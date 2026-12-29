"""Better Canvas archive format, library integration and desktop editing."""

import json
import sys
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from commonUtils.testing.stages import TestStage
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.better_canvas.package import BOARD, MANIFEST, BoardArchive, new_board
from features.notes_library.canvas.runtime import canvas_snapshot, validate_canvas
from features.notes_library.canvas.json_canvas import canvas_index
from features.notes_library.core.library import NotesLibrary
from features.notes_library.core.documents import document_kind

TEST_STAGE = TestStage.REGRESSION


def archive(members):
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as zipped:
        for name, data in members.items():
            # ZipInfo turns "\" into "/" on Windows; keep the raw name so
            # unsafe names reach the reader on every platform.
            info = zipfile.ZipInfo(name)
            info.filename = name
            zipped.writestr(info, data)
    return output.getvalue()


def board(*nodes):
    return json.dumps({"nodes": list(nodes), "edges": []})


TEXT_CARD = dict(id="a", type="text", text="Kickoff agenda", x=0, y=0, width=200, height=100)


class BoardArchiveTests(TestCase):
    def test_new_board_has_manifest_and_empty_board(self):
        data = new_board()
        with zipfile.ZipFile(BytesIO(data)) as zipped:
            names = zipped.namelist()
            manifest = json.loads(zipped.read(MANIFEST))
        self.assertEqual(names[0], MANIFEST)
        self.assertIn(BOARD, names)
        self.assertEqual((manifest["format"], manifest["version"]), ("logistics-bettercanvas", 1))
        self.assertEqual(json.loads(BoardArchive.from_bytes(data).board), {"nodes": [], "edges": []})

    def test_saving_replaces_board_and_keeps_notes_and_assets(self):
        image = bytes(range(256)) * 8
        cards = [dict(id=i, type="file", file=f, source="board", x=0, y=0, width=10, height=10)
                 for i, f in (("n", "notes/n1.md"), ("p", "assets/photo.png"))]
        data = archive({BOARD: board(*cards), "notes/n1.md": "# Note", "assets/photo.png": image})
        snapshot = canvas_snapshot(data, "Plans/Trip.bettercanvas")
        saved = snapshot.encode(board(TEXT_CARD, *cards))
        validate_canvas(saved)
        reopened = BoardArchive.from_bytes(saved)
        self.assertEqual(json.loads(reopened.board)["nodes"][0]["text"], "Kickoff agenda")
        self.assertEqual(json.loads(reopened.board)["nodes"][1]["source"], "board")
        self.assertEqual(reopened.members["notes/n1.md"], b"# Note")
        self.assertEqual(reopened.members["assets/photo.png"], image)
        self.assertEqual(reopened.notes(), ["notes/n1.md"])
        self.assertEqual(reopened.assets(), ["assets/photo.png"])
        self.assertIn("modified", reopened.manifest)

    def test_unchanged_board_text_round_trips(self):
        data = archive({BOARD: board(TEXT_CARD)})
        snapshot = canvas_snapshot(data, "Trip.bettercanvas")
        self.assertEqual(BoardArchive.from_bytes(snapshot.encode(snapshot.text)).board, board(TEXT_CARD).encode())

    def test_unsafe_or_unexpected_members_are_refused(self):
        names = ["../escape.md", "/abs.md", "notes/../../x.md", "C:/x.md", "stray.txt"]
        if sys.platform != "win32":
            # Windows zipfile already reads "\" as "/", giving a safe name.
            names.append("notes\\x.md")
        for name in names:
            with self.subTest(name=name), self.assertRaises(ValueError):
                BoardArchive.from_bytes(archive({BOARD: board(), name: "x"}))

    def test_damaged_or_foreign_archives_are_refused(self):
        with self.assertRaises(ValueError):
            BoardArchive.from_bytes(b'{"nodes":[]}')
        cases = {
            "no board": archive({"notes/a.md": "x"}),
            "bad board": archive({BOARD: "[]"}),
            "foreign": archive({BOARD: board(), MANIFEST: json.dumps({"format": "other"})}),
            "newer": archive({BOARD: board(), MANIFEST: json.dumps({"version": 99})}),
        }
        for label, data in cases.items():
            with self.subTest(label), self.assertRaises(ValueError):
                validate_canvas(data)

    def test_search_index_reads_board_text(self):
        text, _ = canvas_index(archive({BOARD: board(TEXT_CARD)}))
        self.assertIn("Kickoff agenda", text)


