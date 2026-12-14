"""The Notes Library's navigation and document rows look the same for every document type."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from unittest.mock import patch

from shiboken6 import isValid

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.desktop.library_workspace import TabbedNotesLibrary

TEST_STAGE = TestStage.REGRESSION


class NotesLibraryRowTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.enterContext(patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Discard))

    def opened(self, root):
        (root / '.obsidian').mkdir()
        (root / 'Note.md').write_text('# Note\n')
        (root / 'Plain.txt').write_text('text\n')
        owner = TabbedNotesLibrary(lambda: LocalFiles(root), 'Rows')
        owner.show()
        self.addCleanup(lambda: owner.close() if isValid(owner) else None)
        self.wait_until(lambda: not owner.progress.busy)
        return owner

    def pane(self, owner, path):
        child = owner.open_note(path, new_tab=True)
        self.wait_until(lambda: not child.progress.busy and child.index >= 0)
        return child

    def menu(self, child):
        child.document_menu.aboutToShow.emit()
        return [action.text() for action in child.document_menu.actions() if not action.isSeparator()]

    def test_breadcrumb_has_no_fill_and_more_has_no_arrow(self):
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            child = self.pane(owner, 'Plain.txt')
            viewport = child.breadcrumb_viewport
            self.assertFalse(viewport.viewport().autoFillBackground())
            self.assertFalse(child.breadcrumbs.autoFillBackground())
            self.assertIn('menu-indicator', child.document_actions.styleSheet())
            # The Files pane's commands are plain icons, like Back and Forward.
            for button in (owner.new_note_button, owner.new_folder_button, owner.collapse_button, owner.neural_view_button):
                self.assertTrue(button.autoRaise(), button.accessibleName())
            # The text page's row holds only its own controls; the breadcrumb names the file.
            self.assertFalse(child.text_document.title.isVisibleTo(child.text_document))
            self.assertIn('Rename…', self.menu(child))

    def test_markdown_editing_keeps_one_more_button_holding_the_properties(self):
        with self.temporary_directory() as directory:
            child = self.pane(self.opened(Path(directory)), 'Note.md')
            child.viewer.edit_button.setChecked(True)
            self.wait_until(lambda: child.viewer.editor_toolbar.isVisibleTo(child.viewer))
            self.assertFalse(child.viewer.properties_button.isVisibleTo(child.viewer))
            self.assertTrue(child.document_actions.isVisibleTo(child))
            entries = self.menu(child)
            self.assertIn('Edit YAML…', entries)
            self.assertLess(entries.index('Edit YAML…'), entries.index('Rename…'))
            child.viewer.edit_button.setChecked(False)
            self.assertNotIn('Edit YAML…', self.menu(child))

    def test_document_row_keeps_tools_at_their_own_width(self):
        with self.temporary_directory() as directory:
            child = self.pane(self.opened(Path(directory)), 'Note.md')
            tools = child.document_tools
            # A trailing stretch takes the spare width, so tools start at the left at their own size.
            self.assertIsNotNone(tools.itemAt(tools.count() - 1).spacerItem())
            widget = qt.QPushButton('Tool')
            tools.insertWidget(0, widget)
            child.tools_bar.resize(900, 32)
            child.tools_bar.show()
            tools.activate()
            self.assertLess(widget.width(), 300)
