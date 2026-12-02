"""Graph indexing, visibility, incremental edits and retirement on synthetic libraries."""

import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from features.notes_library.catalog import Catalog, markdown_scopes
from features.notes_library.graph import GraphFeed, vault_exclusions
from features.notes_library.notes import NotesLibrary

TEST_STAGE = TestStage.REGRESSION


class GraphTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Graph worker checks require Node.")
    def test_shipped_worker_search_filters_depth_and_color_groups(self):
        subprocess.run(
            [
                shutil.which("node"),
                Path(__file__).with_name("notes_graph_worker_checks.js"),
            ],
            check=True,
            timeout=15,
        )

    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root = base / "Library"
        self.root.mkdir()
        self.library = NotesLibrary(
            LocalFiles(base), "Library", index_database=base / "index.sqlite"
        )
        self.addCleanup(self.library.close)
        self.visible = lambda path, **kwargs: "Private" not in path
        (self.root / "Private").mkdir()
        (self.root / "Private" / "C.md").write_text("[[A]]")
        (self.root / "A.md").write_text(
            "---\ntags: [demo/project]\nrating: 3\n---\n[[B]] ![[asset.png]] "
            "[[Missing]] [[Private/C]] [outside](../outside.md) #alpha \x60#literal\x60"
        )
        (self.root / "B.md").write_text("B")
        (self.root / "asset.png").write_bytes(b"\x89PNG")
        (self.root / "Orphan.md").write_text("")

    def test_bases_metadata_and_shared_graph_edges(self):
        (self.root / "Broken.md").write_bytes(b"\xff")
        rows = {
            r["path"]: r
            for r in self.library.connection_index.files(
                self.library, visible=self.visible, cancelled=lambda: False
            )
        }
        a = rows["Library/A.md"]
        self.assertEqual(a["properties"]["rating"], 3)
        self.assertEqual(set(a["tags"]), {"alpha", "demo/project"})
        self.assertEqual(set(a["links"]), {"Library/B.md", "Library/asset.png"})
        self.assertEqual(a["unresolved"], (("Missing", "Library/Missing"),))
        self.assertEqual(rows["Library/B.md"]["backlinks"], ("Library/A.md",))
        self.assertNotIn("Library/Private/C.md", rows)
        self.assertEqual(rows["Library/Orphan.md"]["links"], ())
        self.assertTrue(rows["Library/Broken.md"]["unreadable_text"])

    def test_markdown_search_scopes_follow_real_headings_and_task_blocks(self):
        scopes = markdown_scopes(
            "---\nx: 1\n---\nFirst\n=====\n- [ ] one\n  continued\n"
            "- [x] two\n\n~~~md\n# fake heading\n- [ ] fake task\n~~~\n# Last\n"
        )
        self.assertEqual(scopes["section"], [[0, 3], [3, 13], [13, 14]])
        self.assertEqual(scopes["task"], [[5, 7, False], [7, 8, True]])
        self.assertIn([9, 13], scopes["block"])

    def test_edit_updates_only_the_changed_note_and_affected_neighbors(self):
        catalog = Catalog(self.library, self.visible).scan(lambda: False)
        entry = self.library.entry("Library/A.md")
        with patch.object(
            self.library, "entry", side_effect=AssertionError("Redundant stat")
        ):
            note = self.library.connection_index.note(
                self.library, "Library/A.md", entry=entry
            )
            self.assertEqual(note["revision"], entry["revision"])
        (self.root / "A.md").write_text("[[Orphan]]")
        self.library.connection_index.invalidate("Library/A.md")
        with patch.object(self.library, "read", wraps=self.library.read) as read:
            changes = catalog.update(["Library/A.md"], lambda: False)
        self.assertEqual([c.args[0] for c in read.call_args_list], ["Library/A.md"])
        self.assertEqual(
            changes,
            {"Library/A.md", "Library/B.md", "Library/asset.png", "Library/Orphan.md"},
        )
        self.assertEqual(
            catalog.file("Library/Orphan.md")["backlinks"], ("Library/A.md",)
        )
        self.assertEqual(catalog.file("Library/B.md")["backlinks"], ())
        self.assertIsNone(catalog.update(["Library/renamed.md"], lambda: False))

    def test_vault_exclusions_and_delayed_worker_retirement(self):
        (self.root / ".obsidian").mkdir()
        (self.root / ".obsidian/app.json").write_text(
            json.dumps({"userIgnoreFilters": ["Work", "/draft/"]})
        )
        self.assertEqual(
            vault_exclusions(self.library, lambda: False), ["Work", "/draft/"]
        )
        entered, release = Event(), Event()
        original = self.library.read

        def delayed(*args, **kwargs):
            entered.set()
            release.wait(3)
            return original(*args, **kwargs)

        with patch.object(self.library, "read", side_effect=delayed):
            feed = GraphFeed(self.library, self.visible)
            try:
                self.assertTrue(entered.wait(3))
                feed.close()
                self.library.close()
            finally:
                release.set()
                feed.thread.join(3)
        self.assertFalse(feed.thread.is_alive())
        self.assertFalse(feed.openable("Library/A.md"))
        self.assertIsNone(feed.pop())

    def test_private_feed_revoked_with_a_full_output_queue(self):
        class PrivateFiles(LocalFiles):
            private = True

        database = self.root.parent / "private-names.sqlite"
        library = NotesLibrary(
            PrivateFiles(self.root.parent), "Library", index_database=database
        )
        with patch("features.notes_library.graph.CHUNK", 16):
            feed = GraphFeed(library, self.visible)
            try:
                deadline = monotonic() + 3
                while monotonic() < deadline:
                    with feed._lock:
                        if len(feed._output) == 4:
                            break
                    sleep(0.01)
                else:
                    self.fail("Private graph never filled its bounded message queue")
                library.close()
                self.assertIsNone(feed.pop())
                feed.thread.join(3)
                self.assertFalse(feed.thread.is_alive())
                self.assertFalse(feed._output)
                self.assertFalse(feed.openable("Library/A.md"))
                self.assertFalse(database.exists())
            finally:
                feed.close()
                library.close()

    def test_localcrypt_revocation_retires_the_live_index_and_queued_body(self):
        from features.rclone import session
        from tests.local_crypt_fixture import crypt_fixture, require_pinned_rclone

        binary = require_pinned_rclone()
        with (
            TemporaryDirectory() as directory,
            crypt_fixture(directory, binary, pull=False) as fixture,
        ):
            database = Path(directory) / "plain-index.sqlite"
            library = NotesLibrary(fixture.provider, index_database=database)
            feed = GraphFeed(library)
            try:
                deadline = monotonic() + 12
                while monotonic() < deadline:
                    packet = feed.pop()
                    if packet and packet.kind == "error":
                        self.fail(packet.text)
                    if packet and packet.kind == "complete" and packet.last:
                        break
                    sleep(0.01)
                else:
                    self.fail("Encrypted graph never published its inventory")
                self.assertTrue(feed.openable("note.md"))
                self.assertFalse(database.exists())
                feed.request("contents")
                session.forget(fixture.provider.context)
                self.assertFalse(feed.openable("note.md"))
                self.assertIsNone(feed.pop())
                feed.thread.join(3)
                self.assertFalse(feed.thread.is_alive())
                self.assertFalse(feed._output)
            finally:
                feed.close()
                library.close()
