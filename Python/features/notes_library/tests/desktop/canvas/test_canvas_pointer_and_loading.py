"""Canvas boards: loading placeholders, resize grips and pen versus finger input."""

import json

from PySide6.QtWebEngineCore import QWebEnginePage

from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.canvas.surface import canvas_html

TEST_STAGE = TestStage.REGRESSION

# A 1x1 PNG, so the page decodes a real picture.
PIXEL = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
         "hKmMIQAAAABJRU5ErkJggg==")
CARDS = [dict(id="f", type="file", file="Photo.png", x=0, y=0, width=300, height=200),
         dict(id="p", type="file", file="Plan.pdf", x=400, y=0, width=300, height=200)]


class LoadingPlaceholderTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        # A page without a view: nothing is shown on screen.
        self.page = QWebEnginePage()
        self.addCleanup(self.page.deleteLater)
        loaded = []
        self.page.loadFinished.connect(loaded.append)
        self.page.setHtml(canvas_html("/* test palette */:root{--window:#ffffff;--text:#111111;"
                                      "--surface:#f4f4f4;--control_border:#999999;--border:#dddddd;"
                                      "--accent:#2a6fd6}"))
        self.wait_until(lambda: bool(loaded), timeout=10, message="Canvas page loads")
        # Requests stay in the page: a mobile board would navigate to wake its host.
        self.js("board.send = function (request) { this.requests.push(request); }; 1")
        self.js("document.querySelector('canvas').style.cssText = 'width:800px;height:300px';"
                f"board.start({json.dumps(dict(nodes=CARDS, edges=[]))}, true, 'test', false, {{}});"
                "board.camera = {x: 0, y: 0, z: 1}; board.still = false; 1")

    def js(self, expression):
        result = []
        self.page.runJavaScript(expression, 0, result.append)
        self.wait_until(lambda: bool(result), timeout=5, message="Canvas JS completes")
        return result[0]

    def paint(self):
        return self.js("board.previewBudget = 24; paint(board); board.loadingInView")

    def key(self, name):
        return self.js(f"board.requests.find(r => r.name === '{name}').key")

    def test_cards_animate_until_their_picture_decodes(self):
        self.assertIs(self.paint(), True)
        self.assertIs(self.js("board.preview(board.model.nodes.get('f')) === PREVIEW_LOADING"), True)
        # The placeholder's ring sits in the middle of the card's content area.
        ring = "(() => { const r = Math.min(devicePixelRatio || 1, 3); return [...board.surface.getContext('2d')" \
               ".getImageData(Math.round(163 * r), Math.round(115 * r), 1, 1).data].join(); })()"
        self.assertNotEqual(self.js(ring), "244,244,244,255")
        photo = self.key("Photo.png")
        # The picture has arrived but not decoded: the card still waits.
        self.assertIs(self.js(f"board.receivePreview({json.dumps(photo)}, {{image: {json.dumps(PIXEL)}}});"
                              f"board.pictures.get({json.dumps(photo)}).loading"), True)
        self.wait_until(lambda: self.js(f"!!board.pictures.get({json.dumps(photo)}).bitmap"), timeout=5)
        self.assertIs(self.js(f"'loading' in board.pictures.get({json.dumps(photo)})"), False)
        # The PDF card is the only one left waiting; a failed picture ends its wait too.
        self.assertIs(self.paint(), True)
        self.js(f"board.receivePreview({json.dumps(self.key('Plan.pdf'))}, {{text: 'No preview for this file.'}}); 1")
        self.assertIs(self.paint(), False)

    def test_page_turns_show_the_placeholder_and_still_mode_stops_motion(self):
        self.assertIs(self.js("board.pages.set('p', 2); board.preview(board.model.nodes.get('p'))"
                              " === PREVIEW_LOADING"), True)
        self.js("board.still = true; 1")
        # Still placeholders are drawn but never keep the board repainting.
        self.assertIs(self.paint(), False)
        self.assertIs(self.js("board.loadingTick === undefined || board.loadingTick === 0"), True)
        # Cards past the per-frame budget wait their turn, and thumbnails stay plain.
        self.assertIs(self.js("board.previewBudget = 0; board.preview(board.model.nodes.get('f')) === PREVIEW_QUEUED"),
                      True)
        self.assertTrue(self.js("boardThumbnail().startsWith('data:image/png')"))

    def test_previews_stay_visible_down_to_ten_percent(self):
        self.assertEqual(self.js("""(() => {
            const zooms = [];
            board.preview = () => { zooms.push(board.camera.z); };
            for (const z of [.099, .10]) {
                board.camera.z = z;
                paint(board);
            }
            return JSON.stringify(zooms);
        })()"""), "[0.1,0.1]")


