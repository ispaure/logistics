"""Check TestFlight archive configuration, signing and existing-build distribution."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from mobile_build.deployment.testflight_tools import BUNDLE, build_number, export_options, export_release, keychain_groups_match, release_identity, validate_profile


class TestFlightWorkflowTests(unittest.TestCase):
    identity = dict(bundle_id=BUNDLE, team_id='ABCDEFGHIJ', application_identifier='ABCDEFGHIJ.' + BUNDLE,
                    keychain_access_groups=[])

    def test_archive_includes_watch_only_with_both_explicit_signing_profiles(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from mobile_build.deployment import testflight_tools as tools
        for profiles, expected in (((None, None), False), (('watch', 'widget'), True)):
            with self.subTest(profiles=profiles), TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'pyproject.toml').write_text('fixture')
                args = SimpleNamespace(watch_profile=profiles[0], watch_widget_profile=profiles[1])
                with patch.object(tools, 'ROOT', root), patch.object(tools, 'stage'), \
                        patch.object(tools.cloud_build, 'licenses'), patch.object(tools.cloud_build, 'run'), \
                        patch.object(tools, 'run'), \
                        patch.object(tools.cloud_build, 'ios', side_effect=RuntimeError('stop before signing')) as configure:
                    with self.assertRaisesRegex(RuntimeError, 'stop before signing'):
                        tools.archive_release(args, root / 'archive', self.identity, {})
                    self.assertEqual(configure.call_args.kwargs, {'include_watch': expected})

    def manager_archive(self, root, signing, *, checked=None, args=None):
        """Run archive_release with the Manager's signing up to the archive command; return its command and project."""
        import json
        import plistlib
        from types import SimpleNamespace
        from build_manager.buildkit import signing as apple
        from logistics_build.manager_devices import APPLE_SIGNING
        from mobile_build.deployment import testflight_tools as tools
        (root / 'pyproject.toml').write_text('fixture')
        project = root / 'archive/build/logisticsmobile/ios/xcode'
        pbx = project / 'Logistics Mobile.xcodeproj/project.pbxproj'
        ids = [signing['bundle_id'], *(row['bundle_id'] for row in signing['targets']), 'org.python.support']
        data = dict(objects={str(index): dict(buildSettings=dict(PRODUCT_BUNDLE_IDENTIFIER=bundle))
                             for index, bundle in enumerate(ids)})
        seen = {}
        def configure(path, include_watch):
            seen['include_watch'] = include_watch
            pbx.parent.mkdir(parents=True)
            (project / 'LogisticsMobile').mkdir()
            (project / 'LogisticsMobile/LogisticsMobile-Info.plist').write_bytes(plistlib.dumps({}))
        def run(command, directory, env, log):
            if command[-1] == 'archive':
                seen['command'] = command
                raise RuntimeError('stop before xcodebuild')
        args = args or SimpleNamespace(watch_profile=None, watch_widget_profile=None, profile=None,
                                       unsigned_check=False, build_number='123')
        with patch.dict('os.environ', {APPLE_SIGNING: json.dumps(signing)}), \
                patch.object(tools, 'ROOT', root), patch.object(tools, 'stage'), \
                patch.object(tools.cloud_build, 'licenses'), patch.object(tools.cloud_build, 'run'), \
                patch.object(tools.cloud_build, 'ios', side_effect=configure), patch.object(tools, 'run', side_effect=run), \
                patch.object(tools.subprocess, 'check_output', return_value=json.dumps(data).encode()), \
                patch.object(tools, 'signing_settings', side_effect=lambda value, team: value), \
                patch.object(tools, 'normal_launcher', side_effect=lambda value: value), \
                patch.object(apple, 'check_profiles', return_value=checked or dict(bundles=[], problems=[])), \
                patch.object(tools, 'auth_args', side_effect=AssertionError('No App Store Connect key')):
            with self.assertRaisesRegex(RuntimeError, 'stop before xcodebuild'):
                tools.archive_release(args, root / 'archive', self.identity, {})
        return seen, plistlib.loads(pbx.read_bytes())

    def manager_signing(self):
        group = 'group.' + BUNDLE
        targets = [dict(name=name, bundle_id=BUNDLE + suffix, platform=platform, app_groups=[group],
                        distribution_profile=name + '-store')
                   for name, suffix, platform in (('inbox', '.inbox', 'ios'), ('widgets', '.widgets', 'ios'),
                                                  ('widget_actions', '.widget-actions', 'ios'),
                                                  ('watch', '.watchkitapp', 'watchos'),
                                                  ('watch_widgets', '.watchkitapp.widgets', 'watchos'))]
        return dict(team='ABCDEFGHIJ', bundle_id=BUNDLE, profile='development', distribution_profile='main-store',
                    entitlements=['com.apple.developer.networking.wifi-info'], app_groups=[group], targets=targets,
                    problems=[])

    def test_manager_runs_archive_with_the_managers_app_store_profile_for_every_bundle(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        signing = self.manager_signing()
        with TemporaryDirectory() as directory:
            seen, pbx = self.manager_archive(Path(directory), signing)
        command = seen['command']
        self.assertTrue(seen['include_watch'])
        self.assertIn('CODE_SIGN_STYLE=Manual', command)
        self.assertIn('CODE_SIGN_IDENTITY=Apple Distribution', command)
        self.assertIn('BUILD_MANAGER_PROFILE=main-store', command)
        self.assertIn('BUILD_MANAGER_PROFILE_WATCH_WIDGETS=watch_widgets-store', command)
        self.assertNotIn('-allowProvisioningUpdates', command)
        settings = {row['buildSettings']['PRODUCT_BUNDLE_IDENTIFIER']: row['buildSettings'] for row in pbx['objects'].values()}
        self.assertEqual(settings[BUNDLE]['PROVISIONING_PROFILE_SPECIFIER'], '$(BUILD_MANAGER_PROFILE)')
        self.assertEqual(settings[BUNDLE + '.widget-actions']['PROVISIONING_PROFILE_SPECIFIER'],
                         '$(BUILD_MANAGER_PROFILE_WIDGET_ACTIONS)')
        self.assertNotIn('PROVISIONING_PROFILE_SPECIFIER', settings['org.python.support'])
        # Without watch targets in the Manager's signing, the package omits the Watch app.
        signing['targets'] = [row for row in signing['targets'] if row['platform'] == 'ios']
        with TemporaryDirectory() as directory:
            seen, _ = self.manager_archive(Path(directory), signing)
        self.assertFalse(seen['include_watch'])

    def test_manager_runs_refuse_unready_store_signing_and_profile_files(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        signing = self.manager_signing()
        problem = dict(bundles=[], problems=[BUNDLE + ': It lacks com.apple.security.application-groups.'])
        for checked, args, message in (
                (problem, None, 'App Store signing is not ready: .*application-groups'),
                (None, SimpleNamespace(watch_profile=None, watch_widget_profile=None, profile=Path('main'),
                                       unsigned_check=False, build_number='123'), 'profile files are for runs outside'),
                (None, None, "Manager's Apple team differs")):
            with self.subTest(message=message), TemporaryDirectory() as directory:
                root = Path(directory)
                values = dict(signing, team='ZZZZZZZZZZ') if 'team differs' in message else signing
                with self.assertRaisesRegex(ValueError, message):
                    self.manager_archive(root, values, checked=checked, args=args)
                self.assertFalse((root / 'archive').exists())

    def test_manager_signed_archive_exports_with_exactly_its_profiles(self):
        import json
        import plistlib
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from mobile_build.deployment import testflight_tools as tools
        profiles = {BUNDLE: 'main-store', BUNDLE + '.inbox': 'inbox-store'}
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            record = dict(identity=self.identity, build={'signed': True, 'build_number': '123'}, profile_uuid=None,
                          extension_profile_uuids={}, distribution_profiles=profiles)
            (workspace / 'release.json').write_text(json.dumps(record))
            with patch.object(tools, 'release_identity', return_value=self.identity), \
                    patch.object(tools, 'inspect_app'), patch.object(tools, 'auth_args', return_value=[]), \
                    patch.object(tools, 'run', side_effect=RuntimeError('stop before external tools')):
                with self.assertRaisesRegex(RuntimeError, 'stop before external tools'):
                    tools.export_release(workspace, {})
            options = plistlib.loads((workspace / 'ExportOptions.plist').read_bytes())
        self.assertEqual(options['provisioningProfiles'], profiles)
        self.assertEqual((options['signingStyle'], options['signingCertificate'], options['destination']),
                         ('manual', 'Apple Distribution', 'export'))
        self.assertFalse(options['manageAppVersionAndBuildNumber'])

    def test_partial_watch_signing_is_rejected_before_archive_creation(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from mobile_build.deployment import testflight_tools as tools
        for profiles in (('watch', None), (None, 'widget')):
            with self.subTest(profiles=profiles), TemporaryDirectory() as directory:
                workspace = Path(directory) / 'archive'
                args = SimpleNamespace(watch_profile=profiles[0], watch_widget_profile=profiles[1])
                with self.assertRaisesRegex(ValueError, 'both --watch-profile'):
                    tools.archive_release(args, workspace, self.identity, {})
                self.assertFalse(workspace.exists())

    def test_archive_lock_does_not_precreate_release_directory(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from build_manager.locking import workspace_lock
        from mobile_build.deployment import testflight_tools as tools
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'pyproject.toml').write_text('[tool.briefcase]\nbundle="io.github.ispaure"\nversion="0.1.9"\n')
            workspace = root / 'build/testflight/123'

            def archive(args, destination, identity, env):
                self.assertEqual(destination, workspace)
                self.assertFalse(destination.exists())
                with self.assertRaises(RuntimeError):
                    with workspace_lock(destination.parent / '.123.retention.lock'):
                        pass
                destination.mkdir()

            with patch.object(tools, 'ROOT', root), \
                    patch.object(tools, 'release_identity', return_value=self.identity), \
                    patch.object(tools, 'installed', return_value=[]), \
                    patch.object(tools, 'choose', return_value=('/Applications/Xcode.app', 'sdk')), \
                    patch.object(tools, 'archive_release', side_effect=archive) as build, \
                    patch('logistics_build.build_retention.clean_builds'), \
                    patch.dict('os.environ'), \
                    patch('sys.argv', ['testflight_tools', 'archive', '--build-number', '123']):
                tools.main()
                build.assert_called_once()
            self.assertTrue(workspace.is_dir())

    def test_distribute_existing_workspace_checks_uploaded_identity_without_build_or_upload(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from mobile_build.deployment import testflight_tools as tools
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'pyproject.toml').write_text('[tool.briefcase]\nbundle="io.github.ispaure"\nversion="0.1.16"\n')
            workspace = root / 'retained' / '123'
            workspace.mkdir(parents=True)
            build = dict(build_number='123', bundle_id=BUNDLE, signed=True, version='0.1.16')
            (workspace / 'release.json').write_text(json.dumps(dict(identity=self.identity, build=build)))
            uploaded = workspace / 'upload-result.json'
            uploaded.write_text(json.dumps(dict(status='uploaded', build=build)))
            with patch.object(tools, 'ROOT', root), \
                    patch.object(tools, 'release_identity', return_value=self.identity), \
                    patch.object(tools, 'distribute_external') as distribute, \
                    patch.object(tools, 'export_release') as export, \
                    patch('logistics_build.build_retention.clean_builds'), \
                    patch('sys.argv', ['testflight_tools', 'distribute', '--build-number', '123',
                                       '--workspace', str(workspace)]):
                tools.main()
                distribute.assert_called_once_with(workspace.resolve())
                export.assert_not_called()
                uploaded.write_text(json.dumps(dict(status='uploaded', build=dict(build, build_number='999'))))
                with self.assertRaisesRegex(ValueError, 'identity/build'):
                    tools.main()
                self.assertEqual(distribute.call_count, 1)

    def test_xcode_uses_saved_api_key_and_rejects_partial_environment_override(self):
        from mobile_build.deployment.testflight_tools import auth_args
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            key = Path(directory) / 'key.p8'; key.touch()
            saved = dict(key_path=str(key), key_id='ABCDEFGHIJ', issuer_id='issuer')
            with patch.dict('os.environ', {}, clear=True), patch('mobile_build.deployment.testflight_tools.EXTERNAL_AUTH') as local, \
                    patch('mobile_build.deployment.testflight_tools.external_credentials', return_value=saved):
                local.exists.return_value = True
                self.assertEqual(auth_args(), ['-authenticationKeyPath', str(key), '-authenticationKeyID',
                                               'ABCDEFGHIJ', '-authenticationKeyIssuerID', 'issuer'])
                local.exists.return_value = False
                self.assertEqual(auth_args(), [])
                with patch.dict('os.environ', {'ASC_KEY_ID': 'ABCDEFGHIJ'}):
                    with self.assertRaisesRegex(ValueError, 'Set all'):
                        auth_args()

    def test_release_never_defaults_to_upload_or_renumbers_the_build(self):
        options = export_options('ABCDEFGHIJ')
        self.assertEqual(options['destination'], 'export')
        self.assertEqual(options['method'], 'app-store-connect')
        self.assertFalse(options['manageAppVersionAndBuildNumber'])
        self.assertEqual(export_options('ABCDEFGHIJ', {'UUID': 'profile'})['provisioningProfiles'], {BUNDLE: 'profile'})
        self.assertEqual(export_options('ABCDEFGHIJ', upload=True)['destination'], 'upload')
        paired = export_options('ABCDEFGHIJ', {'UUID':'main'}, inbox_profile={'UUID':'inbox'})
        self.assertEqual(paired['provisioningProfiles'], {BUNDLE:'main', BUNDLE + '.inbox':'inbox'})
        with self.assertRaises(ValueError):
            export_options('ABCDEFGHIJ', inbox_profile={'UUID':'inbox'})

    def test_retained_manual_export_keeps_all_extension_profile_mappings(self):
        import json
        import plistlib
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from mobile_build.deployment import testflight_tools as tools
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            extensions = {'.inbox': 'inbox', '.widgets': 'widgets', '.widget-actions': 'actions',
                          '.watchkitapp': 'watch', '.watchkitapp.widgets': 'watch-widget'}
            record = dict(identity=self.identity, build={'signed': True, 'build_number': '123'},
                          profile_uuid='main', extension_profile_uuids=extensions)
            (workspace / 'release.json').write_text(json.dumps(record))
            with patch.object(tools, 'release_identity', return_value=self.identity), \
                    patch.object(tools, 'inspect_app'), patch.object(tools, 'auth_args', return_value=[]), \
                    patch.object(tools, 'run', side_effect=RuntimeError('stop before external tools')):
                with self.assertRaisesRegex(RuntimeError, 'stop before external tools'):
                    tools.export_release(workspace, {})
            options = plistlib.loads((workspace / 'ExportOptions.plist').read_bytes())
            self.assertEqual(options['provisioningProfiles'],
                {BUNDLE: 'main', **{BUNDLE + suffix: uuid for suffix, uuid in extensions.items()}})

    def test_baseline_rejects_changed_team_bundle_or_prefix(self):
        baseline = dict(bundle_id=BUNDLE, team_id='ABCDEFGHIJ', signing_identity=self.identity)
        with patch('mobile_build.deployment.testflight_tools.CONFIG') as config:
            config.exists.return_value = True
            import json
            config.read_text.return_value = json.dumps(baseline)
            self.assertEqual(release_identity(), self.identity)
            with self.assertRaises(ValueError):
                release_identity('OTHERTEAM1X', self.identity['application_identifier'])
            with self.assertRaises(ValueError):
                release_identity('ABCDEFGHIJ', 'OTHERTEAM1X.' + BUNDLE)
            with self.assertRaises(ValueError):
                release_identity('ABCDEFGHIJ', 'ABCDEFGHIJ.other.app')

    def test_default_keychain_access_can_be_explicit_but_not_changed(self):
        self.assertTrue(keychain_groups_match([], self.identity))
        self.assertTrue(keychain_groups_match([self.identity['application_identifier']], self.identity))
        self.assertFalse(keychain_groups_match(['different.group'], self.identity))
        self.assertFalse(keychain_groups_match([self.identity['application_identifier'], 'extra.group'], self.identity))

    def test_development_ad_hoc_wrong_identity_and_expired_profiles_rejected(self):
        profile = dict(TeamIdentifier=['ABCDEFGHIJ'], ExpirationDate=datetime.now() + timedelta(days=5),
                       Entitlements={'application-identifier': self.identity['application_identifier'],
                                     'get-task-allow': False, 'beta-reports-active': True})
        validate_profile(profile, self.identity)
        validate_profile(dict(profile, Entitlements=dict(profile['Entitlements'],
                         **{'keychain-access-groups': ['ABCDEFGHIJ.*']})), self.identity)
        for changes in ({'ProvisionedDevices': ['phone']}, {'ProvisionsAllDevices': True},
                        {'TeamIdentifier': ['OTHERTEAM1X']}, {'ExpirationDate': datetime.now() - timedelta(days=1)},
                        {'Entitlements': dict(profile['Entitlements'], **{'get-task-allow': True})},
                        {'Entitlements': dict(profile['Entitlements'], **{'keychain-access-groups': ['other.group']})}):
            with self.assertRaises(ValueError):
                validate_profile(dict(profile, **changes), self.identity)

    def test_build_numbers_are_positive_and_explicit(self):
        self.assertEqual(build_number('202610131'), '202610131')
        for invalid in ('0', '-1', '01', '1.0', '1234567890', 'upload'):
            with self.assertRaises(ValueError):
                build_number(invalid)

    def test_unsigned_archive_cannot_export_or_upload(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory, patch('mobile_build.deployment.testflight_tools.run') as run:
            workspace = Path(directory)
            for dirty, signed in ((False, False), (True, False)):
                (workspace / 'release.json').write_text(json.dumps({'source': {'dirty': dirty}, 'build': {'signed': signed}}))
                for upload in (False, True):
                    with self.assertRaises(ValueError):
                        export_release(workspace, {}, upload=upload)
            run.assert_not_called()

    def test_upload_requires_reviewed_export_explicit_opt_in_and_unchanged_artifacts(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from hashlib import sha256
        from mobile_build.deployment.testflight_tools import archive_fingerprint

        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            app = workspace / 'Logistics.xcarchive/Products/Applications/Logistics Mobile.app'
            app.mkdir(parents=True)
            executable = app / 'LogisticsMobile'
            executable.write_bytes(b'archived executable')
            (workspace / 'export').mkdir()
            ipa = workspace / 'export/Logistics.ipa'
            ipa.write_bytes(b'reviewed ipa')
            record = dict(identity=self.identity, source={'dirty': True},
                          build={'signed': True, 'build_number': '202610144'}, profile_uuid=None)
            (workspace / 'release.json').write_text(json.dumps(record))
            verified = dict(archive_sha256=archive_fingerprint(app),
                            ipa_sha256=sha256(ipa.read_bytes()).hexdigest())
            with patch('mobile_build.deployment.testflight_tools.release_identity', return_value=self.identity), \
                    patch('mobile_build.deployment.testflight_tools.inspect_app'), \
                    patch('mobile_build.deployment.testflight_tools.auth_args', return_value=[]), \
                    patch('mobile_build.deployment.testflight_tools.prepare_external', return_value=None) as prepare, \
                    patch('mobile_build.deployment.testflight_tools.run') as run, \
                    patch.dict('os.environ', {'TESTFLIGHT_UPLOAD': ''}):
                with self.assertRaisesRegex(ValueError, 'Export and verify'):
                    export_release(workspace, {}, upload=True)
                (workspace / 'export-verified.json').write_text(json.dumps(verified))
                with self.assertRaisesRegex(ValueError, 'Uploading is explicit'):
                    export_release(workspace, {}, upload=True)
                with patch.dict('os.environ', {'TESTFLIGHT_UPLOAD': '1'}):
                    executable.write_bytes(b'changed executable')
                    with self.assertRaisesRegex(ValueError, 'has changed'):
                        export_release(workspace, {}, upload=True)
                    executable.write_bytes(b'archived executable')
                    ipa.write_bytes(b'changed ipa')
                    with self.assertRaisesRegex(ValueError, 'has changed'):
                        export_release(workspace, {}, upload=True)
                    run.assert_not_called()
                    ipa.write_bytes(b'reviewed ipa')
                    export_release(workspace, {}, upload=True)
                    run.assert_called_once()
                    import plistlib
                    options = plistlib.loads((workspace / 'UploadOptions.plist').read_bytes())
                    self.assertEqual(options['destination'], 'upload')
                    self.assertFalse(options['manageAppVersionAndBuildNumber'])
                    run.reset_mock()
                    prepare.side_effect = ValueError('Missing API key')
                    with self.assertRaisesRegex(ValueError, 'Missing API key'):
                        export_release(workspace, {}, upload=True)
                    run.assert_not_called()
                    prepare.side_effect = None
                    prepared = object()
                    prepare.return_value = prepared
                    events = []
                    run.side_effect = lambda *a, **kw: events.append('upload')
                    with patch('mobile_build.deployment.testflight_tools.distribute_external',
                               side_effect=lambda *a: events.append('distribute')) as distribute:
                        export_release(workspace, {}, upload=True)
                        distribute.assert_called_once_with(workspace, prepared)
                    self.assertEqual(events, ['upload', 'distribute'])
                    run.reset_mock()
                    run.side_effect = RuntimeError('Upload failed')
                    with patch('mobile_build.deployment.testflight_tools.distribute_external') as distribute:
                        with self.assertRaisesRegex(RuntimeError, 'Upload failed'):
                            export_release(workspace, {}, upload=True)
                        distribute.assert_not_called()
