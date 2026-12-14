"""Board pen options: the notebook-style brush, color and width panel and the eraser options."""

import json
import os
from unittest import TestCase

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWebEngineCore import QWebEnginePage

from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.canvas.surface import canvas_html

TEST_STAGE = TestStage.REGRESSION

CARDS = [dict(id="t", type="text", text="Card", x=0, y=0, width=260, height=120)]


class PenPanelTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        # A page without a view: nothing is shown on screen.
        self.page = QWebEnginePage()
        self.addCleanup(self.page.deleteLater)
        loaded = []
        self.page.loadFinished.connect(loaded.append)
        self.page.setHtml(canvas_html("/* test palette */:root{--window:#ffffff;--text:#111111;"
                                      "--surface:#f4f4f4;--control_border:#999999;--border:#dddddd}"))
        self.wait_until(lambda: bool(loaded), timeout=10, message="Canvas page loads")
        self.js("board.send = function (request) { this.requests.push(request); }; 1")
        self.js("document.querySelector('canvas').style.cssText = 'width:400px;height:800px';"
                f"board.start({json.dumps(dict(nodes=CARDS, edges=[]))}, true, 'test', true, {{container: true}});"
                "setDrawing(true); 1")

    def js(self, expression):
        result = []
        self.page.runJavaScript(expression, 0, result.append)
        self.wait_until(lambda: bool(result), timeout=5, message="Canvas JS completes")
        return result[0]

    def labels(self, group):
        return self.js(f"[...$('{group}').children].map(b => b.getAttribute('aria-label')).join('|')").split("|")

    def pressed(self, group):
        return self.js(f"$('{group}').querySelector('[aria-pressed=true]')?.getAttribute('aria-label') || ''")

    def test_toolbar_and_brush_options_do_not_select_text_but_card_editor_does(self):
        self.assertEqual(self.js("getComputedStyle($('tools')).userSelect"), "none")
        self.assertEqual(self.js("getComputedStyle($('inkPen')).userSelect"), "none")
        self.assertEqual(self.js("getComputedStyle($('inkBrushes').firstElementChild).userSelect"), "none")
        self.js("setDrawing(false); board.pick('t'); board.edit(); true")
        self.assertEqual(self.js("getComputedStyle(inPlace.input.element).userSelect"), "text")

    def test_pen_options_are_buttons_with_notebook_nibs(self):
        # No dropdowns anywhere in the drawing options.
        self.assertEqual(self.js("document.querySelectorAll('#context select, .ink-panel select').length"), 0)
        self.assertEqual(self.labels("inkBrushes"), ["Ballpoint", "Fineliner", "Marker", "Pencil", "Mechanical pencil",
                                                     "Calligraphy", "Paintbrush", "Highlighter", "Shader"])
        # Every brush card draws the notebook editor's nib for that brush.
        self.assertIs(self.js("[...$('inkBrushes').children].every(b => b.querySelector('svg path'))"), True)
        self.assertEqual(self.labels("inkWidths"), ["Thin", "Medium", "Thick"])
        # Pen opens its options when tapped again; tapping it once more closes them.
        self.assertIs(self.js("$('inkPanel').hidden"), True)
        self.js("$('inkPen').click(); 1")
        self.assertIs(self.js("$('inkPanel').hidden"), False)
        self.assertEqual(self.js("$('inkPen').getAttribute('aria-expanded')"), "true")
        self.js("$('inkBrushes').children[7].click(); 1")
        self.assertEqual(self.js("ink.tool"), 18)
        # A highlighter has a single width, as in the notebook editor.
        self.assertEqual(self.labels("inkWidths"), ["Fixed width"])
        self.js("$('inkColors').children[1].click(); 1")
        self.assertEqual(self.js("ink.color"), self.js("inkBrush(18).colors[1]"))
        self.assertEqual(self.pressed("inkColors"), self.js("$('inkColors').children[1].getAttribute('aria-label')"))
        # The Pen button shows the brush and color in use.
        self.assertEqual(self.js("$('inkPen').querySelector('.ink-dot').style.background"),
                         self.js("$('inkColors').children[1].querySelector('.disc').style.background"))
        self.js("$('inkPen').click(); 1")
        self.assertIs(self.js("$('inkPanel').hidden"), True)

    def test_a_press_elsewhere_or_turning_draw_off_closes_the_options(self):
        self.js("$('inkPen').click(); 1")
        self.js("board.surface.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerId: 3,"
                " pointerType: 'mouse', button: 0, buttons: 1})); 1")
        self.assertIs(self.js("$('inkPanel').hidden"), True)
        self.js("$('inkPen').click(); setDrawing(false); 1")
        self.assertIs(self.js("$('inkPanel').hidden"), True)
        self.assertEqual(self.js("$('inkPen').getAttribute('aria-expanded')"), "false")

    def test_eraser_kind_and_size_are_buttons(self):
        self.js("$('inkErase').click(); 1")
        self.assertIs(self.js("ink.erasing"), True)
        self.assertIs(self.js("$('eraserPanel').hidden"), True)
        self.js("$('inkErase').click(); 1")
        self.assertIs(self.js("$('eraserPanel').hidden"), False)
        self.assertEqual(self.labels("inkEraserKinds"), ["Part of a stroke", "Whole strokes"])
        self.assertEqual(self.labels("inkEraserSizes"), ["Small eraser", "Medium eraser", "Large eraser"])
        self.js("$('inkEraserKinds').children[1].click(); $('inkEraserSizes').children[2].click(); 1")
        self.assertEqual(self.js("[ink.eraser, ink.eraserSize].join()"), "whole,32")
        self.assertEqual(self.pressed("inkEraserSizes"), "Large eraser")
        # Back to the pen: the eraser options close.
        self.js("$('inkPen').click(); 1")
        self.assertIs(self.js("ink.erasing"), False)
        self.assertIs(self.js("$('eraserPanel').hidden"), True)

    def test_saved_pens_show_their_nib_and_color(self):
        self.js("ink.tool = 17; ink.color = 0; renderInkTools(); $('inkPresets').lastElementChild.click(); 1")
        self.assertEqual(self.js("ink.presets.length"), 1)
        pen = "$('inkPresets').firstElementChild"
        self.assertIs(self.js(f"!!{pen}.querySelector('svg path') && !!{pen}.querySelector('.ink-dot')"), True)
        self.assertEqual(self.js(f"{pen}.getAttribute('aria-label')"), "Pen: Fineliner, medium")

    def test_three_brushes_at_most_and_a_board_saves_its_pens(self):
        self.assertIs(self.js("board.dirty()"), False)
        self.js("$('inkPresets').lastElementChild.click(); 1")
        self.assertIs(self.js("!!$('inkPresets').querySelector('[aria-label=\"Save this pen\"]')"), True)
        self.js("ink.tool = 18; ink.color = 13; $('inkPresets').lastElementChild.click(); 1")
        # The pen and two saved pens: three brushes, and + goes away, as in the notebook editor.
        self.assertEqual(self.js("ink.presets.length"), 2)
        self.assertEqual(self.labels("inkPresets"), ["Pen: Ballpoint, medium", "Pen: Highlighter"])
        # A Better Canvas board keeps its pens in its file: they save with the board, quietly.
        self.assertEqual(self.js("board.requests.filter(r => r.op === 'pens').length"), 0)
        self.assertIs(self.js("board.dirty() && board.quiet()"), True)
        self.assertEqual(self.js("JSON.parse(board.snapshot()).pens.map(p => p.brush[0]).join()"), "15,18")
        self.js("board.didSave(board.model.version); 1")
        self.assertIs(self.js("board.dirty()"), False)

    def test_the_drawing_options_float_without_moving_the_board_or_trail(self):
        trail = [dict(title="Home", path="Home.bettercanvas"), dict(title="Trip", path="Trip.bettercanvas")]
        # Narrow enough that the drawing tools float in their own bar.
        self.js(f"document.body.style.width = '220px'; board.start({json.dumps(dict(nodes=CARDS, edges=[]))}, true,"
                f" 'test', true, {{container: true, trail: {json.dumps(trail)}}}); 1")
        place = "[Math.round($('trail').getBoundingClientRect().top), board.camera.x, board.camera.y, board.camera.z].join()"
        before = self.js(place)
        # A page without a view draws no frames, so run what its resize observers run.
        self.js("setDrawing(true); placeContext(); 1")
        self.assertEqual(self.js(place), before)
        self.assertGreaterEqual(self.js("$('context').offsetTop"),
                                self.js("$('trail').offsetTop + $('trail').offsetHeight"))
        self.js("setDrawing(false); placeContext(); 1")
        self.assertEqual(self.js(place), before)

    def test_wide_rows_hide_draw_and_a_second_press_returns_to_pointing(self):
        self.js("setDrawing(false); document.body.style.width = '1200px'; fitTools(); 1")
        self.assertIs(self.js("ink.inline && !$('inkTools').hidden && $('context').hidden"), True)
        self.assertEqual(self.js("getComputedStyle($('draw')).display"), 'none', 'The tools replace Draw')
        self.assertIs(self.js("!!$('inkPen').querySelector('svg path')"), True)
        lit = "['inkPen','inkErase','inkSelect'].filter(i => $(i).getAttribute('aria-pressed') === 'true').join()"
        self.assertEqual(self.js(lit), "")
        self.js("$('inkPen').click(); 1")
        self.assertEqual(self.js(f"[ink.active, {lit}, $('inkPanel').hidden].join('|')"), "true|inkPen|true")
        self.js("$('inkPen').click(); 1")
        self.assertEqual(self.js(f"[ink.active, {lit}, $('inkPanel').hidden].join('|')"), "false||true")
        # Holding (or right-clicking) the pen opens its options and chooses it.
        self.js("$('inkPen').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true})); 1")
        self.assertEqual(self.js(f"[ink.active, {lit}, $('inkPanel').hidden].join('|')"), "true|inkPen|false")
        self.js("setDrawing(false); 1")
        # A saved pen also goes back to pointing on a second press.
        self.js("ink.presets = [{id: 'p1', brush: ['fineliner', '#d33', 3]}]; renderPens(); "
                "$('inkPresets').querySelector('button').click(); 1")
        self.assertEqual(self.js("[ink.active, ink.pen].join()"), "true,p1")
        self.js("$('inkPresets').querySelector('button').click(); 1")
        self.assertIs(self.js("ink.active"), False)
        # Too narrow: Draw comes back and the tools float in their own bar while drawing.
        self.js("document.body.style.width = '220px'; fitTools(); 1")
        self.assertIs(self.js("!ink.inline && getComputedStyle($('draw')).display !== 'none'"), True)

    def test_a_plain_canvas_shares_the_device_pens(self):
        self.js(f"board.start({json.dumps(dict(nodes=CARDS, edges=[]))}, true, 'test', true, {{}}); setDrawing(true);"
                "$('inkPresets').lastElementChild.click(); 1")
        self.assertEqual(self.js("board.requests.filter(r => r.op === 'pens').length"), 1)
        self.assertIs(self.js("board.dirty()"), False)


