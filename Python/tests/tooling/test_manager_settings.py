"""Project settings keep identities guarded and providers consistent with the UI."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mobile_build.deployment import manager_settings as settings


class ManagerSettingsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        source = Path(__file__).resolve().parents[3] / 'mobile_build'
        for name in ('testflight-distribution.json', 'firebase-distribution.json', 'play-distribution.json', 'pyproject.toml'):
            shutil.copyfile(source / name, self.root / name)

    def test_manager_profile_migrates_legacy_values_only_on_save(self):
        import os
        legacy = self.root / 'legacy.json'
        destination = self.root / 'Application Support/project/profile.json'
        settings.save_profile(legacy, {'vm.windows': 'saved Windows', 'firebase.group': 'Saved group'},
                              allowed={'vm.windows', 'firebase.group'})
        with patch.dict(os.environ, {'LOGISTICS_MANAGER_PROFILE': str(destination),
                                    'LOGISTICS_MANAGER_LEGACY_PROFILE': str(legacy)}):
            values, _ = settings.settings(self.root)
            self.assertEqual(values['vm.windows'], 'saved Windows')
            self.assertFalse(destination.exists())
            before = legacy.read_bytes()
            settings.save(self.root, {'vm.fedora': 'detected UUID'})
            saved = settings.load_profile(destination)
            self.assertEqual(saved['firebase.group'], 'Saved group')
            self.assertEqual(saved['vm.fedora'], 'detected UUID')
            self.assertEqual(legacy.read_bytes(), before)
            settings.save_profile(legacy, {'firebase.group': 'Changed legacy'}, allowed={'firebase.group'})
            self.assertEqual(settings.settings(self.root)[0]['firebase.group'], 'Saved group')

    def test_manager_apple_signing_values_are_ignored_and_kept_on_save(self):
        import os
        profile = self.root / 'Application Support/project/profile.json'
        # The Manager stores its shared Apple signing section beside the project's values.
        settings.save_profile(profile, {'apple.team': 'ABCDEFGHIJ', 'apple.profile': 'automatic',
                                        'firebase.group': 'Saved group'},
                              allowed={'apple.team', 'apple.profile', 'firebase.group'})
        with patch.dict(os.environ, {'LOGISTICS_MANAGER_PROFILE': str(profile)}):
            values, _ = settings.settings(self.root)
            self.assertNotIn('apple.team', values)
            self.assertEqual(values['firebase.group'], 'Saved group')
            settings.save(self.root, {'vm.fedora': 'detected UUID', 'apple.team': 'ZZZZZZZZZZ'})
            saved = settings.load_profile(profile)
        self.assertEqual(saved['apple.team'], 'ABCDEFGHIJ')
        self.assertEqual(saved['apple.profile'], 'automatic')
        self.assertEqual(saved['vm.fedora'], 'detected UUID')

    def test_retired_app_store_profile_settings_are_unused_and_kept_on_save(self):
        import os
        profile = self.root / 'Application Support/project/profile.json'
        retired = {name: '/fixture/' + name + '.mobileprovision' for name in settings.RETIRED_SIGNING}
        settings.save_profile(profile, dict(retired, **{'firebase.group': 'Saved group'}),
                              allowed={*retired, 'firebase.group'})
        self.assertNotIn('signing.app_profile', settings.defaults(self.root))
        with patch.dict(os.environ, {'LOGISTICS_MANAGER_PROFILE': str(profile)}):
            values, _ = settings.settings(self.root)
            self.assertFalse(set(values) & settings.RETIRED_SIGNING)
            settings.save(self.root, {'vm.fedora': 'detected UUID', 'signing.app_profile': '/elsewhere'})
            saved = settings.load_profile(profile)
        # App Store profiles come from the Manager's Apple signing; stored values stay as they were.
        self.assertEqual({name: saved[name] for name in settings.RETIRED_SIGNING}, retired)
        self.assertEqual(saved['vm.fedora'], 'detected UUID')

    def test_empty_guests_detect_owned_machines_and_preserve_explicit_selectors(self):
        import os
        with patch.dict(os.environ, {'LOGISTICS_MANAGER_CHECKOUT': '/reviewed/manager'}), \
                patch('build_manager.vm.dedicated_guest', side_effect=lambda kind, checkout: kind + '-uuid') as discover:
            values, sources = settings.settings(self.root)
            self.assertEqual(values['vm.fedora'], 'linux-uuid')
            self.assertEqual(values['vm.windows'], 'windows-uuid')
            self.assertIn('Detected dedicated', sources['vm.fedora'])
            self.assertFalse(settings.profile_path(self.root).exists())
            settings.save(self.root, {'vm.windows': 'explicit Windows', 'vm.fedora_mode': 'container-on-ubuntu'})
            discover.reset_mock()
            values, _ = settings.settings(self.root)
            self.assertEqual(values['vm.windows'], 'explicit Windows')
            self.assertEqual(values['vm.fedora'], '')
            discover.assert_not_called()

    def test_unavailable_detection_leaves_settings_editable_with_reason(self):
        import os
        with patch.dict(os.environ, {'LOGISTICS_MANAGER_CHECKOUT': '/reviewed/manager'}), \
                patch('build_manager.vm.dedicated_guest', side_effect=ValueError('Ownership conflict')):
            values, sources = settings.settings(self.root)
            self.assertEqual(values['vm.fedora'], '')
            self.assertIn('Ownership conflict', sources['vm.fedora'])

    def test_retired_ubuntu_settings_do_not_block_fedora_and_are_removed_on_save(self):
        path = settings.profile_path(self.root)
        legacy = {'vm.linux': 'Retired Ubuntu', 'vm.linux_scope': 'both',
                  'vm.fedora': 'Synthetic Fedora', 'vm.fedora_mode': 'container-on-ubuntu',
                  'vm.fedora_container_host': 'Authorized container host'}
        settings.save_profile(path, legacy, allowed=legacy)
        before = path.read_bytes()
        values, _ = settings.settings(self.root, overrides={'vm.linux_scope': 'ubuntu'})
        self.assertNotIn('vm.linux', values)
        self.assertNotIn('vm.linux_scope', values)
        self.assertEqual(values['vm.fedora'], 'Synthetic Fedora')
        self.assertEqual(values['vm.fedora_container_host'], 'Authorized container host')
        self.assertEqual(path.read_bytes(), before)
        settings.save(self.root, {'vm.fedora': 'Replacement Fedora'})
        saved = settings.load_profile(path)
        self.assertNotIn('vm.linux', saved)
        self.assertNotIn('vm.linux_scope', saved)
        self.assertEqual(saved['vm.fedora'], 'Replacement Fedora')
        with self.assertRaisesRegex(ValueError, 'Unknown settings field'):
            settings.settings(self.root, overrides={'vm.unknown': 'invalid'})

    def test_settings_round_trip_and_environment_source_does_not_change_defaults(self):
        before = (self.root / 'testflight-distribution.json').read_text()
        settings.save(self.root, {'testflight.external_group': 'Synthetic group', 'testflight.poll_interval_seconds': '12'})
        with patch.dict('os.environ', {'LOGISTICS_TESTFLIGHT_GROUP': 'Environment group'}):
            values, sources = settings.settings(self.root)
            self.assertEqual(values['testflight.external_group'], 'Environment group')
            self.assertEqual(sources['testflight.external_group'], 'environment')
        self.assertEqual(values['testflight.poll_interval_seconds'], 12)
        self.assertEqual((self.root / 'testflight-distribution.json').read_text(), before)

    def test_reset_preserves_masked_values_until_save_and_removes_only_selected_keys(self):
        import os
        group = 'firebase.group'
        timing = 'testflight.poll_interval_seconds'
        signing = 'auth.github_reference'
        defaults = settings.defaults(self.root)
        with patch.dict(os.environ, {}, clear=True):
            settings.save(self.root, {group: 'Saved group', signing: '/fixture/reference.mobileprovision'})
            path = settings.profile_path(self.root)
            self.assertNotIn(timing, settings.load_profile(path))
            self.assertNotIn('testflight.processing_timeout_seconds', settings.load_profile(path))
            settings.save(self.root, {timing: '12'})
            with patch.dict(os.environ, {'LOGISTICS_FIREBASE_GROUP': 'Environment group'}):
                values, _, resets = settings.settings_with_resets(self.root)
                self.assertEqual(values[group], 'Environment group')
                self.assertEqual(resets[group], dict(overridden=True, value='Environment group', origin='environment'))
                before = path.read_bytes()
                for invalid in ([signing], ['testing.android_api'], [group, group], 'firebase.group'):
                    with self.assertRaises(ValueError):
                        settings.save(self.root, {}, resets=invalid)
                    self.assertEqual(path.read_bytes(), before)
                settings.save(self.root, {'firebase.release_notes': 'New notes'}, resets=[group, timing])
                self.assertEqual(settings.settings(self.root)[0][group], 'Environment group')
            self.assertEqual(settings.settings(self.root)[0][group], defaults[group])
            self.assertEqual(settings.load_profile(path), {
                signing: '/fixture/reference.mobileprovision', 'firebase.release_notes': 'New notes'})

    def test_reset_from_legacy_keeps_other_values_and_does_not_revive_removed_key(self):
        import os
        group = 'testflight.external_group'
        timing = 'testflight.poll_interval_seconds'
        legacy = self.root / 'legacy.json'
        profile = self.root / 'profile.json'
        settings.save_profile(legacy, {group: 'Old group', timing: 12}, allowed={group, timing})
        before = legacy.read_bytes()
        with patch.dict(os.environ, {'LOGISTICS_MANAGER_PROFILE': str(profile),
                                     'LOGISTICS_MANAGER_LEGACY_PROFILE': str(legacy)}, clear=True):
            _, _, resets = settings.settings_with_resets(self.root)
            self.assertTrue(resets[group]['overridden'])
            settings.save(self.root, {}, resets=[group])
            self.assertEqual(settings.load_profile(profile), {timing: 12})
            self.assertEqual(settings.settings(self.root)[0][group], settings.defaults(self.root)[group])
            self.assertEqual(legacy.read_bytes(), before)

    def test_identity_invalid_group_and_invalid_waits_do_not_write_profile(self):
        for change in ({'testflight.app_id': '123'}, {'testflight.external_group': ''},
                       {'testflight.poll_interval_seconds': '0'}, {'firebase.app_id': 'bad'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                settings.save(self.root, change)
        self.assertFalse(settings.profile_path(self.root).exists())

    def test_existing_provider_uses_same_profile_destination_without_upload(self):
        settings.save(self.root, {'firebase.group': 'Synthetic testers'})
        original = json.loads((self.root / 'firebase-distribution.json').read_text())
        self.assertEqual(settings.distribution(self.root, 'firebase', original)['group'], 'Synthetic testers')

    def test_vm_only_profile_preserves_callers_loaded_provider_defaults(self):
        settings.save(self.root, {'vm.fedora': 'Synthetic Fedora'})
        original = dict(group='Provider file group', bundle_id='fixture.bundle')
        self.assertEqual(settings.distribution(self.root, 'firebase', original), original)
        path = settings.profile_path(self.root)
        profile = json.loads(path.read_text())
        profile['values']['firebase.bundle_id'] = 'other.bundle'
        path.write_text(json.dumps(profile))
        with self.assertRaisesRegex(ValueError, 'identity'):
            settings.distribution(self.root, 'firebase', original)

    def test_historical_version_comes_from_selected_commit_not_live_checkout(self):
        import os
        import subprocess
        with TemporaryDirectory(prefix='version-review-') as directory:
            root=Path(directory);mobile=root/'mobile_build';mobile.mkdir()
            config=mobile/'pyproject.toml';config.write_text('[tool.briefcase]\nversion = "1.2.3"\n')
            environment=dict(os.environ,GIT_AUTHOR_NAME='Fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',
                GIT_COMMITTER_NAME='Fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid')
            def git(*arguments):
                return subprocess.check_output(['git','-C',str(root),*arguments],env=environment,text=True).strip()
            git('init','-q');git('add','.');git('commit','-qm','version fixture');commit=git('rev-parse','HEAD')
            config.write_text('[tool.briefcase]\nversion = "9.9.9"\n')
            self.assertEqual(settings.app_version(mobile), '9.9.9')
            self.assertEqual(settings.app_version(mobile,revision=commit),'1.2.3')

    def test_settings_identify_unused_shared_folder_fields_and_clearable_avd(self):
        from logistics_build.build_project import LogisticsProject
        project=LogisticsProject(self.root.parent)
        project.mobile=self.root
        rows=project.settings_view()
        self.assertTrue(rows['vm.shared_host']['read_only'])
        self.assertTrue(rows['vm.shared_guest']['read_only'])
        self.assertIn('not used',rows['vm.shared_host']['origin'])
        self.assertFalse(rows['android.avd']['read_only'])
        # Labelled as unsupported and filed under Legacy; its help still says to leave it empty.
        self.assertIn('unsupported',rows['android.avd']['label'])
        self.assertIn('Leave empty',rows['android.avd']['description'])
        self.assertEqual({rows[name]['section'] for name in ('android.avd','vm.shared_host','vm.shared_guest')},{'Legacy'})
