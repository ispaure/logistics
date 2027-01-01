"""Real CLI remote reads against synthetic local and crypt backends."""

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
import unittest
from unittest.mock import patch

from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from commonUtils.runtime.resources.provider import capabilities
from features.rclone.remote import executable
from features.rclone.credentials import application_session as session
from features.rclone.remote.resources import RemoteResources
from features.rclone.remote.policy import direct_kind, LocalCopyRequired
from tests.support.local_crypt_fixture import crypt_fixture


class RemoteFailureTests(unittest.TestCase):
    def test_provider_errors_become_fixed_recovery_messages_without_private_details(self):
        from commonUtils.integrations.wrappers.cmdShellWrapper.binary import BinaryCommandError
        from features.rclone.remote.resources import remote_failure
        for diagnostic, expected in [
            ('oauth2: invalid_grant', 'renew the underlying Drive remote authorization'),
            ('empty token found', 'account authorization'),
            ("didn't find section in config file", 'backing remote is missing'),
            ('failed to decrypt password', 'Restore the original rclone crypt settings'),
            ('googleapi: Error 403: userRateLimitExceeded', 'rate limit'),
            ('directory not found', 'folder was not found'),
            ('insufficientPermissions', 'denied access'),
            ("couldn't fetch token: dial tcp: no such host", 'network connection'),
            ('unexpected provider error', 'exit status 7'),
        ]:
            with self.subTest(diagnostic=diagnostic):
                error = BinaryCommandError(7, (diagnostic + ' token=private-sentinel /private/path').encode())
                message = remote_failure(error)
                self.assertIn(expected, message)
                self.assertNotIn('private-sentinel', message)
                self.assertNotIn('/private/path', message)


