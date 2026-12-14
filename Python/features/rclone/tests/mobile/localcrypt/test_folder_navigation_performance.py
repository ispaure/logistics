"""Navigation work stays bounded without weakening local resource boundaries."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.EXTENDED
import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from services.documents.collection_drive import CollectionFiles
from features.rclone.localcrypt.mobile.resources import CryptFiles
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.runtime.resources.local import LocalFiles
from mobile.app.application import LogisticsMobile


class FolderNavigationTests(unittest.TestCase):
    def folder_app(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        LogisticsMobile.storage_root = Path(directory.name)
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, app.loop)
        self.addCleanup(app.main_window.close)
        app.show_cloud(present=False)
        return app

    def test_source_round_trip_reuses_native_rows_and_renders_once(self):
        app = self.folder_app()
        app.cloud_client = SimpleNamespace(generation=0, cancel=lambda: None, package_records=[
            dict(package_name='Personal.zip', remotes=['Drive']),
            dict(package_name='Session network shares', remotes=['Mac'])])
        app.set_loaded_remote_names(['Drive', 'Mac'])
        app.remember_credential_association('Personal.zip', ['Drive'], session_only=True)
        app.remember_credential_association('Session network shares', ['Mac'], session_only=True)
        app.show_workspaces()
        local = app.folder_buttons['All files']
        app.change_folder_source('rclone')
        cloud = app.folder_buttons['Drive']
        app.folder_credential.value = 'Personal'
        with patch.object(app, 'update_folder_list', wraps=app.update_folder_list) as render:
            app.change_folder_source('Network shares')
            self.assertEqual(render.call_count, 1)
        server = app.folder_buttons['Mac']
        for source, name, button in [('Local', 'All files', local),
                                      ('rclone', 'Drive', cloud),
                                      ('Network shares', 'Mac', server)]:
            app.change_folder_source(source)
            self.assertIs(app.folder_buttons[name], button)
        self.assertLessEqual(len(app.folder_tab_views), 3)

    def test_tab_rows_refresh_in_place_after_local_and_credential_changes(self):
        app = self.folder_app()
        app.cloud_remote.items = ['Secret']
        app.cloud_crypt_remotes = {'Secret'}
        app.show_workspaces()
        app.change_folder_source('rclone')
        unlocked = app.folder_buttons['Secret']
        self.assertIn('unlocked', unlocked.accessible_name)
        app.change_folder_source('Local')
        (app.private_root / 'LocalFiles' / 'New folder').mkdir(parents=True)
        app.change_folder_source('rclone')
        app.change_folder_source('Local')
        self.assertNotIn('New folder', app.folder_buttons)
        app.remember_credential_association('Personal.zip', ['Secret'], session_only=True)
        retained = patch.object(app, 'retained_credential_associations', return_value=[
            dict(zip='Personal.zip', remotes=['Secret'], crypt_remotes=['Secret'])])
        retained.start()
        self.addCleanup(retained.stop)
        app.cloud_remote.items = []
        app.change_folder_source('rclone')
        self.assertIn('Secret', app.folder_buttons)
        self.assertEqual(app.folder_buttons['Secret'].parent.children[0].control_icon, 'folder_locked')
        # Retained metadata keeps the known connection available for unlock.
        app.cloud_remote.items = ['Secret']
        app.update_folder_list(app.folder_choices())
        restored = app.folder_buttons['Secret']
        self.assertEqual(restored.parent.children[0].control_icon, 'folder_unlocked')
        choices = app.folder_picker_choices
        choices['Secret']['name'] = 'Renamed'
        app.update_folder_list(choices)
        self.assertIs(app.folder_buttons['Secret'], restored)
        self.assertEqual(app.folder_picker_choices['Secret']['name'], 'Renamed')

    def test_large_encrypted_tab_reads_credential_state_a_constant_number_of_times(self):
        app = self.folder_app()
        names = [f'Server-Library-{index}' for index in range(120)]
        app.cloud_remote.items = names
        app.cloud_crypt_remotes = set(names)
        app.show_workspaces()
        choices = app.folder_picker_choices
        app.folder_source = 'rclone'
        with patch.object(app, 'loaded_remote_names', wraps=app.loaded_remote_names) as loaded, patch.object(
                app, 'retained_credential_associations', wraps=app.retained_credential_associations) as retained:
            app.update_folder_list(choices)
            self.assertEqual(len(app.folder_buttons), 120)
            self.assertEqual(loaded.call_count, 1)
            self.assertLessEqual(retained.call_count, 3)
        with patch('mobile.workspaces.folder_actions.toga.Button', side_effect=AssertionError('Rebuilt tab')):
            app.update_folder_list(choices)

    def test_remote_metadata_publications_do_not_rebuild_unchanged_local_rows(self):
        app = self.folder_app()
        for name in ('Team-Books', 'Team-Notes'):
            (app.private_root / 'LocalFiles' / name).mkdir(parents=True, exist_ok=True)
        app.show_workspaces()
        rows = dict(app.folder_buttons)
        content = app.folder_list.children[0]
        previous = app.folder_picker_choices
        app.cloud_remote.items = ['RemoteOnly']
        app.remember_credential_association('Cloud.zip', ['RemoteOnly'], session_only=True)
        with patch('mobile.workspaces.folder_actions.toga.Button', side_effect=AssertionError('Rebuilt unchanged rows')):
            # Tab entry can see old discovery choices with new credential state,
            # followed by the worker's newer choices. Neither changes Local.
            app.update_folder_list(previous)
            app.update_folder_list(app.folder_choices())
        self.assertIs(app.folder_list.children[0], content)
        for name, button in rows.items():
            self.assertIs(app.folder_buttons[name], button)

    def test_folder_add_remove_preserves_sibling_controls_and_literal_names(self):
        app = self.folder_app()
        base = app.private_root / 'LocalFiles'
        for name in ('Team-Books', 'Team-Notes'):
            (base / name).mkdir(parents=True, exist_ok=True)
        app.show_workspaces()
        received, shared = app.folder_buttons['Received Files'], app.folder_buttons['All files']
        self.assertFalse(app.folder_tree_buttons)
        for add in (True, False):
            folder = base / 'Team-Comics'
            folder.mkdir() if add else folder.rmdir()
            app.update_folder_list(app.folder_choices())
            self.assertEqual(set(app.folder_buttons), {'Received Files', 'All files'})
            self.assertIs(app.folder_buttons['Received Files'], received)
            self.assertIs(app.folder_buttons['All files'], shared)

    def test_collection_snapshot_matches_rows_with_constant_location_checks(self):
        with TemporaryDirectory() as root:
            provider = CollectionFiles(root)
            (provider.root / 'folder').mkdir()
            (provider.root / '.hidden').write_text('hidden')
            for index in range(120):
                (provider.root / f'{index}.txt').write_text(str(index))
            expected = LocalFiles.list(provider)
            from services.documents import collection_drive as storage_location
            with patch.object(storage_location, 'collection_path', wraps=storage_location.collection_path) as locate:
                self.assertEqual(provider.list(), expected)
                self.assertLessEqual(locate.call_count, 3)

    def test_device_folder_snapshot_bounds_collection_reads_and_preserves_guards(self):
        from mobile.files.local_sources import DeviceFiles
        from services.documents import collection_drive as storage_location
        with TemporaryDirectory() as root:
            provider = DeviceFiles(root)
            folder = provider.folders[0]
            for index in range(120):
                (provider.root / folder / f'{index}.txt').write_text(str(index))
            expected = LocalFiles.list(provider, folder)
            with patch.object(storage_location, 'collection_base', wraps=storage_location.collection_base) as locate:
                self.assertEqual(provider.list(folder), expected)
                self.assertLessEqual(locate.call_count, 3)
            private = provider.root / 'private'
            private.mkdir()
            with self.assertRaisesRegex(ValueError, 'private app storage'):
                provider.list('private')
            linked = provider.root / folder / 'linked.txt'
            linked.symlink_to(provider.root / folder / '0.txt')
            with self.assertRaisesRegex(ValueError, 'Linked storage'):
                provider.list(folder)
            linked.unlink()
            with self.assertRaises(OperationCancelled):
                provider.list(folder, cancelled=lambda: True)

    def test_collection_listing_rejects_linked_files_and_checks_cancellation(self):
        with TemporaryDirectory() as root:
            provider = CollectionFiles(root)
            target = provider.root / 'original.txt'
            target.write_text('test')
            linked = provider.root / 'link.txt'
            for make in (lambda: linked.symlink_to(target), lambda: os.link(target, linked)):
                make()
                with self.assertRaises(ValueError):
                    provider.list()
                linked.unlink()
            with self.assertRaises(OperationCancelled):
                provider.list(cancelled=lambda: True)

    def test_collection_listing_respects_nested_protected_roots(self):
        from commonUtils.filesystem.local_access import protect_local_root
        with TemporaryDirectory() as root:
            provider = CollectionFiles(root)
            protected = provider.root / 'private'
            protected.mkdir()
            release = protect_local_root(self, protected, 'Private resource')
            try:
                with self.assertRaisesRegex(PermissionError, 'Private resource'):
                    provider.list()
            finally:
                release()

    def test_localcrypt_names_cross_native_boundary_in_bounded_batches(self):
        class Client:
            generation = 0

            def __init__(self):
                self.batches = []
            def request(self, action, **values):
                if action == 'crypt_path':
                    return dict(identity='a' * 64, path=values['path'])
                if action == 'crypt_paths':
                    self.batches.append(values['entries'])
                    return [item['path'] for item in values['entries']]
                raise AssertionError(action)
        with TemporaryDirectory() as root:
            client = Client()
            provider = CryptFiles(root, client, 'Secret')
            for index in range(600):
                (provider.root / f'{index}.txt').write_text('ciphertext fixture')
            (provider.root / 'unfinished.12345678.partial').write_text('partial')
            rows = provider.list()
            self.assertEqual(len(rows), 600)
            self.assertEqual(len(client.batches), 3)
            self.assertTrue(all(0 < len(batch) <= 256 for batch in client.batches))
            self.assertCountEqual([item['path'] for batch in client.batches for item in batch],
                                  [f'{index}.txt' for index in range(600)])
            self.assertTrue(all(row['revision'] for row in rows))

    def test_private_listing_rejects_replaced_client_even_with_same_generation(self):
        from mobile.files.manager.files_ui import FilesUI
        from contextlib import nullcontext
        host = SimpleNamespace(active_host=True, cloud_client=SimpleNamespace(generation=1),
            file_browser=SimpleNamespace(population_paused=nullcontext),
            file_storage=SimpleNamespace(value='Private'), file_location=SimpleNamespace(value=''),
            populate_file_browser=Mock())
        def listing(*args, **kwargs):
            host.cloud_client = SimpleNamespace(generation=1)
            return []
        provider = SimpleNamespace(private=True, relative=lambda path: path, list=listing)
        host.file_provider_for = lambda label: provider
        self.assertFalse(asyncio.run(FilesUI.browse_local_during_transfer(host, '')))
        host.populate_file_browser.assert_not_called()

    def test_navigation_does_not_refresh_global_ui_or_wait_for_thumbnails(self):
        with TemporaryDirectory() as root:
            LogisticsMobile.storage_root = Path(root)
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            async def check():
                app.show_cloud(present=False)
                await app.show_files(location=('Local files', ''))
                folder = app.file_provider.root / 'books'
                folder.mkdir()
                (folder / 'page.jpg').write_bytes(b'preview fixture')
                app.file_location.value = 'books'
                release = asyncio.Event()
                async def delayed_thumbnail(*args):
                    await release.wait()
                with patch.object(app, 'set_cloud_busy') as busy, patch.object(app, 'refresh_downloads') as downloads, patch.object(
                        app.file_browser, '_load_thumbnail', side_effect=delayed_thumbnail):
                    self.assertTrue(await asyncio.wait_for(app.browse_files(), 2))
                    self.assertEqual(app.file_path, 'books')
                    self.assertEqual(app.file_status.value, '')
                    header = app.file_browser.location_bar
                    self.assertEqual(header.caption.children, [header.folder_name, header.storage_identity])
                    busy.assert_not_called()
                    downloads.assert_not_called()
                    release.set()
                    await app.file_browser.close()
            try:
                app.loop.run_until_complete(check())
            finally:
                app.main_window.close()
                close_loop(app.loop)