class EmbeddedContentTests(TestCase):
    def setUp(self):
        self.snapshot = canvas_snapshot(archive({BOARD: board()}), "Trip.bettercanvas")

    def embedded_card(self, member, identity="e"):
        return dict(id=identity, type="file", file=member, source="board", x=0, y=0, width=200, height=100)

    def test_embedded_files_and_notes_are_saved_only_while_referenced(self):
        asset = self.snapshot.embed("../Photo 1.png", b"png-bytes")
        self.assertRegex(asset, r"^assets/[0-9a-f]{8}-Photo 1\.png$")
        self.snapshot.update_notes({"notes/n1.md": "# Agenda"})
        saved = BoardArchive.from_bytes(self.snapshot.encode(
            board(self.embedded_card(asset), self.embedded_card("notes/n1.md", "n"))))
        self.assertEqual(saved.members[asset], b"png-bytes")
        self.assertEqual(saved.members["notes/n1.md"], b"# Agenda")
        # Removing the card drops its file on save, but the session keeps it for undo.
        reloaded = canvas_snapshot(self.snapshot.encode(board()), "Trip.bettercanvas", previous=self.snapshot)
        self.assertEqual(BoardArchive.from_bytes(reloaded.encode(board())).assets(), [])
        restored = BoardArchive.from_bytes(reloaded.encode(board(self.embedded_card(asset))))
        self.assertEqual(restored.members[asset], b"png-bytes")

    def test_notes_are_validated_and_editor_options_list_them(self):
        for name in ("assets/x.md", "notes/../x.md", "notes/x.txt"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.snapshot.update_notes({name: "x"})
        self.snapshot.update_notes({"notes/n1.md": "Hello"})
        self.assertEqual(self.snapshot.editor_options()["notes"], {"notes/n1.md": "Hello"})

    def test_previews(self):
        image = self.snapshot.embed("dot.png", b"\x89PNG")
        other = self.snapshot.embed("clip.mp4", b"0" * 10)
        self.assertTrue(self.snapshot.preview(image)["image"].startswith("data:image/png;base64,"))
        self.assertEqual(self.snapshot.preview(other)["text"], "MP4  ·  10 bytes")
        with self.assertRaises(ValueError):
            self.snapshot.preview("assets/missing.png")

    def test_search_reads_notes_and_neural_view_skips_embedded_files(self):
        data = archive({BOARD: board(self.embedded_card("assets/a-x.png")), "notes/n.md": "Packing list",
                        "assets/a-x.png": b"x"})
        text, targets = canvas_index(data)
        self.assertIn("Packing list", text)
        self.assertEqual(targets, ())

    def test_plain_canvas_refuses_board_requests(self):
        from features.notes_library.canvas.runtime import query
        plain = canvas_snapshot(board().encode(), "Map.canvas")
        # A plain canvas saves uploads as library attachments (test_notes_library_drops);
        # stored files and sub-boards stay Better Canvas features.
        for request in ({"op": "embed", "name": "a", "data": ""}, {"op": "embeddedPreview", "name": "a"},
                        {"op": "newBoard"}):
            with self.subTest(op=request["op"]), self.assertRaises(ValueError):
                query(None, "Map.canvas", request, visible=None, cancelled=lambda: False, snapshot=plain)

    def test_background_import_keeps_the_image_for_both_canvas_formats(self):
        from base64 import b64encode
        from io import BytesIO
        import tempfile
        from commonUtils.runtime.resources.documents import LocalDocuments
        from PIL import Image
        from features.notes_library.canvas.runtime import import_attachment, query

        with BytesIO() as output, Image.new('RGB', (20, 15), 'blue') as picture:
            picture.save(output, format='PNG')
            data = output.getvalue()
        request = dict(op='embed', target='background', name='Sky.png', data=b64encode(data).decode(), serial=8)
        access = dict(visible=lambda *args, **kwargs: True, cancelled=lambda: False)
        with tempfile.TemporaryDirectory() as directory:
            picked_file = Path(directory, 'Sky.png')
            picked_file.write_bytes(data)
            library = NotesLibrary(LocalFiles(Path(directory)), '')
            try:
                for path, snapshot in [('Trip.bettercanvas', self.snapshot),
                                       ('Trip.canvas', canvas_snapshot(board().encode(), 'Trip.canvas'))]:
                    if path.endswith('.canvas'):
                        result = import_attachment(library, path, snapshot, dict(target='background', serial=8),
                                                   access['cancelled'], selected=(LocalDocuments(), picked_file))
                    else:
                        result = query(library, path, request, snapshot=snapshot, **access)
                    action, (serial, member, embedded, error) = result
                    self.assertEqual((action, serial, error), ('pickedAttachment', 8, ''))
                    group = dict(id='g', type='group', x=0, y=0, width=400, height=280, background=member)
                    if embedded:
                        group['backgroundSource'] = 'board'
                        snapshot = canvas_snapshot(snapshot.encode(board(group)), path)
                    op = 'embeddedPreview' if embedded else 'preview'
                    action, (_, preview) = query(library, path, dict(op=op, name=member, key='group', background=True),
                                                 snapshot=snapshot, **access)
                    self.assertEqual(action, 'receivePreview')
                    self.assertTrue(preview['image'].startswith('data:image/png;base64,'))
            finally:
                library.close()

    def test_promote_copies_into_the_library(self):
        import tempfile
        from base64 import b64encode
        from features.notes_library.canvas.runtime import query
        yes = lambda *a, **k: True
        with tempfile.TemporaryDirectory() as directory:
            library = NotesLibrary(LocalFiles(Path(directory)), "")
            self.addCleanup(library.close)
            action, (member, *_rest) = query(library, "Trip.bettercanvas", {
                "op": "embed", "name": "a.pdf", "data": b64encode(b"%PDF").decode(), "point": None},
                visible=yes, cancelled=lambda: False, snapshot=self.snapshot)
            self.assertEqual(action, "embedded")
            action, (identity, path) = query(library, "Trip.bettercanvas", {
                "op": "promote", "id": "e", "name": member, "destination": "Docs/a.pdf"},
                visible=yes, cancelled=lambda: False, snapshot=self.snapshot)
            self.assertEqual((action, identity, path), ("promoted", "e", "Docs/a.pdf"))
            self.assertEqual((Path(directory) / "Docs/a.pdf").read_bytes(), b"%PDF")
            query(library, "Trip.bettercanvas", {
                "op": "promote", "id": "n", "name": "notes/n.md", "text": "# Note", "destination": "Note.md"},
                visible=yes, cancelled=lambda: False, snapshot=self.snapshot)
            self.assertEqual((Path(directory) / "Note.md").read_text(), "# Note")
            with self.assertRaises((OSError, ValueError)):
                query(library, "Trip.bettercanvas", {
                    "op": "promote", "id": "e", "name": member, "destination": "Docs/a.pdf"},
                    visible=yes, cancelled=lambda: False, snapshot=self.snapshot)


class BoardLibraryTests(TestCase):
    def test_library_creates_and_routes_better_canvas(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            library = NotesLibrary(LocalFiles(Path(directory)), "")
            self.addCleanup(library.close)
            path = library.create("Trip", None, extension="bettercanvas")
            self.assertEqual(path, "Trip.bettercanvas")
            self.assertEqual(document_kind(path), "canvas")
            validate_canvas((Path(directory) / path).read_bytes())
            self.assertEqual(library.read_text(path), "")


class BoardHostTests(QtTestCase):
    def test_desktop_editor_opens_and_saves_into_the_archive(self):
        from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary
        from shiboken6 import isValid

        self.app = qt.QApplication.instance() or qt.QApplication([])
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / "Trip.bettercanvas").write_bytes(
                archive({BOARD: board(TEXT_CARD), "assets/a.bin": b"\0keep"}))
            owner = TabbedNotesLibrary(lambda: LocalFiles(root), "Board tests")
            owner.resize(980, 720)
            owner.show()
            self.enterContext(patch.object(qt.QMessageBox, "question",
                                           return_value=qt.QMessageBox.StandardButton.Discard))
            self.addCleanup(lambda: owner.close() if isValid(owner) else None)
            self.wait_until(lambda: not owner.progress.busy)
            pane = owner.open_note("Trip.bettercanvas", new_tab=True)
            self.wait_until(lambda: bool(pane.structured_editors.get("canvas"))
                            and pane.structured_editors["canvas"].ready, timeout=15)
            editor = pane.structured_editors["canvas"]
            editor.web.page().runJavaScript("board.pick('a'); board.move(12,0)")
            self.wait_until(lambda: editor.dirty)
            self.assertTrue(editor.save())
            self.wait_until(lambda: not editor.busy, timeout=15)
            saved = BoardArchive.from_bytes((root / "Trip.bettercanvas").read_bytes())
            self.assertEqual(json.loads(saved.board)["nodes"][0]["x"], 12)
            # Files no card refers to leave the package on save.
            self.assertNotIn("assets/a.bin", saved.members)
            js = self.js_runner(editor)
            js("board.send({op: 'embed', name: 'dot.png', data: btoa('png'), point: {x: 400, y: 0}})")
            self.wait_until(lambda: js("board.model.rows.nodes.length") == 2)
            js("board.notes.set('notes/abc.md', '# Hello'); board.changedNotes.set('notes/abc.md', '# Hello');"
               "board.addNode('file', {file: 'notes/abc.md', source: 'board'}, {x: 0, y: 300})")
            self.assertTrue(editor.save())
            self.wait_until(lambda: not editor.busy, timeout=15)
            saved = BoardArchive.from_bytes((root / "Trip.bettercanvas").read_bytes())
            self.assertEqual(len(saved.assets()), 1)
            self.assertEqual(saved.members[saved.assets()[0]], b"png")
            self.assertEqual(saved.members["notes/abc.md"], b"# Hello")
            self.assertNotIn("assets/a.bin", saved.members)
            self.assertFalse(js("board.dirty()"))
            pane.retire()

    def test_ink_ignores_plain_drags_until_the_select_tool_picks_it(self):
        from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary
        from shiboken6 import isValid

        self.app = qt.QApplication.instance() or qt.QApplication([])
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / "Ink.bettercanvas").write_bytes(archive({BOARD: board()}))
            owner = TabbedNotesLibrary(lambda: LocalFiles(root), "Board tests")
            owner.resize(980, 720)
            owner.show()
            self.enterContext(patch.object(qt.QMessageBox, "question",
                                           return_value=qt.QMessageBox.StandardButton.Discard))
            self.addCleanup(lambda: owner.close() if isValid(owner) else None)
            self.wait_until(lambda: not owner.progress.busy)
            pane = owner.open_note("Ink.bettercanvas", new_tab=True)
            self.wait_until(lambda: bool(pane.structured_editors.get("canvas"))
                            and pane.structured_editors["canvas"].ready, timeout=15)
            js = self.js_runner(pane.structured_editors["canvas"])
            # Local storage autosaves, so the board shows no Save, even though Save is an edit tool.
            self.assertTrue(js("$('save').hidden"))
            js("board.camera = {x: 0, y: 0, z: 1};"
               "const line = (y) => ({tool: 15, color: 0, width: 2, world: [[100, y, 2], [200, y, 2]]});"
               "board.editRows([['ink', drawingFromWorld('ink', [line(100), line(160)])]]); 1")
            # A press on the ink reaches the board beneath, so a drag pans.
            self.assertEqual(js("String(hit({x: 150, y: 100}).id)"), "null")
            picked = json.loads(js("setDrawing(true); setInkMode('select');"
                                   "selectInk([{x: 90, y: 150}, {x: 210, y: 150}, {x: 210, y: 170}, {x: 90, y: 170}]);"
                                   "JSON.stringify([...board.selected])"))
            self.assertEqual(len(picked), 1)
            self.assertNotEqual(picked[0], "ink")
            self.assertEqual(js("board.model.nodes.get('ink').strokes.length"), 1)
            self.assertEqual(js(f"board.model.nodes.get('{picked[0]}').strokes.length"), 1)
            # Selected ink can be dragged; the rest still lets drags through.
            self.assertEqual(js("hit({x: 150, y: 160}).id"), picked[0])
            self.assertEqual(js("String(hit({x: 150, y: 100}).id)"), "null")
            # Open color swatches follow a light/dark switch, as the ink they paint does.
            swatch = "document.querySelector('#inkColors .swatch.chosen .disc').style.background"
            light = js(f"setInkMode('pen'); ink.tool = 15; ink.color = 0; renderInkTools(); {swatch}")
            dark = js("document.documentElement.style.setProperty('--paper', '#111111'); board.theme();"
                      f"[{swatch}, inkRgba({{tool: 15, color: 0}}, true)].join('|')").split("|")
            self.assertNotEqual(dark[0], light)
            self.assertEqual(js(f"const probe = document.createElement('i'); probe.style.background = '{dark[1]}';"
                                "probe.style.background"), dark[0])
            js("document.documentElement.style.removeProperty('--paper'); board.theme(); 1")
            js("setDrawing(false); 1")
            self.assertEqual(js("board.selected.size"), 0)
            pane.retire()

    def test_slow_base_cards_never_hold_up_pages_or_closing(self):
        import time
        import features.notes_library.subfeatures.obsidian_compat.bases.query as bases
        from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary
        from shiboken6 import isValid

        self.app = qt.QApplication.instance() or qt.QApplication([])
        started = []

        def slow(*args, cancelled, **kwargs):
            # A Bases card over a large library: minutes, unless cancelled.
            started.append(True)
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if cancelled():
                    raise ValueError("Cancelled.")
                time.sleep(.02)
            return {"text": "Bases card"}

        with self.temporary_directory() as directory:
            root = Path(directory)
            from features.notebooks.documents.notebook import Notebook
            book = Notebook.new("Sketch")
            book.add_page()
            (root / "Sketch.rmdoc").write_bytes(book.to_bytes())
            (root / "Briefs.base").write_text("views:\n  - type: table\n    name: Briefs\n")
            cards = [dict(id="b", type="file", file="Briefs.base", x=260, y=0, width=200, height=200),
                     dict(id="r", type="file", file="Sketch.rmdoc", x=0, y=0, width=200, height=260)]
            (root / "Desk.bettercanvas").write_bytes(archive({BOARD: board(*cards)}))
            self.enterContext(patch.object(bases, "base_card", side_effect=slow))
            owner = TabbedNotesLibrary(lambda: LocalFiles(root), "Board tests")
            owner.resize(980, 720)
            owner.show()
            self.addCleanup(lambda: owner.close() if isValid(owner) else None)
            self.wait_until(lambda: not owner.progress.busy)
            pane = owner.open_note("Desk.bettercanvas", new_tab=True)
            self.wait_until(lambda: bool(pane.structured_editors.get("canvas"))
                            and pane.structured_editors["canvas"].ready, timeout=15)
            editor = pane.structured_editors["canvas"]
            js = self.js_runner(editor)
            self.wait_until(lambda: started and js("board.pageCounts.get('Sketch.rmdoc') || 0") == 2, timeout=15)
            # A second page arrives while the Bases card is still running.
            js("turnPage(board.model.nodes.get('r'), 1); 1")
            self.wait_until(lambda: js("[...board.pictures.keys()].some(k => JSON.parse(k)[4] === 1)"), timeout=10)
            self.assertTrue(editor.slow_lookup.busy)
            # The page is kept on the card, so the board reopens on it.
            self.assertEqual(json.loads(js("board.snapshot()"))["data"]["nodes"][1]["page"], 1)
            js("turnPage(board.model.nodes.get('r'), -1); 1")
            self.assertNotIn("page", json.loads(js("board.snapshot()"))["data"]["nodes"][1])
            # Page turns alone save without asking, even where boards ask first.
            self.assertTrue(json.loads(js("board.state()"))["quiet"])
            import features.notes_library.canvas.runtime as runtime
            with patch.object(runtime, "saves_on_leave", return_value=False), \
                    patch.object(qt.QMessageBox, "question", side_effect=AssertionError("asked")):
                self.assertFalse(editor.can_leave(), "Leaving waits for the quiet save")
            self.wait_until(lambda: not editor.busy and not json.loads(js("board.state()"))["dirty"], timeout=10)
            js("turnPage(board.model.nodes.get('r'), 1); 1")
            js("board.editRows([[ 'b', {...board.model.nodes.get('b'), x: 300} ]]); 1")
            self.assertFalse(json.loads(js("board.state()"))["quiet"], "A real edit still asks")
            js("board.history(false); 1")
            self.assertFalse(json.loads(js("board.state()"))["quiet"])
            # Closing cancels the running card instead of waiting for it.
            owner.close()
            self.wait_until(lambda: not isValid(owner) or not owner.isVisible(), timeout=5)
            self.wait_until(lambda: not isValid(editor) or not editor.settling, timeout=5)

    def test_open_on_a_card_uses_a_new_tab_and_keeps_the_board(self):
        from features.notes_library.core.library import NotesLibrary
        from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary
        from shiboken6 import isValid

        self.app = qt.QApplication.instance() or qt.QApplication([])
        with self.temporary_directory() as directory:
            root = Path(directory)
            NotesLibrary(LocalFiles(root)).create("Sketch", extension="rmdoc")
            card = dict(id="r", type="file", file="Sketch.rmdoc", x=0, y=0, width=200, height=260)
            (root / "Desk.bettercanvas").write_bytes(archive({BOARD: board(card, TEXT_CARD)}))
            owner = TabbedNotesLibrary(lambda: LocalFiles(root), "Board tests")
            owner.resize(980, 720)
            owner.show()
            self.addCleanup(lambda: owner.close() if isValid(owner) else None)
            self.wait_until(lambda: not owner.progress.busy)
            pane = owner.open_note("Desk.bettercanvas", new_tab=True)
            self.wait_until(lambda: bool(pane.structured_editors.get("canvas"))
                            and pane.structured_editors["canvas"].ready, timeout=15)
            editor = pane.structured_editors["canvas"]
            js = self.js_runner(editor)
            js("board.pick('a'); board.move(12, 0); 1")
            self.wait_until(lambda: editor.dirty)
            before = len(owner.document_tabs.documents)
            js("board.pick('r'); board.runAction('open'); 1")
            self.wait_until(lambda: len(owner.document_tabs.documents) == before + 1, timeout=15)
            opened = owner.document_tabs.current
            self.assertIsNot(opened, pane)
            self.wait_until(lambda: opened.history and opened.history[opened.index] == "Sketch.rmdoc", timeout=15)
            # The board keeps its tab and its unsaved move.
            self.assertTrue(isValid(editor))
            self.assertTrue(js("board.dirty()"))
            self.enterContext(patch.object(qt.QMessageBox, "question",
                                           return_value=qt.QMessageBox.StandardButton.Discard))

    def test_files_lists_board_contents_and_opens_their_cards(self):
        from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary
        from features.notes_library.panels.desktop.files_tree import BOARD_MEMBER_ROLE
        from shiboken6 import isValid

        self.app = qt.QApplication.instance() or qt.QApplication([])
        with self.temporary_directory() as directory:
            root = Path(directory)
            note = dict(id="n", type="file", file="notes/plan.md", x=0, y=0, width=200, height=120)
            image = dict(id="i", type="file", file="assets/0a1b2c3d-map.png", x=300, y=0, width=200, height=120)
            from features.notebooks.documents.notebook import Notebook
            from features.notebooks.remarkable.export import save_rmdoc
            sketch = "assets/ab12cd34-Sketch.rmdoc"
            (root / "Trip.bettercanvas").write_bytes(archive({
                BOARD: board(note, image), "notes/plan.md": b"# Packing plan\n- tent",
                "assets/0a1b2c3d-map.png": b"png", sketch: save_rmdoc(Notebook.new("Sketch"))}))
            (root / "Other.md").write_text("# Other")
            owner = TabbedNotesLibrary(lambda: LocalFiles(root), "Board tests")
            owner.resize(980, 720)
            owner.show()
            self.enterContext(patch.object(qt.QMessageBox, "question",
                                           return_value=qt.QMessageBox.StandardButton.Discard))
            self.addCleanup(lambda: owner.close() if isValid(owner) else None)
            self.wait_until(lambda: not owner.progress.busy and "Trip.bettercanvas" in owner.items)
            row = owner.items["Trip.bettercanvas"]
            self.assertEqual(row.childIndicatorPolicy(), qt.QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            row.setExpanded(True)
            self.wait_until(lambda: not owner.progress.busy and row.childCount() > 0,
                            timeout=15, message='Board entries did not finish loading')
            labels = [row.child(i).text(0) for i in range(row.childCount())]
            self.assertEqual(labels, ["Packing plan", "map.png", "Sketch.rmdoc"])
            # Like any other document, a stored file takes over the current tab.
            pane = owner.open_note("Other.md")
            self.wait_until(lambda: not pane.progress.busy and pane.history, timeout=15)
            tabs = len(owner.document_tabs.documents)
            owner.choose(row.child(1))
            self.assertIs(owner.document_tabs.current, pane)
            self.assertEqual(len(owner.document_tabs.documents), tabs)
            self.wait_until(lambda: bool(pane.structured_editors.get("canvas"))
                            and pane.structured_editors["canvas"].ready, timeout=15)
            js = self.js_runner(pane.structured_editors["canvas"])
            self.wait_until(lambda: js("JSON.stringify([...board.selected])") == '["i"]')
            self.assertEqual(row.child(0).data(0, BOARD_MEMBER_ROLE), "notes/plan.md")
            # A stored notebook opens as itself in the same tab, under its board.
            owner.choose(row.child(2))
            self.assertIs(owner.document_tabs.current, pane)
            self.wait_until(lambda: pane.history[pane.index] == "Trip.bettercanvas/" + sketch
                            and pane.canvas is not None and pane.document_stack.currentWidget() is pane.canvas,
                            timeout=15)
            self.assertEqual(len(owner.document_tabs.documents), tabs)
            self.assertEqual(pane.breadcrumbs.folders, ["Trip.bettercanvas"])
            self.assertEqual(pane.breadcrumbs.entries[0], ("Trip.bettercanvas", "Trip.bettercanvas"))
            pane.retire()

    def js_runner(self, editor):
        def js(expression):
            result = []
            editor.web.page().runJavaScript(expression, 0, result.append)
            self.wait_until(lambda: bool(result), timeout=5)
            return result[0]
        return js


class StandaloneTests(QtTestCase):
    def test_standalone_root_prefers_marked_library_folder(self):
        from features.notes_library.core.discovery import standalone_root
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / "Vault/Trips").mkdir(parents=True)
            (root / "Loose").mkdir()
            (root / "Vault/.noteslibrary").write_text("")
            provider = LocalFiles(root)
            self.assertEqual(standalone_root(provider, "Vault/Trips/Board.bettercanvas"), "Vault")
            self.assertEqual(standalone_root(provider, "Loose/Map.canvas"), "Loose")

    def test_new_document_data_and_creation_suffixes(self):
        from features.notes_library.core.documents import new_document_data
        from mobile.documents.pickers.destination_publication import DestinationRequest
        validate_canvas(new_document_data("bettercanvas"))
        validate_canvas(new_document_data("canvas"))
        self.assertTrue(new_document_data("base"))
        with self.temporary_directory() as directory:
            request = DestinationRequest.capture(
                LocalFiles(Path(directory)), "", "Trip.bettercanvas", b"", (".bettercanvas",), notebook=False,
                creating=True, session_count=0, session_limit=32, store=None, source_document=None)
            self.assertTrue(request.structured)
            validate_canvas(request.data)

    def test_window_edits_and_saves_a_board_outside_a_library(self):
        from commonUtils.runtime.resources.selection import ResourceChoice
        from features.notes_library.core.discovery import standalone_root
        from features.notes_library.core.preparation import prepare_document
        from features.notes_library.desktop.standalone_document import StandaloneDocumentWindow

        self.app = qt.QApplication.instance() or qt.QApplication([])
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / "Plans").mkdir()
            (root / "Plans/Trip.bettercanvas").write_bytes(archive({BOARD: board(TEXT_CARD)}))
            provider = LocalFiles(root)
            library = NotesLibrary(provider, standalone_root(provider, "Plans/Trip.bettercanvas"))
            prepared = prepare_document(library, "Plans/Trip.bettercanvas")
            window = StandaloneDocumentWindow(ResourceChoice(provider, "Plans/Trip.bettercanvas"), library, prepared)
            window.show()
            editor = window.editor
            self.wait_until(lambda: editor.ready, timeout=15)
            # On its own a board does not save itself, so its page shows Save.
            hidden = []
            editor.web.page().runJavaScript("$('save').hidden", 0, hidden.append)
            self.wait_until(lambda: bool(hidden), timeout=5)
            self.assertIs(hidden[0], False)
            menus = window.command_menus
            self.wait_until(lambda: "Draw" in [a.text() for a in menus.menus["Insert"].actions()])
            editor.web.page().runJavaScript("board.pick('a'); board.move(5,0)")
            self.wait_until(lambda: editor.dirty and editor.page_state.get("undo"))
            # Undo through the shared command (as Ctrl+Z would), then redo it.
            self.assertTrue(menus.trigger("undo"))
            self.wait_until(lambda: editor.page_state.get("redo"))
            self.assertTrue(menus.trigger("redo"))
            self.wait_until(lambda: not editor.page_state.get("redo"))
            self.assertTrue(menus.trigger("save"))
            self.wait_until(lambda: not editor.busy and not editor.dirty, timeout=15)
            self.wait_until(lambda: not editor.busy, timeout=15)
            saved = BoardArchive.from_bytes((root / "Plans/Trip.bettercanvas").read_bytes())
            self.assertEqual(json.loads(saved.board)["nodes"][0]["x"], 5)
            window.close()

    def test_desktop_dispatch_routes_structured_documents(self):
        from desktop.documents import catalog as document_catalog
        with patch("features.notes_library.desktop.standalone_document.open_standalone_document",
                   return_value="window") as opened, \
                patch("feature_registry.application.registry.is_feature_enabled", return_value=True):
            with self.temporary_directory() as directory:
                provider = LocalFiles(Path(directory))
                self.assertEqual(document_catalog.open_resource(provider, "Map.canvas"), "window")
                self.assertEqual(document_catalog.open_resource(provider, "Data.base"), "window")
        self.assertEqual(opened.call_count, 2)


