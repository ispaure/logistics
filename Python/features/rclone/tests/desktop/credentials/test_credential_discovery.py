"""Credential discovery selects one root without creating an optional Dropbox folder."""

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
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from services import personal_paths as marcUtils
from features.rclone.credentials import packages as credentials


class CredentialDiscoveryTests(unittest.TestCase):
    def test_personal_dropbox_defaults_preserve_windows_probe_and_home_fallback(self):
        from services import personal_paths
        from commonUtils.runtime.platform import OS
        with patch.object(personal_paths, 'get_os', return_value=OS.WIN), \
                patch.object(personal_paths.os.path, 'isdir', return_value=True):
            self.assertEqual(personal_paths.get_marc_dropbox_root(),
                             Path(r'B:\Yagi Dropbox\Marc-Andre Voyer'))
        for system in (OS.WIN, OS.MAC, OS.LINUX):
            with self.subTest(system=system), \
                    patch.object(personal_paths, 'get_os', return_value=system), \
                    patch.object(personal_paths.os.path, 'isdir', return_value=False), \
                    patch.object(personal_paths.files, 'get_user_home_dir', return_value=Path('/fixture')):
                self.assertEqual(personal_paths.get_marc_dropbox_root(),
                                 Path('/fixture/Yagi Dropbox/Marc-Andre Voyer'))

    def test_existing_dropbox_takes_precedence_over_checkout_packages(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            local = root / 'checkout/Credentials/rclone'
            dropbox = root / 'dropbox'
            extra = dropbox / 'Software/GIT/logistics/Credentials/rclone'
            for directory in (local, extra):
                directory.mkdir(parents=True)
                (directory / 'package.zip').write_bytes(b'fixture')
                (directory / 'not-a-package.txt').write_text('fixture')
            with patch.object(credentials.config, 'LogisticsConfig', return_value=SimpleNamespace(path_logistics_remote_cred=local)), patch.object(marcUtils, 'get_marc_dropbox_root', return_value=dropbox):
                self.assertEqual({file.path for file in credentials.get_logistics_remote_credentials_zip_lst()},
                                 {extra.resolve() / 'package.zip'})
                self.assertEqual(credentials.get_credential_package_directories(), (extra,))
                # An empty preferred folder still must not merge in local packages.
                (extra / 'package.zip').unlink()
                self.assertEqual(credentials.get_logistics_remote_credentials_zip_lst(), [])
                from zipfile import ZipFile
                incoming = root / 'incoming.zip'
                with ZipFile(incoming, 'w') as archive:
                    archive.writestr('fixture.txt', 'synthetic package')
                self.assertEqual(credentials.import_credential_package(incoming), extra.resolve() / incoming.name)
                self.assertFalse((local / incoming.name).exists())
                self.assertEqual({file.path for file in credentials.get_logistics_remote_credentials_zip_lst()},
                                 {extra.resolve() / incoming.name})

    def test_missing_dropbox_is_not_created_and_same_root_is_deduplicated(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            local = root / 'Credentials/rclone'
            local.mkdir(parents=True)
            (local / 'package.zip').touch()
            missing = root / 'missing-dropbox'
            with patch.object(credentials.config, 'LogisticsConfig', return_value=SimpleNamespace(path_logistics_remote_cred=local)), patch.object(marcUtils, 'get_marc_dropbox_root', return_value=missing):
                self.assertEqual(len(credentials.get_logistics_remote_credentials_zip_lst()), 1)
                self.assertFalse(missing.exists())
            extra = root / 'Software/GIT/logistics/Credentials/rclone'
            extra.parent.mkdir(parents=True)
            extra.symlink_to(local, target_is_directory=True)
            with patch.object(credentials.config, 'LogisticsConfig', return_value=SimpleNamespace(path_logistics_remote_cred=local)), patch.object(marcUtils, 'get_marc_dropbox_root', return_value=root):
                self.assertEqual(credentials.get_credential_package_directories(), (local,))

    def test_obsolete_and_blender_credential_roots_are_not_discovered(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            local = root / 'checkout/Credentials/rclone'
            local.mkdir(parents=True)
            for directory in (root / 'checkout/RemoteCredentials',
                              root / 'Software/GIT/logistics/RemoteCredentials',
                              root / 'Software/GIT/logistics/Credentials/blender_addons'):
                directory.mkdir(parents=True)
                (directory / 'private.zip').touch()
            with patch.object(credentials.config, 'LogisticsConfig', return_value=SimpleNamespace(path_logistics_remote_cred=local)), patch.object(marcUtils, 'get_marc_dropbox_root', return_value=root):
                self.assertEqual(credentials.get_logistics_remote_credentials_zip_lst(), [])

    def test_all_package_locations_use_zip_names_and_find_existing_configs(self):
        from features.rclone.config import rclone_conf
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            config_dir = root / 'configs'
            config_dir.mkdir()
            existing = config_dir / 'Personal.account.conf'
            existing.write_text('[fixture]\n')
            packages = [root / location / 'Personal.account.zip'
                        for location in ('checkout/Credentials/rclone', 'dropbox', 'checkout/Credentials/rclone/nested')]
            with patch.object(rclone_conf, 'get_rclone_config_dir', return_value=config_dir):
                for package in packages:
                    config_path = rclone_conf.get_credential_config_path(package)
                    self.assertEqual(config_path, existing)
                    self.assertTrue(config_path.is_file())
                self.assertEqual(rclone_conf.get_credential_config_path(root / 'Other.zip'),
                                 config_dir / 'Other.conf')
