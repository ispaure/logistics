"""Check file selection, private reader handoff and cleanup for editor-launched pickers."""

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
from unittest.mock import patch
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.selection import ResourceChoice


class EditorResourcePickerTests(QtTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def test_encrypted_destination_names_put_folder_first_and_disambiguate_packages(self):
        from types import SimpleNamespace
        from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
        copies = [SimpleNamespace(remote=name, package=Path(package)) for name, package in
                  [('Personal', 'keys.zip'), ('Shared', 'one.zip'), ('Shared', 'two.zip')]]
        with patch('features.rclone.localcrypt.mapping.connections', return_value=copies), \
             patch('features.rclone.localcrypt.storage_locations.install_local_storage_policy'), \
             patch('feature_registry.application.registry.is_feature_enabled', return_value=True), \
             patch('ui_toolkit.qt.documents.opening.editors.choose_resource') as choose:
            choose_editor_resource(None, 'save')
        names = [name for name, _ in choose.call_args.args[0]]
        self.assertEqual(names[-3:], ['Personal - Encrypted Copy',
                                     'Shared · one.zip - Encrypted Copy',
                                     'Shared · two.zip - Encrypted Copy'])

    def test_choose_folder_storages_follow_show_legacy(self):
        from types import SimpleNamespace
        from ui_toolkit.qt.workspace_visibility import workspace_visibility
        from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
        copies = [SimpleNamespace(remote=name, package=Path(package)) for name, package in
                  [('Personal', 'keys.zip'), ('Legacy-Archive', 'keys.zip'), ('Shared', 'Legacy keys.zip')]]
        visibility = workspace_visibility()
        visibility.set_show_legacy(False)
        self.addCleanup(visibility.set_show_legacy, False)

        def storages():
            with patch('features.rclone.localcrypt.mapping.connections', return_value=copies), \
                 patch('features.rclone.localcrypt.storage_locations.install_local_storage_policy'), \
                 patch('feature_registry.application.registry.is_feature_enabled', return_value=True), \
                 patch('ui_toolkit.qt.documents.opening.editors.choose_resource') as choose:
                choose_editor_resource(None, 'folder')
            return [name for name, _ in choose.call_args.args[0] if name.endswith('Encrypted Copy')]

        self.assertEqual(storages(), ['Personal - Encrypted Copy'])
        visibility.set_show_legacy(True)
        self.assertEqual(storages(), ['Personal - Encrypted Copy', 'Legacy-Archive - Encrypted Copy',
                                      'Shared - Encrypted Copy'])

    def test_private_markdown_loads_images_without_disk_cache(self):
        from ui_toolkit.qt.documents.opening.editors import prepare_editor, make_private_editor
        with self.temporary_directory() as directory:
            root = Path(directory).resolve()
            (root / 'note.md').write_text('# Private\n![image](image.png)')
            (root / 'image.png').write_bytes(b'image fixture')
            provider = LocalFiles(root)
            provider.private = True
            choice = ResourceChoice(provider, 'note.md')
            session = prepare_editor(choice, markdown=True)
            self.assertEqual(session.resources[root / 'image.png'], b'image fixture')
            window = make_private_editor(choice, session, markdown=True)
            self.assertTrue(window.viewer.storage.private)
            self.assertEqual(window.windowTitle(), '🕵️ Private - note.md — Markdown')
            self.assertTrue(window.viewer.open_action.isEnabled())
            window.close()

    def test_reader_launchers_use_shared_picker_with_format_filters(self):
        from features.reading.declaration import launch
        from features.reading.declaration import launch as launch_comic
        with patch('ui_toolkit.qt.documents.opening.readers.choose_editor_resource', return_value=None) as picker:
            self.assertIsNone(launch(None))
            self.assertEqual(picker.call_args.kwargs['extensions'], ('.epub',))
            self.assertIsNone(launch_comic(None))
            self.assertEqual(picker.call_args.kwargs['extensions'], ('.cbz',))

    def test_reader_picker_local_handoff_closes_choice_before_opening(self):
        from ui_toolkit.qt.documents.opening.readers import choose_reader_document
        with self.temporary_directory() as directory:
            root = Path(directory).resolve()
            released = []
            choice = ResourceChoice(LocalFiles(root), 'book.epub', lambda: released.append(True))
            def opened(path):
                self.assertEqual(released, [True])
                self.assertEqual(path, root / 'book.epub')
                return 'opened'
            with patch('ui_toolkit.qt.documents.opening.readers.choose_editor_resource', return_value=choice):
                self.assertEqual(choose_reader_document(None, 'epub', open_local=opened), 'opened')

    def test_cancelled_private_reader_open_releases_choice_without_presenting(self):
        from threading import Event
        from commonUtils.ui.resources.picker import ResourceTaskDialog
        from ui_toolkit.qt.documents.opening.readers import open_reader_choice
        release_worker = Event()
        def dialog(parent, title):
            value = ResourceTaskDialog(parent, title)
            qt.QTimer.singleShot(0, value.operation.request_cancel)
            qt.QTimer.singleShot(20, release_worker.set)
            return value
        def read(*args, **kwargs):
            release_worker.wait(2)
            return object()
        with self.temporary_directory() as directory:
            released = []
            provider = LocalFiles(Path(directory))
            provider.private = True
            choice = ResourceChoice(provider, 'book.epub', lambda: released.append(True))
            with patch('ui_toolkit.qt.documents.opening.readers.ResourceTaskDialog', side_effect=dialog), \
                 patch('features.reading.epub.package.EPUBBook', side_effect=read), \
                 patch('ui_toolkit.qt.documents.opening.readers.retain') as present:
                self.assertIsNone(open_reader_choice(choice, None, 'epub'))
            self.assertEqual(released, [True])
            present.assert_not_called()

    def test_failed_private_reader_open_releases_choice(self):
        from ui_toolkit.qt.documents.opening.readers import open_reader_choice
        with self.temporary_directory() as directory:
            released = []
            provider = LocalFiles(Path(directory))
            provider.private = True
            choice = ResourceChoice(provider, 'missing.epub', lambda: released.append(True))
            with patch.object(qt.QMessageBox, 'warning') as warning:
                self.assertIsNone(open_reader_choice(choice, None, 'epub'))
            warning.assert_called_once()
            self.assertEqual(released, [True])