class DrawingTests(TestCase):
    STROKE = {"tool": 15, "color": 0, "width": 2, "points": [0, 0, 6, 40, 8, 7]}

    def drawing(self, **fields):
        return {"id": "d", "type": "drawing", "x": 0, "y": 0, "width": 20, "height": 10,
                "viewBox": [20, 10], "strokes": [self.STROKE], **fields}

    def test_drawing_cards_reach_the_editor_and_round_trip(self):
        from features.notes_library.canvas.json_canvas import CanvasSource
        source = CanvasSource(board(self.drawing()))
        projected = source.projection()
        self.assertEqual(projected["nodes"][0]["strokes"], [self.STROKE])
        moved = dict(projected["nodes"][0], x=5)
        saved = json.loads(source.updated({"nodes": [moved], "edges": []}))
        self.assertEqual(saved["nodes"][0]["strokes"], [self.STROKE])
        self.assertEqual(saved["nodes"][0]["x"], 5)

    def test_malformed_ink_is_refused(self):
        from features.notes_library.canvas.json_canvas import CanvasSource
        for bad in ({"viewBox": [20]}, {"viewBox": "20 10"},
                    {"strokes": [dict(self.STROKE, points=[0, 0])]},
                    {"strokes": [dict(self.STROKE, points=[0, 0, 1.5])]},
                    {"strokes": [dict(self.STROKE, extra=1)]},
                    {"strokes": "ink"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                CanvasSource(board(self.drawing(**bad)))

    def test_page_receives_notebook_brush_profiles(self):
        from features.notes_library.canvas.surface import canvas_html
        from features.notebooks.ink.brushes import BRUSHES
        html = canvas_html("")
        self.assertNotIn("/*INK_PROFILES*/", html)
        start = html.index("const INK = ") + len("const INK = ")
        profiles = json.JSONDecoder().raw_decode(html[start:])[0]
        self.assertEqual(set(profiles["brushes"]), {str(tool) for tool in BRUSHES})


class NotebookPreviewTests(TestCase):
    def test_notebook_cards_show_a_theme_matched_first_page(self):
        from base64 import b64decode
        from features.notebooks.documents.notebook import Notebook
        notebook = Notebook.new("Sketches").to_bytes()
        package = BoardArchive.new().with_board(board().encode(), {"assets/1-Sketches.rmdoc": notebook})
        snapshot = canvas_snapshot(package.to_bytes(), "Plans/Trip.bettercanvas")
        pictures = [snapshot.preview("assets/1-Sketches.rmdoc", dark=dark, cancelled=lambda: False)["image"]
                    for dark in (False, True)]
        for picture in pictures:
            self.assertTrue(picture.startswith("data:image/png;base64,"))
            self.assertTrue(b64decode(picture.split(",", 1)[1]).startswith(b"\x89PNG"))
        self.assertNotEqual(*pictures)


class VideoCardTests(QtTestCase):
    def test_library_and_embedded_videos_stream_from_loopback(self):
        from urllib.request import urlopen
        from features.notes_library.canvas.runtime import query
        clip = b"\x00\x00\x00\x18ftypmp42" + bytes(2000)
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / "Clips").mkdir()
            (root / "Clips/Trip.mp4").write_bytes(clip)
            package = BoardArchive.new().with_board(board().encode(), {"assets/1-Inside.mp4": clip[::-1]})
            (root / "Board.bettercanvas").write_bytes(package.to_bytes())
            library = NotesLibrary(LocalFiles(root), "")
            snapshot = canvas_snapshot(package.to_bytes(), "Board.bettercanvas")
            visible = lambda path, directory=False: True
            try:
                for request, expected in (({"op": "video", "name": "Clips/Trip.mp4", "key": "a"}, clip),
                                          ({"op": "video", "name": "assets/1-Inside.mp4", "embedded": True,
                                            "key": "b"}, clip[::-1])):
                    action, (key, url) = query(library, "Board.bettercanvas", request, visible=visible,
                                               cancelled=lambda: False, snapshot=snapshot)
                    self.assertEqual((action, key), ("playVideo", request["key"]))
                    self.assertTrue(url.startswith("http://127.0.0.1:"))
                    with urlopen(url, timeout=5) as response:
                        self.assertEqual(response.read(), expected)
                with self.assertRaises(ValueError):
                    query(library, "Board.bettercanvas", {"op": "video", "name": "notes/a.md", "key": "c"},
                          visible=visible, cancelled=lambda: False, snapshot=snapshot)
            finally:
                library.close()


class SubBoardTests(QtTestCase):
    def test_sub_boards_live_beside_their_parent_and_form_a_trail(self):
        from base64 import b64encode
        from features.notes_library.canvas.runtime import editor_options, query, serialize
        from features.notes_library.canvas.json_canvas import CanvasSource
        from features.notes_library.better_canvas.sub_boards import THUMBNAIL, board_card
        png = b"\x89PNG\r\n\x1a\n" + bytes(40)
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / "Plans").mkdir()
            (root / "Plans/Trip.bettercanvas").write_bytes(new_board())
            library = NotesLibrary(LocalFiles(root), "")
            visible = lambda path, directory=False: True
            parent = canvas_snapshot(new_board(), "Plans/Trip.bettercanvas")
            created = [query(library, "Plans/Trip.bettercanvas", {"op": "newBoard", "point": {"x": 1, "y": 2}},
                             visible=visible, cancelled=lambda: False, snapshot=parent) for _ in range(2)]
            self.assertEqual([args for _, args in created],
                             [({"x": 1, "y": 2}, "Plans/Trip/Untitled board.bettercanvas"),
                              ({"x": 1, "y": 2}, "Plans/Trip/Untitled board 2.bettercanvas")])
            child = "Plans/Trip/Untitled board.bettercanvas"
            options = editor_options(canvas_snapshot(new_board(), child), library, child)
            self.assertEqual([step["title"] for step in options["trail"]], ["Trip", "Untitled board"])
            self.assertEqual(options["trail"][0]["path"], "Plans/Trip.bettercanvas")

            # Saving stores a thumbnail that the parent's card then shows.
            snapshot = canvas_snapshot((root / child).read_bytes(), child)
            raw = json.dumps({"version": 1, "data": {"nodes": json.loads(board(TEXT_CARD))["nodes"], "edges": []},
                              "thumbnail": "data:image/png;base64," + b64encode(png).decode()})
            data, _ = serialize(CanvasSource(snapshot.text), snapshot, raw)
            self.assertEqual(BoardArchive.from_bytes(data).members[THUMBNAIL], png)
            (root / child).write_bytes(data)
            card = board_card(library, child)
            self.assertEqual(card["caption"], "1 card")
            self.assertTrue(card["image"].startswith("data:image/png;base64,"))
            with self.assertRaises(ValueError):
                serialize(CanvasSource(snapshot.text), snapshot, json.dumps(
                    {"version": 1, "data": {"nodes": [], "edges": []}, "thumbnail": "data:image/gif;base64,AAAA"}))


