"""IDE-only modifier navigation feedback and stale worker results."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
from unittest.mock import patch

from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.ide.projects.registrations import Project
from features.ide.desktop.workspace import ProjectWorkspace


class IDELinkTests(QtTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def test_reachable_link_preserves_buffer_and_rejects_stale_hover(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            path = root / 'main.py'
            path.write_text('value = 1\nprint(value)\n')
            view = ProjectWorkspace(Project('links', str(root), autosave='off'))
            view.resize(900, 600)
            view.show()
            view.open_path(path)
            self.wait(view)
            doc = view.current
            self.app.processEvents()
            cursor = doc.textCursor()
            cursor.setPosition(18)
            point = doc.cursorRect(cursor).center()
            requests = []
            with patch.object(view, 'run', side_effect=lambda callback, done, failed=None: requests.append((callback, done))):
                doc.update_link(point, True)
                self.assertEqual(doc.viewport().cursor().shape(), qt.Qt.CursorShape.PointingHandCursor)
                callback, done = requests.pop()
                done(callback())
                self.assertEqual(doc.link_selection.cursor.selectedText(), 'value')
                self.assertTrue(doc.link_selection.format.fontUnderline())
                self.assertFalse(doc.document().isModified())
                self.assertEqual(doc.textCursor().position(), 0)
                doc.highlight_cursor()
                self.assertTrue(any(s.cursor.selectedText() == "value" and s.format.fontUnderline()
                                    for s in doc.extraSelections()))
                doc.update_link(point, False)
                self.assertIsNone(doc.link_selection)
                self.assertEqual(doc.viewport().cursor().shape(), qt.Qt.CursorShape.IBeamCursor)
                doc.update_link(point, True)
                callback, done = requests.pop()
                doc.update_link(point, False)
                done(callback())
                self.assertIsNone(doc.link_selection)
                doc.update_link(point, True)
                callback, done = requests.pop()
                done([])
                self.assertIsNone(doc.link_selection)
                doc.update_link(point, False)
                doc.update_link(point, True)
                callback, done = requests.pop()
                doc.insertPlainText('# edit\n')
                done(callback())
                self.assertIsNone(doc.link_selection)
            doc.reload()
            self.assertTrue(view.prepare_close())
            view.close()

    def wait(self, view):
        self.wait_until(lambda: not view.worker and not view.queue,
                        message='Workspace worker did not finish')
