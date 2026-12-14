"""Check mobile file browsing, thumbnail privacy and provider admission."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from mobile.app.application import LogisticsMobile

TEST_STAGE = TestStage.REGRESSION


class FileUITests(unittest.TestCase):
    def test_managed_collection_refresh_keeps_provider_and_retained_listing(self):
        from mobile_build.tests.support.app import mobile_app
        from services.documents.collection_drive import collection_path

        with mobile_app() as app:
            root = collection_path(app.private_root) / 'Retained folder'
            root.mkdir(parents=True)
            (root / 'Original.txt').write_text('Original')
            run = app.loop.run_until_complete
            self.assertTrue(run(app.show_files(location=('Local files', root.name))))
            browser, provider = app.file_browser, app.file_provider
            (root / 'New.txt').write_text('Added while the reader was open')

            with patch.object(browser, 'refresh_entries', wraps=browser.refresh_entries) as refresh:
                self.assertTrue(run(app.browse_files(preserve_listing=True)))

            refresh.assert_called_once()
            self.assertIs(app.file_provider, provider)
            self.assertIs(browser.search_provider, provider)
            self.assertEqual(browser.location, ('Local files', root.name))
            self.assertEqual({entry.label for entry in browser.entries}, {'Original.txt', 'New.txt'})

    def test_automatic_thumbnails_refuse_unscoped_private_and_remote_providers(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from commonUtils.runtime.resources.local import LocalFiles
        from mobile_build.tests.support.app import mobile_app
        class PrivateFiles(LocalFiles):
            private = True
        class RemoteFiles(LocalFiles):
            remote_storage = True
        with mobile_app() as app:
            app.loop.run_until_complete(app.show_files())
            root = app.private_root / 'Private images'
            root.mkdir()
            (root / 'private.png').write_bytes(b'Never decode automatically')
            app.file_path = ''
            app.cloud_client = SimpleNamespace(supports_streaming=True, cancel=Mock())
            decoder = Mock(side_effect=AssertionError('Private image was decoded automatically'))
            for provider_type in (PrivateFiles, RemoteFiles):
                provider = app.file_provider = provider_type(root)
                row = provider.entry('private.png')
                with patch('mobile.files.browser_preview.callbacks', return_value=(decoder, None)):
                    app.populate_file_browser([row])
                    app.file_browser.show_tiles()
                source = app.file_browser.thumbnails
                self.assertFalse(source.enabled)
                with patch.object(provider, 'open', side_effect=AssertionError('Content was opened')):
                    self.assertEqual(source.load(row, (160, 160), lambda: False), b'')
                self.assertFalse(app.file_browser.icons)
            decoder.assert_not_called()

    def test_local_thumbnail_decoder_errors_keep_file_icon_and_cancellation_propagates(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from commonUtils.runtime.operations import OperationCancelled
        from commonUtils.runtime.resources.local import LocalFiles
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory).resolve()
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            try:
                app.loop.run_until_complete(app.show_files())
                root = app.private_root / 'Images'
                root.mkdir()
                (root / 'broken.png').write_bytes(b'Invalid PNG')
                app.file_provider = provider = LocalFiles(root)
                app.file_path = ''
                app.cloud_client = SimpleNamespace(supports_streaming=True, cancel=Mock())
                decoder = Mock(side_effect=ValueError('image exceeds decode dimensions'))
                with patch('mobile.files.browser_preview.callbacks', return_value=(decoder, None)):
                    app.populate_file_browser(provider.list())
                loader = app.file_browser.thumbnails.load
                row = provider.entry('broken.png')
                self.assertEqual(loader(row, (160, 160), lambda: False), b'')
                decoder.side_effect = OperationCancelled()
                with self.assertRaises(OperationCancelled):
                    loader(row, (160, 160), lambda: True)
                (root / 'broken.png').write_bytes(b'Replaced before decoding')
                decoder.reset_mock()
                self.assertEqual(loader(row, (160, 160), lambda: False), b'')
                decoder.assert_not_called()
                (root / 'broken.png').unlink()
                self.assertEqual(loader(row, (160, 160), lambda: False), b'')
            finally:
                app.main_window.close()
                close_loop(app.loop)

    def test_credential_cleanup_retires_private_rows_but_keeps_ordinary_choices(self):
        from types import SimpleNamespace
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory).resolve()
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            try:
                app.loop.run_until_complete(app.show_files())
                app.file_changing_location = True
                app.file_storage.items = ['Local files', 'Private fixture']
                app.file_storage.value = 'Private fixture'
                app.file_changing_location = False
                app.file_provider = SimpleNamespace(private=True)
                app.file_rows = {'private': {'name': 'secret.txt'}}
                app.clear_private_catalog()
                self.assertIsNone(app.file_provider)
                self.assertEqual(app.file_rows, {})
                self.assertTrue(app.file_browser.closed)
                self.assertEqual(app.file_storage.value, app.local_browser_root())
                self.assertNotIn('Private fixture', [row.value for row in app.file_storage.items])
            finally:
                app.main_window.close()
                close_loop(app.loop)

    def test_credential_cleanup_during_cold_local_read_preserves_picker_and_listing(self):
        from services.documents.collection_drive import CollectionFiles
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory).resolve()
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            original = CollectionFiles.list
            def restoring(provider, *args, **kwargs):
                # Restore/credential replacement can finish while local I/O runs.
                app.loop.call_soon_threadsafe(app.clear_private_catalog)
                return original(provider, *args, **kwargs)
            try:
                (app.private_root / 'LocalFiles').mkdir(exist_ok=True)
                (app.private_root / 'LocalFiles/note.txt').write_text('local fixture')
                with patch.object(CollectionFiles, 'list', restoring):
                    self.assertTrue(app.loop.run_until_complete(app.show_files(location=('Local files', ''))))
                self.assertIn('Local files', [row.value for row in app.file_storage.items])
                self.assertEqual(app.file_storage.value, 'Local files')
                self.assertFalse(app.file_browser.closed)
                self.assertEqual([entry.label for entry in app.file_browser.entries], ['note.txt'])
                rows = app.file_rows.copy()
                app.clear_private_catalog()
                self.assertEqual(app.file_rows, rows)
                self.assertFalse(app.file_browser.closed)
            finally:
                app.main_window.close()
                close_loop(app.loop)

    def test_cold_local_files_open_while_initial_cloud_restore_is_blocked(self):
        import asyncio
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory).resolve()
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            self.assertFalse(app.cloud_busy)
            self.assertIsNone(app.cloud_client)
            self.assertFalse(hasattr(app, 'cloud_view'))
            release = asyncio.Event()
            original = app.show_cloud
            def initialize(*args, **kwargs):
                original(*args, **kwargs)
                async def restore():
                    await release.wait()
                app.cloud_restore_task = asyncio.create_task(restore())
            async def exercise():
                try:
                    initialize(present=False)
                    with patch.object(app, 'show_cloud', side_effect=AssertionError('Local files must not initialize Cloud')):
                        await asyncio.wait_for(app.show_files(), 1)
                    self.assertFalse(app.cloud_restore_task.done())
                    self.assertIn('Local files', [row.value for row in app.file_storage.items])
                    self.assertIsNotNone(app.file_browser)
                finally:
                    release.set()
                    await app.cloud_restore_task
            try:
                app.loop.run_until_complete(exercise())
            finally:
                app.main_window.close()
                close_loop(app.loop)

    def test_encrypted_provider_reads_during_transfer_without_allowing_mutations(self):
        from features.rclone.localcrypt.mobile.resources import CryptFiles
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory).resolve()
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            try:
                app.show_cloud(present=False)
                app.loop.run_until_complete(app.show_files())
                provider = object.__new__(CryptFiles)
                provider.root, provider.client = Path(directory), object()
                provider.reopen = lambda: provider
                app.file_provider = provider
                app.file_rows = {'note': {'path': 'note.md', 'name': 'note.md', 'directory': False}}
                app.file_selection.items = ['note']
                app.file_selection.value = 'note'
                app.cloud_busy = app.transfer_busy = True
                with patch.object(CryptFiles, 'entry', return_value={'directory': False}), patch.object(
                        app, 'open_crypt', new_callable=AsyncMock) as opened:
                    app.loop.run_until_complete(app.read_managed_file())
                    opened.assert_awaited_once()
                    self.assertTrue(opened.call_args.kwargs['copies'].offline)
                mutation = unittest.mock.Mock()
                self.assertFalse(app.loop.run_until_complete(app.file_work(mutation)))
                mutation.assert_not_called()
                self.assertTrue(app.cloud_busy and app.transfer_busy)
                # Pulled providers carry their own namespace. Browsing and
                # editor picking must return that same object, not reconstruct
                # one from its display label and lose the association.
                label = 'Fixture - Encrypted Copy'
                app.file_roots = app.editor_storage_roots = {label: provider}
                self.assertIs(app.file_provider_for(label), provider)
                self.assertIs(app.editor_provider(label), provider)
            finally:
                app.cloud_busy = app.transfer_busy = False
                app.main_window.close()
                close_loop(app.loop)

    def test_superseded_host_ignores_late_folder_results_and_errors(self):
        import asyncio
        from threading import Event
        from commonUtils.runtime.resources.local import LocalFiles
        for failed in (False, True):
            with self.subTest(failed=failed), TemporaryDirectory() as directory:
                LogisticsMobile.storage_root = Path(directory).resolve()
                self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
                app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
                replacement = None
                started, release = Event(), Event()
                original = LocalFiles.list
                def delayed(provider, *args, **kwargs):
                    started.set()
                    if not release.wait(5):
                        raise RuntimeError('Folder fixture was not released')
                    if failed:
                        raise OSError('Late folder failure')
                    return original(provider, *args, **dict(kwargs, cancelled=lambda: False))
                async def exercise():
                    nonlocal replacement
                    app.show_cloud(present=False)
                    await app.show_files()
                    status = app.file_status.value
                    with patch.object(type(app.file_provider), 'list', new=delayed), patch.object(app, 'populate_file_browser') as publish:
                        task = asyncio.create_task(app.browse_files())
                        try:
                            for _ in range(100):
                                if started.is_set():
                                    break
                                await asyncio.sleep(.01)
                            self.assertTrue(started.is_set())
                            replacement = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
                            self.assertFalse(app.active_host)
                            body = replacement.body
                            release.set()
                            self.assertFalse(await task)
                            publish.assert_not_called()
                            self.assertEqual(app.file_status.value, status)
                            self.assertIs(replacement.body, body)
                        finally:
                            release.set()
                            await task
                try:
                    app.loop.run_until_complete(exercise())
                finally:
                    hosts = [app, *([replacement] if replacement is not None else [])]
                    for host in hosts:
                        host.main_window.close()
                    for loop in {host.loop for host in hosts}:
                        if not loop.is_closed():
                            loop.close()

    def test_local_delete_confirmation_and_save_as_retarget(self):
        class Client:
            def crypt_remotes(self): return []
            def cancel(self): pass
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory).resolve()
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics Mobile', 'io.github.ispaure.logisticsmobile')
            try:
                app.cloud_client = Client()
                app.show_cloud()
                app.loop.run_until_complete(app.show_files(location=('Local files', '')))
                root = app.private_root / 'LocalFiles'
                (root / 'remove.txt').write_text('delete fixture')
                app.loop.run_until_complete(app.browse_files())
                app.file_selection.value = next(iter(app.file_rows))
                with patch.object(app.main_window, 'dialog', AsyncMock(return_value=False)):
                    app.loop.run_until_complete(app.delete_file())
                self.assertTrue((root / 'remove.txt').exists())
                with patch.object(app.main_window, 'dialog', AsyncMock(return_value=True)):
                    app.loop.run_until_complete(app.delete_file())
                self.assertFalse((root / 'remove.txt').exists())
                app.create_chosen_document('md')
                app.editor.value = 'ordinary draft saved through provider'
                app.loop.run_until_complete(app.show_document_save_as())
                app.save_as_name.value = 'saved.md'
                app.loop.run_until_complete(app.save_text_destination())
                self.assertEqual((root / 'saved.md').read_text(), 'ordinary draft saved through provider')
                app.provider_sessions().active.crypt_text.value = 'updated at the new destination'
                app.loop.run_until_complete(app.save_crypt())
                self.assertEqual((root / 'saved.md').read_text(), 'updated at the new destination')
                app.provider_sessions().active.crypt_text.value = 'keep this draft when reopening fails'
                previous = (app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None)
                app.loop.run_until_complete(app.show_crypt_save_as())
                app.save_as_name.value = 'published-but-not-reopened.md'
                with patch('features.text_editor.documents.text_sessions.LocalTextCopies.open', side_effect=OSError('injected reopen failure')):
                    app.loop.run_until_complete(app.save_text_destination())
                self.assertEqual((root / 'published-but-not-reopened.md').read_text(), 'keep this draft when reopening fails')
                self.assertIs((app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None), previous)
                self.assertEqual(app.provider_sessions().active.crypt_text.value, 'keep this draft when reopening fails')
                self.assertIsNotNone(app.save_as_data)
                self.assertIn('was saved', app.save_as_status.value)
                app.save_as_name.value = 'changed-before-reopen.md'
                from features.text_editor.documents.text_sessions import LocalTextCopies
                original_open = LocalTextCopies.open
                def changed_open(copies, key, **kwargs):
                    (copies.provider.root / key).write_text('external replacement')
                    return original_open(copies, key, **kwargs)
                with patch.object(LocalTextCopies, 'open', changed_open):
                    app.loop.run_until_complete(app.save_text_destination())
                self.assertIs((app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None), previous)
                self.assertEqual(app.provider_sessions().active.crypt_text.value, 'keep this draft when reopening fails')
                self.assertIn('was saved', app.save_as_status.value)
                app.save_as_name.value = 'published-but-ui-failed.md'
                with patch.object(app, '_show_crypt_content', side_effect=ValueError('injected widget failure')):
                    app.loop.run_until_complete(app.save_text_destination())
                self.assertIs((app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None), previous)
                self.assertEqual(app.provider_sessions().active.crypt_text.value, 'keep this draft when reopening fails')
                self.assertIsNotNone(app.save_as_data)
                app.save_as_name.value = 'published-but-navigation-refused.md'
                with patch.object(app, 'show_view', return_value=False):
                    app.loop.run_until_complete(app.save_text_destination())
                self.assertIs((app.provider_sessions().active.crypt_reader if app.provider_sessions().active else None), previous)
                self.assertEqual(app.provider_sessions().active.crypt_text.value, 'keep this draft when reopening fails')
                app.clear_private_reader(discard=True)

            finally:
                app.main_window.close()
                close_loop(app.loop)

    def test_tap_folders_back_history_search_sort_and_failed_navigation(self):
        class Client:
            def crypt_remotes(self): return []
            def cancel(self): pass
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory).resolve()
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics Mobile', 'io.github.ispaure.logisticsmobile')
            async def check():
                app.cloud_client = Client()
                app.show_cloud()
                await app.show_files(location=('Local files', ''))
                root = app.private_root / 'LocalFiles'
                (root / 'books').mkdir()
                (root / 'books/page2.md').write_text('two')
                (root / 'books/page10.md').write_text('ten ten')
                await app.browse_files()
                browser = app.file_browser
                folder = next(entry for entry in browser.entries if entry.container)
                await browser.activate_entry(folder)
                self.assertEqual(app.file_path, 'books')
                self.assertTrue(browser.back_button.enabled)
                self.assertEqual([entry.label for entry in browser.entries], ['page2.md', 'page10.md'])
                browser.sort.value = 'Size largest'
                self.assertEqual([entry.label for entry in browser.entries], ['page10.md', 'page2.md'])
                first = browser.entries[0]
                await browser.activate_entry(first)
                browser.search.value = 'PAGE2'
                while browser.tasks:
                    await __import__('asyncio').gather(*tuple(browser.tasks))
                self.assertEqual([entry.label for entry in browser.entries], ['page2.md'])
                with self.assertRaises(ValueError):
                    app.selected_file()
                await browser.back_button.on_press()
                self.assertEqual(app.file_path, '')
                self.assertEqual(browser.search.value, '')
                self.assertFalse(browser.back_button.enabled)
                folder = next(entry for entry in browser.entries if entry.container)
                await browser.activate_entry(folder)
                (root / 'books/sub').mkdir()
                (root / 'books/sub/nested.md').write_text('nested')
                browser.search_button.on_press()
                browser.search.value = 'nested'
                while browser.tasks:
                    await __import__('asyncio').gather(*tuple(browser.tasks))
                self.assertEqual([entry.label for entry in browser.entries], ['nested.md'])
                self.assertEqual(browser.entries[0].payload['path'], 'books/sub/nested.md')
                await browser.activate_entry(browser.entries[0])
                self.assertEqual(app.selected_file()[1], 'books/sub/nested.md')
                browser.close_search_button.on_press()
                old_history = list(browser.history.locations)
                # Failed directory loads leave the existing listing and history usable.
                app.file_location.value = 'missing'
                self.assertFalse(await app.browse_files())
                self.assertEqual(app.file_path, 'books')
                self.assertEqual(app.file_location.value, 'books')
                self.assertEqual(browser.history.locations, old_history)
                await app.show_editor_browser('open')
                editor = app.editor_browser
                folder = next(entry for entry in editor.entries if entry.container)
                await editor.activate_entry(folder)
                self.assertEqual(app.picker_folder.value, 'books')
                editor.search.value = 'page10'
                editor.render()  # Tap a row from the rendered query snapshot.
                await editor.activate_entry(editor.entries[0])
                self.assertEqual(app.save_as_name.value, 'page10.md')
                await editor.back_button.on_press()
                self.assertEqual(app.picker_folder.value, '')
                await browser.close()
                await editor.close()
            try:
                app.loop.run_until_complete(check())
            finally:
                app.main_window.close()
                close_loop(app.loop)
