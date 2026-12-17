"""Editors in their own window save with an icon at the right end of the top row."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import unittest
from pathlib import Path

from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt


class StandaloneSaveTests(QtTestCase):
    def last_widget(self, layout):
        return layout.itemAt(layout.count() - 1).widget()

    def test_markdown_window_ends_its_toolbar_with_save(self):
        from commonUtils.ui.markdown.window import MarkdownWindow
        with self.temporary_directory() as directory:
            path = Path(directory) / 'note.md'
            path.write_text('# Note\n')
            window = MarkdownWindow(path, allow_edit=True)
            self.assertIs(self.last_widget(window.viewer.toolbar), window.save_button)
            self.assertIs(window.save_button.defaultAction(), window.viewer.save_action)
            reader = MarkdownWindow(path)
            self.assertFalse(hasattr(reader, 'save_button'), 'A read-only window has nothing to save')
            window.close()
            reader.close()

    def test_text_editor_puts_save_at_the_top_right(self):
        from features.text_editor.desktop.window import EditorWindow
        with self.temporary_directory() as directory:
            root = Path(directory)
            window = EditorWindow(history_path=root / 'recent.json', preferences_path=root / 'preferences.ini')
            top = window.save_button.parentWidget().layout()
            self.assertIs(window.centralWidget().layout().itemAt(0).widget(), window.save_button.parentWidget())
            self.assertIs(self.last_widget(top), window.save_button)
            self.assertIs(window.save_button.defaultAction(), window.actions['save'])

    def test_notebook_save_icon_shows_only_in_its_own_window(self):
        from features.notebooks.desktop.workspace import NotebookWorkspace
        page = Path('Python/features/notebooks/ink/assets/desktop.html').read_text()
        self.assertIn('id="saveDocument"', page)
        with self.temporary_directory() as directory:
            window = qt.QMainWindow()
            alone = NotebookWorkspace(window, root=directory, library=False)
            embedded = NotebookWorkspace(qt.QWidget(), root=directory, library=False)
            # state() reports standalone from the window the workspace sits in.
            self.assertIs(alone.document_window, window)
            self.assertIsNone(embedded.document_window)
            source = Path('Python/features/notebooks/desktop/workspace.py').read_text()
            self.assertIn("value['standalone'] = self.document_window is not None", source)



class CodeZoomTests(QtTestCase):
    def test_code_views_zoom_and_reset_together(self):
        from unittest.mock import patch
        from ui_toolkit.qt.code_editors import code_font

        class Font:
            size = 11
            def set_size(self, size):
                self.size = size
        font = Font()
        with patch.object(code_font, 'code_font', return_value=font):
            code_font.zoom_code_font(1)
            self.assertEqual(font.size, 12)
            code_font.zoom_code_font(-2)
            self.assertEqual(font.size, 10)
            code_font.zoom_code_font(0)
            self.assertEqual(font.size, code_font.DEFAULT_CODE_SIZE)

    def test_ide_view_menu_has_zoom_keys(self):
        from pathlib import Path
        source = Path('Python/features/ide/desktop/menus.py').read_text()
        for line in ("'Zoom In', lambda: zoom_code_font(1), key.ZoomIn", "'Reset Zoom', lambda: zoom_code_font(0), 'Ctrl+0'"):
            self.assertIn(line, source)


if __name__ == '__main__':
    unittest.main()
