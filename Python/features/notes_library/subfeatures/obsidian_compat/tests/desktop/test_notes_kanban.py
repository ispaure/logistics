"""Kanban boards: exact round trips, list/card edits, creation and routing."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from commonUtils.persistence.text import decode_bytes
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from features.notes_library.subfeatures.obsidian_compat.plugins.kanban.board import NEW_KANBAN, Board, edit, is_kanban, stamp
from features.notes_library.subfeatures.obsidian_compat.plugins.kanban.surface import KanbanSession, execute
from features.notes_library.core.library import NotesLibrary
from features.notes_library.core.preparation import prepare_document
from services.documents.storage import DocumentResource

TEST_STAGE = TestStage.REGRESSION

BOARD = """---
kanban-plugin: board
tags:
  - todo
status: implementation
---

> Work one brief at a time. See [[Roadmap|the roadmap]].

## Todo

## In Progress

- [ ] [[Briefs/14 - Validate|P1 · Validate the suite]]
    - Depends on 01–13.
    - 2026-12-02 · Started from `760ffbe`.

## Blocked

- [ ] [[Briefs/17 - LAN|P8 · LAN multiplayer]]
    - Awaiting devices.

## Done

- [x] [[Briefs/18 - Import|P8 · Import files]]
    - Accepted.

- [x] [[Briefs/06 - Resume|P3 · Resume safely]]

