"""Ciphertext mirror, streaming readers/editors, private UI and credential lifetime."""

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
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
from commonUtils.filesystem.native_paths import native_path
from commonUtils.ui import pyside as qt
from features.rclone.localcrypt import backend as local_crypt
from features.rclone.localcrypt import mapping as copy_mapping
from features.reading.comics.metadata.comic_document import ComicDocument
from tests.support.local_crypt_fixture import crypt_fixture


from features.rclone.tests.desktop.localcrypt.localcrypt_cases import LocalCryptCase


class LocalCryptBrowserTests(LocalCryptCase):
    def test_native_drop_copies_nested_files_into_unlocked_storage(self):
        from commonUtils.ui.tasks.process_progress import _windows
        from features.rclone.localcrypt.desktop.views import CryptBrowserView

        with self.temporary_directory() as directory, crypt_fixture(directory, self.binary, pull=False) as f, \
             patch('features.rclone.localcrypt.desktop.views.executable.get_rclone_path', return_value=self.binary):
            source = f.root / 'Incoming'
            (source / 'sub').mkdir(parents=True)
            original = source / 'sub' / 'data.txt'
            original.write_bytes(b'generated private drop')
            host = CryptBrowserView(f.item)
            host.show()
            try:
                self.wait(lambda: not host.file_browser.busy)
                viewport = host.file_browser.views.navigation_views[0].viewport()
                point = viewport.rect().bottomRight() - qt.QPoint(2, 2)
                mime = qt.QMimeData()
                mime.setUrls([qt.QUrl.fromLocalFile(str(source))])
                copy = qt.Qt.DropAction.CopyAction
                left = qt.Qt.MouseButton.LeftButton
                flags = qt.Qt.KeyboardModifier.NoModifier
                before = set(_windows)
                enter = qt.QDragEnterEvent(point, copy, mime, left, flags)
                qt.QApplication.sendEvent(viewport, enter)
                self.assertTrue(enter.isAccepted())
                drop = qt.QDropEvent(qt.QPointF(point), copy, mime, left, flags)
                qt.QApplication.sendEvent(viewport, drop)
                self.assertTrue(drop.isAccepted())
                self.wait(lambda: bool(set(_windows) - before))
                transfer, = set(_windows) - before
                try:
                    self.wait(lambda: transfer.result is not None)
                    self.assertEqual(transfer.result.state, 'succeeded', transfer.details.text())
                    self.assertEqual(original.read_bytes(), b'generated private drop')
                    with host.provider.open('Incoming/sub/data.txt') as source_stream:
                        self.assertEqual(source_stream.read(), original.read_bytes())
                    self.assertNotIn(original.read_bytes(), host.provider.encrypted_path('Incoming/sub/data.txt').read_bytes())
                finally:
                    transfer.close()
            finally:
                self.wait(host.prepare_close)
                host.close()

    def test_browser_move_verifies_localcrypt_and_preserves_source_on_locked_destination(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from desktop.browser.moves import MoveSource, move_selection
        from features.rclone.credentials import application_session as session

        with self.temporary_directory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            source = f.root / 'ordinary.txt'
            source.write_bytes(b'Generated LocalCrypt move fixture')
            state = f.root / 'state'
            state.mkdir()
            with patch('desktop.documents.catalog.cache_directory', return_value=state):
                result = move_selection((MoveSource.local(source),), f.provider, '', state,
                                        cancelled=lambda: False, report=lambda *args: None)
                self.assertEqual(len(result.completed), 1, result.issues)
                self.assertFalse(source.exists())
                self.assertIn('original storage', '\n'.join(result.issues))
                with f.provider.open(source.name) as stream:
                    self.assertEqual(stream.read(), b'Generated LocalCrypt move fixture')
                self.assertNotIn(b'Generated LocalCrypt move fixture',
                                 f.provider.encrypted_path(source.name).read_bytes())

                target = f.root / 'Exported fixture'
                target.mkdir()
                item = MoveSource(f.provider, source.name, f.provider.entry(source.name)['revision'])
                result = move_selection((item,), LocalFiles(target), '', state,
                                        cancelled=lambda: False, report=lambda *args: None)
                self.assertEqual(len(result.completed), 1, result.issues)
                self.assertEqual((target / source.name).read_bytes(), b'Generated LocalCrypt move fixture')
                self.assertFalse(f.provider.encrypted_path(source.name).exists())

                source.write_bytes(b'Keep this on a rejected or cancelled move')
                for cancelled in (True, False):
                    if not cancelled:
                        session.forget(f.context)
                    result = move_selection((MoveSource.local(source),), f.provider, '', state,
                                            cancelled=lambda: cancelled, report=lambda *args: None)
                    self.assertEqual(result.completed, ())
                    self.assertEqual(result.cancelled, cancelled)
                    self.assertEqual(source.read_bytes(), b'Keep this on a rejected or cancelled move')
                self.assertIn('locked', '\n'.join(result.issues).lower())

    def test_regular_browser_routes_navigation_and_reuses_private_tab(self):
        from desktop.browser.file_browser import FileBrowserPage, _browser_view, _new_browser_tab, _crypt_location
        from features.rclone.localcrypt.desktop.views import CryptBrowserView
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f, \
             patch('feature_registry.application.registry.get_browser_extensions', return_value=[]), \
             patch('features.rclone.localcrypt.desktop.views.executable.get_rclone_path', return_value=self.binary):
            page = FileBrowserPage(root_path=f.root)
            original = page.workspace.active_view
            browser = original.file_browser
            try:
                browser.navigate(f.item.data)
                self.wait(lambda: isinstance(page.workspace.active_view, CryptBrowserView))
                private = page.workspace.active_view
                self.wait(lambda: not private.file_browser.operation.busy)
                self.assertTrue(private.view_title.startswith('🕵️ Private - '))
                self.assertEqual(private.file_browser.tree.topLevelItemCount(), 5)
                self.assertIn('note.md', [private.file_browser.tree.topLevelItem(i).text(0) for i in range(5)])
                self.assertEqual(browser.navigation.directory, f.root)
                with patch('desktop.browser.file_browser.time.monotonic', return_value=123), \
                     patch('desktop.browser.file_browser._crypt_location', return_value=(f.item, True)) as resolve, \
                     patch.object(copy_mapping, 'storage_root', return_value=f.item.root) as root_lookup:
                    for _ in range(1000):
                        self.assertTrue(original._directory_boundary(f.item.data))
                    resolve.assert_called_once()
                    root_lookup.assert_called_once()
                # Ciphertext I/O paths may carry Windows' extended prefix.
                # Both spellings must route privately before any OS activation.
                for raw in (f.item.data, native_path(f.item.data), f.provider.encrypted_path('note.md')):
                    self.assertEqual(_crypt_location(raw), (f.item, True))
                index = browser.model.index(str(f.item.data))
                self.assertTrue(index.isValid())
                self.assertEqual(browser.model.rowCount(index), 0)
                self.assertFalse(browser.model.canFetchMore(index))
                browser.set_directory(f.item.data)
                self.wait(lambda: not original._crypt_route_pending)
                self.assertEqual(len(page.workspace.docks), 2)
                # Breadcrumb, tree expansion, columns and direct view roots all route.
                for invoke in (lambda: browser.navigation.requested.emit(f.item.data),
                               lambda: browser.views.set_root(f.item.data),
                               lambda: browser.views._expanded(browser.sort_model.mapFromSource(index)),
                               lambda: browser._activate_path(f.provider.encrypted_path('note.md'))):
                    invoke()
                    self.wait(lambda: not original._crypt_route_pending)
                    self.assertEqual(browser.navigation.directory, f.root)
                    self.assertEqual(len(page.workspace.docks), 2)
                browser.views.set_mode(2)
                browser.views.select_source(index)
                self.wait(lambda: not browser.views._column_selection_pending and not original._crypt_route_pending)
                self.assertEqual(browser.navigation.directory, f.root)
                self.assertEqual(len(page.workspace.docks), 2)
                alias = f.root / 'alias'
                alias.symlink_to(f.item.data, target_is_directory=True)
                aliased = _browser_view(alias)
                try:
                    self.assertIsInstance(aliased, CryptBrowserView)
                    self.wait(lambda: not aliased.file_browser.operation.busy)
                    self.assertEqual(aliased.file_browser.navigation.directory, f.item.data)
                finally:
                    self.wait(aliased.prepare_close)
                    aliased.close()
                # A private new tab keeps a logical path, never a ciphertext path.
                f.provider.mkdir('Readable folder')
                private.file_browser.navigate(f.item.data / 'Readable folder')
                self.wait(lambda: not private.file_browser.operation.busy)
                page.workspace._activate(next(dock for dock in page.workspace.docks if dock.widget() is private))
                cloned = _new_browser_tab(page.workspace)
                self.wait(lambda: not cloned.file_browser.operation.busy)
                self.assertEqual(cloned.file_browser.navigation.directory, f.item.data / 'Readable folder')
                unmapped = f.item.root / 'unmapped'
                unmapped.mkdir()
                with patch.object(qt.QMessageBox, 'warning') as warning:
                    browser.navigate(unmapped)
                    self.wait(lambda: not original._crypt_route_pending)
                    warning.assert_called_once()
            finally:
                self.wait(page.prepare_close)
                page.close()

    def test_session_only_private_tab_drags_to_and_from_regular_tabs_and_ignores_its_own_folder(self):
        from desktop.browser.drop_targets import BrowserDropTargets, MIME, SESSION
        from desktop.browser.moves import MoveSource, PrivateMoveMime
        from desktop.browser.file_browser import FileBrowserPage, _PrivateBrowserLocation
        from features.rclone.localcrypt.desktop.views import CryptBrowserView
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f, \
             patch('feature_registry.application.registry.get_browser_extensions', return_value=[]), \
             patch('features.rclone.localcrypt.desktop.views.executable.get_rclone_path', return_value=self.binary):
            self.assertEqual(f.item.context.suffix, '.session')
            plain = f.root / 'Regular tab'
            plain.mkdir()
            outgoing = plain / 'outgoing.txt'
            outgoing.write_bytes(b'regular tab to private tab')
            page = FileBrowserPage(root_path=plain)
            page.resize(900, 600)
            page.show()
            regular = page.workspace.active_view
            private = page.workspace.add_view(_PrivateBrowserLocation(f.item, f.item.data))
            controller = BrowserDropTargets.instance()
            self.addCleanup(controller.clear)
            try:
                self.assertIsInstance(private, CryptBrowserView)
                self.wait(lambda: not private.file_browser.busy and not regular.file_browser.busy)
                left, none = qt.Qt.MouseButton.LeftButton, qt.Qt.KeyboardModifier.NoModifier
                move = qt.Qt.DropAction.MoveAction

                def tab(host):
                    dock = next(dock for dock in page.workspace.docks if dock.widget() is host)
                    for bar in page.workspace.findChildren(qt.QTabBar):
                        for index in range(bar.count()):
                            if bar.isVisible() and page.workspace._tab_dock(bar, index) is dock:
                                return bar, bar.tabRect(index).center()
                    return dock, dock.rect().center()

                def drop(widget, point, mime, actions=move):
                    event = qt.QDropEvent(qt.QPointF(point), actions, mime, left, none)
                    self.assertTrue(controller.eventFilter(widget, event))
                    return event

                # Regular → private tab: the local file is encrypted in place of the original.
                mime = qt.QMimeData()
                mime.setUrls([qt.QUrl.fromLocalFile(str(outgoing))])
                mime.setData(MIME, SESSION)
                self.assertTrue(drop(*tab(private), mime).isAccepted())
                self.wait(lambda: not outgoing.exists() and not private.move_actions.busy)
                with private.provider.open('outgoing.txt') as stream:
                    self.assertEqual(stream.read(), b'regular tab to private tab')

                # Private → regular tab, after confirming decrypted output.
                self.wait(lambda: not private.file_browser.busy)
                mime = PrivateMoveMime((MoveSource(private.provider, 'note.md',
                                                   private.provider.entry('note.md')['revision']),))
                with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes):
                    self.assertTrue(drop(*tab(regular), mime).isAccepted())
                    self.wait(lambda: (plain / 'note.md').exists() and not regular.move_actions.busy)
                self.assertFalse(private.provider.encrypted_path('note.md').exists())

                # Dropping back into the items' own folder neither moves nor shows progress.
                self.wait(lambda: not private.file_browser.busy and not regular.file_browser.busy)
                for host in (private, regular):
                    host.move_actions.operation.hide()
                with patch('desktop.browser.moves.BrowserMoves.start') as start:
                    viewport = private.file_browser.views.navigation_views[0].viewport()
                    corner = viewport.rect().bottomRight() - qt.QPoint(2, 2)
                    mime = PrivateMoveMime((MoveSource(private.provider, 'outgoing.txt'),))
                    self.assertTrue(drop(viewport, corner, mime).isAccepted())
                    self.assertTrue(drop(*tab(private), mime).isAccepted())
                    viewport = regular.file_browser.views.navigation_views[0].viewport()
                    corner = viewport.rect().bottomRight() - qt.QPoint(2, 2)
                    mime = qt.QMimeData()
                    mime.setUrls([qt.QUrl.fromLocalFile(str(plain / 'note.md'))])
                    mime.setData(MIME, SESSION)
                    event = drop(viewport, corner, mime, move | qt.Qt.DropAction.CopyAction)
                    self.assertTrue(event.isAccepted())
                    self.assertEqual(event.dropAction(), qt.Qt.DropAction.CopyAction)
                    self.app.processEvents()
                    start.assert_not_called()
                self.assertFalse(private.move_actions.operation.isVisible())
                self.assertFalse(regular.move_actions.operation.isVisible())
                self.assertTrue((plain / 'note.md').is_file())
            finally:
                self.wait(page.prepare_close)
                page.close()

    def test_hub_refresh_reads_local_and_crypt_folders_once_for_many_accounts(self):
        from features.rclone.declaration import _get_remote_sources
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f, \
             patch('features.rclone.credentials.packages.get_loaded_credential_config_paths',
                   return_value=[f.context, *(f.root / f'account{i}.session' for i in range(7))]), \
             patch('services.folders.entries.get_local_folders', return_value=[]) as ordinary, \
             patch.object(copy_mapping, 'connections', wraps=copy_mapping.connections) as copies:
            sources = _get_remote_sources()
            for source in sources:
                source.get_local_folders()
            ordinary.assert_called_once()
            copies.assert_called_once()

    def test_folder_sources_do_not_duplicate_the_same_encrypted_copy(self):
        from features.rclone.declaration import _get_remote_sources, CopyContext
        from types import SimpleNamespace
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f, \
             patch('features.rclone.credentials.packages.get_loaded_credential_config_paths', return_value=[f.context]), \
             patch('services.folders.entries.get_local_folders', return_value=[]) as local:
            sources = _get_remote_sources()
            self.assertEqual(len(sources), 1)
            self.assertIsInstance(sources[0].get_local_folders()[0], local_crypt.LocalCryptFolder)
            local.return_value = [SimpleNamespace(name='Secret', path=f.root / 'Local' / 'Secret')]
            sources = _get_remote_sources()
            self.assertEqual(len(sources), 2)
            self.assertIsInstance(sources[1].context, CopyContext)
            with patch('features.rclone.credentials.packages.get_loaded_credential_config_paths', return_value=[]):
                self.assertEqual(len(_get_remote_sources()), 1)

    def test_private_browser_shared_views_render_comic_covers_in_memory(self):
        from features.rclone.localcrypt.desktop.views import CryptBrowserView
        from commonUtils.ui.file_browser.views import BrowserViews
        from commonUtils.ui.readers.reader_menus import RecentFiles
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f, \
             patch('features.rclone.localcrypt.desktop.views.executable.get_rclone_path', return_value=self.binary), \
             patch.object(RecentFiles, 'add', side_effect=AssertionError('Private thumbnails wrote recents')):
            with (f.plain / 'encrypted.cbz').open('rb') as comic:
                f.provider.create_file('sibling.cbz', comic)
            view = CryptBrowserView(f.item)
            view.resize(1100, 750)
            view.show()
            browser = view.file_browser
            try:
                self.wait(lambda: not browser.busy)
                self.assertIsInstance(browser.views, BrowserViews)
                self.assertIsNone(browser.views.storage)
                self.assertEqual(set(browser.view_selector.buttons), {0, 1, 2})
                document = ComicDocument(f.item.data / 'plain.cbz', source=f.provider)
                document.save({'Title': 'Private panel metadata'})
                browser.refresh()
                self.wait(lambda: not browser.busy)
                browser.views.select_source(browser.model.browse_index(f.item.data / 'plain.cbz'))
                self.wait(lambda: browser.tabs.count() == 2 and not browser.busy)
                self.assertIn('Private panel metadata', browser.tabs.widget(1).toPlainText())
                self.assertEqual(browser.tabs.tabText(1), 'Comic Metadata')
                self.assertTrue(browser.preview_panel.isVisible())
                browser.views.select_source(browser.model.browse_index(f.item.data / 'page.png'))
                self.wait(lambda: browser.tabs.count() == 2 and browser.tabs.tabText(1) == 'Image Information' and not browser.busy)
                self.assertIn('Width: 24', browser.tabs.widget(1).toPlainText())
                self.assertIn('Height: 32', browser.tabs.widget(1).toPlainText())
                with patch.object(view.provider, 'archive_password', wraps=view.provider.archive_password) as lookup:
                    browser.view_selector.setCurrentIndex(1)
                    paths = [f.item.data / name for name in ('plain.cbz', 'encrypted.cbz', 'page.png', 'sibling.cbz')]
                    self.wait(lambda: all(path in browser.views.covers.icons for path in paths) and not browser.busy)
                    lookup.assert_called_once()
                    self.assertEqual(
                        browser.views.covers.icons[paths[1]].pixmap(24, 32).toImage(),
                        browser.views.covers.icons[paths[3]].pixmap(24, 32).toImage())
                self.assertTrue(all(not browser.views.covers.icons[path].isNull() for path in paths))
                self.assertFalse(browser.persistent_index)
                f.provider.mkdir('Readable folder')
                browser.refresh()
                self.wait(lambda: not browser.busy)
                browser.view_selector.setCurrentIndex(2)
                browser.views.select_source(browser.model.browse_index(f.item.data / 'Readable folder'))
                self.wait(lambda: browser.navigation.directory == f.item.data / 'Readable folder' and not browser.busy)
            finally:
                self.wait(view.prepare_close)
                self.assertEqual(len(browser.views.covers.icons), 0)
                view.close()

    def test_regular_and_private_file_passwords_retry_in_the_same_prompt(self):
        from PySide6.QtTest import QTest
        from ui_toolkit.qt.documents.archive_password import ask_password, ValidatedPasswordDialog
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            for source, path in ((None, f.plain / 'encrypted.cbz'), (f.provider, f.item.data / 'encrypted.cbz')):
                state = {'phase': 0, 'checks': [], 'timeout': time.monotonic() + 10}
                timer = qt.QTimer()
                def drive():
                    dialogs = [widget for widget in self.app.topLevelWidgets()
                               if isinstance(widget, ValidatedPasswordDialog) and widget.isVisible()]
                    if not dialogs:
                        return
                    dialog = dialogs[0]
                    if time.monotonic() > state['timeout']:
                        dialog.reject()
                    elif state['phase'] == 0:
                        state['phase'] = 1
                        dialog.password.setText('wrong password')
                        QTest.keyClick(dialog.password, qt.Qt.Key.Key_Return)
                    elif state['phase'] == 1 and dialog.error.text() and not dialog.operation.busy:
                        state['checks'] = [dialog.password.text() == '', dialog.password.hasFocus(),
                                           'Incorrect password' in dialog.error.text()]
                        state['phase'] = 2
                        dialog.password.setText('synthetic-archive-password')
                        QTest.keyClick(dialog.password, qt.Qt.Key.Key_Enter)
                timer.timeout.connect(drive)
                timer.start(10)
                try:
                    self.assertEqual(ask_password(path, 'Unlock this file.', source=source), 'synthetic-archive-password')
                    self.assertEqual(state['checks'], [True, True, True])
                finally:
                    timer.stop()
                    timer.deleteLater()

    def test_browser_markdown_and_metadata_use_memory_only_hosts(self):
        from features.rclone.localcrypt.desktop.views import CryptBrowserView
        from features.reading.comics.metadata.desktop.editor import MetadataEditor
        from commonUtils.ui.readers.reader_menus import RecentFiles
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            with patch('features.rclone.localcrypt.desktop.views.executable.get_rclone_path', return_value=self.binary), \
                 patch.object(RecentFiles, 'add', side_effect=AssertionError('Private reader must not persist a recent filename')):
                view = CryptBrowserView(f.item)
                self.wait(lambda: not view.file_browser.operation.busy)
                self.assertFalse(view.file_browser.persistent_index)
                self.assertEqual(view.file_browser.tree.topLevelItemCount(), 5)
                self.assertFalse(hasattr(view.file_browser, 'index_search'))
                with patch('features.rclone.localcrypt.desktop.views.show_document') as present:
                    view.open_document(f.item.data / 'note.md')
                    self.wait(lambda: not view.open_operation.busy)
                window = present.call_args.args[0]
                try:
                    self.assertEqual(window.viewer.editor.toPlainText(), f.original.decode())
                    self.assertIs(window.viewer.pages.currentWidget(), window.viewer.browser)
                    self.assertFalse(window.viewer.edit_button.isChecked())
                    self.assertTrue(window.viewer.save_as_action.isEnabled())
                    self.assertTrue(window.viewer.open_action.isEnabled())
                    image = window.viewer.browser.loadResource(qt.QTextDocument.ResourceType.ImageResource,
                                                               qt.QUrl.fromLocalFile(str(f.item.data / 'page.png')))
                    self.assertFalse(image.isNull())
                    window.viewer.set_edit_mode('source')
                    window.viewer.editor.setPlainText('# Changed through private Markdown UI')
                    window.viewer.editor.document().setModified(True)
                    self.assertFalse(window.viewer.save_document())
                    self.wait(lambda: not window.viewer.storage.operation.busy)
                    self.assertEqual(f.provider.read_bytes('note.md'), b'# Changed through private Markdown UI')
                    self.assertFalse(window.viewer.is_modified)
                finally:
                    window.close()
                editor = MetadataEditor(f.item.data / 'encrypted.cbz', source=f.provider)
                try:
                    self.wait(lambda: not editor.busy)
                    self.assertIsNotNone(editor.document, editor.message.text())
                    self.assertTrue(editor.document.private)
                finally:
                    editor.close()
                    view.prepare_close()
                    self.wait(lambda: not view.open_operation.busy and not view.file_browser.operation.busy)
                    view.close()
