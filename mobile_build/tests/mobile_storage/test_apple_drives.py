"""iOS drive discovery, reconnect and scoped folder access."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = 'Marc-André Voyer'
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from commonUtils.testing.stages import TestStage
from mobile.files import apple_drives
from mobile.files.apple_drives import Access, Drive, inspect_folders
from mobile.files.external import locations
from mobile.settings.external_storage import forget_access
from mobile.workspaces.external_tab import ExternalTab, drive_rows, picker_drives

TEST_STAGE = TestStage.REGRESSION


class AppleDrivesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.private = self.root / 'private'
        self.private.mkdir()
        self.disk = self.root / 'Pictures'
        self.disk.mkdir()
        self.url = Mock(path=str(self.disk))
        self.url.startAccessingSecurityScopedResource.return_value = True
        self.url.resourceValuesForKeys_error_.return_value.objectForKey.return_value = 'A'
        self.url.bookmarkDataWithOptions_includingResourceValuesForKeys_relativeToURL_error_.return_value.\
            base64EncodedStringWithOptions.return_value = 'YWJj'
        self.app = NS(private_root=self.private, navigation_generation=4, show_files=AsyncMock())
        self.store = Access(self.private)
        self.provider = locations(self.app).attach_url(self.url)
        self.addCleanup(locations(self.app).close)
        self.key = self.store.remember(self.provider)
        self.tab = NS(app=self.app, selected=lambda: True, opening=False)

    def test_grants_are_private_deduplicated_and_never_merge_by_label(self):
        self.assertEqual(self.key, self.store.remember(self.provider))
        item, = self.store.items()
        self.assertNotIn(str(self.disk), self.store.path.read_text())
        self.assertEqual(item['volume'], 'a')
        rows = drive_rows((Drive('Pictures', 'a'), Drive('Pictures', 'b')),
                          [(self.key, 'Pictures', 'a')], locations(self.app).roots)
        self.assertEqual(rows, (('open', self.provider.label, 'Pictures'), ('grant', 'b', 'Pictures')))
        self.assertEqual(drive_rows([], [], {}), ())
        self.store.path.write_text('[{}]')
        with self.assertRaises(ValueError):
            self.store.items()

    def test_discovery_balances_temporary_access_after_denial_unplug_and_volume_change(self):
        with patch.dict('sys.modules', {'rubicon.objc.runtime': NS(autoreleasepool=nullcontext)}), \
                patch.object(apple_drives, 'resolve', return_value=(self.url, False)):
            items = self.store.items()
            self.assertEqual(inspect_folders(items), ((self.key, 'Pictures', 'a'),))
            self.url.resourceValuesForKeys_error_.return_value.objectForKey.return_value = 'B'
            self.assertFalse(inspect_folders(items))
            self.disk.rmdir()
            self.url.resourceValuesForKeys_error_.return_value.objectForKey.return_value = 'A'
            available, gone = ExternalTab.scan(items, locations(self.app).roots)
            self.assertEqual((available, gone), ((), [self.provider.label]))
            self.url.startAccessingSecurityScopedResource.return_value = False
            self.assertFalse(inspect_folders(items))
        self.assertEqual(self.url.stopAccessingSecurityScopedResource.call_count, 3)
        self.assertEqual(self.url.startAccessingSecurityScopedResource.call_count, 5)

    async def test_available_drive_is_listed_once_without_holding_scope_or_prompting(self):
        with patch.dict('sys.modules', {'rubicon.objc.runtime': NS(autoreleasepool=nullcontext)}), \
                patch.object(apple_drives, 'resolve', return_value=(self.url, False)):
            self.assertEqual(await picker_drives(self.app, writable=True), {self.provider.label: self.provider})
            locations(self.app).close()
            available = await picker_drives(self.app, writable=True)
            self.assertEqual(available, {self.provider.label: apple_drives.SavedFolder(self.key)})
            self.assertEqual(self.url.startAccessingSecurityScopedResource.call_count,
                             self.url.stopAccessingSecurityScopedResource.call_count)
            with patch.object(apple_drives.os, 'access', return_value=False):
                self.assertFalse(await picker_drives(self.app, writable=True))
                self.assertEqual(await picker_drives(self.app, writable=False), available)
            self.disk.rmdir()
            self.assertFalse(await picker_drives(self.app, writable=False))
            self.assertEqual(self.store.items()[0]['id'], self.key)

    async def test_unplugged_active_folder_and_changed_volume_do_not_appear_in_pickers(self):
        with patch.dict('sys.modules', {'rubicon.objc.runtime': NS(autoreleasepool=nullcontext)}), \
                patch.object(apple_drives, 'resolve', return_value=(self.url, False)):
            self.disk.rename(self.disk.with_name('removed'))
            self.disk.mkdir()
            self.url.resourceValuesForKeys_error_.return_value.objectForKey.return_value = 'other'
            self.assertFalse(await picker_drives(self.app, writable=True))
            self.assertFalse(await picker_drives(self.app, writable=False))

    async def test_saved_grant_reopens_without_a_picker_and_refreshes_stale_bookmark(self):
        locations(self.app).close()
        self.url.bookmarkDataWithOptions_includingResourceValuesForKeys_relativeToURL_error_.return_value.\
            base64EncodedStringWithOptions.return_value = 'ZGVm'
        with patch('mobile.workspaces.external_tab.resolve', return_value=(self.url, True)):
            await ExternalTab.open(self.tab, 'saved', self.key)
        self.assertEqual(self.store.items()[0]['bookmark'], 'ZGVm')
        provider = locations(self.app).roots[self.provider.label]
        self.app.show_files.assert_awaited_once_with(location=(provider.label, ''), location_provider=provider)

    async def test_changed_volume_does_not_open_or_replace_active_folder(self):
        other = Mock(path=str(self.disk))
        other.resourceValuesForKeys_error_.return_value.objectForKey.return_value = 'B'
        self.app.main_window = Mock()
        with patch('mobile.workspaces.external_tab.resolve', return_value=(other, False)), \
                patch('mobile.workspaces.external_tab.message', new=AsyncMock()) as message:
            await ExternalTab.open(self.tab, 'saved', self.key)
        message.assert_awaited_once()
        self.app.show_files.assert_not_called()
        self.assertFalse(self.provider.disconnected)
        other.stopAccessingSecurityScopedResource.assert_called_once()

    async def test_forgotten_while_resolving_never_reopens(self):
        def forget(item):
            self.store.forget(self.key)
            return self.url, False

        locations(self.app).close()
        with patch('mobile.workspaces.external_tab.resolve', side_effect=forget):
            await ExternalTab.open(self.tab, 'saved', self.key)
        self.app.show_files.assert_not_called()
        self.assertFalse(locations(self.app).roots)

    def test_forget_waits_for_operations_then_releases_all_windows_and_leaves_files(self):
        other = NS(transfer_busy=True)
        other_provider = locations(other).attach_url(self.url)
        other_provider.access_id = self.key
        self.app.workspace = NS(window_owners=NS(hosts={1: self.app, 2: other}))
        with self.assertRaisesRegex(OSError, 'transfers'):
            forget_access(self.app, self.key)
        self.assertTrue(self.store.items())
        other.transfer_busy = False
        forget_access(self.app, self.key)
        self.assertFalse(self.store.items())
        self.assertTrue(self.provider.disconnected and other_provider.disconnected)
        self.assertTrue(self.disk.is_dir())