class BoardPenStorageTests(TestCase):
    PENS = [{"id": "a", "brush": [17, 6, 1]}, {"id": "b", "brush": [18, 13, 1]}]

    def test_pens_are_kept_in_the_board_manifest(self):
        from features.notes_library.better_canvas.package import BoardArchive, new_board
        from features.notes_library.canvas.json_canvas import CanvasSource
        from features.notes_library.canvas.runtime import canvas_snapshot, serialize
        snapshot = canvas_snapshot(new_board(), "Trip.bettercanvas")
        # A board saved before pens brings none: the host offers the device's.
        self.assertNotIn("pens", snapshot.editor_options())
        raw = json.dumps({"version": 1, "data": {"nodes": [], "edges": []}, "pens": self.PENS})
        data, _ = serialize(CanvasSource(snapshot.text), snapshot, raw)
        self.assertEqual(BoardArchive.from_bytes(data).manifest["pens"], self.PENS)
        self.assertEqual(canvas_snapshot(data, "Trip.bettercanvas").editor_options()["pens"], self.PENS)

    def test_a_merged_save_keeps_this_windows_pens(self):
        from features.notes_library.better_canvas.members import merge
        from features.notes_library.better_canvas.package import BoardArchive, with_pens
        base = BoardArchive.new()
        ours = with_pens(base.with_board(b'{"nodes":[],"edges":[]}'), self.PENS)
        current = base.with_board(base.board, dict(base.members, **{"notes/x.md": b"x"}))
        merged = BoardArchive.from_bytes(merge(base, ours, current))
        self.assertEqual(merged.manifest["pens"], self.PENS)
        self.assertIn("notes/x.md", merged.members)

    def test_older_lists_of_three_pens_keep_the_first_two(self):
        from features.notes_library.better_canvas.pens import read_pens
        self.assertEqual(read_pens(self.PENS + [{"id": "c", "brush": [15, 0, 2]}]), self.PENS)
