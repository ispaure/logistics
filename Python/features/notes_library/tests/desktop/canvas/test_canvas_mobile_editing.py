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
                "document.body.style.width = '400px';"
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

    def test_a_board_tap_or_zoom_restores_the_mobile_view_controls(self):
        self.assertIs(self.js("$('viewbar').hidden"), False)
        self.js("board.viewControls.hide(); tap('touch', 2, 2); 1")
        self.assertIs(self.js("$('viewbar').hidden"), False)
        self.js("board.viewControls.hide(); board.zoom(1.5); 1")
        self.assertIs(self.js("$('viewbar').hidden"), False)

    def test_mobile_board_edit_leaves_the_canvas_notice_empty(self):
        self.js("board.editRows([['t', {...board.model.nodes.get('t'), x: 25}]]); 1")
        self.assertIs(self.js("board.dirty() && $('notice').textContent === ''"), True)
        self.js("board.tell('Document unavailable'); 1")
        self.assertEqual(self.js("$('notice').textContent"), 'Document unavailable')

    def test_mobile_board_width_change_keeps_the_world_center_and_zoom(self):
        self.js("canvas.style.width = '300px'; boardResized(); 1")
        self.assertEqual(json.loads(self.camera()), {'x': -30, 'y': 20, 'z': .5})

    def test_short_board_groups_cards_and_keeps_drawing_and_history_available(self):
        self.js("Object.defineProperty(shortBoardViewport, 'matches', {value: true}); fitMobileCardActions(); 1")
        self.assertEqual(self.js("cardGroups.filter(group => !group.trigger.hidden).length"), 3)
        self.assertIs(self.js("['undo', 'redo', 'inkPen', 'inkErase', 'inkSelect'].every(id => !$(id).hidden)"), True)
        self.js("cardGroups.find(group => group.trigger.title === 'Writing cards').trigger.click(); 1")
        self.assertIs(self.js("!cardmenu.hidden && [...cardmenu.children].some(button => button.textContent === 'Text')"), True)

    def test_wide_landscape_reserves_room_for_drawing_and_history(self):
        self.js("Object.defineProperty(shortBoardViewport, 'matches', {value: false});"
                "Object.defineProperty(landscapeBoardViewport, 'matches', {value: true});"
                "document.body.style.width = '951px'; board.setControlInsets(0, 86, 0); fitTools(); 1")
        self.assertIs(self.js("cardGroups.some(group => !group.trigger.hidden) && "
                              "$('add').offsetTop === $('mobileEditingTools').offsetTop"), True)

    def test_split_insets_fit_the_tools_before_the_canvas_can_reflow(self):
        result = self.js("""(() => {
            Object.defineProperty(shortBoardViewport, 'matches', {value: false});
            Object.defineProperty(landscapeBoardViewport, 'matches', {value: true});
            document.body.style.width = '951px';
            $('save').hidden = true;
            ink.presets = [{id:'one',brush:[17,0,2]}, {id:'two',brush:[15,0,2]}];
            renderInkTools();
            board.setControlInsets(0, 84, 0);
            const top = $('stage').getBoundingClientRect().top;
            return [320, 0, 320, 0].every(left => {
                board.setControlInsets(0, 84, 0, false, left);
                return $('stage').getBoundingClientRect().top === top;
            });
        })()""")
        self.assertIs(result, True)

    def test_button_dialogs_stay_between_system_rails(self):
        from PySide6.QtWebEngineWidgets import QWebEngineView

        view = QWebEngineView()
        self.addCleanup(view.close)
        view.setPage(self.page)
        view.resize(466, 678)
        view.show()
        self.wait_until(lambda: self.js("innerWidth") == 466, message="Canvas uses the phone-width viewport")
        self.js("board.setControlInsets(72, 86, 0); menu('Choose a vault file'); 1")
        self.assertIs(self.js("""(() => {
            const rect = $('panel').getBoundingClientRect();
            return rect.left >= 72 && rect.right <= innerWidth - 86;
        })()"""), True)

    def test_jump_picker_done_dismisses_the_input_and_keeps_results_available(self):
        self.js("jump(); 1")
        self.assertEqual(self.js("document.activeElement.enterKeyHint"), 'done')
        self.js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true})); 1")
        self.assertIs(self.js("$('panel').open && document.activeElement.tagName !== 'INPUT'"), True)

    def test_group_background_picker_keeps_draft_and_does_not_create_a_card(self):
        result = self.js("""(() => {
            board.mobile = false;
            const id = board.addNode('group', {label: 'Room'});
            const count = board.model.rows.nodes.length;
            cardSettings(board.model.nodes.get(id));
            const name = board.draft.inputs.find(([key]) => key === 'label')[1];
            name.value = 'Kitchen'; name.oninput();
            $('fields').querySelector('.attachment-buttons button').click();
            const request = board.requests.at(-1);
            board.files(request.serial, [{name:'Designs', path:'Designs', directory:true}]);
            $('filesList').querySelector('button').click();
            const child = board.requests.at(-1);
            board.files(request.serial, [{name:'stale.png', path:'stale.png'}]);
            board.files(child.serial, [{name:'Room.png', path:'Designs/Room.png'}]);
            $('filesList').querySelector('button').click();
            if (board.applyDraft() || board.model.nodes.get(id).background)
                return false;
            $('buttons').lastElementChild.click();
            board.applyDraft();
            const group = board.model.nodes.get(id);
            return request.imagesOnly && child.path === 'Designs' && group.label === 'Kitchen' &&
                group.background === 'Designs/Room.png' && board.model.rows.nodes.length === count;
        })()""")
        self.assertIs(result, True)

    def test_mobile_vault_picker_applies_only_the_native_confirmed_file(self):
        result = self.js("""(() => {
            const id = board.addNode('group', {label: 'Room', background: 'Old/Sky.png'});
            cardSettings(board.model.nodes.get(id));
            $('fields').querySelector('.attachment-buttons button').click();
            const request = board.requests.at(-1);
            if (board.applyDraft()) return false;
            board.vaultFilePicked(request.serial + 1, 'Stale.png');
            board.vaultFilePicked(request.serial, 'New/Sky.png');
            board.applyDraft();
            return request.op === 'pickVaultFile' && request.imagesOnly && request.initial === 'Old/Sky.png' &&
                board.model.nodes.get(id).background === 'New/Sky.png';
        })()""")
        self.assertIs(result, True)

    def test_mobile_background_import_requests_the_native_image_picker(self):
        result = self.js("""(() => {
            const id = board.addNode('group', {label: 'Room'});
            cardSettings(board.model.nodes.get(id));
            const importButton = $('fields').querySelectorAll('.attachment-buttons button')[1];
            importButton.click();
            const request = board.requests.at(-1);
            board.pickedAttachment(request.serial, '', false, '');
            importButton.click();
            const retry = board.requests.at(-1);
            board.pickedAttachment(retry.serial, 'assets/sky.png', true, '');
            board.applyDraft();
            const group = board.model.nodes.get(id);
            return request.op === 'pickAttachment' && request.target === 'background' &&
                retry.serial !== request.serial && group.background === 'assets/sky.png' &&
                group.backgroundSource === 'board';
        })()""")
        self.assertIs(result, True)

    def test_kanban_edits_in_its_original_card_bounds(self):
        result = self.js("""(() => {
            openKanban(board.model.nodes.get('p'), {lanes: ['One','Two','Three'].map(title => ({title, cards: []})), writable: true});
            const {box, panel} = inPlace, lanes = box.querySelector('.klanes');
            return !panel && box.style.width === '240px' && box.style.height === '320px' &&
                lanes.children.length === 3 && lanes.scrollWidth > lanes.clientWidth;
        })()""")
        self.assertIs(result, True)

    def test_jump_search_field_fits_above_a_landscape_keyboard(self):
        # The viewless page has no viewport width, so give the dialog the width a
        # landscape phone gives it (min(430px, 100vw - 20px)) instead of wrapping its title.
        self.js("jump(); dialog.style.width = dialog.style.maxWidth = '430px'; fakeViewport.height = 140; placeDialog(); 1")
        self.assertIs(self.js("""(() => {
            const input = document.activeElement.getBoundingClientRect();
            const fields = $('fields').getBoundingClientRect();
            return input.top >= fields.top && input.bottom <= fields.bottom;
        })()"""), True)