class NotebookCardTests(QtTestCase):
    def test_library_notebook_card_previews_its_first_page(self):
        from features.notebooks.documents.notebook import Notebook
        from features.notes_library.canvas.surface import preview_card
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / "Sketch.rmdoc").write_bytes(Notebook.new("Sketch").to_bytes())
            library = NotesLibrary(LocalFiles(root), "")
            card = preview_card(library, "Board.canvas", "Sketch.rmdoc", "", visible=lambda p, directory=False: True,
                                cancelled=lambda: False, dark=True)
            self.assertTrue(card["image"].startswith("data:image/png;base64,"))


class PaperAppearanceCardTests(QtTestCase):
    def test_pdf_cards_follow_the_pdf_paper_choice_live(self):
        from pypdf import PdfWriter
        from commonUtils.runtime.resources.selection import ResourceChoice
        from features.notes_library.core.discovery import standalone_root
        from features.notes_library.core.preparation import prepare_document
        from features.notes_library.desktop.standalone_document import StandaloneDocumentWindow
        from ui_toolkit.qt.documents import paper_appearance as paper

        self.app = qt.QApplication.instance() or qt.QApplication([])
        writer = PdfWriter()
        writer.add_blank_page(200, 300)
        pdf = BytesIO()
        writer.write(pdf)
        member = "assets/ab12cd34-Plan.pdf"
        card = dict(id="p", type="file", file=member, source="board", x=0, y=0, width=260, height=360)
        with self.temporary_directory() as directory:
            root = Path(directory)
            with patch.object(paper, "desktop_path", lambda kind: root / "prefs" / kind / "paper.json"):
                paper.save_appearance("pdf", "dark")
                path = root / "Trip.bettercanvas"
                path.write_bytes(archive({BOARD: board(card), member: pdf.getvalue()}))
                provider = LocalFiles(root)
                library = NotesLibrary(provider, standalone_root(provider, "Trip.bettercanvas"))
                window = StandaloneDocumentWindow(ResourceChoice(provider, "Trip.bettercanvas"), library,
                                                  prepare_document(library, "Trip.bettercanvas"))
                window.show()
                try:
                    editor = window.editor
                    self.wait_until(lambda: editor.ready, timeout=15)
                    js = BoardHostTests.js_runner(self, editor)
                    # The page centre of the PDF picture: black on dark paper.
                    centre = ("(() => { const p = [...board.pictures.entries()].find(([k, v]) => v.bitmap"
                              " && JSON.parse(k)[3] === %s); if (!p) return null; const b = p[1].bitmap,"
                              " c = document.createElement('canvas'); c.width = b.width; c.height = b.height;"
                              " const x = c.getContext('2d'); x.drawImage(b, 0, 0);"
                              " return JSON.stringify([...x.getImageData(b.width >> 1, b.height >> 1, 1, 1).data]"
                              ".slice(0, 3)); })()")
                    self.assertEqual(js("JSON.stringify(board.paper)"), '{"notebook":"system","pdf":"dark"}')
                    # A picture can exist before its pixels are painted, so wait for the colour itself.
                    self.wait_until(lambda: js(centre % "true") == "[0,0,0]", timeout=15,
                                    message=lambda: "dark PDF centre: %r" % js(centre % "true"))
                    paper.save_appearance("pdf", "light")
                    self.wait_until(lambda: js("board.paper.pdf") == "light", timeout=5)
                    self.wait_until(lambda: js(centre % "false") == "[255,255,255]", timeout=15,
                                    message=lambda: "light PDF centre: %r" % js(centre % "false"))
                    self.assertIs(js("board.darkPaper('x.rmdoc') === board.dark"), True)
                finally:
                    window.close()