class ResizeGripTests(LoadingPlaceholderTests):
    """Grips fade in on the hovered card with a mouse, and on the selected card with touch."""

    test_cards_animate_until_their_picture_decodes = None
    test_page_turns_show_the_placeholder_and_still_mode_stops_motion = None
    test_previews_stay_visible_down_to_ten_percent = None

    def grip(self, card_id, active=False):
        return self.js(f"gripAlpha('{card_id}', {str(active).lower()})")

    def test_mouse_hover_fades_the_grip_in_and_out(self):
        self.js("board.touchInput = false; board.gripHover = 'f'; 1")
        first = self.grip("f")
        self.assertGreaterEqual(first, 0)
        self.assertLess(first, 1)
        self.wait_until(lambda: self.grip("f") == 1, timeout=2)
        self.assertEqual(self.grip("p"), 0)
        # The mouse leaves: it fades out rather than vanishing.
        self.js("board.gripHover = null; 1")
        self.assertGreater(self.grip("f"), 0)
        self.wait_until(lambda: self.grip("f") == 0, timeout=2)
        # Still boards switch it at once, and the mouse resizes cards without selecting them.
        self.js("board.still = true; board.gripHover = 'p'; 1")
        self.assertEqual(self.grip("p"), 1)
        self.assertIs(self.js("!!hit({x: 299, y: 199}).resize"), True)

    def test_touch_shows_and_resizes_only_the_selected_card(self):
        self.js("board.touchInput = true; board.still = true; board.selected = new Set(); 1")
        self.assertEqual(self.grip("f"), 0)
        # An unselected card's corner drags the card.
        self.assertIs(self.js("hit({x: 299, y: 199}).resize === undefined && hit({x: 299, y: 199}).id === 'f'"),
                      True)
        self.js("board.selected = new Set(['f']); 1")
        self.assertEqual(self.grip("f", True), 1)
        self.assertIs(self.js("!!hit({x: 299, y: 199}).resize"), True)

    def test_a_mouse_on_a_phone_or_tablet_hovers_and_touch_switches_back(self):
        # A board on iPhone or iPad starts touch-style, as `(hover: none)` reports there.
        self.js(f"board.start({json.dumps(dict(nodes=CARDS, edges=[]))}, true, 'phone', true, {{}});"
                "board.camera = {x: 0, y: 0, z: 1}; board.touchInput = true; board.gripHover = null; 1")
        move = ("(() => { const r = board.surface.getBoundingClientRect();"
                " board.surface.dispatchEvent(new PointerEvent('pointermove', {pointerType: '%s', pointerId: 7,"
                " clientX: r.left + 150, clientY: r.top + 100, bubbles: true})); return 1; })()")
        # A connected mouse or trackpad pointer hovers like on desktop.
        self.js(move % "mouse")
        self.assertIs(self.js("board.touchInput"), False)
        self.assertEqual(self.js("board.gripHover"), "f")
        self.assertIs(self.js("!!hit({x: 299, y: 199}).resize"), True)
        # The next finger (or pen) goes back to selected-card grips.
        self.js(move % "touch")
        self.assertIs(self.js("board.touchInput"), True)
        self.assertEqual(self.js("String(board.gripHover)"), "null")
        self.assertIs(self.js("hit({x: 299, y: 199}).resize === undefined"), True)



