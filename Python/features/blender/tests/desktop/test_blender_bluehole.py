"""Blue Hole branch/commit cache and safe GitHub archive normalization."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import errno
import socket
import ssl
from urllib.error import HTTPError, URLError
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
import zipfile

from features.blender.addons import bluehole
from features.blender.presets.manager import BlenderManager
from features.blender.installation.releases import load_releases


class BlueHoleTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.manager = BlenderManager(Path(self.temp.name))
        self.release = load_releases(platform='windows-x64')[0]
        self.resolver = patch.object(bluehole, 'resolve_branch', side_effect=lambda channel, version: f'blender-4.5.1/{channel}')
        self.resolver.start(); self.addCleanup(self.resolver.stop)

    def download(self, commit, destination, cancelled):
        with zipfile.ZipFile(destination, 'w') as archive:
            archive.writestr(f'BlueHole-{commit}/__init__.py', 'bl_info={"name":"Blue Hole","version":(1,0,0),"blender":(4,2,0)}\n')
            archive.writestr(f'BlueHole-{commit}/Lib/module.py', commit)

    def test_cache_publication_refuses_a_racing_empty_directory(self):
        commit = 'a' * 40
        destination = self.manager.root / 'addons/bluehole/blender-4.5.1/main' / commit
        def download_and_race(*args):
            self.download(*args)
            destination.mkdir()
        with patch.object(bluehole, 'branch_commit', return_value=commit), \
                patch.object(bluehole, 'download', side_effect=download_and_race):
            with self.assertRaises(FileExistsError):
                bluehole.update(self.manager, self.release, 'main')
        self.assertEqual(list(destination.iterdir()), [])
        self.assertEqual(list(destination.parent.iterdir()), [destination])

    def test_auto_update_defaults_on_for_existing_presets_and_requires_a_boolean(self):
        config = {'enabled': True, 'branch': 'main'}
        self.assertTrue(bluehole.validate(config)['auto_update'])
        self.assertFalse(bluehole.validate({**config, 'auto_update': False})['auto_update'])
        for invalid in (None, 0, 1, 'false'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                bluehole.validate({**config, 'auto_update': invalid})

    def test_rechecks_head_but_downloads_same_commit_only_once(self):
        with patch.object(bluehole, 'branch_commit', return_value='a' * 40) as head, patch.object(bluehole, 'download', side_effect=self.download) as download:
            first, commit = bluehole.update(self.manager, self.release, 'main')
            second, _ = bluehole.update(self.manager, self.release, 'main')
        self.assertEqual(head.call_count, 2)
        self.assertEqual(download.call_count, 1)
        self.assertEqual(first.identity, bluehole.IDENTITY)
        self.assertEqual(first.digest, second.digest)
        self.assertEqual(commit, 'a' * 40)
        with zipfile.ZipFile(first.package) as archive:
            self.assertIn('BlueHole/Lib/module.py', archive.namelist())

    def test_new_commits_with_same_addon_version_get_independent_cache_entries(self):
        with patch.object(bluehole, 'branch_commit', side_effect=['a' * 40, 'b' * 40]), patch.object(bluehole, 'download', side_effect=self.download):
            first, _ = bluehole.update(self.manager, self.release, 'beta')
            second, _ = bluehole.update(self.manager, self.release, 'beta')
        self.assertEqual(first.version, second.version)
        self.assertNotEqual(first.package, second.package)
        self.assertNotEqual(first.digest, second.digest)
        self.assertTrue(first.package.exists())

    def test_unsafe_downloads_are_not_published(self):
        def unsafe(commit, path, cancelled):
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('../escape.py', 'bad')
        with patch.object(bluehole, 'branch_commit', return_value='a' * 40), patch.object(bluehole, 'download', side_effect=unsafe):
            with self.assertRaises(ValueError):
                bluehole.update(self.manager, self.release, 'alpha')
        self.assertFalse((self.manager.root / 'escape.py').exists())
        self.assertEqual(list(self.manager.root.rglob('addon.zip')), [])

    def test_incompatible_download_is_rejected(self):
        def incompatible(commit, path, cancelled):
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr(f'BlueHole-{commit}/__init__.py',
                                 'bl_info={"name":"Blue Hole","version":(1,0,0),"blender":(99,0,0)}')
        with patch.object(bluehole, 'branch_commit', return_value='a' * 40), \
                patch.object(bluehole, 'download', side_effect=incompatible):
            with self.assertRaisesRegex(ValueError, 'not declared compatible'):
                bluehole.update(self.manager, self.release, 'alpha')
        self.assertFalse(self.manager.preferences.exists())

    def test_environment_preservation_replaces_only_default_and_keeps_custom_exactly(self):
        previous = self.manager.root / 'previous'; current = self.manager.root / 'current'
        for root in (previous, current):
            (root / 'envFiles/default').mkdir(parents=True)
            (root / 'envFiles/artist').mkdir()
        (previous / 'envFiles/default/old.ini').write_text('old default')
        (previous / 'envFiles/artist/preferences.ini').write_text('artist settings')
        (current / 'envFiles/default/new.ini').write_text('new default')
        (current / 'envFiles/artist/preferences.ini').write_text('publisher example')
        (current / 'envFiles/artist/extra.ini').write_text('must not be merged')
        bluehole.preserve_environments(previous, current)
        self.assertEqual((current / 'envFiles/artist/preferences.ini').read_text(), 'artist settings')
        self.assertFalse((current / 'envFiles/artist/extra.ini').exists())
        self.assertTrue((current / 'envFiles/default/new.ini').exists())
        self.assertFalse((current / 'envFiles/default/old.ini').exists())
        self.assertTrue((previous / 'envFiles/default/old.ini').exists())

    def test_deluxe_stamps_once_preserves_backup_and_rejects_symlink_escape(self):
        from dataclasses import replace
        from features.blender.addons.packages import inspect_package
        root = self.manager.create_preset(self.release, 'Deluxe')
        prefs = root / 'config/userpref.blend'
        prefs.write_bytes(b'original artist preferences')
        package = self.manager.root / 'deluxe.zip'
        with zipfile.ZipFile(package, 'w') as archive:
            archive.writestr('BlueHole/__init__.py', 'bl_info={"name":"Blue Hole","version":(1,0,0),"blender":(4,2,0)}')
            archive.writestr('BlueHole/overlays/deluxe/payload/userpref.blend', b'Deluxe payload')
            archive.writestr('BlueHole/overlays/deluxe/payload/keyconfig/BH_Keymaps.py', '# keymaps')
        addon = replace(inspect_package(package), source='GitHub')
        stamp = bluehole.apply_deluxe(addon, root, None)
        self.assertEqual(prefs.read_bytes(), b'Deluxe payload')
        self.assertEqual((root / 'config/userpref.before-bluehole-deluxe.blend').read_bytes(), b'original artist preferences')
        prefs.write_bytes(b'customized after stamp')
        self.assertEqual(bluehole.apply_deluxe(addon, root, stamp), stamp)
        self.assertEqual(prefs.read_bytes(), b'customized after stamp')
        target = root / 'scripts/presets/keyconfig/BH_Keymaps.py'
        target.unlink()
        outside = self.manager.root / 'outside.py'
        outside.write_text('outside')
        target.symlink_to(outside)
        with self.assertRaises(ValueError):
            bluehole.apply_deluxe(addon, root, None)
        self.assertEqual(outside.read_text(), 'outside')

    def test_network_failure_is_distinct_from_invalid_download_and_cancellation(self):
        from commonUtils.runtime.operations import OperationCancelled
        offline = URLError(OSError(errno.ENETUNREACH, 'network unreachable'))
        with patch.object(bluehole, 'branch_commit', side_effect=offline):
            with self.assertRaisesRegex(bluehole.UpdateOffline, 'check Blue Hole main'):
                bluehole.update(self.manager, self.release, 'main')
        with patch.object(bluehole, 'branch_commit', return_value='a' * 40), \
                patch.object(bluehole, 'urlopen', side_effect=offline):
            with self.assertRaisesRegex(bluehole.UpdateOffline, 'download Blue Hole'):
                bluehole.update(self.manager, self.release, 'main')
        with patch.object(bluehole, 'branch_commit', side_effect=URLError(socket.gaierror(socket.EAI_AGAIN, 'DNS unavailable'))):
            with self.assertRaises(bluehole.UpdateOffline):
                bluehole.update(self.manager, self.release, 'main')
        with self.assertRaises(OperationCancelled):
            bluehole.update(self.manager, self.release, 'main', cancelled=lambda: True)

    def test_github_and_local_failures_do_not_allow_offline_fallback(self):
        failures = (HTTPError('https://api.github.com/', 503, 'unavailable', {}, None),
                    URLError(ssl.SSLError('certificate validation failed')),
                    URLError(TimeoutError('request timed out')),
                    ValueError('malformed GitHub metadata'))
        for error in failures:
            with self.subTest(error=error), patch.object(bluehole, 'branch_commit', side_effect=error):
                with self.assertRaises(type(error)) as raised:
                    bluehole.update(self.manager, self.release, 'main')
                self.assertIs(raised.exception, error)
        disk_error = OSError(errno.ENETUNREACH, 'package destination is on an unavailable volume')
        with patch.object(bluehole, 'branch_commit', return_value='a' * 40), \
                patch.object(bluehole, 'urlopen'), patch.object(Path, 'open', side_effect=disk_error):
            with self.assertRaises(OSError) as raised:
                bluehole.update(self.manager, self.release, 'main')
            self.assertIs(raised.exception, disk_error)

    def test_versioned_branch_resolution_uses_latest_baseline_for_selected_channel(self):
        self.resolver.stop()
        names = ['blender-4.5.1/main', 'blender-5.1.0/main', 'blender-5.3.0/main', 'blender-4.5.1/beta', 'blender-5.2.0/alpha', 'unrelated']
        with patch('commonUtils.runtime.updates.github.json_get', return_value=[{'name': name} for name in names]):
            self.assertEqual(bluehole.resolve_branch('main', '5.2.0'), 'blender-5.1.0/main')
            self.assertEqual(bluehole.resolve_branch('main', '4.5.1'), 'blender-4.5.1/main')
            self.assertEqual(bluehole.resolve_branch('beta', '5.2.0'), 'blender-4.5.1/beta')
            with self.assertRaises(bluehole.NoCompatibleBranch):
                bluehole.resolve_branch('alpha', '5.1.0')
            with self.assertRaises(bluehole.NoCompatibleBranch):
                bluehole.resolve_branch('main', '4.5.0')
        pages = [[{'name': f'feature-{i}'} for i in range(100)], [{'name': 'blender-4.5.1/main'}]]
        with patch('commonUtils.runtime.updates.github.json_get', side_effect=pages) as get:
            self.assertEqual(bluehole.resolve_branch('main', '5.2.0'), 'blender-4.5.1/main')
            self.assertIn('page=2', get.call_args.args[0])

    def test_supported_blender_versions_select_their_own_channel_family(self):
        self.resolver.stop()
        names = [f'blender-{version}/{channel}'
                 for version in ('4.5.1', '5.2.2') for channel in bluehole.BRANCHES]
        with patch('commonUtils.runtime.updates.github.json_get',
                   return_value=[{'name': name} for name in names]):
            for version in ('4.5.1', '5.2.2'):
                for channel in bluehole.BRANCHES:
                    with self.subTest(version=version, channel=channel):
                        self.assertEqual(bluehole.resolve_branch(channel, version),
                                         f'blender-{version}/{channel}')

    def test_update_uses_managed_blender_version_for_branch_and_cache(self):
        self.resolver.stop()
        names = [f'blender-{version}/{channel}'
                 for version in ('4.5.1', '5.2.2') for channel in bluehole.BRANCHES]
        releases = {release.version: release for release in load_releases(platform='windows-x64')}
        with patch('commonUtils.runtime.updates.github.json_get',
                   return_value=[{'name': name} for name in names]), \
                patch.object(bluehole, 'branch_commit', return_value='a' * 40) as head, \
                patch.object(bluehole, 'download', side_effect=self.download):
            for version in ('4.5.1', '5.2.2'):
                for channel in bluehole.BRANCHES:
                    with self.subTest(version=version, channel=channel):
                        addon, commit = bluehole.update(self.manager, releases[version], channel)
                        branch = f'blender-{version}/{channel}'
                        head.assert_called_with(branch)
                        self.assertEqual(addon.branch, branch)
                        self.assertEqual(commit, 'a' * 40)
                        self.assertEqual(addon.package,
                                         self.manager.root / 'addons/bluehole' / branch / commit / 'addon.zip')

    def test_qualified_branch_commit_is_url_encoded(self):
        with patch('commonUtils.runtime.updates.github.json_get', return_value={'commit': {'sha': 'a' * 40}}) as get:
            self.assertEqual(bluehole.branch_commit('blender-4.5.1/main'), 'a' * 40)
            self.assertTrue(get.call_args.args[0].endswith('blender-4.5.1%2Fmain'))

    def test_original_channel_cache_is_reused_after_rename(self):
        with patch.object(bluehole, 'resolve_branch', return_value='main'), patch.object(bluehole, 'branch_commit', return_value='a' * 40), patch.object(bluehole, 'download', side_effect=self.download):
            old, _ = bluehole.update(self.manager, self.release, 'main')
        with patch.object(bluehole, 'branch_commit', return_value='a' * 40), patch.object(bluehole, 'download') as download:
            new, _ = bluehole.update(self.manager, self.release, 'main')
        download.assert_not_called()
        self.assertEqual(new.package, old.package)
        self.assertEqual(new.branch, 'blender-4.5.1/main')

    def test_invalid_branch_is_rejected_before_network(self):
        with patch('commonUtils.runtime.updates.github.json_get') as get:
            with self.assertRaises(ValueError):
                bluehole.branch_commit('../unsafe')
            with self.assertRaises(ValueError):
                bluehole.validate({'enabled': True, 'branch': 'development'})
        get.assert_not_called()


if __name__ == '__main__':
    unittest.main()
