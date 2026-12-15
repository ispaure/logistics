"""One presented feature, atomic engine toggles and deduplicated metadata actions."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from commonUtils.tests.qt_test_case import QtTestCase
from unittest.mock import Mock, patch
from tests.mobile_runtime.books_fixture import make_book
from commonUtils.ui import pyside as qt
from commonUtils.ui.features import ActionContext
from feature_registry.application import registry
from features import images, reading
from features.reading.epub.file_type import EPUBFile
from features.reading.comics.archive.cbz import CBZFile


class ReadingFeatureTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])

    def test_books_comics_and_pdfs_are_one_feature_with_calibre_as_its_sub_feature(self):
        with patch.object(registry, 'load_features', return_value=[reading, images]):
            states = {state.name: state for state in registry.get_feature_states()}
            self.assertEqual(set(states), {'reading', 'images'})
            self.assertEqual(states['reading'].label, 'Reading')
            self.assertEqual(states['reading'].members, ('reading',))
            self.assertEqual(states['reading'].dependencies, ('images',))
            definition = registry.get_feature_definition('reading')
            self.assertEqual([launcher.editor_id for launcher in definition.document_launchers], ['epub', 'comic', 'pdf'])
            self.assertEqual(registry.get_pages(), [])
        states = {state.name: state for state in registry.get_feature_states()}
        self.assertEqual([part.name for part in states['reading'].sub_features], ['reading.calibre'])

    def test_mixed_selection_has_one_metadata_action_and_routes_to_both_editors(self):
        from commonUtils.ui.file_browser.extensions import InstalledFeature
        from features.reading.desktop.books_controller import BooksController
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            epub = EPUBFile(make_book(root / 'book.epub'))
            cbz = CBZFile(root / 'comic.cbz')
            browser = qt.QWidget()
            browser.install_extension = Mock()
            self.addCleanup(browser.deleteLater)
            book_controller = BooksController(browser)
            controller = SimpleNamespace(_open_editor=Mock(), _notify_idle=Mock(), _books_controller=book_controller)
            binding = InstalledFeature(reading.register(), browser, host=browser, controller=controller)
            context = SimpleNamespace(selection=(epub, cbz))
            actions = {action.key: action for item in context.selection
                       for action in binding._actions_for(item, context)}
            metadata = [action for action in actions.values() if action.title == 'Edit Metadata…']
            self.assertEqual(len(metadata), 1)
            from features.reading.library.metadata_editor.desktop.actions import edit_metadata
            with patch.object(book_controller, 'open') as open_epub:
                edit_metadata(ActionContext(browser, browser, controller, (epub, cbz)))
            open_epub.assert_called_once_with(epub.path, edit=True)
            controller._open_editor.assert_called_once_with((cbz.path,))
