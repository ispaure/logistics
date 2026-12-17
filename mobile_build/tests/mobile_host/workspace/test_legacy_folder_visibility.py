"""Check that mobile Workspaces hide legacy rclone copies until Show Legacy is on."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

from types import SimpleNamespace
import unittest


class MobileHelperTests(unittest.TestCase):
    def host(self, show=False):
        from mobile.workspaces.folder_actions import WorkspacesUI
        host = WorkspacesUI.__new__(WorkspacesUI)
        host.show_legacy_session = show
        return host

    def test_browsing_never_hides_ordinary_legacy_folders(self):
        host = self.host()
        self.assertTrue(host.folder_path_visible('Documents/Legacy-Notes'))
        self.assertTrue(host.folder_path_visible('Legacy-Old/file.md', directory=False))
        self.assertFalse(host.folder_path_visible('Books/.DS_Store'))

    def test_storage_lists_hide_legacy_rclone_copies_until_shown(self):
        roots = {'Local files': None, 'Books - Encrypted Copy': 'Books',
                 'Legacy-Old - Encrypted Copy': 'Legacy-Old',
                 'Shared · Legacy keys.zip - Encrypted Copy': SimpleNamespace(location=SimpleNamespace(remote='Shared')),
                 'Old copy': SimpleNamespace(remote='Legacy-Old')}
        self.assertEqual(set(self.host().visible_locations(roots)), {'Local files', 'Books - Encrypted Copy'})
        self.assertEqual(self.host(True).visible_locations(roots), roots)

    def test_libraries_follow_their_remote_not_their_folder(self):
        host = self.host()
        self.assertTrue(host.library_folder_visible(dict(folder='Legacy-Comics', provider=SimpleNamespace(remote='Books'))))
        self.assertFalse(host.library_folder_visible(dict(folder='Comics', provider=SimpleNamespace(remote='Legacy-Old'))))
        self.assertTrue(host.library_folder_visible(dict(folder='Comics', provider=SimpleNamespace())))


if __name__ == '__main__':
    unittest.main()
