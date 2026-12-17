"""Interoperability, provider boundaries and real WebEngine canvas interaction."""

import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from commonUtils.testing.stages import TestStage
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.canvas.json_canvas import CanvasSource, canvas_file, canvas_index
from features.notes_library.core.library import NotesLibrary
from features.notes_library.core.documents import document_kind
from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary

TEST_STAGE = TestStage.REGRESSION


def card(identity, kind="text", **fields):
    row = dict(id=identity, type=kind, x=-40, y=18, width=180, height=95)
    if kind == "text":
        row["text"] = "Draft"
    return dict(row, **fields)


def large_board(count=2048):
    nodes = [
        card(
            str(i),
            x=(i % 64) * 240 - 7500,
            y=(i // 64) * 140 - 2100,
            text=f"Station {i}",
        )
        for i in range(count)
    ]
    edges = [
        dict(
            id=f"e{i}",
            fromNode=str(i - 1),
            toNode=str(i),
            label=f"Route {i}",
            toSide="left",
            fromSide="right",
        )
        for i in range(1, count)
    ]
    return {"nodes": nodes, "edges": edges, "extension": {"precision": 2**80 + 3}}


class CanvasFormatTests(TestCase):
    def test_file_cards_keep_the_page_they_were_left_on(self):
        src = CanvasSource(json.dumps({"nodes": [card("r", "file", file="Sketch.rmdoc")]}))
        edited = src.projection()
        edited["nodes"][0]["page"] = 6
        saved = CanvasSource(src.updated(edited))
        self.assertEqual(saved.projection()["nodes"][0]["page"], 6)
        for page in (-1, "6", 1.5, True):
            with self.subTest(page=page), self.assertRaisesRegex(ValueError, "page|field"):
                CanvasSource(json.dumps({"nodes": [card("r", "file", file="Sketch.rmdoc", page=page)]}))

    def test_card_shapes_save_as_advanced_canvas_style_attributes(self):
        src = CanvasSource(json.dumps({"nodes": [card("t", styleAttributes={"shape": "circle", "border": None})]}))
        edited = src.projection()
        self.assertEqual(edited["nodes"][0]["styleAttributes"], {"shape": "circle", "border": None})
        edited["nodes"][0]["styleAttributes"] = {"shape": "predefined-process"}
        saved = json.loads(src.updated(edited))
        self.assertEqual(saved["nodes"][0]["styleAttributes"], {"shape": "predefined-process"})
        # Back to the plain rounded rectangle: the field goes away.
        del edited["nodes"][0]["styleAttributes"]
        self.assertNotIn("styleAttributes", json.loads(src.updated(edited))["nodes"][0])
        # Looks this editor cannot show open anyway and stay in the file as they were.
        for style in ("circle", ["circle"], {"shape": 3}):
            with self.subTest(style=style):
                odd = CanvasSource(json.dumps({"nodes": [card("t", styleAttributes=style)]}))
                rows = odd.projection()
                self.assertNotIn("styleAttributes", rows["nodes"][0])
                self.assertEqual(json.loads(odd.updated(rows))["nodes"][0]["styleAttributes"], style)
                rows["nodes"][0]["styleAttributes"] = style
                with self.assertRaisesRegex(ValueError, "Unexpected"):
                    odd.updated(rows)

    def test_edit_preserves_omissions_extensions_order_precision_and_identifiers(self):
        raw = json.dumps(
            {
                "plugin": {"amount": "decimal"},
                "nodes": [
                    card("group", "group", label="North", background="Images/A#B.png"),
                    card(
                        "a",
                        "file",
                        file="Notes/A.md",
                        subpath="#A",
                        state={"large": 2**80 + 1},
                    ),
                    card("extra", "plugin-card", text={"opaque": True}),
                ],
            }
        ).replace('"decimal"', "1.2345678901234567890123e-300")
        src = CanvasSource(raw)
        self.assertEqual(src.updated(src.projection()), raw)
        edited = src.projection()
        edited["nodes"][1]["x"] += 14
        saved = src.updated(edited)
        self.assertIn("1.2345678901234567890123E-300", saved)
        actual = CanvasSource(saved)
        self.assertEqual(actual.root["plugin"], src.root["plugin"])
        self.assertEqual(actual.root["nodes"][2], src.root["nodes"][2])
        self.assertEqual(actual.root["nodes"][1], dict(src.root["nodes"][1], x=-26))
        self.assertNotIn("edges", actual.root)
        self.assertEqual(
            canvas_index(raw.encode())[1], ("Images/A#B.png", "Notes/A.md")
        )
        self.assertEqual(CanvasSource("{}").updated({"nodes": [], "edges": []}), "{}")
        with self.assertRaises(ValueError):
            CanvasSource('{"nodes":[],"nodes":[]}')
        self.assertEqual(document_kind("Map.CANVAS"), "canvas")

    def test_literal_vault_file_with_nested_canvas_conflict_and_read_only(self):
        from tempfile import TemporaryDirectory
        from features.notes_library.core.preparation import prepare_document

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Vault/Sub").mkdir(parents=True)
            (root / "Vault/A#B.md").write_text("root")
            (root / "Vault/Sub/A#B.md").write_text("nearby")
            library = NotesLibrary(LocalFiles(root), "Vault")
            self.addCleanup(library.close)
            yes = lambda *a, **k: True
            self.assertEqual(
                canvas_file(library, "A#B.md", visible=yes), "Vault/A#B.md"
            )
            for name in ["../outside.md", "/etc/passwd", ".hidden/data.md"]:
                with self.assertRaises((OSError, ValueError)):
                    canvas_file(library, name, visible=yes)
            with self.assertRaises(ValueError):
                canvas_file(library, "A#B.md", visible=lambda *a, **kw: False)
            path = library.create("Map", "Vault/Sub", extension="canvas")
            with self.assertRaises((OSError, ValueError)):
                library.create("Map", "Vault/Sub", extension="canvas")
            opened = prepare_document(library, path)
            try:
                (root / path).write_bytes(b'{"external":true}')
                with self.assertRaises((OSError, ValueError)):
                    opened.resource.save(b'{"nodes":[]}')
                self.assertEqual((root / path).read_bytes(), b'{"external":true}')
            finally:
                opened.close()


class CanvasHostTests(QtTestCase):
    def open_board(self, root, data, provider=LocalFiles):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        path = root / "Board.canvas"
        path.write_text(json.dumps(data))
        owner = TabbedNotesLibrary(lambda: provider(root), "Canvas tests")
        owner.resize(980, 720)
        owner.show()
        self.enterContext(
            patch.object(
                qt.QMessageBox,
                "question",
                return_value=qt.QMessageBox.StandardButton.Discard,
            )
        )
        from shiboken6 import isValid

        self.addCleanup(lambda: owner.close() if isValid(owner) else None)
        self.wait_until(lambda: not owner.progress.busy)
        pane = owner.open_note("Board.canvas", new_tab=True)
        self.wait_until(
            lambda: bool(pane.structured_editors.get("canvas"))
            and pane.structured_editors["canvas"].ready,
            timeout=15,
        )
        editor = pane.structured_editors["canvas"]

        def js(expression):
            result = []
            editor.web.page().runJavaScript(expression, 0, result.append)
            self.wait_until(lambda: bool(result), timeout=5)
            return result[0]

        return pane, editor, js

    def test_read_only_provider_allows_navigation_and_rejects_edits(self):
        class ReadOnlyFiles(LocalFiles):
            read_only = True

        with self.temporary_directory() as directory:
            root = Path(directory)
            pane, editor, js = self.open_board(root, {"nodes": [card("a")]}, ReadOnlyFiles)
            self.assertFalse(js("board.model.writable"))
            self.assertTrue(js("document.getElementById('save').hidden"))
            js("board.pick('a'); board.fit(board.selected); board.move(25,0)")
            self.assertTrue(js("board.selected.has('a') && board.model.nodes.get('a').x===-40"))
            self.assertTrue(js("document.querySelector('#add').hidden"))
            self.assertFalse(editor.save())
            pane.retire()

    def test_localcrypt_save_and_lock_retire_an_unsaved_canvas(self):
        from io import BytesIO
        from shiboken6 import isValid
        from features.notes_library.browser.desktop.window import NotesLibraryWindow
        from features.rclone.remote import executable
        from features.rclone.credentials import application_session as session
        from features.rclone.localcrypt.backend import CryptResources
        from tests.support.local_crypt_fixture import crypt_fixture

        binary = executable.get_rclone_path()
        if not binary.is_file():
            self.skipTest("Pinned rclone executable not installed")
        with self.temporary_directory() as directory, crypt_fixture(directory, binary, pull=False) as fixture:
            fixture.provider.create_file("Board.canvas", BytesIO(json.dumps({"nodes": [card("a")]}).encode()))
            window = NotesLibraryWindow(lambda: CryptResources(fixture.item, binary=binary), "Private canvas")
            window.show()
            self.wait_until(lambda: not window.progress.busy, timeout=30)
            window.open_note("Board.canvas")
            self.wait_until(lambda: bool(window.structured_editors) and window.structured_editors["canvas"].ready,
                            timeout=30, message=lambda: window.viewer.status.text())
            editor = window.structured_editors["canvas"]
            resource = editor.resource
            self.assertTrue(editor.web.page().profile().isOffTheRecord())
            editor.web.page().runJavaScript("board.pick('a'); board.move(12,0)")
            self.wait_until(lambda: editor.dirty)
            self.assertTrue(editor.save())
            self.wait_until(lambda: not editor.busy, timeout=30)
            saved = json.loads(fixture.provider.read_bytes("Board.canvas"))["nodes"][0]
            self.assertEqual((saved["id"], saved["x"]), ("a", -28))
            editor.web.page().runJavaScript("board.move(20,0)")
            self.wait_until(lambda: editor.dirty)
            session.forget(window.provider.context)
            self.wait_until(lambda: not isValid(window) or window.locked, timeout=10)
            self.assertTrue(resource.closed)
            self.assertIsNone(editor.source)
            self.assertIsNone(editor.web)

    def test_base_card_previews_named_view_and_opens_through_notes_navigation(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / "Manifest.base").write_text(
                "views:\n  - type: table\n    name: Everything\n"
                "  - type: table\n    name: Cargo\n"
                '    filters: file.ext == "md"\n    order: [file.name]\n'
            )
            (root / "Quartz.md").write_text("# Quartz")
            node = card("base", "file", file="Manifest.base", subpath="#Cargo")
            pane, editor, js = self.open_board(root, {"nodes": [node]})
            def preview():
                return js("Array.from(board.pictures.values())[0]?.text || ''")
            self.wait_until(lambda: "Quartz" in preview(), timeout=12, message=preview)
            self.assertIn("Cargo", preview())
            self.assertIn("1 file", preview())
            js("board.pick('base'); board.runAction('open')")
            # Files open from a card in a new tab; the board keeps its own.
            owner = pane.workspace
            self.wait_until(lambda: owner.document_tabs.current is not pane)
            opened = owner.document_tabs.current
            self.wait_until(lambda: "base" in opened.structured_editors)
            base = opened.structured_editors["base"]
            self.wait_until(lambda: base.session is not None and not base.busy)
            self.assertIs(opened.document_stack.currentWidget(), base)
            self.assertEqual(base.session.resource.path, "Manifest.base")
            self.assertIs(pane.document_stack.currentWidget(), editor)
            self.assertIsNotNone(editor.resource)
            opened.retire()
            pane.retire()

    def test_large_board_keyboard_history_conflict_and_retirement(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            pane, editor, js = self.open_board(root, large_board())
            path = root / "Board.canvas"

            def key(value):
                js(
                    'document.dispatchEvent(new KeyboardEvent("keydown",{key:'
                    + json.dumps(value)
                    + ",bubbles:true}))"
                )

            self.assertEqual(js("board.model.nodes.size"), 2048)
            self.assertTrue(js("board.model.rows.edges.length===2047"))
            key("]")
            key("ArrowRight")
            self.assertEqual(js('board.model.nodes.get("0").x'), -7498)
            js("document.getElementById('undo').click()")
            self.assertFalse(json.loads(editor.read_js("state"))["dirty"])
            js("document.getElementById('redo').click()")
            self.assertTrue(editor.save())
            self.wait_until(lambda: not editor.busy)
            actual = json.loads(path.read_bytes())
            self.assertEqual(actual["nodes"][0]["x"], -7498)
            self.assertEqual(actual["extension"]["precision"], 2**80 + 3)
            key("ArrowDown")
            path.write_text('{"external":true}')
            self.assertTrue(editor.save())
            self.wait_until(lambda: not editor.busy)
            self.assertTrue(json.loads(editor.read_js("state"))["dirty"])
            self.assertEqual(json.loads(path.read_text()), {"external": True})
            pane.retire()
            self.assertIsNone(editor.web)
            self.assertIsNone(editor.source)
            self.assertIsNone(editor.resource)

    def test_status_and_view_controls_share_the_window_footer_row(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / "Home.md").write_text("# Home")
            pane, editor, js = self.open_board(root, {"nodes": [card("a")]})
            window = pane.workspace
            footer, status, zoom = editor.footer, editor.status, editor.view_controls["zoom"]
            # One row across the whole window, below the side panel and the board.
            self.assertTrue(window.operation_footer.isAncestorOf(footer))
            self.assertTrue(footer.isVisible())
            self.assertTrue(js("document.getElementById('viewbar').hidden"))
            self.assertLessEqual(footer.mapTo(window, qt.QPoint()).x(), window.split.mapTo(window, qt.QPoint()).x())
            self.assertGreater(footer.mapTo(window, qt.QPoint()).y(), window.split.geometry().bottom())
            self.assertAlmostEqual(status.mapTo(window, qt.QPoint()).y() + status.height() / 2,
                                   zoom.mapTo(window, qt.QPoint()).y() + zoom.height() / 2, delta=2)
            # The board reports its zoom and notices to the row.
            js("board.zoom(1.5)")
            self.wait_until(lambda: zoom.text() == "150%", timeout=5)
            editor.view_controls["fit"].click()
            self.wait_until(lambda: zoom.text() != "150%", timeout=5)
            js("board.tell('Card moved')")
            self.wait_until(lambda: status.text() == "Card moved", timeout=5)
            self.assertEqual(js("document.getElementById('notice').textContent"), "")
            js("board.tell('')")
            self.wait_until(lambda: status.text() == "", timeout=5)
            # Another document in the same tab hides the board's row.
            pane.open_note("Home.md")
            self.wait_until(lambda: not footer.isVisible(), timeout=10)
            pane.retire()

    def test_command_zoom_keys_and_webkit_trackpad_pinch(self):
        with self.temporary_directory() as directory:
            pane, editor, js = self.open_board(Path(directory), {"nodes": [card("a")]})
            js("board.zoom(1)")
            js('document.dispatchEvent(new KeyboardEvent("keydown",{key:"=",ctrlKey:true,bubbles:true}))')
            self.wait_until(lambda: not js("board.smooth.animating"), timeout=3)
            self.assertGreater(js("board.camera.z"), 1.1)
            js('document.dispatchEvent(new KeyboardEvent("keydown",{key:"0",metaKey:true,bubbles:true}))')
            self.assertEqual(js("board.camera.z"), 1)
            # WebKit reports a trackpad pinch as gesture events with a cumulative scale.
            gesture = ("(type,scale)=>{const e=new Event(type,{bubbles:true,cancelable:true});"
                       "Object.assign(e,{scale,clientX:200,clientY:200});canvas.dispatchEvent(e);return e.defaultPrevented}")
            self.assertTrue(js(f"({gesture})('gesturestart',1)"))
            js(f"({gesture})('gesturechange',2)")
            self.assertAlmostEqual(js("board.camera.z"), 2)
            self.assertTrue(js("board.smooth.pinching"))
            js(f"({gesture})('gestureend',2)")
            self.assertFalse(js("board.smooth.pinching"))
            pane.retire()

    def test_pointer_movement_resize_pinch_and_labelled_connection(self):
        from PySide6.QtTest import QTest

        with self.temporary_directory() as directory:
            root = Path(directory)
            rows = [card("a", x=0, y=0), card("b", x=300, y=20)]
            pane, editor, js = self.open_board(root, {"nodes": rows})
            target = editor.web.focusProxy()

            def position(x, y):
                return qt.QPoint(
                    *json.loads(
                        js(
                            # The toolbar row sits above the canvas element.
                            f"JSON.stringify([Math.round(canvas.getBoundingClientRect().left+board.camera.x+{x}*board.camera.z), Math.round(canvas.getBoundingClientRect().top+board.camera.y+{y}*board.camera.z)])"
                        )
                    )
                )

            def drag(start, end):
                QTest.mousePress(target, qt.Qt.MouseButton.LeftButton, pos=start)
                QTest.mouseMove(target, end, delay=10)
                QTest.mouseRelease(target, qt.Qt.MouseButton.LeftButton, pos=end)

            drag(position(55, 42), position(75, 54))
            self.wait_until(lambda: js("board.model.nodes.get('a').x") > 18)
            moved = json.loads(js("JSON.stringify(board.model.nodes.get('a'))"))
            drag(
                position(moved["x"] + 178, moved["y"] + 93),
                position(moved["x"] + 219, moved["y"] + 124),
            )
            self.wait_until(lambda: js("board.model.nodes.get('a').width") > 210)
            # Tapping the selected card's right-side dot starts a line; the next card ends it.
            grown = json.loads(js("JSON.stringify(board.model.nodes.get('a'))"))
            QTest.mouseClick(
                target, qt.Qt.MouseButton.LeftButton,
                pos=position(grown["x"] + grown["width"], grown["y"] + grown["height"] / 2))
            self.wait_until(lambda: js("board.connection") == "a")
            QTest.mouseClick(
                target, qt.Qt.MouseButton.LeftButton, pos=position(355, 62)
            )
            # The new line is selected; its dialog opens from Edit line.
            self.wait_until(lambda: js("board.model.rows.edges.length") == 1)
            js("board.runAction('editLine')")
            self.wait_until(lambda: js("!!board.draft?.edge"))
            js("""
                const label=document.querySelector('#fields input');
                label.value='Delivers'; label.dispatchEvent(new Event('input'));
                const ends=document.querySelectorAll('#fields select');
                ends[1].value='arrow'; ends[3].value='none';
                document.querySelector('#buttons .primary').click();
            """)
            edge = json.loads(js("JSON.stringify(board.model.rows.edges[0])"))
            self.assertEqual(
                (
                    edge["fromNode"],
                    edge["toNode"],
                    edge["fromEnd"],
                    edge["toEnd"],
                    edge["label"],
                ),
                ("a", "b", "arrow", "none", "Delivers"),
            )
            js("board.connection='a'; board.pick('a'); document.querySelector('#buttons .primary').click()")
            self.assertTrue(js("""
                (()=>{const e=board.model.rows.edges[1], route=board.ends(e);
                     const p=route[1], q=route[2], c=board.camera;
                     const target=hit({x:c.x+c.z*(p.x+q.x)/2,y:c.y+c.z*(p.y+q.y)/2});
                     return e.fromNode==='a' && e.toNode==='a' && target.edge && target.id===e.id;})()
            """))
            js("board.pick(null); board.fit()")
            before = js("board.camera.z")
            version = js("board.model.version")
            # Browser-generated pointer capture requires trusted contacts. Supply
            # capture for the synthetic two-contact sequence on this test page.
            js("""
                const capture=canvas.setPointerCapture; canvas.setPointerCapture=()=>{};
                const contact=(type,id,x,y)=>canvas.dispatchEvent(new PointerEvent(type,{
                    pointerId:id,pointerType:'touch',clientX:x,clientY:y,button:0,bubbles:true}));
                contact('pointerdown',11,140,160);contact('pointerdown',12,240,160);
                contact('pointermove',12,320,160);contact('pointerup',11,140,160);
                contact('pointerup',12,320,160);canvas.setPointerCapture=capture;
            """)
            self.assertGreater(js("board.camera.z"), before * 1.6)
            self.assertEqual(js("board.model.version"), version)
            self.assertTrue(editor.save())
            self.wait_until(lambda: not editor.busy)
            self.assertEqual(
                json.loads((root / "Board.canvas").read_text())["edges"][0], edge
            )
            pane.retire()