class EmptyBoardTapTests(LoadingPlaceholderTests):
    """Cards are added from the toolbar, not by double-clicking the empty board."""

    test_cards_animate_until_their_picture_decodes = None
    test_page_turns_show_the_placeholder_and_still_mode_stops_motion = None
    test_previews_stay_visible_down_to_ten_percent = None

    def test_double_clicking_empty_board_opens_no_add_menu(self):
        self.js("board.touchInput = false; board.selected = new Set(); 1")
        clicks = ("(() => { const r = board.surface.getBoundingClientRect();"
                  " const send = (name, buttons) => board.surface.dispatchEvent(new PointerEvent(name, {"
                  " pointerType: 'mouse', pointerId: 1, clientX: r.left + 150, clientY: r.top + 260,"
                  " buttons, button: 0, isPrimary: true, bubbles: true, cancelable: true}));"
                  " for (let i = 0; i < 2; i++) { send('pointerdown', 1); send('pointerup', 0); } return 1; })()")
        self.assertEqual(self.js("hit({x: 150, y: 260}).id === null"), True)
        self.js(clicks)
        self.assertIs(self.js("dialog.open"), False)
        self.assertEqual(self.js("board.selected.size"), 0)

STROKE = """window.stroke = (type, id, x0, y0, x1, y1) => {
    const r = board.surface.getBoundingClientRect();
    const send = (name, x, y, buttons) => board.surface.dispatchEvent(new PointerEvent(name, {
        pointerType: type, pointerId: id, clientX: r.left + x, clientY: r.top + y, buttons, button: 0,
        pressure: .5, isPrimary: true, bubbles: true, cancelable: true}));
    send('pointerdown', x0, y0, 1);
    send('pointermove', (x0 + x1) / 2, (y0 + y1) / 2, 1);
    send('pointermove', x1, y1, 1);
    send('pointerup', x1, y1, 0);
    return 1;
};
window.strokes = () => board.model.rows.nodes.filter(n => n.type === 'drawing')
    .reduce((sum, n) => sum + n.strokes.length, 0);
1"""


