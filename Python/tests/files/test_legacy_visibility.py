"""Check the one Show Legacy rule that desktop and mobile location lists share."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

from pathlib import Path
from types import SimpleNamespace
import unittest

from services.folders import legacy


class LegacyRuleTests(unittest.TestCase):
    def test_workspace_names_need_the_dash(self):
        self.assertTrue(legacy.is_legacy_workspace('Legacy-Photos'))
        self.assertTrue(legacy.is_legacy_workspace('legacy-photos'))
        self.assertFalse(legacy.is_legacy_workspace('LegacyPhotos'))
        self.assertFalse(legacy.is_legacy_workspace('Photos'))
        self.assertFalse(legacy.is_legacy_workspace(None))

    def test_credentials_match_by_package_name_from_any_spelling(self):
        for value in ('Legacy keys', 'Legacy keys.zip', Path('/packages/Legacy keys.zip'),
                      'Legacy.session', 'C:\\keys\\legacy.conf'):
            self.assertTrue(legacy.is_legacy_credential(value), value)
        for value in ('keys.zip', Path('/Legacy/keys.zip'), 'My legacy keys'):
            self.assertFalse(legacy.is_legacy_credential(value), value)

    def test_storage_labels_name_the_remote_and_its_package(self):
        self.assertTrue(legacy.is_legacy_storage('Legacy-Old - Encrypted Copy'))
        self.assertTrue(legacy.is_legacy_storage('Legacy-Old - Local Copy'))
        self.assertTrue(legacy.is_legacy_storage('Shared · Legacy keys.zip - Encrypted Copy'))
        self.assertFalse(legacy.is_legacy_storage('Shared · keys.zip - Encrypted Copy'))
        self.assertFalse(legacy.is_legacy_storage('Local files'))
        self.assertFalse(legacy.is_legacy_storage('On My iPhone'))

    def test_saved_labels_keep_the_plain_prefix_and_ignore_parent_folders(self):
        self.assertTrue(legacy.is_legacy(label='Legacy keys'))
        self.assertFalse(legacy.is_legacy(label='/Users/me/Legacy keys'))

    def test_visible_follows_the_setting(self):
        self.assertFalse(legacy.visible(False, workspace='Legacy-A'))
        self.assertTrue(legacy.visible(True, workspace='Legacy-A'))
        self.assertTrue(legacy.visible(False, workspace='A', credential='keys.zip'))
        self.assertFalse(legacy.visible(False, workspace='A', credential='Legacy.zip'))

    def test_filter_reads_names_from_items(self):
        items = [SimpleNamespace(remote='A', package=Path('keys.zip')),
                 SimpleNamespace(remote='Legacy-B', package=Path('keys.zip')),
                 SimpleNamespace(remote='C', package=Path('Legacy.zip'))]
        keys = dict(workspace=lambda item: item.remote, credential=lambda item: item.package)
        self.assertEqual([item.remote for item in legacy.filter_visible(items, False, **keys)], ['A'])
        self.assertEqual(legacy.filter_visible(items, True, **keys), items)


class HiddenCredentialTests(unittest.TestCase):
    def test_catalog_hides_remotes_only_legacy_packages_provide(self):
        from features.rclone.credentials.mobile.catalog import CredentialCatalog
        catalog = CredentialCatalog([dict(package_name='keys.zip', remotes=['Books', 'Shared']),
                                     dict(package_name='Legacy keys.zip', remotes=['Old', 'Shared'])])
        def visible(name):
            return legacy.visible(False, credential=name)
        self.assertEqual(catalog.hidden_remotes(visible=visible), {'Old'})
        self.assertEqual(catalog.hidden_remotes(visible=lambda name: True), set())
        self.assertNotIn('Legacy keys', catalog.groups({'Old', 'Books'}, visible=visible))

    def test_all_leaves_out_folders_only_hidden_credentials_own(self):
        from mobile.workspaces.folder_choices import without_hidden_credentials
        choices = {
            'Old': dict(remote='Old', copies=[dict(remote='Old')]),
            'Shared': dict(remote='Shared', copies=[dict(remote='Old'), dict(remote='Books')]),
            'Device': dict(device_root=True, remote='Old'),
            'Plain': dict(copies=[dict(source='Local')]),
        }
        self.assertEqual(set(without_hidden_credentials(choices, {'Old'})), {'Shared', 'Device', 'Plain'})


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


class DesktopListTests(unittest.TestCase):
    def test_saved_data_hides_neural_views_and_folders_inside_legacy_synced_folders(self):
        from desktop.settings.saved_data import places
        from services import location_data
        shares = Path('/shares')

        def graph(folder):
            return SimpleNamespace(kind=location_data.LOCAL, label=str(shares / folder), graph_folders=1,
                                   positions=0, bookmarks=0, recent=0, favourites=0, extra=None)

        saved = [graph('Legacy-Old/Comics'), graph('Current/Comics')]
        folders = [shares / 'Legacy-Old' / 'Books', shares / 'Current' / 'Books']
        titles = {place.title for place in places(saved, folders, shares=shares, legacy=False)}
        self.assertEqual(titles, {'Current'})
        titles = {place.title for place in places(saved, folders, shares=shares, legacy=True)}
        self.assertEqual(titles, {'Current', 'Legacy-Old'})

    def test_open_remote_lists_only_visible_credentials_and_remotes(self):
        import os
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from unittest.mock import patch
        from commonUtils.ui import pyside as qt
        qt.QApplication.instance() or qt.QApplication([])
        from ui_toolkit.qt.workspace_visibility import workspace_visibility
        from features.rclone.remote.desktop.browser import choose_remote
        remotes = {'keys': ['Books', 'Legacy-Old'], 'Legacy keys': ['Archive']}
        visibility = workspace_visibility()
        self.addCleanup(visibility.set_show_legacy, False)
        for show, expected in ((False, ['keys / Books (conf)']),
                               (True, ['keys / Books (conf)', 'keys / Legacy-Old (conf)',
                                       'Legacy keys / Archive (conf)'])):
            visibility.set_show_legacy(show)
            with patch('features.rclone.credentials.packages.get_loaded_credential_config_paths',
                       return_value=[Path(name + '.conf') for name in remotes]), \
                 patch('features.rclone.config.rclone_conf.get_rclone_remote_names',
                       side_effect=lambda config: remotes[Path(config).stem]), \
                 patch('features.rclone.smb.desktop_servers.records', return_value=[]), \
                 patch.object(qt.QInputDialog, 'getItem', return_value=('', False)) as ask:
                choose_remote()
            self.assertEqual(ask.call_args.args[3], expected)


if __name__ == '__main__':
    unittest.main()