class RichCardTests(TestCase):
    CARDS = [{"id": "h", "type": "heading", "text": "Plan", "x": 0, "y": 0, "width": 9, "height": 9},
             {"id": "t", "type": "todo", "label": "Pack", "items": "- [x] Passport\n- [ ] Charger",
              "x": 0, "y": 0, "width": 9, "height": 9},
             {"id": "b", "type": "table", "table": "A | B\n1 | 2", "x": 0, "y": 0, "width": 9, "height": 9},
             {"id": "s", "type": "swatch", "label": "Sea", "color": "#2a7fb8", "x": 0, "y": 0, "width": 9, "height": 9},
             {"id": "c", "type": "column", "label": "Ideas", "x": 0, "y": 0, "width": 9, "height": 9}]

    def test_board_card_types_reach_the_editor_and_search(self):
        from features.notes_library.canvas.json_canvas import CanvasSource
        projected = CanvasSource(board(*self.CARDS)).projection()["nodes"]
        self.assertEqual(projected, self.CARDS)
        text, _ = canvas_index(board(*self.CARDS).encode())
        for word in ("Plan", "Charger", "1 | 2", "Ideas"):
            self.assertIn(word, text)

    def test_card_fields_must_be_strings(self):
        from features.notes_library.canvas.json_canvas import CanvasSource
        with self.assertRaises(ValueError):
            CanvasSource(board(dict(self.CARDS[1], items=["Passport"])))


