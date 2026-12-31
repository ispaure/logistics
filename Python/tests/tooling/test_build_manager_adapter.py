"""Project integration contracts; controlled providers never publish or upload."""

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
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from logistics_build.build_project import LogisticsProject
from build_manager.test_manifest import discover as _discover
from mobile_build.deployment import firebase_deploy, manager_settings, testflight_deploy, testflight_external


class BridgeProtocolTests(unittest.TestCase):
    def test_manager_history_uses_the_selected_project_revision(self):
        from build_manager import Phase, Plan
        from logistics_build import manager_bridge

        source = dict(logistics_commit='a' * 40, commonUtils_commit='b' * 40, dirty=True, fingerprint='fixture')
        root = str(manager_bridge.ROOT)
        plan = Plan('Logistics', 'Fixture', source, (Phase('check', ('fixture',), root),), root)
        cases = (
            ('plan', 'make_plan', dict(operation='Build', target='ios', backend='This Mac')),
            ('journey_plan', 'make_journey', dict(intent=dict(schema=1, goal='deliver',
                                                             platforms=['ios', 'android'],
                                                             destinations=['testflight', 'firebase']))),
            ('retained_delivery_plan', 'retained_delivery_plan', dict(run_directory=root, destinations=['ios-devices'])),
        )
        for action, method, values in cases:
            with self.subTest(action=action), patch.dict(os.environ), patch.object(LogisticsProject, method, return_value=plan):
                exported = Plan.from_data(manager_bridge.dispatch(action, values, {}))
                self.assertEqual(exported.source, dict(source, commit=source['logistics_commit']))
                self.assertNotIn('commit', plan.source)

    def test_connection_inspection_is_not_a_build(self):
        from build_manager import Phase, Plan
        from logistics_build import manager_bridge

        root = str(manager_bridge.ROOT)
        plan = Plan('Logistics', 'Verify', dict(logistics_commit='a' * 40),
                    (Phase('verify', ('fixture',), root),), root, effect='inspect')
        with patch.dict(os.environ), patch.object(LogisticsProject, 'verification_plan', return_value=plan):
            self.assertNotIn('commit', manager_bridge.dispatch('verification', {}, {})['source'])

    def test_normal_request_uses_sdk_and_preserves_bootstrap_routing(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from logistics_build import manager_bridge

        def request(action, values):
            payload = dict(schema=1, action=action, values=values, settings_profile='/test/profile.json')
            stdout, stderr = StringIO(), StringIO()
            with patch('sys.stdin', StringIO(json.dumps(payload))), redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(manager_bridge.main(), 0)
            return json.loads(stdout.getvalue()), stderr.getvalue()

        def settings(action, values, context):
            self.assertEqual(action, 'settings')
            self.assertEqual(values, {})
            self.assertEqual(context['settings_profile'], '/test/profile.json')
            print('diagnostic')
            return {'field': {'value': 'choice'}}

        with patch.object(manager_bridge, 'dispatch', side_effect=settings) as dispatch:
            response, diagnostic = request('settings', {})
            self.assertEqual(response, dict(schema=1, result={'field': {'value': 'choice'}}))
            self.assertEqual(diagnostic, 'diagnostic\n')
            dispatch.assert_called_once()
            with self.assertRaisesRegex(ValueError, 'protected credential'):
                request('settings', {'token': 'fixture-value'})
            dispatch.assert_called_once()
        with patch.object(manager_bridge, 'dispatch') as dispatch, \
                patch('logistics_build.tooling_bootstrap.handle', return_value={'status': 'fixture'}) as bootstrap:
            response, _ = request('tooling_status', {})
            self.assertEqual(response, dict(schema=1, result={'status': 'fixture'}))
            bootstrap.assert_called_once_with(manager_bridge.ROOT, 'tooling_status', {})
            dispatch.assert_not_called()


class ManagerAdapterTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix='logistics-adapter-contracts-')
        self.addCleanup(temporary.cleanup)
        private = Path(temporary.name)
        initialize = LogisticsProject.__init__
        def isolated(project, root):
            initialize(project, root)
            from uuid import uuid4
            project.private = private / uuid4().hex
        initialization = patch.object(LogisticsProject, '__init__', isolated)
        initialization.start(); self.addCleanup(initialization.stop)
        discovery = patch('build_manager.test_manifest.discover', side_effect=lambda root, group: _discover(Path(__file__).resolve().parents[3], group))
        discovery.start(); self.addCleanup(discovery.stop)
        retention = patch("logistics_build.build_retention.clean", return_value=[])
        retention.start()
        self.addCleanup(retention.stop)

    def test_only_shared_step_resources_serialize_mobile_platforms(self):
        from logistics_build.build_project import declare_resources
        from build_manager import Phase, Plan
        with TemporaryDirectory() as directory:
            phase = Phase('build', ('fixture-python', '-V'), directory, kind='build')
            check = Phase('contracts', ('fixture-python', '-V'), directory)
            for target in ('ios', 'android'):
                plan = declare_resources(Plan('Fixture', 'Test', {}, (phase, check), directory), target)
                self.assertEqual(plan.phases[0].resources['host.mobile-build'], 1)
                self.assertEqual(plan.phases[0].resources['project.workspace:' + directory], 1)
                self.assertFalse(plan.phases[1].resources)
                self.assertNotIn('host.mobile-device-session', plan.resources)

    def test_mobile_runtime_preparation_and_tests_share_the_actual_project_lock(self):
        from logistics_build.build_project import declare_resources
        from build_manager import Phase, Plan
        with TemporaryDirectory() as directory:
            shared = 'project.mobile-runtime:' + directory
            for target in ('ios', 'android'):
                phases = tuple(Phase(target + suffix, ('fixture-python', '-V'), directory)
                               for suffix in ('-runtime-tools', '-runtime', '-native'))
                plan = declare_resources(Plan('Fixture', 'Test', {}, phases,
                    str(Path(directory) / target)), target)
                self.assertEqual(plan.phases[0].resources[shared], 1)
                self.assertEqual(plan.phases[1].resources[shared], 1)
                self.assertNotIn(shared, plan.phases[2].resources)

    def test_ios_release_archive_ignores_retired_profile_settings(self):
        project = LogisticsProject(Path(__file__).resolve().parents[3])
        with TemporaryDirectory() as directory:
            root = Path(directory)
            snapshot = root / 'snapshot'
            (snapshot / 'mobile_build/build_support').mkdir(parents=True)
            values = manager_settings.defaults(project.mobile)
            # A stale value from before the Manager's Apple signing must not reach the archive.
            values.update({name: '/stale/' + name for name in manager_settings.RETIRED_SIGNING})
            plan = project.mobile_plan('Prepare TestFlight', 'ios', {}, snapshot, root / 'ios', values, {}, '', '', False)
            self.assertFalse([arg for arg in plan.phases[0].argv if 'profile' in arg or arg.startswith('/stale/')])

    def test_prepared_report_keeps_embedded_identity_after_profile_changes(self):
        with TemporaryDirectory() as directory:
            report = Path(directory) / 'prepared.json'
            original = dict(version='1.2.3', build=42, source={'commit': 'a'}, destination='Synthetic group')
            with patch.dict(os.environ, {'LOGISTICS_MANAGER_ARTIFACT_REPORT': str(report)}):
                manager_settings.record_prepared_artifact(original)
            self.assertEqual(json.loads(report.read_text()), original)

    def test_build_preview_does_not_reserve_and_explicit_values_cannot_repeat(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            private = root / 'private'
            private.mkdir()
            with patch.object(firebase_deploy, 'ROOT', root), patch.object(firebase_deploy, 'PRIVATE', private):
                preview = firebase_deploy.next_build()
                self.assertFalse((private / 'build.json').exists())
                selected = preview + 5
                self.assertEqual(firebase_deploy.reserve_build(str(selected)), selected)
                with self.assertRaises(ValueError):
                    firebase_deploy.reserve_build(str(selected))
            with patch.object(testflight_deploy, 'ROOT', root):
                preview = int(testflight_deploy.next_build(root))
                self.assertFalse((root / '.tools/build-manager/ios-build.json').exists())
                self.assertEqual(testflight_deploy.reserve_build(str(preview + 5)), str(preview + 5))
                with self.assertRaises(ValueError):
                    testflight_deploy.reserve_build(str(preview + 5))

    def test_authentication_uses_credential_reference_and_environment_precedence(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / 'synthetic.p8'
            key.touch()
            auth = root / 'credentials.json'
            auth.write_text(json.dumps(dict(key_path=str(key), key_id='ABCDEFGHIJ',
                issuer_id='00000000-0000-0000-0000-000000000001')))
            manager_settings.save_profile(root / 'profile.json', {'auth.testflight_reference': str(auth)},
                                          allowed={'auth.testflight_reference'})
            with patch.object(testflight_external, 'ROOT', root), patch.object(testflight_external, 'AUTH', root / '.testflight-auth.json'), \
                    patch.dict(os.environ, {'LOGISTICS_MANAGER_PROFILE': str(root / 'profile.json'), 'ASC_KEY_ID': '0123456789'}):
                value = testflight_external.credentials()
                self.assertEqual(value['key_id'], '0123456789')
                self.assertEqual(value['key_path'], str(key))
                key.unlink()
                with self.assertRaisesRegex(ValueError, 'missing'):
                    testflight_external.credentials()

    def test_a_key_file_named_for_another_key_id_is_refused(self):
        from logistics_build.manager_devices import APPLE_SIGNING
        from mobile_build.deployment import testflight_tools
        with TemporaryDirectory() as directory:
            root = Path(directory)
            older, general = root / 'AuthKey_OLDKEY0001.p8', root / 'AuthKey_GENERAL001.p8'
            older.touch(); general.touch()
            auth = root / 'credentials.json'
            auth.write_text(json.dumps(dict(key_path=str(general), key_id='GENERAL001',
                issuer_id='00000000-0000-0000-0000-000000000001')))
            # The saved key path names one key while the saved key ID is another's.
            manager_settings.save_profile(root / 'profile.json', {'auth.testflight_reference': str(auth),
                'auth.key_reference': str(older)}, allowed={'auth.testflight_reference', 'auth.key_reference'})
            with patch.object(testflight_external, 'ROOT', root), \
                    patch.object(testflight_external, 'AUTH', root / '.testflight-auth.json'), \
                    patch.object(testflight_tools, 'EXTERNAL_AUTH', root / '.testflight-auth.json'), \
                    patch.dict(os.environ, {'LOGISTICS_MANAGER_PROFILE': str(root / 'profile.json')}):
                for name in ('ASC_KEY_PATH', 'ASC_KEY_ID', 'ASC_ISSUER_ID', APPLE_SIGNING):
                    os.environ.pop(name, None)
                for call in (testflight_external.credentials, testflight_tools.auth_args):
                    with self.subTest(call=call.__name__), \
                            self.assertRaisesRegex(ValueError, 'key file is for key OLDKEY0001, but the key ID is GENERAL001'):
                        call()
                # A matching file name, or one without an Apple key ID, passes.
                for path in (general, root / 'renamed.p8'):
                    path.touch()
                    manager_settings.save_profile(root / 'profile.json', {'auth.testflight_reference': str(auth),
                        'auth.key_reference': str(path)}, allowed={'auth.testflight_reference', 'auth.key_reference'})
                    with self.subTest(path=path.name):
                        self.assertEqual(testflight_tools.auth_args()[1], str(path))

    def test_manager_runs_use_only_the_managers_app_store_connect_key(self):
        from logistics_build.manager_devices import APPLE_SIGNING
        from mobile_build.deployment import testflight_tools
        with TemporaryDirectory() as directory:
            root = Path(directory)
            own, general = root / 'own.p8', root / 'general.p8'
            own.touch(); general.touch()
            auth = root / 'credentials.json'
            auth.write_text(json.dumps(dict(key_path=str(own), key_id='OWNKEY0001',
                issuer_id='00000000-0000-0000-0000-000000000001')))
            manager_settings.save_profile(root / 'profile.json', {'auth.testflight_reference': str(auth),
                'auth.key_reference': str(own)}, allowed={'auth.testflight_reference', 'auth.key_reference'})
            issuer = '00000000-0000-0000-0000-000000000002'
            arguments = ['-authenticationKeyPath', str(general), '-authenticationKeyID', 'GENERAL001',
                         '-authenticationKeyIssuerID', issuer]
            signing = dict(team='ABCDEFGHIJ', xcodebuild_authentication=arguments)
            base = {'LOGISTICS_MANAGER_PROFILE': str(root / 'profile.json')}
            with patch.object(testflight_external, 'ROOT', root), \
                    patch.object(testflight_external, 'AUTH', root / '.testflight-auth.json'), \
                    patch.object(testflight_tools, 'EXTERNAL_AUTH', root / '.testflight-auth.json'), \
                    patch.dict(os.environ, base):
                for name in ('ASC_KEY_PATH', 'ASC_KEY_ID', 'ASC_ISSUER_ID', APPLE_SIGNING):
                    os.environ.pop(name, None)
                # Outside the Manager: the project's own saved key.
                self.assertEqual(testflight_external.credentials()['key_id'], 'OWNKEY0001')
                os.environ[APPLE_SIGNING] = json.dumps(signing)
                self.assertEqual(testflight_external.credentials(),
                                 dict(key_path=str(general), key_id='GENERAL001', issuer_id=issuer))
                self.assertEqual(testflight_tools.auth_args(), arguments)
                # A Manager run without the Manager's key never falls back to the project's own.
                os.environ[APPLE_SIGNING] = json.dumps(dict(signing, xcodebuild_authentication=[]))
                for call in (testflight_external.credentials, testflight_tools.auth_args):
                    with self.subTest(call=call.__name__), self.assertRaisesRegex(ValueError, 'App Store Connect key in Build Manager'):
                        call()

    def test_github_plan_separates_published_ref_and_expected_commit(self):
        root = Path(__file__).resolve().parents[3]
        project = LogisticsProject(root)
        source = dict(dirty=False, logistics_commit='a' * 40)
        plan = project.github_plan('Test', 'ios', source, root / 'test-results/fixture', {}, 'alpha', '')
        self.assertEqual(len(plan.phases), 4)
        for phase in plan.phases:
            self.assertEqual(phase.argv[phase.argv.index('--ref') + 1], 'alpha')
            self.assertEqual(phase.argv[phase.argv.index('--commit') + 1], 'a' * 40)
        self.assertEqual(plan.effect, 'dispatch')
        self.assertEqual([phase.effect for phase in plan.phases], ['dispatch', 'test', 'dispatch', 'test'])
        self.assertEqual(plan.phases[1].dependencies, (plan.phases[0].id,))
        self.assertEqual(plan.phases[3].dependencies, (plan.phases[2].id,))
        with self.assertRaises(ValueError):
            project.github_plan('Test', 'ios', dict(source, dirty=True), root, {}, 'working-tree', '')

    def test_signed_tester_preparation_accepts_captured_working_source(self):
        root = Path(__file__).resolve().parents[3]
        project = LogisticsProject(root)
        from build_manager.proposed_workflow import propose
        proposal = propose(capability=project.journey_capability, goal='deliver', revision='working-tree',
            platforms=['ios', 'android'], destinations=['testflight', 'firebase'], backends={})
        self.assertNotIn('source', {b.id for b in proposal.blockers})
        source = dict(logistics_commit='a'*40, commonUtils_commit='b'*40, dirty=True, fingerprint='c'*64)
        values = manager_settings.defaults(project.mobile)
        with TemporaryDirectory() as directory:
            snapshot = Path(directory)
            (snapshot/'mobile_build').mkdir()
            with patch('logistics_build.build_project.sys.platform', 'darwin'), \
                    patch('logistics_build.build_project.identity', return_value=source), \
                    patch('logistics_build.build_project.materialize', side_effect=lambda root, dest, *a, **kw: (dest/'mobile_build').mkdir(parents=True, exist_ok=True)), \
                    patch('logistics_build.build_project.manager_settings.settings', return_value=(values, {})), \
                    patch('logistics_build.build_project.manager_settings.app_version', return_value='1.2.3'):
                for operation, target in (('Prepare Firebase','android'), ('Prepare TestFlight','ios')):
                    plan = project.make_plan(operation, target, 'This Mac')
                    self.assertTrue(plan.source['dirty'])
                    self.assertEqual(plan.source['fingerprint'], source['fingerprint'])
                    self.assertFalse(any(p.effect in {'upload', 'publish', 'dispatch'} for p in plan.phases))

    def test_macos_local_plan_has_environment_gate_and_exact_desktop_commands(self):
        from logistics_build.validation_plans import desktop_checks
        root = Path(__file__).resolve().parents[3]
        project = LogisticsProject(root)
        # The mocked snapshot has no runner to inspect for file-group support.
        with patch('logistics_build.validation_plans._selects_file_groups', return_value=True), \
                patch('logistics_build.build_project.sys.platform', 'darwin'), patch('logistics_build.build_project.platform.system', return_value='Darwin'), patch('logistics_build.build_project.identity', return_value=dict(logistics_commit='a' * 40, dirty=True, fingerprint='fixture')), \
                patch('logistics_build.build_project.materialize'), patch('build_manager.local.inspect_python', return_value={'system': 'Darwin', 'python': '3.12.2 fixture'}):
            plan = project.make_plan('Test', 'macos', 'This Mac')
        names = [phase.id for phase in plan.phases]
        expected = [name for name, _, _ in desktop_checks('Darwin', 'reports')]
        self.assertEqual(names, ['environment', *expected, 'release-tooling'])
        self.assertEqual(next(phase for phase in plan.phases if phase.id == 'logistics').dependencies,
                         ('environment', 'commonutils', 'commonutils.smoke', 'logistics.smoke', 'test-structure'))
        phases = {phase.id: phase for phase in plan.phases}
        pooled, exclusive = phases['logistics-pooled'], phases['logistics']
        self.assertEqual(pooled.dependencies, exclusive.dependencies)
        turn = 'project.desktop-suite:' + exclusive.cwd
        self.assertEqual([phase.id for phase in plan.phases if turn in phase.resources],
                         ['logistics-pooled', 'logistics'])
        self.assertTrue(all('environment' in phase.dependencies for phase in plan.phases[1:]))
        self.assertTrue(all(phase.environment['LOGISTICS_REQUIRE_LOCALCRYPT_TESTS'] == '1' for phase in plan.phases))
        self.assertEqual(plan.source['toolchain']['system'], 'Darwin')
        with patch('logistics_build.build_project.sys.platform', 'darwin'), patch('logistics_build.build_project.platform.system', return_value='Darwin'), patch('logistics_build.build_project.identity', return_value=dict(logistics_commit='a' * 40, dirty=True, fingerprint='fixture')), \
                patch('logistics_build.build_project.materialize'), patch('build_manager.local.inspect_python', return_value={'system': 'Darwin', 'python': '3.12.2 fixture'}):
            focused = project.make_plan('Test', 'macos', 'This Mac', pattern='test_dev_commands.py')
        command = next(phase for phase in focused.phases if phase.kind == 'test').argv
        self.assertEqual(command[0], plan.phases[0].argv[0])
        self.assertIn('Python/tests/run_regressions.py', command)
        self.assertEqual(command[command.index('--pattern') + 1], 'test_dev_commands.py')
        self.assertIn('junit', next(phase for phase in focused.phases if phase.kind == 'test').artifact_types.values())
        hosted = project.github_plan('Test', 'macos', dict(dirty=False, logistics_commit='a' * 40), root, {}, 'alpha', '')
        self.assertEqual(hosted.source['hosted_coverage'], 'macos')

    def test_linux_plan_requires_explicit_guests_and_uses_frozen_host_driver(self):
        root = Path(__file__).resolve().parents[3]
        project = LogisticsProject(root)
        values = manager_settings.defaults(root / 'mobile_build')
        values.update({'vm.fedora': 'Synthetic Fedora'})
        source = dict(logistics_commit='a' * 40, dirty=True, fingerprint='fixture', selection='working-tree')
        with patch('logistics_build.build_project.sys.platform', 'darwin'), patch('logistics_build.build_project.identity', return_value=source), patch('logistics_build.build_project.materialize') as snapshot, \
                patch('logistics_build.build_project.manager_settings.settings', return_value=(values, {})), \
                patch('build_manager.parallels.Parallels') as provider:
            provider.return_value.selected.return_value = dict(uuid='fedora-id', name='Synthetic Fedora', status='running')
            plan = project.make_plan('Test', 'linux', 'Local Parallels VM')
            self.assertEqual([phase.id for phase in plan.phases], ['test-structure', 'fedora'])
            self.assertEqual(plan.source['linux_coverage'], 'fedora')
            self.assertEqual(plan.phases[-1].resources, {'host.parallels-vm:fedora-id': 1})
            provider.return_value.selected.assert_called_once_with('Synthetic Fedora')
            self.assertTrue(all(phase.cwd == str(project.root / 'tmp/build/snapshots/fixture') for phase in plan.phases))
            self.assertTrue(all(phase.artifacts for phase in plan.phases if phase.kind == 'test'))
            snapshot.assert_called_once()
        with patch('logistics_build.build_project.sys.platform', 'darwin'), patch('logistics_build.build_project.identity', return_value=source), patch('logistics_build.build_project.materialize') as snapshot, \
                patch('logistics_build.build_project.manager_settings.settings', return_value=(values, {})), \
                patch('build_manager.parallels.Parallels') as provider:
            provider.return_value.selected.side_effect = ValueError('Guest is unavailable')
            with self.assertRaisesRegex(ValueError, 'Guest is unavailable'):
                project.make_plan('Test', 'linux', 'Local Parallels VM')
            snapshot.assert_not_called()

    def test_linux_container_uses_only_fedora_on_explicit_host(self):
        root = Path(__file__).resolve().parents[3]
        project = LogisticsProject(root)
        values = manager_settings.defaults(project.mobile)
        values.update({'vm.fedora_mode': 'container-on-ubuntu',
                       'vm.fedora_container_host': 'Authorized host'})
        source = dict(fingerprint='fixture', selection='HEAD')
        with patch('logistics_build.build_project.materialize'), patch('build_manager.parallels.Parallels') as provider:
            provider.return_value.selected.return_value = dict(uuid='host-id', name='Authorized host', status='running')
            plan = project.local_vm_plan('Test', 'linux', source, root / 'test-results/fixture', values, '')
        provider.return_value.selected.assert_called_once_with('Authorized host')
        self.assertEqual([phase.id for phase in plan.phases], ['fedora'])
        command = plan.phases[0].argv
        self.assertEqual(command[command.index('--distribution') + 1], 'fedora')
        self.assertIn('--container-image', command)
        self.assertEqual(plan.source['linux_coverage'], 'fedora')

    def test_windows_guest_resource_is_independent_of_the_checkout(self):
        root = Path(__file__).resolve().parents[3]
        values = manager_settings.defaults(root / 'mobile_build')
        values['vm.windows'] = 'Dedicated Windows'
        source = dict(fingerprint='fixture', selection='HEAD')
        with patch('logistics_build.build_project.materialize'), \
                patch('logistics_build.guest_source_readiness.ensure', return_value={}), \
                patch('build_manager.parallels.Parallels') as provider:
            provider.return_value.selected.return_value = dict(
                uuid='{12345678-90AB-CDEF-1234-567890ABCDEF}', name='Dedicated Windows', status='running')
            projects = [LogisticsProject(root / name) for name in ('first-checkout', 'second-checkout')]
            plans = [project.windows_vm_plan('Test', dict(source), project.private / 'windows', values, '')
                     for project in projects]
        self.assertNotEqual(plans[0].workspace, plans[1].workspace)
        for plan in plans:
            self.assertEqual(plan.phases[0].resources,
                             {'host.parallels-vm:12345678-90ab-cdef-1234-567890abcdef': 1})

    def test_descriptor_exposes_existing_ios_build_operation(self):
        root = Path(__file__).resolve().parents[3]
        capability = json.loads((root / 'build-project.json').read_text())['capabilities']
        self.assertIn('Build', capability['operations_by_target']['ios'])
        self.assertEqual(capability['host_backends']['darwin']['ios']['Build'], ['This Mac'])

    def test_ios_development_build_captures_edits_without_installation(self):
        project = LogisticsProject(Path(__file__).resolve().parents[3])
        values = manager_settings.defaults(project.mobile)
        source = dict(dirty=True, commonUtils_dirty=True, fingerprint='fixture')
        legacy_snapshot = project.private / 'snapshots/legacy'
        with patch('logistics_build.build_project.sys.platform', 'darwin'):
            plan = project.mobile_plan('Build', 'ios', source, legacy_snapshot,
                                       project.private / 'fixture-ios', values, {}, '', '', False)
        self.assertEqual([phase.id for phase in plan.phases], ['ios-build'])
        self.assertEqual(plan.effect, 'build')
        self.assertEqual(plan.source, source)
        self.assertIn('logistics_build.ios_backend', plan.phases[0].argv)
        self.assertIn('build', plan.phases[0].argv)
        self.assertNotIn('--workspace', plan.phases[0].argv)
        self.assertTrue(plan.phases[0].artifacts)
        with patch('logistics_build.build_project.sys.platform', 'linux'):
            with self.assertRaisesRegex(ValueError, 'macOS'):
                project.mobile_plan('Build', 'ios', source, project.root,
                                    project.private, values, {}, '', '', False)

    def test_standalone_ios_build_owns_workspace_and_preserves_legacy_cli(self):
        from build_manager import Plan
        from build_manager.locking import workspace_lock
        from logistics_build import ios_backend
        from logistics_build.build_retention import delete_storage
        from logistics_build.ios_simulator_workspace import build_paths
        import sys

        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            project = LogisticsProject(root)
            project.private = root / 'mobile_build/.tools/build-manager'
            snapshot = project.private / 'snapshots' / ('a' * 64)
            marker = snapshot / 'logistics_build/ios_simulator_workspace.py'
            marker.parent.mkdir(parents=True)
            marker.touch()
            source = dict(dirty=True, fingerprint=snapshot.name)
            options = {'tools.mobile_python': sys.executable, 'tools.xcode': ''}
            with patch('logistics_build.build_project.sys.platform', 'darwin'):
                plan = project.mobile_plan('Build', 'ios', source, snapshot,
                                           project.private / 'workspaces/ios', options, {}, '', '', False)
            workspace = Path(plan.workspace)
            self.assertEqual(workspace.parent, root / 'tmp/build/mobile/ios')
            result = workspace / 'build.json'
            saved = root / 'plan.json'
            plan.save(saved)
            replay = Plan.load(saved)
            self.assertEqual(replay.identity, plan.identity)
            phase = replay.phases[0]
            self.assertEqual(phase.argv[-2:], ('--workspace', str(workspace)))
            self.assertEqual(Path(phase.cwd), snapshot)
            for path in build_paths(snapshot, workspace, result):
                self.assertTrue(path.is_relative_to(workspace))
            with patch.object(ios_backend, 'build') as build, patch.object(ios_backend.signal, 'signal'):
                with patch.object(sys, 'argv', ['ios_backend', *phase.argv[3:]]):
                    ios_backend.main()
                build.assert_called_once_with(snapshot, result, workspace=workspace)
                build.reset_mock()
                with patch.object(sys, 'argv', ['ios_backend', 'build', '--root', str(snapshot),
                                               '--result', str(result)]):
                    ios_backend.main()
                build.assert_called_once_with(snapshot, result)
            with self.assertRaisesRegex(ValueError, 'paths do not match'):
                build_paths(snapshot, workspace, root / 'escaped.json')
            (workspace / 'build').symlink_to(snapshot, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'linked workspace'):
                build_paths(snapshot, workspace, result)
            (workspace / 'build').unlink()
            selection = {'Device workspaces / ios / tmp': [workspace.name]}
            with patch('logistics_build.xcode_storage.storage_group', return_value={
                    'root': root / 'unused', 'eligible': lambda _: False}):
                with workspace_lock(workspace / 'operation.lock'):
                    self.assertFalse(delete_storage(root, selection)['removed'])
                self.assertEqual(delete_storage(root, selection)['removed'], [str(workspace)])
            self.assertTrue(snapshot.is_dir())

    def test_ios_sequence_has_one_build_strict_families_and_owned_cleanup(self):
        project = LogisticsProject(Path(__file__).resolve().parents[3])
        values = manager_settings.defaults(project.mobile)
        def row(kind):
            return dict(udid=kind, name=kind, isAvailable=True, state='Shutdown', deviceTypeIdentifier='com.apple.CoreSimulator.SimDeviceType.'+kind)
        inventory = {'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-27-0': [row('iPhone-18-Pro'), row('iPad-Pro')],
                                 'com.apple.CoreSimulator.SimRuntime.iOS-27-1': [row('iPhone-Duo')]}}
        with patch('logistics_build.build_project.sys.platform','darwin'), patch('build_manager.apple_simulators.AppleSimulators') as client, \
                patch('logistics_build.build_project.subprocess.check_output', return_value='27.1'):
            client.return_value.devices.return_value = inventory
            client.return_value.toolchain.return_value = {'xcode':'Synthetic Xcode','sdk':'Synthetic SDK'}
            plan = project.ios_simulator_plan({}, project.root, project.private/'fixture-ios', values, {}, '', True)
            self.assertEqual([phase.id for phase in plan.phases], ['ios-build','iphone','iphone-cleanup','duo','duo-cleanup','ipad','ipad-cleanup','ios-runtime-tools','ios-runtime','ios-runtime-cleanup'])
            self.assertEqual([row['kind'] for row in plan.source['simulator_sequence']], ['iphone','duo','ipad'])
            self.assertTrue(all(phase.always for phase in plan.phases if phase.kind=='cleanup'))
            self.assertEqual({phase.id:phase.dependencies for phase in plan.phases if phase.id in ('iphone','duo','ipad')},
                             {'iphone':('ios-build',),'duo':('ios-build','iphone-cleanup'),'ipad':('ios-build','duo-cleanup')})
            phases = {phase.id: phase for phase in plan.phases}
            self.assertEqual(phases['ios-runtime'].dependencies, ('ios-runtime-tools', 'ipad-cleanup'))
            self.assertTrue(phases['ios-runtime-cleanup'].always)
            inventory['devices']['com.apple.CoreSimulator.SimRuntime.iOS-27-1'].clear()
            core_only = project.ios_simulator_plan({}, project.root, project.private/'fixture-ios', values, {}, '', False, runtime_only=True)
            self.assertEqual([row['kind'] for row in core_only.source['simulator_sequence']], ['iphone'])
            with self.assertRaisesRegex(RuntimeError,'Duo'):
                project.ios_simulator_plan({},project.root,project.private/'fixture-ios',values,{},'',False)

    def test_windows_transfer_rejects_source_links_instead_of_copying_target_bytes(self):
        from logistics_build.windows_backend import source_zip
        with TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'file.py').write_text('synthetic source')
            (root/'link.py').symlink_to('file.py')
            with patch('logistics_build.windows_backend.source_members',return_value=['link.py']):
                with self.assertRaisesRegex(ValueError,'cannot flatten'):
                    source_zip(root)

    def test_historical_plan_uses_the_resolved_source_version(self):
        root=Path(__file__).resolve().parents[3]
        project=LogisticsProject(root)
        source=dict(logistics_commit='a'*40,commonUtils_commit='b'*40,dirty=False,selection='HEAD',fingerprint='fixture')
        with patch('logistics_build.build_project.git',return_value='fixture-branch'), \
                patch('logistics_build.build_project.identity',return_value=source), \
                patch('logistics_build.build_project.manager_settings.app_version',return_value='1.2.3') as version:
            plan=project.make_plan('Test','ios','GitHub',revision='HEAD')
        version.assert_called_once_with(project.mobile,revision='a'*40)
        self.assertEqual(plan.source['app_version'],'1.2.3')
