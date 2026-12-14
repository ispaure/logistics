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
from features import books, comics, images
from features.books.epub.file_type import EPUBFile
from features.comics.archive.cbz import CBZFile


class ReadingFeatureTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])

    def test_real_feature_is_one_settings_entry_and_keeps_legacy_definitions(self):
        with patch.object(registry, 'load_features', return_value=[books, comics, images]):
            states = {state.name: state for state in registry.get_feature_states()}
            self.assertNotIn('comics', states)
            self.assertEqual(states['books'].label, 'Books & Comics')
            self.assertEqual(states['books'].members, ('books', 'comics'))
            self.assertEqual(registry.get_feature_definition('comics').id, 'comics')
            self.assertEqual(registry.get_feature_definition('books').id, 'books')
            self.assertEqual(registry.get_pages(), [])

    def test_mixed_selection_has_one_metadata_key_and_routes_to_both_editors(self):
        from commonUtils.ui.file_browser.extensions import InstalledFeature
        from features.books.desktop.controller import BooksController
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            epub = EPUBFile(make_book(root / 'book.epub'))
            cbz = CBZFile(root / 'comic.cbz')
            browser = qt.QWidget()
            browser.install_extension = Mock()
            self.addCleanup(browser.deleteLater)
            book_controller = BooksController(browser)
            comic_controller = SimpleNamespace(_open_editor=Mock(), _notify_idle=Mock())
            bindings = [InstalledFeature(books.register(), browser, host=browser, controller=book_controller),
                        InstalledFeature(comics.register(), browser, host=browser, controller=comic_controller)]
            context = SimpleNamespace(selection=(epub, cbz))
            actions = {action.key: action for binding in bindings for item in context.selection
                       for action in binding._actions_for(item, context)}
            metadata = [action for action in actions.values() if action.title == 'Edit Metadata…']
            self.assertEqual(len(metadata), 1)
            from features.books.metadata.desktop.actions import edit_metadata
            with patch.object(book_controller, 'open') as open_epub, \
                 patch('feature_registry.application.registry.get_feature_definition', return_value=SimpleNamespace(
                     install_browser=lambda *a, **k: SimpleNamespace(controller=comic_controller))):
                edit_metadata(ActionContext(browser, browser, book_controller, (epub, cbz)))
            open_epub.assert_called_once_with(epub.path, edit=True)
            comic_controller._open_editor.assert_called_once_with((cbz.path,))
