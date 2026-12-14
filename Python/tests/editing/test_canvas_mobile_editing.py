"""Canvas boards on phones and tablets: card actions while drawing, and editing above the keyboard."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWebEngineCore import QWebEnginePage

from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.canvas.surface import canvas_html

TEST_STAGE = TestStage.REGRESSION

CARDS = [dict(id="t", type="text", text="Top card", x=0, y=0, width=260, height=120),
         dict(id="p", type="file", file="Plan.pdf", x=320, y=0, width=240, height=320),
         dict(id="low", type="text", text="Low card", x=0, y=700, width=220, height=100)]

# Taps and presses as a finger or pen makes them, in board pixels.
POINTER = """
window.tap = (type, x, y, id = 11) => {
    const r = board.surface.getBoundingClientRect();
    for (const name of ['pointerdown', 'pointerup'])
        board.surface.dispatchEvent(new PointerEvent(name, {pointerType: type, pointerId: id, isPrimary: true,
            clientX: r.left + x, clientY: r.top + y, button: 0, buttons: name === 'pointerup' ? 0 : 1,
            bubbles: true, cancelable: true}));
};
window.cardPoint = id => {
    const n = board.model.nodes.get(id), c = board.camera;
    return [c.x + (n.x + n.width / 2) * c.z, c.y + (n.y + n.height / 2) * c.z];
};
"""

# The visible part of the page, which an on-screen keyboard shortens (iOS).
VIEWPORT = """
window.fakeViewport = {offsetTop: 0, height: 5000};
Object.defineProperty(window, 'visualViewport', {value: fakeViewport, configurable: true});
"""


class MobileCanvasEditingTests(QtTestCase):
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
        self.js(POINTER + VIEWPORT + "1")
        # Requests stay in the page: a mobile board would navigate to wake its host.
        self.js("board.send = function (request) { this.requests.push(request); }; 1")
        self.js("board.surface.setPointerCapture = () => {};"
                "document.querySelector('canvas').style.cssText = 'width:400px;height:800px';"
                "board.pageCounts.set('Plan.pdf', 4);"
                f"board.start({json.dumps(dict(nodes=CARDS, edges=[]))}, true, 'test', true, {{container: true}});"
                "boardResized(); board.camera = {x: 20, y: 20, z: .5}; 1")

    def js(self, expression):
        result = []
        self.page.runJavaScript(expression, 0, result.append)
        self.wait_until(lambda: bool(result), timeout=5, message="Canvas JS completes")
        return result[0]

    def camera(self):
        return self.js("JSON.stringify(board.camera)")

    def open_editor(self, card):
        self.js(f"board.pick('{card}'); runPrimary('{card}'); 1")
        self.assertIs(self.js("inPlace.open"), True)

    def card_on_screen(self, card):
        """The card's top and bottom on the board, and the visible part's."""
        return json.loads(self.js(
            f"(() => {{ const n = board.model.nodes.get('{card}'), c = board.camera, a = visibleArea();"
            " return JSON.stringify([c.y + n.y * c.z, c.y + (n.y + n.height) * c.z, a.top, a.top + a.height]); })()"))

    def test_fingers_pick_cards_with_their_actions_while_a_pen_draws(self):
        # A pen turned Draw on by itself; a finger goes back to pointing and picks the card.
        self.js("setDrawing(true, false); tap('touch', ...cardPoint('p')); 1")
        self.assertEqual(self.js("[...board.selected].join()"), "p")
        self.assertIs(self.js("ink.active"), False)
        self.assertIs(self.js("cardbar.hidden"), False)
        actions = self.js("[...cardbar.querySelectorAll('button')].map(b => b.dataset.action).join()")
        self.assertTrue(actions.startswith("open,previous,next"), actions)
        # The bar stays clear of the drawing options at the top.
        self.assertTrue(self.js("cardbar.offsetTop >= $('context').offsetHeight + 12"))
        # Ink picked with the lasso shows no card actions here.
        self.js("setDrawing(true, false); setInkMode('select'); board.pick('t'); 1")
        self.assertIs(self.js("cardbar.hidden"), True)

    def test_an_on_screen_keyboard_brings_the_card_into_view_and_finishing_returns(self):
        before = self.camera()
        self.open_editor("low")
        self.assertIs(self.js("doneEditing.hidden"), False)
        # No keyboard took room yet (a hardware keyboard never does): the view stays put.
        self.assertEqual(self.camera(), before)
        # The keyboard covers the bottom half of the board.
        self.js("fakeViewport.height = board.surface.getBoundingClientRect().top + 400; boardResized(); 1")
        top, bottom, shown_top, shown_bottom = self.card_on_screen("low")
        self.assertGreaterEqual(top, shown_top)
        self.assertLessEqual(bottom, shown_bottom)
        self.assertGreaterEqual(self.js("board.camera.z"), 1)
        self.assertIs(self.js("$('stage').classList.contains('keyboard')"), True)
        # A tap outside finishes the edit and returns to the earlier view without picking anything.
        self.js("tap('touch', 380, 60); 1")
        self.assertIs(self.js("inPlace.open"), False)
        self.assertEqual(self.camera(), before)
        self.assertEqual(self.js("[...board.selected].join()"), "low")
        self.assertIs(self.js("$('stage').classList.contains('keyboard')"), False)

    def test_a_board_shrunk_by_the_keyboard_frames_the_card_and_done_returns(self):
        before = self.camera()
        self.open_editor("low")
        # Android resizes the whole page above the keyboard.
        self.js("board.surface.style.height = '420px'; boardResized(); 1")
        top, bottom, shown_top, shown_bottom = self.card_on_screen("low")
        self.assertGreaterEqual(top, shown_top)
        self.assertLessEqual(bottom, shown_bottom)
        self.js("doneEditing.click(); 1")
        self.assertIs(self.js("inPlace.open"), False)
        self.assertEqual(self.camera(), before)
        self.assertIs(self.js("doneEditing.hidden"), True)

    def test_a_short_keyboard_bar_leaves_the_view_alone(self):
        before = self.camera()
        self.open_editor("t")
        # A hardware keyboard's shortcut bar takes a strip, not half the board.
        self.js("fakeViewport.height = board.surface.getBoundingClientRect().top + 740; boardResized(); 1")
        self.assertEqual(self.camera(), before)
        self.js("closeInPlace(); 1")
        self.assertEqual(self.camera(), before)

    def test_ios_page_scroll_is_undone_and_left_out_of_the_visible_area(self):
        # iOS scrolls the page up to show the field above its keyboard; the
        # page scrolls straight back so the toolbar stays on screen.
        self.js("window.scrolledTo = null; window.scrollTo = (x, y) => { window.scrolledTo = [x, y]; };"
                "Object.defineProperty(window, 'scrollY', {value: 396, configurable: true});"
                "window.dispatchEvent(new Event('scroll')); 1")
        self.assertEqual(self.js("JSON.stringify(scrolledTo)"), "[0,0]")
        # While it is scrolled, the visual viewport offset includes that scroll.
        top = self.js("board.surface.getBoundingClientRect().top")
        self.js("fakeViewport.offsetTop = 396; fakeViewport.height = 299; 1")
        self.assertEqual(json.loads(self.js("JSON.stringify(visibleArea())"))["top"], 0)
        self.assertAlmostEqual(json.loads(self.js("JSON.stringify(visibleArea())"))["height"], 299 - top, delta=1)

    def test_desktop_boards_have_no_done_button(self):
        self.js("board.mobile = false; 1")
        self.open_editor("t")
        self.assertIs(self.js("doneEditing.hidden"), True)