%% kanban:settings
```
{"kanban-plugin":"board","list-collapse":[]}
```
%%
"""


class KanbanModelTests(unittest.TestCase):
    def test_detection_needs_the_plugin_frontmatter(self):
        self.assertTrue(is_kanban(BOARD))
        self.assertTrue(is_kanban(BOARD.encode()))
        self.assertTrue(is_kanban(NEW_KANBAN))
        self.assertFalse(is_kanban("# Notes\n\n## Todo\n\n- [ ] a\n"))
        self.assertFalse(is_kanban("---\ntags: [todo]\n---\n## Todo\n"))

    def test_unchanged_boards_round_trip_exactly(self):
        for source in (BOARD, BOARD.replace("\n", "\r\n"), "﻿" + BOARD, BOARD.rstrip("\n"), NEW_KANBAN.decode()):
            self.assertEqual(Board(source).source(), source)
        board = Board(BOARD)
        self.assertEqual([lane.title for lane in board.lanes], ["Todo", "In Progress", "Blocked", "Done"])
        self.assertEqual(board.separator, "\n")
        model = board.model()
        card = model["lanes"][1]["cards"][0]
        self.assertEqual(card["text"].split("\n")[1:], ["- Depends on 01–13.", "- 2026-12-02 · Started from `760ffbe`."])
        self.assertFalse(card["checked"])
        self.assertEqual([c["checked"] for c in model["lanes"][3]["cards"]], [True, True])
        self.assertIn("the roadmap", model["preamble"])

    def test_moves_keep_untouched_lists_and_card_details(self):
        moved = edit(BOARD, "moveCard", {"lane": 1, "card": 0, "toLane": 0, "position": 0})
        self.assertIn(
            "## Todo\n\n- [ ] [[Briefs/14 - Validate|P1 · Validate the suite]]\n    - Depends on 01–13.\n"
            "    - 2026-12-02 · Started from `760ffbe`.\n\n## In Progress\n\n## Blocked\n", moved)
        blocked_and_done = BOARD[BOARD.index("## Blocked"):]
        self.assertTrue(moved.endswith(blocked_and_done))
        self.assertEqual(Board(moved).source(), moved)
        # Reordering within a list.
        reordered = edit(BOARD, "moveCard", {"lane": 3, "card": 1, "toLane": 3, "position": 0})
        done = Board(reordered).model()["lanes"][3]["cards"]
        self.assertTrue(done[0]["text"].startswith("[[Briefs/06"))

    def test_complete_lists_check_cards_and_archive_restores(self):
        source = edit(BOARD, "completeLane", {"lane": 1, "complete": True})
        self.assertIn("## In Progress\n\n**Complete**\n\n- [ ] [[Briefs/14", source)  # existing cards keep their state
        self.assertIn("## Done\n\n- [x]", edit(edit(BOARD, "completeLane", {"lane": 3, "complete": True}),
                                                "completeLane", {"lane": 3, "complete": False}))
        source = edit(BOARD, "completeLane", {"lane": 3, "complete": True})
        self.assertIn("## Done\n\n**Complete**\n", source)
        source = edit(source, "moveCard", {"lane": 2, "card": 0, "toLane": 3, "position": 2})
        self.assertIn("- [x] [[Briefs/17 - LAN", source)
        source = edit(source, "moveCard", {"lane": 3, "card": 2, "toLane": 0, "position": 0})
        self.assertIn("- [ ] [[Briefs/17 - LAN", source)
        archived = edit(source, "archiveCard", {"lane": 0, "card": 0})
        self.assertIn("\n***\n\n## Archive\n\n- [ ] [[Briefs/17 - LAN", archived)
        self.assertLess(archived.index("## Archive"), archived.index("%% kanban:settings"))
        board = Board(archived)
        self.assertEqual(len(board.lanes), 4)
        self.assertEqual(len(board.archive.cards), 1)
        restored = Board(edit(archived, "restoreCard", {"card": 0, "toLane": 2}))
        self.assertEqual(len(restored.archive.cards), 0)
        self.assertEqual(len(restored.lanes[2].cards), 1)

    def test_card_and_list_edits(self):
        source = edit(BOARD, "addCard", {"lane": 0, "text": "Write the guide\n- with details\n\n  nested"})
        self.assertIn("## Todo\n\n- [ ] Write the guide\n    - with details\n\n      nested\n\n## In Progress", source)
        source = edit(source, "editCard", {"lane": 0, "card": 0, "text": "Write the user guide", "toLane": 2})
        self.assertIn("- [ ] [[Briefs/17 - LAN|P8 · LAN multiplayer]]\n    - Awaiting devices.\n\n- [ ] Write the user guide\n", source)
        source = edit(source, "checkCard", {"lane": 1, "card": 0, "checked": True})
        self.assertIn("- [x] [[Briefs/14", source)
        source = edit(source, "renameLane", {"lane": 1, "title": "  Doing  now "})
        source = edit(source, "addLane", {"title": "Later"})
        self.assertIn("## Later\n\n%% kanban:settings", source)
        source = edit(source, "moveLane", {"lane": 4, "position": 0})
        board = Board(source)
        self.assertEqual([lane.title for lane in board.lanes], ["Later", "Todo", "Doing now", "Blocked", "Done"])
        source = edit(source, "deleteLane", {"lane": 0})
        source = edit(source, "deleteCard", {"lane": 2, "card": 0})
        self.assertEqual([len(lane.cards) for lane in Board(source).lanes], [0, 1, 1, 2])
        for action, args in (("addCard", {"lane": 0, "text": "  \n"}), ("renameLane", {"lane": 0, "title": ""}),
                             ("moveCard", {"lane": 9, "card": 0, "toLane": 0, "position": 0}), ("nope", {})):
            with self.subTest(action=action), self.assertRaises(ValueError):
                edit(source, action, args)

    def test_list_titles_keep_inner_hashes(self):
        board = Board("---\nkanban-plugin: board\n---\n\n## C# work ##\n\n## Issue #4\n")
        self.assertEqual([lane.title for lane in board.lanes], ["C# work", "Issue #4"])

    def test_new_board_accepts_cards(self):
        source = edit(NEW_KANBAN.decode(), "addCard", {"lane": 2, "text": "Shipped"})
        self.assertIn("## Done\n\n**Complete**\n- [x] Shipped\n\n%% kanban:settings", source)


class KanbanSessionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / "Work").mkdir()
        (self.root / "Work/Board.md").write_text(BOARD)
        self.library = NotesLibrary(LocalFiles(self.root))
        self.addCleanup(self.library.close)

    def session(self):
        resource = DocumentResource(self.library.provider, "Work/Board.md", max_bytes=1 << 20)
        self.addCleanup(resource.close)
        return KanbanSession(self.library, resource, decode_bytes(resource.read(), path=self.root / "Work/Board.md"))

    def test_commands_save_and_reject_stale_boards(self):
        session = self.session()
        method, model = execute(session, "load", {}, lambda: False)
        self.assertEqual((method, model["title"], len(model["lanes"])), ("draw", "Board", 4))
        method, model = execute(session, "moveCard", {"stamp": model["stamp"], "lane": 2, "card": 0, "toLane": 0,
                                                       "position": 0}, lambda: False)
        self.assertEqual(len(model["lanes"][0]["cards"]), 1)
        self.assertIn("## Todo\n\n- [ ] [[Briefs/17", (self.root / "Work/Board.md").read_text())
        stale = model["stamp"]
        (self.root / "Work/Board.md").write_text(BOARD.replace("Awaiting devices.", "Edited elsewhere."))
        method, model = execute(session, "deleteCard", {"stamp": stale, "lane": 0, "card": 0}, lambda: False)
        self.assertIn("changed in another app", model["notice"])
        self.assertIn("Edited elsewhere.", (self.root / "Work/Board.md").read_text())
        self.assertEqual(model["stamp"], stamp((self.root / "Work/Board.md").read_text()))
        self.assertEqual(execute(session, "open", {"target": "Briefs/14 - Validate"}, lambda: False),
                         ("link", "Briefs/14 - Validate"))
        self.assertEqual(execute(session, "open", {"target": "https://example.com/x"}, lambda: False),
                         ("external", "https://example.com/x"))
        method, model = execute(session, "source", {"stamp": model["stamp"], "text": NEW_KANBAN.decode()}, lambda: False)
        self.assertEqual([lane["title"] for lane in model["lanes"]], ["To do", "In progress", "Done"])

    def test_undo_and_edits_beside_another_apps_changes(self):
        session = self.session()
        path = self.root / "Work/Board.md"
        _, model = execute(session, "load", {}, lambda: False)
        _, model = execute(session, "moveCard", {"stamp": model["stamp"], "lane": 2, "card": 0, "toLane": 0,
                                                  "position": 0}, lambda: False)
        _, model = execute(session, "checkCard", {"stamp": model["stamp"], "lane": 0, "card": 0, "checked": True},
                           lambda: False)
        self.assertEqual(model["undo"], "check card")
        _, model = execute(session, "undo", {}, lambda: False)
        self.assertEqual((model["undo"], model["notice"]), ("move card", "Undid check card."))
        _, model = execute(session, "undo", {}, lambda: False)
        self.assertEqual(path.read_text(), BOARD)
        self.assertEqual(model["undo"], "")
        # Another app edits the Done list; a move between the other lists still applies.
        drawn = model["stamp"]
        path.write_text(BOARD.replace("    - Accepted.", "    - Accepted twice."))
        _, model = execute(session, "moveCard", {"stamp": drawn, "lane": 1, "card": 0, "toLane": 0, "position": 0},
                           lambda: False)
        self.assertEqual(model["notice"], "")
        text = path.read_text()
        self.assertIn("Accepted twice.", text)
        self.assertIn("## Todo\n\n- [ ] [[Briefs/14", text)
        # Undo refuses to overwrite a newer external edit.
        path.write_text(text.replace("Accepted twice.", "Accepted thrice."))
        _, model = execute(session, "undo", {}, lambda: False)
        self.assertIn("cannot be undone", model["notice"])
        self.assertIn("Accepted thrice.", path.read_text())
        # A command for a list another app changed is refused.
        drawn = model["stamp"]
        path.write_text(path.read_text().replace("Accepted thrice.", "Edited."))
        _, model = execute(session, "deleteCard", {"stamp": drawn, "lane": 3, "card": 0}, lambda: False)
        self.assertIn("repeat your change", model["notice"])
        self.assertIn("Edited.", path.read_text())

    def test_creation_and_desktop_routing(self):
        path = self.library.create("Plan", "Work", extension="kanban")
        self.assertEqual(path, "Work/Plan.md")
        self.assertEqual((self.root / path).read_bytes(), NEW_KANBAN)
        result = prepare_document(self.library, path)
        try:
            self.assertEqual(result.kind, "kanban")
            self.assertEqual(result.snapshot.text, NEW_KANBAN.decode())
        finally:
            result.close()
        (self.root / "Work/Plain.md").write_text("# Plain\n")
        result = prepare_document(self.library, "Work/Plain.md")
        try:
            self.assertEqual(result.kind, "markdown")
        finally:
            result.close()


if __name__ == "__main__":
    unittest.main()