class CommandMenuTests(QtTestCase):
    def test_inner_layers_win_ids_and_keys(self):
        from ui_toolkit.qt.menus.commands import Command, merge
        ran = []
        outer = [Command("save", "Save", lambda: ran.append("library save"), "File", "Ctrl+S"),
                 Command("back", "Back", lambda: None, "View", "Alt+Left")]
        inner = [Command("previous-page", "Previous Page", lambda: None, "View", "Alt+Left"),
                 Command("save", "Save Board", lambda: ran.append("board save"), "File", "Ctrl+S")]
        merged = {command.id: command for command in merge([outer, inner])}
        merged["save"].run()
        self.assertEqual(ran, ["board save"])
        self.assertIsNone(merged["back"].shortcut)
        self.assertEqual(merged["previous-page"].shortcut, "Alt+Left")

    def test_menus_follow_the_document_and_claim_duplicate_keys(self):
        from ui_toolkit.qt.menus.commands import Command, CommandMenus, adopt_action, fill_context_menu
        self.app = qt.QApplication.instance() or qt.QApplication([])
        window = qt.QMainWindow()
        self.addCleanup(window.deleteLater)
        legacy = qt.QAction("Save document", window)
        legacy.setShortcut(qt.QKeySequence("Ctrl+S"))
        window.addAction(legacy)
        ran, layers = [], [[Command("new", "New", lambda: ran.append("new"), "File", "Ctrl+N")]]
        menus = CommandMenus(window, lambda: layers)
        self.assertEqual([a.text() for a in menus.menus["File"].actions()], ["New"])
        self.assertFalse(menus.menus["Insert"].menuAction().isVisible())
        wide = qt.QShortcut(qt.QKeySequence("Ctrl+N"), window)
        wide.setContext(qt.Qt.ShortcutContext.WindowShortcut)
        menus.rebuild()
        self.assertFalse(wide.isEnabled())  # the New command owns Ctrl+N now
        layers.append([adopt_action(legacy, id="save", menu="File"),
                       Command("delete", "Delete", lambda: ran.append("delete"), context=True)])
        menus.rebuild()
        menus.rebuild()
        # The adopted action itself sits in the menu and keeps its own key.
        self.assertIn(legacy, menus.menus["File"].actions())
        self.assertEqual(legacy.shortcut().toString(), "Ctrl+S")
        self.assertTrue(menus.trigger("new"))
        layers[0] = []
        menus.rebuild()
        self.assertTrue(wide.isEnabled())  # released once no command uses the key
        context = qt.QMenu()
        self.assertEqual(fill_context_menu(context, menus.commands), 1)
        context.actions()[0].trigger()
        self.assertEqual(ran, ["new", "delete"])


