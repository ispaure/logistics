"""Neural view indexing, visibility, incremental edits and retirement on synthetic libraries."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from features.notes_library.links.catalog import Catalog, markdown_scopes
from features.notes_library.neural_view.feed import NeuralViewFeed
from features.notes_library.subfeatures.obsidian_compat.vault_config import excluded_patterns
from features.notes_library.core.library import NotesLibrary

TEST_STAGE = TestStage.REGRESSION


class NeuralViewTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Graph worker checks require Node.")
    def test_shipped_worker_search_filters_depth_and_color_groups(self):
        subprocess.run(
            [
                shutil.which("node"),
                Path(__file__).with_name("neural_view_worker_checks.js"),
            ],
            check=True,
            timeout=15,
        )

    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        # The Neural view cache writes to app-private storage; keep it in the test folder.
        self.enterContext(patch.dict("os.environ", {"COMMONUTILS_STORAGE_ROOT": str(base / "storage")}))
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

    def test_bases_metadata_and_shared_neural_view_edges(self):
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

    def test_property_links_share_edges_with_body_links_and_follow_edits(self):
        source = self.root / "Properties.md"
        (self.root / "Dated 1.2.markdown").write_text("")
        (self.root / "Plain text.md").write_text("")
        source.write_text(
            '---\nrelated: "[[B#Heading|Display]]"\n'
            'topics: ["[[Dated 1.2]]", "Plain text"]\n'
            'details:\n  - "[cover](asset.png)"\n  - page: "[[Orphan]]"\n'
            '  - hidden: "[[Private/C]]"\n'
            '"[[Plain text]]": "https://example.com"\n---\n'
            "[reference][one] [[#Section]] `[[Plain text]]`\n\n[one]: B.md\n"
        )
        catalog = Catalog(self.library, self.visible).scan(lambda: False)
        path = "Library/Properties.md"
        self.assertEqual(
            catalog.file(path)["links"],
            ("Library/B.md", "Library/Dated 1.2.markdown", "Library/Orphan.md", "Library/asset.png"),
        )
        self.assertEqual(catalog.file("Library/Orphan.md")["backlinks"], (path,))
        source.write_text('---\nrelated: "[[Plain text]]"\n---\n')
        self.library.connection_index.invalidate(path)
        catalog.update([path], lambda: False)
        self.assertEqual(catalog.file(path)["links"], ("Library/Plain text.md",))
        self.assertEqual(catalog.file("Library/Orphan.md")["backlinks"], ())

    def test_saved_neural_view_cache_reopens_without_rereading_unchanged_notes(self):
        from features.notes_library.neural_view.cache import NeuralViewCache

        initial = Catalog(self.library, self.visible).scan(lambda: False)
        cache = NeuralViewCache(self.library)
        self.assertIsNotNone(cache.location)
        path = cache.location.folder / NeuralViewCache.NAME
        self.assertTrue(str(path).startswith(str(self.root.parent / "storage" / "Location Data" / "Local")))
        cache.save(positions={"Library/A.md": [12.5, -3.0], "tag:demo": [1, 2]})
        if sys.platform != "win32":
            # Windows has no POSIX owner-only mode bits to check.
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(any(p.name.startswith(".") for p in self.root.iterdir()),
                         "the cache never writes into the library")

        # A new session starts with an empty in-memory index.
        reopened = NotesLibrary(LocalFiles(self.root.parent), "Library",
                                index_database=self.root.parent / "index.sqlite")
        self.addCleanup(reopened.close)
        positions = NeuralViewCache(reopened).load()
        self.assertEqual(positions["Library/A.md"], [12.5, -3.0])
        with patch.object(reopened, "read", wraps=reopened.read) as read:
            restored = Catalog(reopened, self.visible).scan(lambda: False)
        read.assert_not_called()
        self.assertEqual(initial.rows, restored.rows)

        # A changed file has a new revision, so only it is read again.
        (self.root / "B.md").write_text("B now links [[Orphan]]")
        another = NotesLibrary(LocalFiles(self.root.parent), "Library",
                               index_database=self.root.parent / "index.sqlite")
        self.addCleanup(another.close)
        NeuralViewCache(another).load()
        with patch.object(another, "read", wraps=another.read) as read:
            updated = Catalog(another, self.visible).scan(lambda: False)
        self.assertEqual([call.args[0] for call in read.call_args_list], ["Library/B.md"])
        self.assertIn("Library/Orphan.md", updated.file("Library/B.md")["links"])

        # A corrupt cache is ignored rather than trusted.
        path.write_bytes(b"not a cache")
        self.assertEqual(NeuralViewCache(another).load(), {})

        class PrivateFiles(LocalFiles):
            private = True

        private = NotesLibrary(PrivateFiles(self.root.parent), "Library",
                               index_database=self.root.parent / "private.sqlite")
        self.addCleanup(private.close)
        self.assertIsNone(NeuralViewCache(private).location,
                          "a protected library without a credential key is never cached")

    def test_saved_neural_view_draws_first_and_the_scan_sends_only_changes(self):
        def messages(feed, done):
            seen, chunks = [], {}
            deadline = monotonic() + 6
            while monotonic() < deadline:
                packet = feed.pop()
                if packet is None:
                    sleep(.01)
                    continue
                chunks.setdefault(packet.kind, []).append(packet.text)
                if packet.last:
                    seen.append((packet.kind, json.loads("".join(chunks.pop(packet.kind)))))
                    if done(seen):
                        return seen
            self.fail("Graph stopped: " + repr([kind for kind, _ in seen]))

        def completes(count):
            return lambda seen: sum(kind == "complete" for kind, _ in seen) >= count

        first = NeuralViewFeed(self.library, self.visible)
        try:
            opened = messages(first, completes(1))
            first.remember_layout({"Library/A.md": [1.0, 2.0]})
            deadline = monotonic() + 3
            while first._layout is not None and monotonic() < deadline:
                sleep(.01)
        finally:
            first.close()
            first.thread.join(3)
        self.assertNotIn("positions", [kind for kind, _ in opened], "Nothing saved yet")

        # A note changes and one is deleted while the Neural view is closed.
        (self.root / "B.md").write_text("B now links [[Orphan]]")
        (self.root / "asset.png").unlink()
        reopened = NotesLibrary(LocalFiles(self.root.parent), "Library",
                                index_database=self.root.parent / "index.sqlite")
        self.addCleanup(reopened.close)
        second = NeuralViewFeed(reopened, self.visible)
        try:
            seen = messages(second, completes(2))
        finally:
            second.close()
            second.thread.join(3)
        kinds = [kind for kind, _ in seen]
        first_complete = kinds.index("complete")
        self.assertEqual(kinds[0], "positions")
        self.assertIn("reset", kinds[:first_complete], "The saved Neural view is drawn before scanning")
        drawn = {row["id"] for kind, rows in seen[:first_complete] if kind == "rows" for row in rows}
        self.assertIn("Library/asset.png", drawn)
        self.assertNotIn("progress", kinds[:first_complete])
        after = seen[first_complete + 1:]
        self.assertNotIn("reset", [kind for kind, _ in after], "The view is corrected in place")
        removed = [path for kind, paths in after if kind == "remove" for path in paths]
        self.assertEqual(removed, ["Library/asset.png"])
        updated = [row["id"] for kind, rows in after if kind == "rows" for row in rows]
        self.assertIn("Library/B.md", updated)
        self.assertNotIn("Library/Orphan.md", updated, "Unchanged rows are not resent")

    def test_reopened_index_reuses_connections_and_rechecks_visibility(self):
        initial = Catalog(self.library, self.visible).scan(lambda: False)
        with (
            patch.object(self.library, "read", wraps=self.library.read) as read,
            patch.object(Catalog, "_lookup", side_effect=AssertionError("Repeated resolution")),
        ):
            reopened = Catalog(self.library, self.visible).scan(lambda: False)
        read.assert_not_called()
        self.assertEqual(initial.rows, reopened.rows)
        restricted = Catalog(
            self.library, lambda path, **kwargs: self.visible(path) and not path.endswith("/Missing")
        ).scan(lambda: False)
        self.assertEqual(restricted.file("Library/A.md")["unresolved"], ())
        expanded = Catalog(self.library, lambda *_args, **_kw: True).scan(lambda: False)
        self.assertIn("Library/Private/C.md", expanded.file("Library/A.md")["links"])
        (self.root / "A.md").write_text('---\nrelated: "[[Orphan]]"\n---\n')
        updated = Catalog(self.library, self.visible).scan(lambda: False)
        self.assertEqual(updated.file("Library/A.md")["links"], ("Library/Orphan.md",))

    def test_neural_view_reports_live_counts_without_the_shared_filename_queue(self):
        entered, release = Event(), Event()
        original = self.library.read

        def delayed(*args, **kwargs):
            entered.set()
            release.wait(3)
            return original(*args, **kwargs)

        def packets_until(feed, done):
            deadline = monotonic() + 4
            while monotonic() < deadline:
                packet = feed.pop()
                if packet:
                    yield packet
                    if done(packet):
                        return
                else:
                    sleep(.01)
            self.fail("Graph progress stopped")

        with (
            patch("features.notes_library.files.operations.directory_index",
                  side_effect=AssertionError("Graph queued behind the shared index")),
            patch.object(self.library, "read", side_effect=delayed),
        ):
            feed = NeuralViewFeed(self.library, self.visible)
            try:
                first = list(packets_until(feed, lambda p: p.kind == "progress" and '"links"' in p.text))
                self.assertEqual([json.loads(p.text)["phase"] for p in first][0], "folders")
                self.assertEqual(json.loads(first[-1].text),
                                 dict(phase="links", done=0, total=4, nodes=4, links=0, tags=0))
                self.assertTrue(entered.wait(3))
                release.set()
                trailing = list(packets_until(feed, lambda p: p.kind == "complete" or p.kind == "error"))
                updates = [json.loads(p.text) for p in trailing if p.kind == "progress"]
                self.assertEqual(updates[-2], dict(phase="links", done=4, total=4, nodes=4, links=2, tags=2))
                self.assertEqual(updates[-1], dict(phase="building"))
                self.assertEqual(trailing[-1].kind, "complete")
            finally:
                release.set()
                feed.close()
                feed.thread.join(3)

    def test_excluded_patterns_and_delayed_worker_retirement(self):
        (self.root / ".obsidian").mkdir()
        (self.root / ".obsidian/app.json").write_text(
            json.dumps({"userIgnoreFilters": ["Work", "/draft/"]})
        )
        self.assertEqual(
            excluded_patterns(self.library, lambda: False), ["Work", "/draft/"]
        )
        entered, release = Event(), Event()
        original = self.library.read

        def delayed(*args, **kwargs):
            entered.set()
            release.wait(3)
            return original(*args, **kwargs)

        with patch.object(self.library, "read", side_effect=delayed):
            feed = NeuralViewFeed(self.library, self.visible)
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
        with patch("features.notes_library.neural_view.feed.CHUNK", 16):
            feed = NeuralViewFeed(library, self.visible)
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
                self.assertFalse(library.connection_index._rows)
                self.assertFalse(library.connection_index._resolutions)
                self.assertFalse(feed.openable("Library/A.md"))
                self.assertFalse(database.exists())
            finally:
                feed.close()
                library.close()

    def test_localcrypt_revocation_retires_the_live_index_and_queued_body(self):
        from features.rclone.credentials import application_session as session
        from tests.support.local_crypt_fixture import crypt_fixture, require_pinned_rclone

        binary = require_pinned_rclone()
        with (
            TemporaryDirectory() as directory,
            crypt_fixture(directory, binary, pull=False) as fixture,
        ):
            database = Path(directory) / "plain-index.sqlite"
            library = NotesLibrary(fixture.provider, index_database=database)
            feed = NeuralViewFeed(library)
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


class NeuralViewSavedNamesTests(unittest.TestCase):
    """Names written to disk or kept in saved history stay the same across releases."""

    def test_saved_layout_file_store_key_and_history_entry_keep_their_names(self):
        from features.notes_library.core.documents import NEURAL_VIEW_ENTRY
        from features.notes_library.neural_view.cache import NeuralViewCache
        from services.location_cache.store import BUILT_IN

        # Each library's saved layout file in its Location Data folder.
        self.assertEqual(NeuralViewCache.NAME, "graph.z")
        # The location cache store key that Saved data counts and deletes by.
        self.assertIn("graphs", [store.key for store in BUILT_IN])
        # The history entry a tab or note history keeps for the view.
        self.assertEqual(NEURAL_VIEW_ENTRY, "\x00graph")

    def test_launch_migration_still_reads_the_old_shared_cache_folder(self):
        import inspect
        from services import location_data

        self.assertIn("'NotesGraph'", inspect.getsource(location_data.migrate_legacy_graphs))