class PenInputTests(LoadingPlaceholderTests):
    """On phones and tablets a pen draws at once; fingers draw only when Draw is chosen."""

    test_cards_animate_until_their_picture_decodes = None
    test_page_turns_show_the_placeholder_and_still_mode_stops_motion = None

    def board(self, mobile=True, pencil_only=False):
        options = json.dumps(dict(container=True, pencilOnly=pencil_only))
        self.js(f"board.start({json.dumps(dict(nodes=CARDS, edges=[]))}, true, 'ink', {str(mobile).lower()}, {options});"
                "board.camera = {x: 0, y: 0, z: 1}; setDrawing(false); resetPenContact(); 1")
        self.js(STROKE)

    def test_a_pen_turns_drawing_on_and_fingers_keep_panning(self):
        self.board()
        # Before any pen, a tool chosen by hand draws with fingers.
        self.js("toggleDrawing(); stroke('touch', 4, 300, 240, 380, 280)")
        self.assertEqual(self.js("[ink.active, ink.anyInput, strokes()].join()"), "true,true,1")
        self.js("toggleDrawing(); 1")
        self.assertIs(self.js("ink.active"), False)
        # A pen turns drawing on by itself, with the eraser it last used.
        self.js("setDrawing(true); setInkMode('erase'); setDrawing(false); stroke('pen', 2, 80, 240, 220, 270)")
        self.assertEqual(self.js("[ink.active, ink.anyInput, inkMode()].join()"), "true,false,erase")
        self.js("setInkMode('pen'); resetPenContact(); stroke('pen', 2, 80, 240, 220, 270)")
        self.assertEqual(self.js("strokes()"), 2)
        # A finger then points: drawing goes off without a stroke, and the pen picks it up again.
        self.js("resetPenContact(); stroke('touch', 3, 80, 280, 220, 290)")
        self.assertEqual(self.js("[ink.active, strokes()].join()"), "false,2")
        self.js("stroke('pen', 5, 80, 300, 220, 310)")
        self.assertEqual(self.js("[ink.active, inkMode(), strokes()].join()"), "true,pen,3")
        # Once a pen has drawn, fingers keep pointing even with a tool chosen by hand.
        self.js("setDrawing(false); toggleDrawing(); resetPenContact(); stroke('touch', 6, 300, 320, 380, 330)")
        self.assertEqual(self.js("[ink.active, strokes()].join()"), "false,3")
        # Used as a pointer, the pen pans like a finger and never turns drawing on.
        self.js("board.setPenPoints(true); stroke('pen', 7, 80, 340, 220, 350)")
        self.assertEqual(self.js("[ink.active, strokes()].join()"), "false,3")

    def test_two_fingers_navigate_with_a_brush_selected(self):
        self.board()
        result = self.js("""(() => {
            toggleDrawing();
            const r = board.surface.getBoundingClientRect();
            const send = (type, id, x, y, buttons = 1) => board.surface.dispatchEvent(new PointerEvent(type, {
                pointerType: 'touch', pointerId: id, isPrimary: id === 1, clientX: r.left + x,
                clientY: r.top + y, buttons, button: 0, bubbles: true, cancelable: true
            }));
            send('pointerdown', 1, 100, 100);
            send('pointermove', 1, 120, 100);
            const draft = !!ink.draft;
            send('pointerdown', 2, 220, 100);
            send('pointermove', 1, 110, 130);
            send('pointermove', 2, 270, 130);
            const navigated = board.camera.z > 1 && board.camera.y !== 0;
            send('pointerup', 1, 110, 130, 0);
            send('pointermove', 2, 300, 150);
            send('pointercancel', 2, 300, 150, 0);
            const clean = !ink.draft && !strokes() && !contacts.size;
            stroke('touch', 3, 300, 245, 340, 260);
            return [draft, navigated, clean, ink.active, strokes()].join();
        })()""")
        self.assertEqual(result, "true,true,true,true,1")

    def test_fast_pen_recontacts_keep_each_stroke_and_its_lift_endpoint(self):
        self.board()
        result = self.js("""(() => {
            const r = board.surface.getBoundingClientRect();
            const send = (type, x, y, buttons) => board.surface.dispatchEvent(new PointerEvent(type, {
                pointerType: 'pen', pointerId: 1, clientX: r.left + x, clientY: r.top + y,
                pressure: .6, buttons, button: 0, bubbles: true, cancelable: true
            }));
            send('pointerdown', 110, 100, 1);
            send('pointermove', 130, 110, 1);
            send('pointerup', 150, 120, 0);
            const first = board.model.nodes.get(ink.lastDrawing).strokes[0];
            for (let i = 0; i < 10; i++) {
                send('pointerdown', 130 + i * 8, 110, 1);
                send('pointerup', 135 + i * 8, 120, 0);
            }
            const drawing = board.model.nodes.get(ink.lastDrawing);
            return [strokes(), drawing.strokes[0] === first, ...worldStrokes(drawing)[0].world.at(-1).slice(0, 2)].join();
        })()""")
        self.assertEqual(result, "11,true,150,120")

    def test_a_resting_hand_never_draws_or_pans_while_the_pen_writes(self):
        self.board()
        self.js("toggleDrawing(); 1")
        self.assertEqual(self.js("[ink.active, ink.anyInput].join()"), "true,true")
        # The pen is down: a palm landing beside it is ignored.
        palm = ("(() => { const r = board.surface.getBoundingClientRect(), at = (name, type, id, x, buttons) =>"
                " board.surface.dispatchEvent(new PointerEvent(name, {pointerType: type, pointerId: id, buttons,"
                " clientX: r.left + x, clientY: r.top + 250, pressure: .5, bubbles: true, cancelable: true}));"
                " at('pointerdown', 'pen', 5, 100, 1); at('pointerdown', 'touch', 6, 500, 1);"
                " const during = [!!ink.draft?.touch, contacts.has(6)].join();"
                " at('pointermove', 'pen', 5, 200, 1); at('pointerup', 'pen', 5, 200, 0);"
                " at('pointerup', 'touch', 6, 500, 0); return during; })()")
        self.assertEqual(self.js(palm), "false,false")
        self.assertEqual(self.js("strokes()"), 1)
        # A finger stroke the hand began just before the pen landed is dropped.
        self.js("resetPenContact(); 1")
        early = ("(() => { const r = board.surface.getBoundingClientRect(), at = (name, type, id, x, buttons) =>"
                 " board.surface.dispatchEvent(new PointerEvent(name, {pointerType: type, pointerId: id, buttons,"
                 " clientX: r.left + x, clientY: r.top + 280, pressure: .5, bubbles: true, cancelable: true}));"
                 " at('pointerdown', 'touch', 7, 500, 1); at('pointermove', 'touch', 7, 520, 1);"
                 " at('pointerdown', 'pen', 8, 100, 1); at('pointermove', 'pen', 8, 200, 1);"
                 " at('pointerup', 'pen', 8, 200, 0); at('pointerup', 'touch', 7, 520, 0); return strokes(); })()")
        self.assertEqual(self.js(early), 2)

    def test_the_system_pen_only_choice_keeps_fingers_off_the_ink(self):
        self.board(pencil_only=True)
        # Chosen with Draw, a finger still does not draw: it turns drawing off.
        self.js("toggleDrawing(); stroke('touch', 4, 300, 240, 380, 280)")
        self.assertEqual(self.js("[ink.active, strokes()].join()"), "false,0")
        # The mouse draws.
        self.js("toggleDrawing(); stroke('mouse', 1, 300, 280, 380, 290)")
        self.assertEqual(self.js("strokes()"), 1)
        # Coming back from Settings with the choice turned off lets fingers draw.
        self.js("board.setPencilOnly(false); stroke('touch', 9, 420, 240, 520, 280)")
        self.assertEqual(self.js("strokes()"), 2)
        self.js("stroke('pen', 2, 80, 240, 220, 270)")
        self.assertEqual(self.js("strokes()"), 3)

    def test_desktop_pens_follow_the_draw_button(self):
        self.board(mobile=False)
        self.js("stroke('pen', 2, 80, 240, 220, 270)")
        self.assertEqual(self.js("[ink.active, strokes()].join()"), "false,0")
        self.js("resetPenContact(); toggleDrawing(); stroke('pen', 2, 80, 240, 220, 270);"
                "resetPenContact(); stroke('mouse', 1, 300, 240, 380, 280)")
        self.assertEqual(self.js("strokes()"), 2)


