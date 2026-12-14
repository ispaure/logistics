"""Apple Pencil double-tap and squeeze on the mobile notebook page."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from PySide6.QtWebEngineCore import QWebEnginePage

from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt

TEST_STAGE = TestStage.REGRESSION


class NotebookPencilActionTests(QtTestCase):
    def setUp(self):
        from features.notebooks.ink.web_canvas import editor_html
        from features.notebooks.ink.commands import Editor
        from features.notebooks.documents.notebook import Notebook

        self.app = qt.QApplication.instance() or qt.QApplication([])
        # A page without a view: nothing is shown on screen.
        self.page = QWebEnginePage()
        self.addCleanup(self.page.deleteLater)
        loaded = []
        self.page.loadFinished.connect(loaded.append)
        self.page.setHtml(editor_html(Editor(Notebook.new("Fixture")).state(), "logistics-notebook://fixture/",
                                      paper_preview=False, mobile=True))
        self.wait_until(lambda: bool(loaded), timeout=15, message="Notebook page loads")
        self.wait_until(lambda: self.js("typeof window.notebookPencilAction") == "function", timeout=5)

    def js(self, expression):
        result = []
        self.page.runJavaScript(expression, 0, result.append)
        self.wait_until(lambda: bool(result), timeout=5, message="Notebook JS completes")
        return result[0]

    def act(self, action):
        return self.js(f"notebookPencilAction({action!r}); mode")

    def test_switch_eraser_returns_to_the_tool_before_it(self):
        self.assertEqual(self.js("mode"), "ink")
        self.assertEqual(self.act("switchEraser"), "erase")
        self.assertEqual(self.js("document.getElementById('erase').getAttribute('aria-pressed')"), "true")
        self.assertEqual(self.act("switchEraser"), "ink")
        # From the lasso, the eraser hands back to the lasso.
        self.js("document.getElementById('select').click(); 1")
        self.assertEqual(self.js("mode"), "select")
        self.assertEqual(self.act("switchEraser"), "erase")
        self.assertEqual(self.act("switchEraser"), "select")

    def test_switch_previous_swaps_and_palettes_open_writing_tools(self):
        self.assertEqual(self.act("switchPrevious"), "erase")
        self.assertEqual(self.act("switchPrevious"), "ink")
        self.assertEqual(self.js("notebookPencilAction('showColorPalette');"
                                 "[mode, document.getElementById('sheetTitle').textContent].join('|')"),
                         "ink|Writing tools")

    def test_nothing_changes_mid_stroke_on_read_only_pages_or_for_ignore(self):
        self.assertEqual(self.act("ignore"), "ink")
        self.assertEqual(self.act("runSystemShortcut"), "ink")
        self.assertEqual(self.js("active = 1; notebookPencilAction('switchEraser'); active = null; mode"), "ink")
        self.assertEqual(self.js("state.read_only = true; notebookPencilAction('switchEraser'); mode"), "ink")