class AttachmentWriterTests(TestCase):
    """better_canvas/members.py: one writer, attachment saves never lost."""

    def package(self, root, members):
        path = root / "Trip.bettercanvas"
        path.write_bytes(archive({BOARD: board(TEXT_CARD), **members}))
        return path

    def test_attachment_save_rewrites_only_its_member_and_tells_watchers(self):
        from features.notes_library.better_canvas.members import board_key, update_members, watch
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.package(root, {"notes/a.md": b"# A", "assets/b.png": b"png"})
            heard = []
            stop = watch(lambda key, changes: heard.append((key, changes)))
            try:
                update_members(LocalFiles(root), "Trip.bettercanvas", {"notes/a.md": b"# A2"})
            finally:
                stop()
            saved = BoardArchive.from_bytes(path.read_bytes())
            self.assertEqual(saved.members["notes/a.md"], b"# A2")
            self.assertEqual(saved.members["assets/b.png"], b"png")
            self.assertEqual(json.loads(saved.board)["nodes"][0]["id"], "a")
            self.assertEqual(heard, [(board_key(LocalFiles(root), "Trip.bettercanvas"), {"notes/a.md": b"# A2"})])
            with self.assertRaises(ValueError):
                update_members(LocalFiles(root), "Trip.bettercanvas", {"board.json": b"{}"})

    def test_board_save_keeps_attachments_saved_elsewhere(self):
        from services.documents.storage import DocumentResource
        from features.notes_library.better_canvas.members import save_board, update_members
        from features.notes_library.canvas.runtime import canvas_snapshot
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.package(root, {"notes/a.md": b"# A", "notes/b.md": b"# B"})
            provider = LocalFiles(root)
            resource = DocumentResource(provider, "Trip.bettercanvas", max_bytes=1 << 26)
            snapshot = canvas_snapshot(resource.read(), path)
            # Another editor saves note A while the board window is open.
            update_members(provider, "Trip.bettercanvas", {"notes/a.md": b"# A from a tab"})
            # The board window moved its card and edited note B.
            snapshot.update_notes({"notes/b.md": "# B here"})
            moved = board(dict(TEXT_CARD, x=40))
            data = snapshot.archive.with_board(moved.encode(), dict(snapshot.pool)).to_bytes()
            save_board(resource, snapshot, data)
            saved = BoardArchive.from_bytes(path.read_bytes())
            self.assertEqual(saved.members["notes/a.md"], b"# A from a tab")
            self.assertEqual(saved.members["notes/b.md"], b"# B here")
            self.assertEqual(json.loads(saved.board)["nodes"][0]["x"], 40)
            resource.close()

    def test_two_windows_changing_the_layout_do_not_overwrite_each_other(self):
        from services.documents.storage import DocumentResource
        from features.notes_library.better_canvas.members import save_board
        from features.notes_library.canvas.runtime import canvas_snapshot
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.package(root, {})
            provider = LocalFiles(root)
            first = DocumentResource(provider, "Trip.bettercanvas", max_bytes=1 << 26)
            second = DocumentResource(provider, "Trip.bettercanvas", max_bytes=1 << 26)
            one, two = canvas_snapshot(first.read(), path), canvas_snapshot(second.read(), path)
            save_board(first, one, one.archive.with_board(board(dict(TEXT_CARD, x=1)).encode()).to_bytes())
            with self.assertRaisesRegex(ValueError, "another window"):
                save_board(second, two, two.archive.with_board(board(dict(TEXT_CARD, x=2)).encode()).to_bytes())
            self.assertEqual(json.loads(BoardArchive.from_bytes(path.read_bytes()).board)["nodes"][0]["x"], 1)
            first.close()
            second.close()


class NoteCardTests(TestCase):
    """canvas/note_cards.py: library notes edited from their card."""

    def test_notes_save_from_the_card_and_refuse_a_stale_version(self):
        from features.notes_library.canvas.runtime import query
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Plan.md").write_text("# Plan\n")
            library = NotesLibrary(LocalFiles(root), "")
            ask = lambda **request: query(library, "Board.bettercanvas", request,
                                          visible=lambda path, **_: True, cancelled=lambda: False)
            action, (key, note) = ask(op="noteRead", name="Plan.md", key="c")
            self.assertEqual((action, key, note["text"]), ("receiveNote", "c", "# Plan\n"))
            self.assertEqual(ask(op="noteWrite", name="Plan.md", key="c", text="# Plan\nMore\n", stamp=note["stamp"]),
                             ("noteWritten", ("c", {})))
            self.assertEqual((root / "Plan.md").read_text(), "# Plan\nMore\n")
            action, (_, result) = ask(op="noteWrite", name="Plan.md", key="c", text="old", stamp=note["stamp"])
            self.assertIn("changed in another app", result["error"])
            self.assertEqual((root / "Plan.md").read_text(), "# Plan\nMore\n")

    def test_kanban_notes_preview_as_lists_and_change_by_command(self):
        from features.notes_library.canvas.runtime import query
        from features.notes_library.canvas.surface import preview_card
        board_text = "---\nkanban-plugin: board\n---\n\n## Todo\n\n- [ ] Pack\n- [ ] Book\n\n## Done\n\n"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Trip.md").write_text(board_text)
            library = NotesLibrary(LocalFiles(root), "")
            preview = preview_card(library, "Board.bettercanvas", "Trip.md", "", visible=lambda path, **_: True,
                                   cancelled=lambda: False)
            self.assertEqual([lane["title"] for lane in preview["kanban"]["lanes"]], ["Todo", "Done"])
            ask = lambda **request: query(library, "Board.bettercanvas", request,
                                          visible=lambda path, **_: True, cancelled=lambda: False)
            _, (_, note) = ask(op="noteRead", name="Trip.md", key="k")
            model = note["kanban"]
            action, (key, model) = ask(op="kanban", name="Trip.md", key="k", action="moveCard",
                                       args={"lane": 0, "card": 0, "toLane": 1, "position": 0, "stamp": model["stamp"]})
            self.assertEqual(action, "kanbanModel")
            self.assertEqual([c["text"] for c in model["lanes"][1]["cards"]], ["Pack"])
            self.assertIn("## Done\n\n- [ ] Pack", (root / "Trip.md").read_text())