class PenExtrasTests(PenInputTests):
    """Stylus details: fixed pressure, the eraser end, Pencil double-tap and hover."""

    test_a_pen_turns_drawing_on_and_fingers_keep_panning = None
    test_a_resting_hand_never_draws_or_pans_while_the_pen_writes = None
    test_the_system_pen_only_choice_keeps_fingers_off_the_ink = None
    test_desktop_pens_follow_the_draw_button = None

    def pen(self, name, x, y, buttons, **extra):
        fields = dict(pointerType="pen", pointerId=11, buttons=buttons, pressure=.9, bubbles=True, cancelable=True,
                      **extra)
        return (f"(() => {{ const r = board.surface.getBoundingClientRect(), f = {json.dumps(fields)};"
                f" f.clientX = r.left + {x}; f.clientY = r.top + {y};"
                f" return new PointerEvent('{name}', f); }})()")

    def test_styluses_without_pressure_draw_at_the_fixed_pressure(self):
        self.board()
        sample = f"inkSample({self.pen('pointerdown', 100, 240, 1)})[2]"
        self.assertAlmostEqual(self.js(sample), .9, places=5)
        self.js("ink.constantPressure = true; 1")
        self.assertEqual(self.js(sample), self.js("fallbackPressure(ink.tool)"))

    def test_the_eraser_end_erases_whatever_the_tool(self):
        self.board()
        # The whole-stroke eraser, so the rub removes the stroke rather than cutting it in two.
        self.js("stroke('pen', 2, 80, 240, 220, 270); resetPenContact(); ink.eraser = 'whole'; 1")
        self.assertEqual(self.js("strokes()"), 1)
        rub = (f"board.surface.dispatchEvent({self.pen('pointerdown', 150, 255, 32, button=5)});"
               f"board.surface.dispatchEvent({self.pen('pointermove', 160, 256, 32)});"
               f"board.surface.dispatchEvent({self.pen('pointerup', 160, 256, 0, button=5)}); strokes()")
        self.assertEqual(self.js(rub), 0)
        self.assertIs(self.js("ink.erasing"), False)

    def test_pencil_double_tap_and_squeeze_follow_the_system_choice(self):
        self.board()
        # Drawing turns on, with the eraser; the next double-tap returns to the pen.
        self.assertEqual(self.js("board.pencilAction('switchEraser'); [ink.active, inkMode()].join()"), "true,erase")
        self.assertEqual(self.js("board.pencilAction('switchEraser'); inkMode()"), "pen")
        self.assertEqual(self.js("setInkMode('select'); board.pencilAction('switchEraser'); inkMode()"), "erase")
        self.assertEqual(self.js("board.pencilAction('switchEraser'); inkMode()"), "select")
        # Previous tool swaps back and forth.
        self.assertEqual(self.js("setInkMode('pen'); board.pencilAction('switchPrevious'); inkMode()"), "select")
        self.assertEqual(self.js("board.pencilAction('switchPrevious'); inkMode()"), "pen")
        # Palettes show the pen bar; "ignore" and unknown actions do nothing.
        self.assertEqual(self.js("setInkMode('erase'); board.pencilAction('showColorPalette'); inkMode()"), "pen")
        self.assertEqual(self.js("board.pencilAction('ignore'); board.pencilAction('runSystemShortcut'); inkMode()"),
                         "pen")
        self.js("setDrawing(false); 1")
        self.assertIs(self.js("board.pencilAction('ignore'); ink.active"), False)

    def test_a_hovering_pen_shows_grips_and_guards_finger_drawing(self):
        self.board(mobile=False)
        self.js(f"board.touchInput = true; board.surface.dispatchEvent({self.pen('pointermove', 150, 100, 0)}); 1")
        self.assertEqual(self.js("[board.touchInput, board.gripHover].join()"), "false,f")
        # Native Pencil hover over the board keeps a resting hand off ink fingers draw.
        self.board()
        self.js("toggleDrawing(); 1")
        # A page without a view has no viewport to hit-test, so the board stands in for it.
        over = ("(() => { const find = document.elementFromPoint; document.elementFromPoint = () => board.surface;"
                " logisticsPenProximity(true, 100, 250, 800, 300); document.elementFromPoint = find; return 1; })()")
        self.js(over)
        self.js("stroke('touch', 3, 80, 280, 220, 290)")
        self.assertEqual(self.js("strokes()"), 0)
        self.js("logisticsPenProximity(false); resetPenContact(); stroke('touch', 4, 80, 280, 220, 290)")
        self.assertEqual(self.js("strokes()"), 1)

    def test_the_board_and_videos_show_a_ring_while_they_load(self):
        self.board()
        self.assertIs(self.js("document.getElementById('boardLoading').hidden"), True)
        self.assertIs(self.js("board.playVideo('f', 'data:video/mp4;base64,AAAA');"
                              "!!document.querySelector('.player .spinner')"), True)