class RemoteBrowserTests(QtTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.binary = executable.get_rclone_path()
        if not cls.binary.is_file():
            raise unittest.SkipTest('Pinned rclone is not installed')

    def test_shared_service_sessions_are_independent_and_identical_reload_revokes(self):
        from features.rclone.composition.desktop_service import service
        from features.rclone.remote.access import DesktopRemoteLocation
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'note.txt').write_bytes(b'note')
            config = root / 'account.session'
            values = {'Files': {'type': 'alias', 'remote': str(root)}}
            session.remember(config, values)
            self.addCleanup(session.forget, config)
            with patch('features.rclone.remote.executable.ensure_rclone', return_value=self.binary):
                first = service.remotes.open(DesktopRemoteLocation(config, 'Files'))
                second = service.remotes.open(DesktopRemoteLocation(config, 'Files'))
            self.addCleanup(first.close)
            self.addCleanup(second.close)
            self.assertTrue(second.session_only)
            self.assertTrue(second.private)
            first.close()
            self.assertEqual(second.read_bytes('note.txt'), b'note')
            session.remember(config, values)
            with self.assertRaises(ValueError):
                second.list()

    def test_saved_config_replacement_with_preserved_mtime_revokes_view(self):
        with TemporaryDirectory() as folder:
            config = Path(folder) / 'account.conf'
            config.write_text('[Files]\ntype = local\n')
            resource = RemoteResources(config, 'Files', binary=self.binary)
            self.addCleanup(resource.close)
            self.assertFalse(resource.session_only)
            self.assertTrue(resource.private)
            old = config.stat()
            replacement = config.with_suffix('.replacement')
            replacement.write_bytes(config.read_bytes())
            os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
            replacement.replace(config)
            with self.assertRaisesRegex(ValueError, 'Credentials changed'):
                resource.check()
            self.assertIsNone(session.credentials(resource.context))

    def test_account_isolation_range_reads_and_revocation(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            providers = []
            for index in range(2):
                data = root / str(index)
                data.mkdir()
                (data / 'note.txt').write_text(f'account {index}')
                context = root / f'{index}.session'
                session.remember(context, {'SameName': {'type': 'alias', 'remote': str(data)}})
                self.addCleanup(session.forget, context)
                provider = RemoteResources(context, 'SameName', binary=self.binary)
                providers.append(provider)
                self.addCleanup(provider.close)
                self.assertEqual(provider.list()[0]['name'], 'note.txt')
                with provider.open('note.txt') as stream:
                    stream.seek(8)
                    self.assertEqual(stream.read(), str(index).encode())
                self.assertFalse(capabilities(provider).replace)
            self.assertNotEqual(providers[0].root, providers[1].root)
            provider = providers[0]
            self.assertFalse(hasattr(provider, 'download'))
            with provider.open('note.txt') as stream:
                session.forget(provider.config_path)
                with self.assertRaisesRegex(ValueError, 'Credentials'):
                    stream.read(1)

    def test_remote_comic_inherits_archive_password(self):
        from commonUtils.archives.zip_access import ArchivePasswordError, open_archive
        from features.reading.comics.metadata.comic_document import ComicDocument
        from features.reading.comics.reader.pages import ComicPages
        with TemporaryDirectory() as folder:
            root = Path(folder)
            series = root / 'Books' / 'Series'
            series.mkdir(parents=True)
            with open_archive(series / 'comic.cbz', 'w', password='fixture-only') as archive:
                archive.writestr('page.png', b'comic page')
            (root / 'remoteConfig.ini').write_text('[LogisticsZIP]\narchive_password=fixture-only\n')
            nearer = root / 'Books' / 'remoteConfig.ini'
            nearer.write_text('[Other]\narchive_password=unrelated\n')
            config = root / 'account.session'
            session.remember(config, {'Files': {'type': 'alias', 'remote': str(root)}})
            self.addCleanup(session.forget, config)
            provider = RemoteResources(config, 'Files', binary=self.binary)
            self.addCleanup(provider.close)
            key = provider.root / 'Books' / 'Series' / 'comic.cbz'

            comic = ComicPages(key, ComicDocument(key, source=provider))
            self.assertEqual(comic.read_page(0), (b'comic page', 'image/png'))

            nearer.write_text('[LogisticsZIP]\narchive_password=\n')
            with self.assertRaises(ArchivePasswordError):
                ComicDocument(key, source=provider)
            comic = ComicPages(key, ComicDocument(key, source=provider, password='fixture-only'))
            self.assertEqual(comic.read_page(0), (b'comic page', 'image/png'))

    def test_crypt_direct_reads(self):
        with TemporaryDirectory() as folder, crypt_fixture(folder, self.binary) as fixture:
            provider = RemoteResources(fixture.context, 'Secret', binary=self.binary)
            self.addCleanup(provider.close)
            self.assertEqual(provider.read_bytes('note.md'), fixture.original)
            from features.reading.comics.metadata.comic_document import ComicDocument
            from features.reading.comics.reader.pages import ComicPages
            comic = ComicDocument(provider.root / 'plain.cbz', source=provider)
            self.assertEqual(ComicPages(comic.path, comic).read_page(0)[0], fixture.image)

    def test_crypt_missing_backing_remote_reports_package_recovery(self):
        from commonUtils.integrations.wrappers.cmdShellWrapper.binary import run_bytes
        with TemporaryDirectory() as folder:
            context = Path(folder) / 'MissingBacking.session'
            password = run_bytes([str(self.binary), 'obscure', 'synthetic-crypt-password']).decode().strip()
            session.remember(context, {'Secret': {
                'type': 'crypt', 'remote': 'MissingDrive:encrypted', 'password': password,
            }})
            self.addCleanup(session.forget, context)
            provider = RemoteResources(context, 'Secret', binary=self.binary)
            self.addCleanup(provider.close)
            with self.assertRaisesRegex(OSError, 'backing remote is missing'):
                provider.list()

    def test_nested_encrypted_folder_navigation(self):
        from commonUtils.integrations.wrappers.cmdShellWrapper.binary import run_bytes
        with TemporaryDirectory() as folder, crypt_fixture(folder, self.binary) as fixture:
            nested = fixture.plain / 'nested/subfolder'
            nested.mkdir(parents=True)
            (nested / 'note.txt').write_bytes(b'nested plaintext sentinel')
            env, source, dest = session.launch(fixture.context, str(fixture.plain / 'nested'), 'Secret:nested')
            run_bytes([str(self.binary), '--config', session.NULL_CONFIG, 'copy', str(source), str(dest)], environment=env)
            provider = RemoteResources(fixture.context, 'Secret', binary=self.binary)
            self.addCleanup(provider.close)
            self.assertEqual(provider.list('nested')[0]['name'], 'subfolder')
            self.assertEqual(provider.read_bytes('nested/subfolder/note.txt'), b'nested plaintext sentinel')

    def test_tab_duplication_current_folder_filter_and_read_only_text(self):
        from desktop.browser.file_browser import FileBrowserWindow, _new_browser_tab
        from features.rclone.remote.desktop.browser import RemoteLocation
        with self.temporary_directory() as folder:
            data = Path(folder) / 'files'
            data.mkdir()
            (data / 'note.txt').write_text('read only')
            (data / 'nested').mkdir()
            (data / 'nested/deep.txt').write_text('hidden from current-folder search')
            context = Path(folder) / 'account.session'
            session.remember(context, {'Files': {'type': 'alias', 'remote': str(data)}})
            self.addCleanup(session.forget, context)
            with patch.object(executable, 'ensure_rclone', return_value=self.binary):
                window = FileBrowserWindow(RemoteLocation(context, 'Files'))
                view = window.workspace.active_view
                self.app = qt.QApplication.instance()
                self.wait_until(lambda: not view.file_browser.busy, timeout=15)
                self.assertFalse(view.file_browser.persistent_index)
                browser = view.file_browser
                with patch.object(view.provider, 'list', wraps=view.provider.list) as listing:
                    browser.filter.setText('deep')
                    self.app.processEvents()
                    self.assertFalse(browser.search_pending)
                    self.assertFalse(browser.search_operation.busy)
                    self.assertEqual(listing.call_count, 0)
                view.open_document(view.provider.root / 'note.txt')
                self.wait_until(lambda: not view.operation.busy, timeout=15)
                text = next(widget for widget in qt.QApplication.topLevelWidgets()
                            if isinstance(widget, qt.QMainWindow) and isinstance(widget.centralWidget(), qt.QPlainTextEdit))
                self.assertTrue(text.centralWidget().isReadOnly())
                self.assertEqual(text.centralWidget().toPlainText(), 'read only')
                text.close()
                duplicate = _new_browser_tab(window.workspace)
                self.assertEqual(duplicate.location, view.location)
                self.assertNotEqual(duplicate.provider.context, view.provider.context)
                self.wait_until(lambda: not duplicate.file_browser.busy, timeout=15)

    def test_drops_upload_to_remote_tabs_and_replace_whole_items_only_when_confirmed(self):
        from desktop.browser.drop_targets import BrowserDropTargets, MIME, SESSION
        from desktop.browser.file_browser import FileBrowserWindow
        from features.rclone.remote.desktop.browser import RemoteLocation
        with self.temporary_directory() as folder:
            root = Path(folder)
            store, local = root / 'store', root / 'local'
            (store / 'Album').mkdir(parents=True)
            (store / 'Album/old.txt').write_text('old album file')
            (store / 'same.txt').write_text('old same')
            (local / 'Album/empty').mkdir(parents=True)
            (local / 'Album/new.txt').write_text('new album file')
            (local / 'same.txt').write_text('new same')
            (local / 'fresh.txt').write_text('fresh upload')
            context = root / 'account.session'
            session.remember(context, {'Files': {'type': 'alias', 'remote': str(store)}})
            self.addCleanup(session.forget, context)
            with patch.object(executable, 'ensure_rclone', return_value=self.binary):
                window = FileBrowserWindow(RemoteLocation(context, 'Files'))
            from shiboken6 import isValid
            self.addCleanup(lambda: isValid(window) and window.close())
            window.resize(900, 600)
            window.show()
            view = window.workspace.active_view
            self.wait_until(lambda: not view.file_browser.busy, timeout=15)
            controller = BrowserDropTargets.instance()
            self.addCleanup(controller.clear)
            viewport = view.file_browser.views.navigation_views[0].viewport()
            corner = viewport.rect().bottomRight() - qt.QPoint(2, 2)
            actions = qt.Qt.DropAction.CopyAction | qt.Qt.DropAction.MoveAction

            def drop(*names, choice=None):
                mime = qt.QMimeData()
                mime.setUrls([qt.QUrl.fromLocalFile(str(local / name)) for name in names])
                mime.setData(MIME, SESSION)
                event = qt.QDropEvent(qt.QPointF(corner), actions, mime, qt.Qt.MouseButton.LeftButton,
                                      qt.Qt.KeyboardModifier.NoModifier)
                with patch('features.rclone.remote.desktop.uploads.replace_choice', return_value=choice) as asked:
                    self.assertTrue(controller.eventFilter(viewport, event))
                    self.assertTrue(event.isAccepted())
                    self.assertEqual(event.dropAction(), qt.Qt.DropAction.CopyAction)
                    self.wait_until(lambda: not view.move_actions.busy and not view.file_browser.busy, timeout=30)
                return asked

            asked = drop('fresh.txt')
            asked.assert_not_called()
            self.assertEqual((store / 'fresh.txt').read_text(), 'fresh upload')
            self.assertTrue((local / 'fresh.txt').is_file())
            names = [view.file_browser.tree.topLevelItem(i).text(0) for i in range(view.file_browser.tree.topLevelItemCount())]
            self.assertIn('fresh.txt', names)

            asked = drop('Album', 'same.txt', choice=None)
            self.assertEqual(asked.call_args.args[2], (('Album', True), ('same.txt', False)))
            self.assertEqual((store / 'Album/old.txt').read_text(), 'old album file')
            self.assertEqual((store / 'same.txt').read_text(), 'old same')

            drop('Album', 'same.txt', 'fresh.txt', choice='skip')
            self.assertEqual((store / 'same.txt').read_text(), 'old same')
            self.assertFalse((store / 'Album/new.txt').exists())

            drop('Album', 'same.txt', choice='replace')
            self.assertEqual(sorted(path.relative_to(store / 'Album').as_posix() for path in (store / 'Album').rglob('*')),
                             ['empty', 'new.txt'])
            self.assertEqual((store / 'same.txt').read_text(), 'new same')
            self.assertTrue((local / 'Album/new.txt').is_file())
            self.assertEqual([path.name for path in store.iterdir() if path.name.startswith('.logistics-upload-')], [])

    def test_replace_prompt_says_folders_are_replaced_not_merged(self):
        from features.rclone.remote.desktop.uploads import replace_choice
        seen = {}
        def respond(label):
            def click():
                box = next(widget for widget in qt.QApplication.topLevelWidgets()
                           if isinstance(widget, qt.QMessageBox) and widget.isVisible())
                seen['text'] = box.text() + '\n' + box.informativeText()
                seen['buttons'] = [button.text() for button in box.buttons()]
                next(button for button in box.buttons() if button.text() == label).click()
            qt.QTimer.singleShot(0, click)
        respond('Replace')
        self.assertEqual(replace_choice(None, 'Photos', (('Album', True), ('a.txt', False)), 3), 'replace')
        self.assertIn('not merged', seen['text'])
        self.assertIn('deletes the existing folder and everything inside it', seen['text'])
        self.assertIn('Skip Existing', seen['buttons'])
        respond('Cancel')
        self.assertIsNone(replace_choice(None, 'Photos', (('a.txt', False),), 1))
        self.assertNotIn('Skip Existing', seen['buttons'])
        self.assertNotIn('merged', seen['text'])

    def test_crypt_remote_upload_is_readable_and_encrypted_at_rest(self):
        with TemporaryDirectory() as folder, crypt_fixture(folder, self.binary) as fixture:
            provider = RemoteResources(fixture.context, 'Secret', binary=self.binary)
            self.addCleanup(provider.close)
            local = Path(folder) / 'upload-source'
            (local / 'Pack').mkdir(parents=True)
            (local / 'Pack/inside.txt').write_bytes(b'crypt upload plaintext sentinel')
            provider.upload(local / 'Pack', '')
            self.assertEqual(provider.read_bytes('Pack/inside.txt'), b'crypt upload plaintext sentinel')
            with self.assertRaises(FileExistsError):
                provider.upload(local / 'Pack', '')
            (local / 'Pack/inside.txt').unlink()
            (local / 'Pack/replacement.txt').write_bytes(b'replacement')
            provider.upload(local / 'Pack', '', replace=True)
            self.assertEqual([row['name'] for row in provider.list('Pack')], ['replacement.txt'])
            clash = Path(folder) / 'clash-source'
            clash.mkdir()
            (clash / 'Pack').write_bytes(b'a file where a folder exists')
            with self.assertRaises(IsADirectoryError):
                provider.upload(clash / 'Pack', '', replace=True)
            self.assertEqual([row['name'] for row in provider.list('Pack')], ['replacement.txt'])
            for path in Path(folder).rglob('*'):
                if path.is_file() and local not in path.parents:
                    self.assertNotIn(b'crypt upload plaintext sentinel', path.read_bytes())

    def test_unsupported_and_oversize_files_require_manual_copy(self):
        for name, size in [('opaque.bin', 30), ('large.txt', 2*1024*1024), ('photo.png', 20*1024*1024)]:
            with self.subTest(name=name), self.assertRaises(LocalCopyRequired):
                direct_kind(name, size)
        self.assertEqual(direct_kind('movie.avi', 30), 'video')
        self.assertEqual(direct_kind('large.cbz', 1024**3), 'archive')

    def test_forgetting_saved_config_revokes_its_in_memory_snapshot(self):
        from features.rclone.config import rclone_conf
        with TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / 'account.conf'
            config.write_text(f'[Files]\ntype=alias\nremote={root}\n')
            provider = RemoteResources(config, 'Files', binary=self.binary)
            self.addCleanup(provider.close)
            self.assertIsNotNone(session.credentials(provider.context))
            self.assertTrue(rclone_conf.delete_config_file(config))
            self.assertIsNone(session.credentials(provider.context))
            with self.assertRaisesRegex(ValueError, 'Credentials'):
                provider.list()

    def test_desktop_selected_file_and_folder_downloads(self):
        from threading import get_ident
        from commonUtils.ui.tasks.process_host import register_process_host
        from commonUtils.ui.tasks.process_progress import ProcessProgressWindow
        from desktop.browser.file_browser import BrowserView, FileBrowserWindow
        from desktop.pages.workspace_actions import WorkspaceActionsPage
        from features.rclone.remote.desktop.browser import RemoteLocation
        from features.rclone.remote.policy import LOCAL_COPY_MESSAGE
        from features.rclone.transfers import remote_download
        with self.temporary_directory() as folder:
            root = Path(folder)
            source, copies = root / 'source', root / 'copies'
            source.mkdir()
            copies.mkdir()
            (source / 'note.txt').write_text('Explicit local copy')
            (source / 'unsupported.bin').write_bytes(b'unsupported')
            (source / 'large.bin').write_bytes(b'x' * (2 * 1024 * 1024))
            nested_source = source / 'nested'
            (nested_source / 'empty').mkdir(parents=True)
            (nested_source / 'child.txt').write_bytes(b'child')
            # Publish a fixed directory timestamp after creating every child.
            # The Windows local backend can otherwise see different implicit
            # last-write times for the same newly populated test directory.
            fixture_time = 1_700_000_000
            os.utime(nested_source, (fixture_time, fixture_time))

            def nested_stat():
                try:
                    info = nested_source.stat()
                    return dict(size=info.st_size, mtime_ns=info.st_mtime_ns, inode=info.st_ino)
                except OSError as error:
                    return type(error).__name__

            initial_stat = nested_stat()
            context = root / 'account.session'
            session.remember(context, {'Files': {'type': 'alias', 'remote': str(source)}})
            self.addCleanup(session.forget, context)
            with patch.object(executable, 'ensure_rclone', return_value=self.binary):
                window = FileBrowserWindow(RemoteLocation(context, 'Files'))
                window.show()
                view = window.workspace.active_view
                (copies / 'keep.txt').write_text('retain the selection')
                local = BrowserView(root_path=copies)
                model = local.file_browser.model
                # Isolate explicit publication from platform filesystem watches.
                model.setOption(model.Option.DontWatchForChanges, True)
                self.wait_until(lambda: model.index(str(copies / 'keep.txt')).isValid())
                modes = local.file_browser.views
                modes.select_source(model.index(str(copies / 'keep.txt')))
                host = qt.QMainWindow()
                actions = WorkspaceActionsPage(lambda: None, host)
                host.setCentralWidget(actions)
                host.show()
                self.enterContext(patch.object(qt.QApplication.instance(), '_commonutils_process_host', create=True))
                register_process_host(actions)
                self.wait_until(lambda: not view.file_browser.busy, timeout=15)
                menu = view.menuBar().actions()[0].menu()
                self.assertEqual([action.text() for action in menu.actions()],
                                 ['Open Remote…', 'Save Selected Items To…'])
                with patch.object(qt.QMessageBox, 'information') as dialog:
                    view.open_document(view.provider.root / 'unsupported.bin')
                    self.wait_until(lambda: not view.operation.busy, timeout=15)
                    self.assertEqual(dialog.call_args.args[2], LOCAL_COPY_MESSAGE)
                    self.assertEqual(list(copies.iterdir()), [copies / 'keep.txt'])
                label, available, download = view.file_browser.actions[0]
                self.assertEqual(label, 'Download locally…')
                for source_name, copy_name in (('note.txt', 'renamed.txt'), ('nested', 'folder')):
                    with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=str(copies)), \
                         patch.object(qt.QInputDialog, 'getText', return_value=(copy_name, True)), \
                         patch.object(qt.QMessageBox, 'warning') as warning:
                        self.assertTrue(available({'path': source_name}))
                        progress = download(view.provider.root / source_name)
                        self.assertIsInstance(progress, ProcessProgressWindow)
                        self.assertEqual(progress.name.text(), 'Pull')
                        self.assertIs(actions.workspace.active_view.document, progress)
                        self.assertFalse(view.operation.busy)
                        self.wait_until(lambda: not progress.busy, timeout=15)
                        self.assertTrue(progress.result.succeeded)
                        self.assertEqual(progress.bar.format(), 'Complete')
                        self.assertEqual(progress.metrics['files'], 1)
                        self.wait_until(lambda: any(
                            model.fileName(model.index(i, 0, model.index(str(copies)))) == copy_name
                            for i in range(model.rowCount(model.index(str(copies))))), timeout=5)
                        self.assertEqual(local.file_browser.navigation.directory, copies)
                        self.assertEqual(local.file_browser.selected_objects()[0].path, copies / 'keep.txt')
                        progress.close()
                        warning.assert_not_called()
                self.assertEqual((copies / 'renamed.txt').read_text(), 'Explicit local copy')
                self.assertEqual((copies / 'folder' / 'child.txt').read_bytes(), b'child')
                self.assertTrue((copies / 'folder' / 'empty').is_dir())
                self.assertEqual({path.name for path in copies.iterdir()}, {'renamed.txt', 'folder', 'keep.txt'})
                with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=str(copies)), \
                     patch.object(qt.QInputDialog, 'getText', return_value=('renamed.txt', True)):
                    progress = download(view.provider.root / 'unsupported.bin')
                    self.wait_until(lambda: not progress.busy, timeout=15)
                    self.assertEqual(progress.result.state, 'failed')
                    self.assertIn('already exists', progress.details.text())
                    progress.close()

                copy = remote_download._copy

                def throttle(arguments, *args, **kwargs):
                    return copy([arguments[0], '--bwlimit', '128k', *arguments[1:]], *args, **kwargs)

                with patch.object(remote_download, '_copy', side_effect=throttle), \
                     patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=str(copies)), \
                     patch.object(qt.QInputDialog, 'getText', return_value=('cancelled.bin', True)):
                    progress = download(view.provider.root / 'large.bin')
                    self.wait_until(lambda: (progress.metrics.get('bytes') or 0) > 0, timeout=15)
                    self.assertTrue(progress.busy)
                    progress.cancel_button.click()
                    self.wait_until(lambda: not progress.busy, timeout=15)
                    self.assertEqual(progress.result.state, 'cancelled')
                    progress.close()
                self.assertEqual({path.name for path in copies.iterdir()}, {'renamed.txt', 'folder', 'keep.txt'})
                self.assertEqual((copies / 'renamed.txt').read_text(), 'Explicit local copy')
                self.assertEqual((source / 'unsupported.bin').read_bytes(), b'unsupported')
                prepared = copies / 'export'
                prepared.mkdir()
                browser = view.file_browser
                index = browser.model.browse_index(view.provider.root / 'nested')
                browser.views.select_source(index)
                with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=str(prepared)), \
                     patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Cancel):
                    view.browser_export.action.trigger()
                self.assertEqual(list(prepared.iterdir()), [])

                revisions = dict(after_fixture_setup=initial_stat, listings=[])
                download_item = remote_download.download_remote_item

                def observe_download(provider, path, destination, **options):
                    # Capture the actual comparison inputs instead of issuing a
                    # separate listing that might see different metadata.
                    revisions.update(path=path, selected=options['expected_revision'], at_start=nested_stat())
                    list_remote = provider.list
                    worker = get_ident()

                    def observe_listing(folder='', **kwargs):
                        rows = list_remote(folder, **kwargs)
                        if get_ident() == worker:
                            row = next((row for row in rows if row['path'] == path), None)
                            revisions['listings'].append(dict(parent=folder,
                                revision=row['revision'] if row is not None else None,
                                directory=row['directory'] if row is not None else None,
                                source_stat=nested_stat()))
                        return rows

                    with patch.object(provider, 'list', side_effect=observe_listing):
                        return download_item(provider, path, destination, **options)

                with patch.object(remote_download, 'download_remote_item', side_effect=observe_download):
                    with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=str(prepared)), \
                         patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes):
                        view.browser_export.action.trigger()
                    export = actions.workspace.active_view.document
                    self.wait_until(lambda: export.result is not None, timeout=15)
                self.assertTrue(export.result.succeeded,
                                f'{export.details.text()}\nGenerated folder revisions: {revisions!r}')
                self.assertEqual((prepared / 'nested' / 'child.txt').read_bytes(), b'child')
                self.assertTrue((prepared / 'nested' / 'empty').is_dir())
                self.assertEqual({path.name for path in prepared.iterdir()}, {'nested'})
                reveal = next(button for button in export.findChildren(qt.QPushButton)
                              if button.text().startswith('Reveal in '))
                self.assertIn('Saved 1 item to', ' '.join(label.text() for label in export.findChildren(qt.QLabel)))
                with patch('commonUtils.ui.desktop_actions.reveal') as revealed:
                    reveal.click()
                revealed.assert_called_once_with(prepared / 'nested')
                self.assertTrue((prepared / 'nested' / 'child.txt').is_file())
                export.close()
                capture = os.environ.get('LOGISTICS_REMOTE_CAPTURE')
                if capture:
                    window.grab().save(capture)

    def test_desktop_selected_file_batch_keeps_revision_and_publication_guards(self):
        from threading import Event
        from commonUtils.runtime.resources.local import LocalFiles
        from desktop.browser.moves import MoveSource, copy_selection
        from features.rclone.transfers import remote_download

        with self.temporary_directory() as folder:
            root = Path(folder)
            source = root / 'source'
            source.mkdir()
            names = ('# take [1].txt', 'another.txt', 'third.bin')
            for name in (*names, 'unselected.txt'):
                (source / name).write_text(name)
            config = root / 'account.conf'
            config.write_text(f'[Files]\ntype=alias\nremote={source}\n')
            provider = RemoteResources(config, 'Files', binary=self.binary)
            self.addCleanup(provider.close)
            rows = {row['name']: row for row in provider.list()}
            selected = tuple(MoveSource(provider, name, rows[name]['revision'], False) for name in names)
            copy = remote_download._copy

            def prepare(label):
                target = root / label
                target.mkdir()
                return target

            def run(target, cancelled=lambda: False):
                return copy_selection(selected, LocalFiles(target), '', cancelled=cancelled, report=lambda *_: None)

            output = prepare('batch')
            with patch.object(remote_download, '_copy', wraps=copy) as commands:
                result = run(output)
            self.assertFalse(result.failed, result.issues)
            self.assertEqual([item.path for item, _ in result.completed], list(names))
            self.assertEqual({item.name: item.read_text() for item in output.iterdir()}, dict(zip(names, names)))
            commands.assert_called_once()
            arguments = commands.call_args.args[0]
            self.assertIn('--files-from-raw', arguments)
            self.assertIn('--transfers=10', arguments)
            self.assertTrue(set(names).isdisjoint(arguments))

            conflicted = prepare('conflict')

            def interfere(*args, **kwargs):
                copy(*args, **kwargs)
                (source / names[0]).write_text('changed size and revision')
                (conflicted / names[1]).write_text('external destination')

            with patch.object(remote_download, '_copy', side_effect=interfere):
                result = run(conflicted)
            self.assertTrue(result.failed)
            self.assertEqual([item.path for item, _ in result.completed], [names[2]])
            self.assertEqual(len(result.issues), 2)
            self.assertIn('changed', result.issues[0])
            self.assertIn('already exists', result.issues[1])
            self.assertEqual({item.name: item.read_text() for item in conflicted.iterdir()},
                             {names[1]: 'external destination', names[2]: names[2]})

            # Use the fresh source revision for a cancellation after copying to the stage.
            rows = {row['name']: row for row in provider.list()}
            selected = tuple(MoveSource(provider, name, rows[name]['revision'], False) for name in names)
            stopped = Event()

            def cancel_after_staging(*args, **kwargs):
                copy(*args, **kwargs)
                stopped.set()

            abandoned = prepare('cancelled')
            with patch.object(remote_download, '_copy', side_effect=cancel_after_staging):
                result = run(abandoned, cancelled=stopped.is_set)
            self.assertTrue(result.cancelled)
            self.assertFalse(result.completed)
            self.assertEqual(list(abandoned.iterdir()), [])

    def test_a_large_selected_copy_uses_resumable_streaming_when_available(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from desktop.browser.moves import MoveSource, copy_selection
        from features.rclone.transfers import desktop_download_source, download_recovery, remote_download

        with self.temporary_directory() as folder:
            root = Path(folder)
            source, destination, state = (root / name for name in ('source', 'destination', 'state'))
            for directory in (source, destination, state):
                directory.mkdir()
            (source / 'archive.7z').write_bytes(b'archive fixture')
            config = root / 'account.conf'
            config.write_text(f'[Files]\ntype=alias\nremote={source}\n')
            provider = RemoteResources(config, 'Files', binary=self.binary)
            self.addCleanup(provider.close)
            row, = provider.list()
            selection = (MoveSource(provider, row['path'], row['revision'], False, row['size']),)
            with patch.object(remote_download, 'LARGE_SELECTION_DOWNLOAD', 1), \
                 patch.object(download_recovery, 'MINIMUM', 1), \
                 patch.object(desktop_download_source, 'application_root', return_value=state), \
                 patch.object(desktop_download_source, 'open_rclone_stream',
                              wraps=desktop_download_source.open_rclone_stream) as stream:
                result = copy_selection(selection, LocalFiles(destination), '', cancelled=lambda: False,
                                        report=lambda *_: None)
                self.assertEqual(desktop_download_source.desktop_queue(provider).jobs(), [])
            self.assertFalse(result.failed, result.issues)
            self.assertEqual((destination / 'archive.7z').read_bytes(), b'archive fixture')
            stream.assert_called_once()

    def test_real_reader_menus_corrupt_files_and_recovery(self):
        from desktop.browser.file_browser import FileBrowserWindow
        from features.rclone.remote.desktop.browser import RemoteLocation
        from features.reading.epub.reader.desktop.reader import BookWindow
        from features.reading.comics.reader.desktop.window import ComicReaderWindow
        from tests.mobile_runtime.books_fixture import make_book
        from io import BytesIO
        from zipfile import ZipFile
        from PIL import Image
        from features.rclone.remote.policy import LOCAL_COPY_MESSAGE
        with self.temporary_directory() as folder:
            root = Path(folder)
            source = root / 'remote'
            source.mkdir()
            make_book(source / 'book.epub')
            image = BytesIO()
            Image.new('RGB', (20, 30), 'blue').save(image, 'PNG')
            (source / 'page.png').write_bytes(image.getvalue())
            (source / 'note.txt').write_text('Remote text')
            (source / 'large.txt').write_bytes(b'x' * (1024 * 1024 + 1))
            for name in ('broken.png', 'broken.cbz', 'broken.epub'):
                (source / name).write_bytes(b'Invalid document')
            with ZipFile(source / 'comic.cbz', 'w') as archive:
                archive.writestr('page.png', image.getvalue())
            context = root / 'account.session'
            session.remember(context, {'Files': {'type': 'alias', 'remote': str(source)}})
            self.addCleanup(session.forget, context)
            with patch.object(executable, 'ensure_rclone', return_value=self.binary):
                window = FileBrowserWindow(RemoteLocation(context, 'Files'))
                window.show()
                view = window.workspace.active_view
                self.wait_until(lambda: not view.file_browser.busy, timeout=15)
                for name, expected in [('book.epub', BookWindow), ('comic.cbz', ComicReaderWindow)]:
                    before = set(qt.QApplication.topLevelWidgets())
                    view.open_document(view.provider.root / name)
                    reader = next(widget for widget in qt.QApplication.topLevelWidgets()
                                  if widget not in before and isinstance(widget, expected))
                    if name == 'book.epub':
                        page = reader.reader
                        self.assertFalse(page.menus.metadata_action.isVisible())
                        self.assertTrue(page.metadata_button.isHidden())
                    else:
                        self.assertFalse(reader.edit_metadata_action.isVisible())
                    reader.close()
                    qt.QApplication.instance().processEvents()
                with patch.object(qt.QMessageBox, 'information') as info, patch.object(qt.QMessageBox, 'warning') as warning:
                    for name in ('large.txt', 'broken.png', 'broken.cbz', 'broken.epub', 'missing.txt'):
                        info.reset_mock()
                        warning.reset_mock()
                        opened = view.open_document(view.provider.root / name)
                        operation = opened.operation if name == 'broken.png' else view.operation
                        self.wait_until(lambda: not operation.busy, timeout=15)
                        dialog = warning if warning.called else info
                        self.assertTrue(dialog.called, name)
                        if name == 'broken.png':
                            from features.images.viewer.desktop.viewer import ImageWindow
                            self.assertIsInstance(opened, ImageWindow)
                            self.assertTrue(opened.document_read_only)
                            self.assertIs(opened.choice.provider, view.provider)
                            self.assertTrue(dialog.call_args.args[2])
                            opened.close()
                            qt.QApplication.instance().processEvents()
                        else:
                            self.assertIn(LOCAL_COPY_MESSAGE, dialog.call_args.args[2], name)
                view.open_document(view.provider.root / 'note.txt')
                self.wait_until(lambda: not view.operation.busy, timeout=15)
                text = next(widget for widget in qt.QApplication.topLevelWidgets()
                            if isinstance(widget, qt.QMainWindow) and isinstance(widget.centralWidget(), qt.QPlainTextEdit))
                self.assertEqual(text.centralWidget().toPlainText(), 'Remote text')
                self.assertTrue(text.centralWidget().isReadOnly())
                text.close()


if __name__ == '__main__':
    unittest.main()
