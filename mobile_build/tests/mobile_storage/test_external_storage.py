"""External folders stay separate from the managed collection and retain their access rules."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from commonUtils.runtime.operations import OperationCancelled
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.mutations import move_resource
from commonUtils.runtime.resources.provider import capabilities
from mobile.files.external import ExternalLocations, Volume
from mobile.files.manager.browsing import FileBrowsing
from mobile.files.operations import FileDestination, FileOperationRequest
from mobile.documents.pickers.editor_picker.storage_choices import PickerStorageChoices


class DriveTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.phone = self.base / 'phone'
        self.drive = self.base / 'disk'
        self.drive.mkdir()
        self.phone.mkdir()
        self.locations = ExternalLocations()
        self.addCleanup(self.locations.close)
        self.app = SimpleNamespace(_impl=None, private_root=self.phone, _external_locations=self.locations,
                                   feature_enabled=lambda name: False)
        self.app.ordinary_file_roots = lambda **kw: FileBrowsing.ordinary_file_roots(self.app, **kw)

    def attach(self, **kwargs):
        self.locations.refresh([Volume('USB', self.drive, **kwargs)])
        return next(iter(self.locations.roots.values()))

    def test_browse_create_move_both_directions_and_save_picker_without_cloud(self):
        disk = self.attach()
        local = LocalFiles(self.phone)
        local.create_file('log.txt', BytesIO(b'message'))
        disk.mkdir('Trip')
        move_resource(local, 'log.txt', disk, 'Trip/log.txt')
        self.assertEqual(disk.list('Trip')[0]['name'], 'log.txt')
        self.assertFalse((self.phone / 'log.txt').exists())
        picker = PickerStorageChoices()
        picker.app = self.app
        picker.destination_storage(SimpleNamespace(kind='download'))
        self.assertIn(disk, picker.editor_storage_roots.values())
        self.assertEqual(picker.initial_location((disk, 'Trip')), (disk.label, 'Trip'))
        picker.creation_storage()
        self.assertIs(picker.editor_storage_roots[disk.label], disk)
        move_resource(disk, 'Trip/log.txt', local, 'return.txt')
        self.assertEqual((self.phone / 'return.txt').read_bytes(), b'message')
        self.assertEqual(disk.list('Trip'), [])

    def copy_request(self, disk, *, data=b'0123456789abcdef' * 131072):
        local = LocalFiles(self.phone)
        (self.phone / 'report.txt').write_bytes(data)
        return FileOperationRequest('copy-to', local, 'report.txt', 'report.txt',
                                    FileDestination(None, None, disk, None),
                                    expected_revision=local.entry('report.txt')['revision'])

    def test_drive_space_and_filesystem_reject_incompatible_transfer_before_staging(self):
        from mobile.files.drive_info import mounted_format, preflight
        volume = self.attach(filesystem='vfat')
        self.assertEqual(mounted_format(self.drive, 'A', [
            f'1 1 0:1 / {self.drive} x - fuse x', '2 1 0:1 / /mnt/media_rw/A x - exfat x']), 'exfat')
        with self.assertRaisesRegex(ValueError, 'FAT'):
            preflight(volume, 'large', {'': dict(directory=False, size=2**32)})
        with self.assertRaisesRegex(ValueError, 'Rename'):
            preflight(volume, 'folder', {'a/b?.txt': dict(directory=False, size=5)})
        with patch('mobile.files.drive_info.shutil.disk_usage', return_value=SimpleNamespace(free=2)):
            with self.assertRaisesRegex(OSError, 'Not enough space'):
                self.copy_request(volume, data=b'large').execute(lambda: False)
        self.assertEqual(list(self.drive.iterdir()), [])

    def test_new_changed_and_destination_only_backup_items_and_stale_preview(self):
        from mobile.files.backup import compare, publish
        src, dest = self.attach(), LocalFiles(self.phone)
        for folder in (self.drive, self.phone):
            (folder / 'notes').mkdir()
            (folder / 'notes/same').write_bytes(b'a')
        (self.drive / 'notes/new').write_bytes(b'new')
        (self.drive / 'notes/different').write_bytes(b'AB')
        (self.phone / 'notes/different').write_bytes(b'CD')
        (self.phone / 'notes/extra').write_bytes(b'keep')

        def preview():
            return compare(src, 'notes', src.entry('notes')['revision'], dest, 'notes', lambda: False)

        def apply(plan, update=True):
            publish(plan, src, 'notes', dest, 'notes', update, lambda: False, lambda **kw: None)

        plan = preview()
        self.assertEqual(plan.changed, ('different',))
        self.assertEqual(plan.added, ('new',))
        self.assertIn('1 only at destination', plan.summary())
        apply(plan, False)
        self.assertEqual((self.phone / 'notes/different').read_bytes(), b'CD')
        with self.assertRaisesRegex(ValueError, 'changed'):
            apply(plan)
        apply(preview())
        self.assertFalse(preview().changed)
        self.assertEqual((self.phone / 'notes/extra').read_bytes(), b'keep')
        self.assertEqual((self.phone / 'notes/different').read_bytes(), b'AB')
        with self.assertRaisesRegex(ValueError, 'outside'):
            compare(src, 'notes', src.entry('notes')['revision'], src, 'notes/sub', lambda: False)

    def test_archive_create_extract_and_read_only_drive_policy(self):
        from features.archives.mobile.operations import ArchiveItem, create_archive, extract_archive, output_path
        disk = self.attach()
        (self.drive / 'note.txt').write_bytes(b'note')
        item = ArchiveItem.from_row(disk, disk.entry('note.txt'))
        create_archive((item,), disk, '', 'trip', 'zip', self.phone, lambda: False)
        item = ArchiveItem.from_row(disk, disk.entry('trip.zip'))
        extract_archive(item, disk, '', 'extracted', lambda: False)
        self.assertEqual((self.drive / 'extracted/note.txt').read_bytes(), b'note')
        with self.assertRaises(PermissionError):
            output_path(self.attach(read_only=True), '', 'bad')

    def test_direct_remote_upload_uses_only_selected_path_and_generation(self):
        from features.rclone.remote.mobile.uploads import upload
        disk = self.attach(read_only=True)
        (self.drive / 'note.txt').write_bytes(b'original')
        client = Mock(generation=2, supports_download_streams=False)
        client.request.return_value = 1
        entries = (('note.txt', disk.entry('note.txt')['revision']),)
        with patch('features.rclone.transfers.mobile.transport.mirror_progress', return_value={}):
            result = upload(disk, entries, 'Cloud', 'identity', 'backup', client, 2, lambda: False, Mock())
        self.assertEqual(result.operation, 'upload')
        call = client.request.call_args
        self.assertEqual(call.args, ('upload_item',))
        self.assertEqual(call.kwargs['local_path'], str(self.drive / 'note.txt'))
        self.assertEqual(call.kwargs['path'], 'backup/note.txt')
        with self.assertRaisesRegex(ValueError, 'connection changed'):
            upload(disk, entries, 'Cloud', 'identity', 'backup', client, 1, lambda: False, Mock())
        self.assertFalse(list(self.phone.iterdir()))

    def test_cancel_after_streaming_starts_never_publishes_or_leaks_staging(self):
        disk = self.attach()
        request = self.copy_request(disk)
        updates = []
        with self.assertRaises(OperationCancelled):
            request.execute(lambda: bool(updates), progress=lambda **info: updates.append(info))
        self.assertEqual(updates[0]['phase'], 'Copying')
        self.assertGreater(updates[0]['done'], 0)
        self.assertEqual(updates[0]['total'], 2 * 1024 * 1024)
        self.assertEqual(list(self.drive.iterdir()), [])
        self.assertEqual((self.phone / 'report.txt').stat().st_size, 2 * 1024 * 1024)

    def test_full_drive_and_corrupt_writes_never_publish_a_partial_folder(self):
        from services.documents.mutations import copy_document_tree
        disk = self.attach()
        local = LocalFiles(self.phone)
        local.mkdir('folder')
        local.create_file('folder/file', BytesIO(b'original'))
        create = disk.create_file
        for fail in (True, False):
            def write(path, stream, **kwargs):
                if fail:
                    raise OSError(28, 'No space left on device')
                create(path, BytesIO(b'altered!'), **kwargs)
            with self.subTest(full=fail), patch.object(disk, 'create_file', side_effect=write):
                with self.assertRaisesRegex((ValueError, OSError), 'No space|verification failed'):
                    copy_document_tree(local, 'folder', 'destination', destination=disk)
                self.assertEqual(list(self.drive.iterdir()), [])
                self.assertEqual((self.phone / 'folder' / 'file').read_bytes(), b'original')

    def test_collision_and_changed_source_are_refused_before_a_copy_starts(self):
        disk = self.attach()
        request = self.copy_request(disk)
        existing = self.drive / 'report.txt'
        existing.write_text('keep')
        with patch.object(disk, 'create_file', side_effect=AssertionError('unnecessary write')):
            with self.assertRaises(FileExistsError):
                request.execute(lambda: False)
            self.assertEqual(existing.read_text(), 'keep')
            existing.unlink()
            (self.phone / 'report.txt').write_text('new')
            with self.assertRaisesRegex(ValueError, 'changed'):
                request.execute(lambda: False)
        self.assertEqual(list(self.drive.iterdir()), [])

    def test_late_name_collision_preserves_both_files_and_discards_stage(self):
        disk = self.attach()
        request = self.copy_request(disk, data=b'source')
        publish = disk.rename
        def race(stage, target):
            (self.drive / target).write_text('other writer')
            publish(stage, target)
        with patch.object(disk, 'rename', side_effect=race), self.assertRaises(FileExistsError):
            request.execute(lambda: False)
        self.assertEqual([p.name for p in self.drive.iterdir()], ['report.txt'])
        self.assertEqual((self.drive / 'report.txt').read_text(), 'other writer')
        self.assertEqual((self.phone / 'report.txt').read_text(), 'source')

    def test_cross_drive_move_never_removes_the_source_after_loss_at_publication(self):
        disk = self.attach()
        request = self.copy_request(disk, data=b'source')
        from services.documents.collection_drive import MobileLocalFiles
        publish = MobileLocalFiles.rename
        def detach(provider, source, destination):
            publish(provider, source, destination)
            provider.disconnect()
        with patch.object(MobileLocalFiles, 'rename', detach), self.assertRaisesRegex(OSError, 'Reconnect'):
            move_resource(request.provider, request.path, disk, request.target)
        self.assertEqual((self.phone / 'report.txt').read_text(), 'source')
        self.assertEqual((self.drive / 'report.txt').read_text(), 'source')

    def test_overlapping_folders_and_unapproved_plaintext_are_refused(self):
        from services.documents.mutations import copy_document_tree
        disk = self.attach()
        request = self.copy_request(disk, data=b'private')
        with patch.object(request.provider, 'private', True), self.assertRaisesRegex(PermissionError, 'unencrypted'):
            request.execute(lambda: False)
        self.assertFalse(list(self.drive.iterdir()))
        disk.mkdir('inside')
        nested = LocalFiles(self.drive / 'inside')
        with self.assertRaisesRegex(ValueError, 'outside'):
            copy_document_tree(disk, 'inside', 'subfolder', destination=nested)
        self.assertEqual(disk.list('inside'), [])

    def test_stale_grant_cannot_write_a_replacement_at_the_same_path(self):
        disk = self.attach()
        self.drive.rename(self.base / 'removed')
        self.drive.mkdir()
        with self.assertRaisesRegex(OSError, 'Reconnect'):
            disk.create_file('bad', BytesIO(b'wrong disk'))
        refreshed = self.attach()
        self.assertIsNot(refreshed, disk)
        with self.assertRaises(OSError):
            disk.list()
        self.assertFalse(list(self.drive.iterdir()))

    def test_managed_roots_and_symlinks_cannot_be_entered(self):
        disk = self.attach()
        for name in ('Logistics', 'Android'):
            (self.drive / name).mkdir()
            with self.assertRaises(ValueError):
                disk.entry(name)
        self.assertEqual(disk.list(), [])
        (self.drive / 'linked').symlink_to(self.phone, target_is_directory=True)
        with self.assertRaises(ValueError):
            disk.transfer_location('linked/hidden')
        with self.assertRaises(ValueError):
            disk.transfer_location('../outside')

    def test_read_only_drive_is_a_source_and_never_a_destination(self):
        (self.drive / 'file.txt').write_text('available')
        disk = self.attach(read_only=True)
        self.assertFalse(capabilities(disk).create)
        self.assertEqual(disk.entry('file.txt')['size'], 9)
        with self.assertRaises(PermissionError):
            disk.mkdir('no')
        picker = PickerStorageChoices()
        picker.app = self.app
        picker.creation_storage()
        self.assertNotIn(disk, picker.editor_storage_roots.values())
        picker.destination_storage(SimpleNamespace(kind='download'))
        self.assertNotIn(disk, picker.editor_storage_roots.values())
        self.assertIn(disk, self.app.ordinary_file_roots().values())

    def test_ios_grants_balance_on_duplicate_denial_disconnect_and_teardown(self):
        url = Mock(path=str(self.drive))
        url.startAccessingSecurityScopedResource.return_value = True
        disk = self.locations.attach_url(url)
        self.assertIs(self.locations.attach_url(url), disk)
        url.stopAccessingSecurityScopedResource.assert_called_once()
        denied = Mock(path=str(self.phone))
        denied.startAccessingSecurityScopedResource.return_value = False
        with self.assertRaises(PermissionError):
            self.locations.attach_url(denied)
        denied.stopAccessingSecurityScopedResource.assert_not_called()
        self.locations.disconnect(disk.label)
        with self.assertRaises(OSError):
            disk.list()
        self.assertEqual(url.stopAccessingSecurityScopedResource.call_count, 2)
        self.locations.attach_url(url)
        self.locations.close()
        self.locations.close()
        self.assertEqual(url.stopAccessingSecurityScopedResource.call_count, 3)

    def test_invalid_ios_path_releases_scope_without_opening_the_working_directory(self):
        for path in ('', None, 'relative'):
            url = Mock(path=path)
            with self.assertRaisesRegex(ValueError, 'folder path'):
                self.locations.attach_url(url)
            url.stopAccessingSecurityScopedResource.assert_called_once_with()

    def test_ios_cannot_regrant_a_parent_or_child_of_internal_storage(self):
        for folder, internal in ((self.drive, self.drive / 'private'), (self.drive, self.base)):
            url = Mock(path=str(folder))
            with self.assertRaisesRegex(ValueError, 'existing location'):
                self.locations.attach_url(url, excluded=(internal,))
            url.stopAccessingSecurityScopedResource.assert_called_once_with()
        self.assertFalse(self.locations.roots)

    def test_pending_drive_picker_rejects_revocation_and_changed_volume_id(self):
        from mobile.files.external import refresh_android
        self.app._impl = type('App', (), {'__module__': 'toga_android.app'})()
        original = self.attach(uuid='A')
        with patch('mobile.settings.storage.removable_volumes', return_value=[Volume('USB', self.drive, uuid='B')]):
            refresh_android(self.app)
        with self.assertRaises(OSError):
            original.require_connected()
        second = self.locations.roots[original.label]
        with patch('mobile.settings.storage.removable_volumes', side_effect=RuntimeError('revoked')):
            picker = PickerStorageChoices()
            picker.app = self.app
            picker.creation_storage()
            self.assertNotIn(original.label, picker.editor_storage_roots)
            with self.assertRaisesRegex(OSError, 'list drives'):
                refresh_android(self.app, required=True)
        with self.assertRaises(OSError):
            second.require_connected()

    def test_same_named_drives_keep_separate_roots_across_refresh(self):
        a, b = Volume('USB', self.drive), Volume('USB', self.phone)
        self.locations.refresh([a, b])
        previous = dict(self.locations.roots)
        self.assertEqual(len(previous), 2)
        self.locations.refresh([b, a])
        self.assertEqual(self.locations.roots, previous)
        self.locations.refresh([])
        self.assertFalse(self.locations.roots)
        for provider in previous.values():
            with self.assertRaises(OSError):
                provider.list()


class DriveChooserTests(unittest.IsolatedAsyncioTestCase):
    async def test_remembered_folder_requires_matching_drive_and_can_be_forgotten(self):
        from mobile.workspaces.drive_actions import Shortcuts, reconnect
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / 'notes').mkdir()
            store = Shortcuts(root)
            item = store.pin('android', 'notes', 'FIRST')
            self.assertEqual(Shortcuts(root).items, [item])
            roots = ExternalLocations()
            roots.refresh([Volume('USB', root, uuid='SECOND')])
            with self.assertRaisesRegex(OSError, 'Reconnect'):
                await reconnect(None, item, roots.roots, lambda: True)
            roots.refresh([Volume('USB', root, uuid='FIRST')])
            provider, path = await reconnect(None, item, roots.roots, lambda: True)
            self.assertEqual(provider.root / path, root / 'notes')
            with self.assertRaises(ValueError):
                store.pin('android', '../other', 'FIRST')
            store.remove(item['id'])
            self.assertFalse(Shortcuts(root).items)

    async def test_android_requires_explicit_grant_and_clears_revoked_roots(self):
        from mobile.files.external import locations
        from mobile.workspaces.external import open_external
        app = SimpleNamespace(_impl=type('App', (), {'__module__': 'toga_android.app'})(),
                              main_window=Mock(), active_host=True, navigation_generation=7,
                              allow_collection_storage=Mock(), show_files=AsyncMock())
        with TemporaryDirectory() as folder:
            inventory = locations(app)
            inventory.refresh([Volume('USB', Path(folder))])
            previous = next(iter(inventory.roots.values()))
            with (patch('mobile.settings.storage.all_files_allowed', return_value=False),
                  patch('mobile.workspaces.external.confirm', side_effect=[False, True])):
                await open_external(app)
                self.assertTrue(previous.disconnected)
                app.allow_collection_storage.assert_not_called()
                await open_external(app)
                app.allow_collection_storage.assert_called_once_with()
            with (patch('mobile.settings.storage.all_files_allowed', return_value=True),
                  patch('mobile.settings.storage.android_sdk', return_value=36),
                  patch('mobile.settings.storage.removable_volumes', return_value=[]),
                  patch('mobile.workspaces.external.message', new=AsyncMock()) as message):
                await open_external(app)
                self.assertIn('No external storage', message.await_args.args[1])
            app.show_files.assert_not_awaited()

    async def test_picker_result_after_navigation_never_opens_a_stale_location(self):
        from mobile.workspaces.external import open_external
        app = SimpleNamespace(active_host=True, navigation_generation=7, show_files=AsyncMock())
        async def change_screen(host, valid):
            self.assertTrue(valid())
            host.navigation_generation += 1
            return Mock()
        with patch('mobile.workspaces.external.choose_external', side_effect=change_screen):
            await open_external(app)
        app.show_files.assert_not_awaited()