class FocusRingTests(LoadingPlaceholderTests):
    """The board keeps keyboard focus without WebKit's blue ring around the viewport."""

    test_cards_animate_until_their_picture_decodes = None
    test_page_turns_show_the_placeholder_and_still_mode_stops_motion = None

    def focus_outline(self, *, keyboard):
        # A page without a view never has focus, so read the style the :focus rules give.
        return self.js("(() => { for (const sheet of document.styleSheets) for (const rule of sheet.cssRules)"
                       f" if (rule.selectorText === '{'.keyboard-nav ' if keyboard else ''}canvas:focus')"
                       " return rule.style.outline; return null; })()")

    def keyboard_nav(self):
        return self.js("document.documentElement.classList.contains('keyboard-nav')")

    def test_programmatic_focus_shows_no_ring_and_the_keyboard_brings_it_back(self):
        # editor.js focuses the board on load; WebKit drew a blue ring around the viewport.
        self.assertEqual(self.focus_outline(keyboard=False), 'none')
        self.assertIn('solid', self.focus_outline(keyboard=True))
        self.assertIs(self.keyboard_nav(), False)
        self.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Tab', bubbles: true})); 1")
        self.assertIs(self.keyboard_nav(), True)
        self.js("board.surface.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})); 1")
        self.assertIs(self.keyboard_nav(), False)