class EmbeddedNotebookTests(QtTestCase):
    def test_saving_an_embedded_notebook_writes_it_back_into_the_board(self):
        from features.notebooks.documents.notebook import Notebook
        from features.notebooks.remarkable.export import save_rmdoc
        from features.notes_library.better_canvas.members import AttachmentResource
        from features.notes_library.better_canvas.embedded_notebooks import open_embedded_notebook
        member = "assets/ab12cd34-Sketch.rmdoc"
        with self.temporary_directory() as directory:
            root = Path(directory)
            path = root / "Plans" / "Trip.bettercanvas"
            path.parent.mkdir()
            path.write_bytes(archive({BOARD: board(TEXT_CARD), member: save_rmdoc(Notebook.new("Sketch"))}))
            resource = AttachmentResource(LocalFiles(root), "Plans/Trip.bettercanvas", member)
            self.assertEqual(resource.title, "Sketch.rmdoc — Trip")
            document = open_embedded_notebook(resource, max_bytes=64 << 20)
            self.assertTrue(document.writable)
            self.assertFalse(document.can_autosave)
            document.save()
            saved = BoardArchive.from_bytes(path.read_bytes())
            Notebook.read(saved.members[member], max_bytes=64 << 20)
            self.assertEqual(json.loads(saved.board)["nodes"][0]["id"], "a")
            with self.assertRaises(ValueError):
                resource.save(b"not a notebook", validate=lambda data: Notebook.read(data, max_bytes=1 << 20))
            resource.close()
            with self.assertRaisesRegex(ValueError, "Save As"):
                document.save()

    def test_library_opens_a_stored_notebook_in_a_tab_inside_the_board(self):
        from features.notebooks.documents.notebook import Notebook
        from features.notebooks.remarkable.export import save_rmdoc
        from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary
        from shiboken6 import isValid

        self.app = qt.QApplication.instance() or qt.QApplication([])
        member = "assets/ab12cd34-Sketch.rmdoc"
        card = dict(id="n", type="file", file=member, source="board", x=0, y=0, width=260, height=200)
        with self.temporary_directory() as directory:
            root = Path(directory)
            path = root / "Trip.bettercanvas"
            path.write_bytes(archive({BOARD: board(card), member: save_rmdoc(Notebook.new("Sketch"))}))
            owner = TabbedNotesLibrary(lambda: LocalFiles(root), "Board tests")
            owner.resize(980, 720)
            owner.show()
            self.enterContext(patch.object(qt.QMessageBox, "question",
                                           return_value=qt.QMessageBox.StandardButton.Discard))
            self.addCleanup(lambda: owner.close() if isValid(owner) else None)
            self.wait_until(lambda: not owner.progress.busy)
            pane = owner.open_note("Trip.bettercanvas", new_tab=True)
            self.wait_until(lambda: bool(pane.structured_editors.get("canvas"))
                            and pane.structured_editors["canvas"].ready, timeout=15)
            editor = pane.structured_editors["canvas"]
            editor.web.page().runJavaScript("board.pick('n'); board.runAction('editNotebook')")
            self.wait_until(lambda: owner.document_tabs.current is not pane, timeout=15)
            tab = owner.document_tabs.current
            self.wait_until(lambda: tab.history and tab.canvas is not None
                            and tab.document_stack.currentWidget() is tab.canvas, timeout=15)
            self.assertEqual(tab.history[tab.index], "Trip.bettercanvas/" + member)
            # The breadcrumb shows the board as the notebook's folder.
            self.assertIn("Trip.bettercanvas", tab.breadcrumbs.folders)
            before = path.read_bytes()
            tab.canvas.document.save()
            self.wait_until(lambda: path.read_bytes() != before, timeout=15)
            Notebook.read(BoardArchive.from_bytes(path.read_bytes()).members[member], max_bytes=64 << 20)
            self.assertTrue(isValid(editor))

    def test_board_window_opens_embedded_notebook_and_saves_it_into_the_package(self):
        from commonUtils.runtime.resources.selection import ResourceChoice
        from features.notebooks.documents.notebook import Notebook
        from features.notebooks.remarkable.export import save_rmdoc
        from features.notes_library.core.discovery import standalone_root
        from features.notes_library.core.preparation import prepare_document
        from features.notes_library.desktop.standalone_document import StandaloneDocumentWindow

        self.app = qt.QApplication.instance() or qt.QApplication([])
        member = "assets/ab12cd34-Sketch.rmdoc"
        card = dict(id="n", type="file", file=member, source="board", x=0, y=0, width=260, height=200)
        with self.temporary_directory() as directory:
            root = Path(directory)
            path = root / "Trip.bettercanvas"
            path.write_bytes(archive({BOARD: board(card), member: save_rmdoc(Notebook.new("Sketch"))}))
            provider = LocalFiles(root)
            library = NotesLibrary(provider, standalone_root(provider, "Trip.bettercanvas"))
            prepared = prepare_document(library, "Trip.bettercanvas")
            window = StandaloneDocumentWindow(ResourceChoice(provider, "Trip.bettercanvas"), library, prepared)
            window.show()
            editor = window.editor
            self.wait_until(lambda: editor.ready, timeout=15)
            pictures = []
            def count():
                editor.web.page().runJavaScript("board.pictures.size", 0, pictures.append)
                return pictures and pictures[-1] > 0 and not editor.settling
            self.wait_until(count, timeout=15)
            editor.web.page().runJavaScript("board.pick('n'); board.edit()")
            self.wait_until(lambda: editor.embedded_windows, timeout=15)
            notebook_window, resource = editor.embedded_windows[0]
            self.assertEqual(notebook_window.windowTitle(), "Sketch.rmdoc — Trip")
            document = notebook_window.centralWidget().document
            document.book.add_page() if hasattr(document.book, "add_page") else None
            before = path.read_bytes()
            document.save()
            self.wait_until(lambda: path.read_bytes() != before and not editor.busy, timeout=15)
            saved = BoardArchive.from_bytes(path.read_bytes())
            Notebook.read(saved.members[member], max_bytes=64 << 20)
            self.wait_until(lambda: not editor.settling, timeout=15)
            notebook_window.close()
            window.close()
