"""Canvas and board cards show a loading placeholder until their picture arrives."""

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
