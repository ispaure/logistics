"""Boards in the mobile Notes Library: their notes and files in Files, and stored notebooks."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mobile_build.tests.support import notes as fixtures


NOTEBOOK = "assets/ab12cd34-Sketch.rmdoc"
NOTE = "notes/plan.md"


def board_bytes():
    from features.notebooks.documents.notebook import Notebook
    from features.notes_library.better_canvas.package import BoardArchive
    cards = [dict(id="n", type="file", file=NOTE, source="board", x=0, y=0, width=200, height=120),
             dict(id="r", type="file", file=NOTEBOOK, source="board", x=300, y=0, width=200, height=260)]
    layout = json.dumps({"nodes": cards, "edges": []}).encode()
    return BoardArchive.new().with_board(layout, {
        NOTE: b"# Packing plan\n- tent", NOTEBOOK: Notebook.new("Sketch").to_bytes()}).to_bytes()


class BoardTreeTests(unittest.TestCase):
    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    def board(self):
        path = self.vault / "Trip.bettercanvas"
        path.write_bytes(board_bytes())
        return path

    def test_drop_from_another_window_links_a_library_file_and_imports_outside_files(self):
        from features.notes_library.file_commands.mobile.drag import LibraryDrag
        from features.notes_library.mobile.sessions import open_library_session
        from services.documents.dropped_files import PastedFile
        self.board()

        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'documents')
            self.assertTrue(await owner.open_note('Vault/Trip.bettercanvas'))
            sender = SimpleNamespace(library=owner.library, valid=lambda: True, root=owner.root,
                                     file_command_busy=False, path=None, embedded=None)
            source = LibraryDrag(sender)
            self.assertTrue(source.start('Vault/Projects/Plan.MD'))
            receiver = owner.file_drag.document_drop
            editor = owner.embedded
            with patch.object(editor, 'call', new=AsyncMock()) as call:
                self.assertTrue(receiver.drop(55, 65, token=source.token))
                source.end()
                self.assertTrue(await receiver.task)
                call.assert_awaited_once_with('dropFiles', ['Projects/Plan.MD'], 55, 65)
                call.reset_mock()

                async def photos(_document):
                    return (PastedFile('Photo.png', b'photo bytes'),)

                self.assertTrue(receiver.start(photos, 90, 100))
                self.assertTrue(await receiver.task)
                action, cards, x, y = call.call_args.args
                self.assertEqual((action, x, y), ('dropFiles', 90, 100))
                self.assertEqual(cards[0]['source'], 'board')
                self.assertEqual(editor.snapshot.member(cards[0]['file']), b'photo bytes')
                self.assertFalse(list(self.vault.rglob('Photo.png')))
            source.dispose()
            owner.close()

        self.run_async(exercise())

    def test_board_expands_in_files_and_its_notes_open_the_board(self):
        from features.notes_library.mobile.sessions import open_library_session
        from features.notes_library.panels.mobile import tree_projection
        self.board()

        async def exercise():
            owner = await open_library_session(self.app, self.provider, "Vault", "documents")
            projection = tree_projection.TreeProjection(owner.root, owner.folders, owner.expanded,
                                                     owner.host.folder_visible, boards=owner.boards)
            entry, depth = next(item for item in projection.entries
                                if item[0]["path"] == "Vault/Trip.bettercanvas")
            row = projection.row(entry, depth, expanded=owner.expanded, folder_pages=owner.folder_pages)
            self.assertTrue(row.board and row.expandable and not row.expanded)
            self.assertFalse(row.native_record()["tree_expanded"])

            await owner.toggle_board("Vault/Trip.bettercanvas")
            projection = tree_projection.TreeProjection(owner.root, owner.folders, owner.expanded,
                                                     owner.host.folder_visible, boards=owner.boards)
            paths = [(entry["path"], entry["name"], depth) for entry, depth in projection.entries]
            at = paths.index(("Vault/Trip.bettercanvas", "Trip.bettercanvas", 0))
            self.assertEqual(paths[at + 1:at + 3], [
                ("Vault/Trip.bettercanvas/" + NOTE, "Packing plan", 1),
                ("Vault/Trip.bettercanvas/" + NOTEBOOK, "Sketch.rmdoc", 1)])
            member = projection.row(*projection.entries[at + 1], expanded=owner.expanded,
                                    folder_pages=owner.folder_pages)
            self.assertTrue(member.member and not member.expandable)
            self.assertIsNone(member.native_record()["tree_expanded"])

            # A stored note opens the board in this view with its card chosen.
            with patch("features.notes_library.canvas.mobile.editor.LibraryCanvas.show_member") as show:
                await owner.open_selected_note("Vault/Trip.bettercanvas/" + NOTE)
            self.assertEqual(owner.path, "Vault/Trip.bettercanvas")
            show.assert_called_once_with(NOTE)
            # Long-press actions do not reach into the board.
            await owner.file_actions("Vault/Trip.bettercanvas/" + NOTE)
            self.assertIsNone(owner.sidebar.action_choice)

            await owner.toggle_board("Vault/Trip.bettercanvas")
            self.assertNotIn("Vault/Trip.bettercanvas", owner.boards)
            owner.close()
        self.run_async(exercise())

    def test_stored_notebook_opens_in_place_and_saves_into_the_board(self):
        from features.notes_library.mobile.sessions import open_library_session
        from features.notebooks.documents.notebook import Notebook
        from features.notes_library.better_canvas.package import BoardArchive
        from features.notes_library.better_canvas.members import AttachmentResource
        path = self.board()
        member_path = "Vault/Trip.bettercanvas/" + NOTEBOOK

        async def exercise():
            owner = await open_library_session(self.app, self.provider, "Vault", "documents")
            self.assertTrue(await owner.open_note("Vault/Trip.bettercanvas"))
            await owner.open_selected_note(member_path)
            self.assertEqual(owner.path, member_path)
            editor = owner.embedded
            self.assertEqual(editor.kind, "notebook")
            self.assertIsInstance(editor.panel.document.resource, AttachmentResource)
            self.assertFalse(editor.panel.state()["can_delete"])
            # The breadcrumb shows the board as the notebook's folder; it opens the board.
            owner.refresh_breadcrumbs()
            crumbs = [child for box in owner.breadcrumbs.children for child in getattr(box, "children", ())
                      if getattr(child, "breadcrumb_folder", None)]
            self.assertEqual([button.breadcrumb_folder for button in crumbs], ["Vault/Trip.bettercanvas"])
            self.assertEqual(crumbs[0].breadcrumb_path, "Vault/Trip.bettercanvas")

            editor.panel.web.evaluate_javascript = AsyncMock(return_value=None)
            editor.panel.editor.apply({"op": "add-page"})
            before = path.read_bytes()
            self.assertTrue(await editor.save())
            self.assertNotEqual(path.read_bytes(), before)
            saved = BoardArchive.from_bytes(path.read_bytes())
            self.assertEqual(len(Notebook.read(saved.members[NOTEBOOK]).pages), 2)
            self.assertIn(NOTE, saved.members)

            # Back returns to the board.
            await owner.navigate_history(-1)
            self.assertEqual(owner.path, "Vault/Trip.bettercanvas")
            owner.close()
        self.run_async(exercise())


class BoardEditNotebookTests(unittest.TestCase):
    def canvas(self, members):
        from features.notes_library.canvas.mobile import editor as host
        canvas = object.__new__(host.LibraryCanvas)
        canvas.serial = asyncio.Lock()
        canvas.closed, canvas.path = False, "Trip.bettercanvas"
        canvas.snapshot = SimpleNamespace(container=True, archive=SimpleNamespace(members=members))
        canvas.browser = SimpleNamespace(embedded=canvas, notice=SimpleNamespace(text=""),
                                         open_note=AsyncMock(return_value=True))
        canvas.active = lambda: True
        requests = [dict(op="editEmbedded", name=NOTEBOOK)]

        async def call(name, *args):
            return json.dumps(requests) if name == "drain" else None
        canvas.call = call
        return canvas

    def test_edit_notebook_opens_it_in_place_of_the_board(self):
        canvas = self.canvas({NOTEBOOK: b"book"})
        asyncio.run(canvas.drain())
        canvas.browser.open_note.assert_awaited_once_with("Trip.bettercanvas/" + NOTEBOOK)

    def test_unsaved_notebook_card_asks_to_save_the_board_first(self):
        canvas = self.canvas({})
        asyncio.run(canvas.drain())
        canvas.browser.open_note.assert_not_awaited()
        self.assertEqual(canvas.browser.notice.text, "Save the board first, then edit this notebook.")

    def test_native_rows_expand_boards_and_keep_stored_files_in_place(self):
        from features.notes_library.panels.mobile.tree_rows import NativeTreeRows
        rows = object.__new__(NativeTreeRows)
        toggled = []
        rows.owner = SimpleNamespace(toggle_board=AsyncMock(side_effect=toggled.append),
                                     toggle_folder=AsyncMock(), file_drag=SimpleNamespace(start=lambda path: True))
        rows.current = lambda row: True
        rows.spawn = asyncio.run
        board = SimpleNamespace(path="Trip.bettercanvas", folder=False, board=True, tree_expanded=False)
        rows.toggle(board)
        self.assertEqual(toggled, ["Trip.bettercanvas"])
        rows.owner.toggle_folder.assert_not_awaited()
        member = SimpleNamespace(path="Trip.bettercanvas/" + NOTE, folder=False, member=True, tree_expanded=None)
        rows.toggle(member)
        self.assertEqual(toggled, ["Trip.bettercanvas"])
        with patch.object(NativeTreeRows, "drag_token", "token"):
            self.assertFalse(rows.start_drag(member))
            self.assertTrue(rows.start_drag(board))

    def test_member_chosen_before_the_board_is_ready_is_selected_once_it_starts(self):
        from features.notes_library.canvas.mobile import editor as host
        canvas = object.__new__(host.LibraryCanvas)
        canvas.ready, canvas.focus_member = False, None
        canvas.show_member(NOTE)
        self.assertEqual(canvas.focus_member, NOTE)


if __name__ == "__main__":
    unittest.main()
