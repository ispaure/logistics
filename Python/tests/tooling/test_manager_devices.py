"""Controlled device contracts. No live discovery, native build or installation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from dataclasses import replace
import json
import os
import plistlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

from commonUtils.runtime.streams import file_sha256
from logistics_build import manager_devices as devices
from logistics_build.build_project import LogisticsProject
from logistics_build.locations import TOOLS_ENVIRONMENT
from logistics_build.manager_journeys import PlanningContext


class ManagerDeviceTests(unittest.TestCase):
    def test_retired_provisioning_choice_from_saved_presets_is_ignored(self):
        from logistics_build.manager_journeys import run_values
        for value in ('existing', 'update', 'anything'):
            self.assertEqual(run_values({'devices.ios_provisioning': value, 'devices.availability': 'wait'}),
                             {'devices.availability': 'wait'})
        self.assertIn('devices.ios_provisioning', devices.RETIRED_CHOICES)
        declared = json.loads((Path(devices.__file__).resolve().parents[1] / 'build-project.json').read_text())
        self.assertNotIn('devices.ios_provisioning', json.dumps(declared))

    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.mobile = self.root / 'mobile_build'
        (self.mobile / '.tools').mkdir(parents=True)
        self.tools = self.root / 'user-cache/tools'
        patcher = patch.dict(os.environ, {TOOLS_ENVIRONMENT: str(self.tools)}); patcher.start(); self.addCleanup(patcher.stop)
        self.package = self.root / 'app.apk'; self.package.write_bytes(b'synthetic apk')
        self.saved = [dict(platform='Android', id='hardware-1', connection='usb-1', name='Tablet', online=False)]
        (self.mobile / '.tools/test-devices.json').write_text(json.dumps(self.saved))
        (self.mobile / '.device.json').write_text(json.dumps(dict(bundle_id=devices.BUNDLE, team_id='ABCDEFGHIJ', device_id='udid-1', device_ids=['udid-1','udid-2'])))
        self.data = dict(schema=1, platform='android', package=str(self.package), package_sha256=file_sha256(self.package),
            bundle_id=devices.BUNDLE, source={'fingerprint':'source'}, targets=[dict(id='hardware-1', connection='usb-1', name='Tablet')])
        self.report = self.root / 'prepared.json'; self.report.write_text(json.dumps(self.data))
        self.receipt = self.root / 'receipt.json'
        self.env = dict(BUILD_MANAGER_APPROVED_PLAN='plan', BUILD_MANAGER_OPERATION_ID='operation',
            BUILD_MANAGER_APPROVED_ARTIFACTS=json.dumps([dict(original_path=str(self.report.resolve()), sha256=file_sha256(self.report))]))

    def test_saved_metadata_only_no_device_commands_and_nothing_selected_by_default(self):
        with patch('subprocess.run', side_effect=AssertionError('No device commands')), patch('subprocess.check_output', side_effect=AssertionError('No device commands')):
            choices = devices.choices(self.root)
        self.assertEqual([row['id'] for row in choices['devices.android']], ['hardware-1'])
        self.assertEqual([row['id'] for row in choices['devices.ios']], ['udid-1','udid-2'])
        with self.assertRaisesRegex(ValueError, 'Choose at least one'):
            devices.selected_devices(self.root, 'android', {})
        self.assertEqual(devices.selected_devices(self.root, 'android', {'devices.android':'["hardware-1"]'})[0]['connection'], 'usb-1')

    def test_saved_signing_overrides_global_mode_and_survives_selection(self):
        devices.save_android_signing(self.root, 'hardware-1', 'debug', 'a' * 64)
        targets = devices.selected_devices(self.root, 'android',
            {'devices.android': '["hardware-1"]', 'devices.android_signing': 'beta'})
        self.assertEqual(targets[0]['android_signing'], dict(mode='debug', certificate='a' * 64))
        self.assertEqual(devices.saved_devices(self.root)['android']['hardware-1']['android_signing'], targets[0]['android_signing'])
        devices.validate_android_identity(dict(targets=targets, identity=dict(certificate='a' * 64)))
        with self.assertRaisesRegex(ValueError, 'differs from saved signing policy'):
            devices.validate_android_identity(dict(targets=targets, identity=dict(certificate='b' * 64)))
        for mode, certificate in [('automatic', 'a' * 64), ('debug', 'bad')]:
            with self.assertRaises(ValueError):
                devices.save_android_signing(self.root, 'hardware-1', mode, certificate)
        with self.assertRaisesRegex(ValueError, 'existing saved'):
            devices.save_android_signing(self.root, 'other', 'debug', 'a' * 64)

    def test_mixed_saved_signers_get_distinct_reviewed_packages_including_release_journey(self):
        from build_manager import Phase, Plan
        project = LogisticsProject(self.root)
        source = dict(fingerprint='source', dirty=False,
            run_overrides={'devices.android_signing': 'beta'},
            effective_settings=dict(values={'tools.mobile_python': sys.executable}))
        context = PlanningContext(str(project.root), 'HEAD', json.dumps(source))
        targets = [dict(id='boox', name='Boox', connection='one',
                        android_signing=dict(mode='beta', certificate='b' * 64)),
                   dict(id='samsung', name='Samsung', connection='two',
                        android_signing=dict(mode='debug', certificate='a' * 64))]
        shared = Phase('release', (sys.executable, '-V'), str(self.root), artifacts=(str(self.report),))
        def snapshot(*args, **kwargs):
            (project.root / 'tmp/build/snapshots/source/mobile_build').mkdir(parents=True, exist_ok=True)
        with patch('logistics_build.build_snapshots.materialize', side_effect=snapshot):
            for release in (None, shared):
                with self.subTest(shared=release is not None):
                    plan = devices.make_plan(project, 'android', targets, context, 'HEAD', shared=release)
                    builds = [phase for phase in plan.phases if phase.effect == 'build']
                    self.assertEqual(len(builds), 2)
                    recipes = {json.loads(Path(phase.argv[phase.argv.index('--recipe') + 1]).read_text())['android_signing_mode']:
                               json.loads(Path(phase.argv[phase.argv.index('--recipe') + 1]).read_text()) for phase in builds}
                    self.assertEqual(recipes['debug']['targets'], [targets[1]])
                    self.assertEqual(recipes['beta']['targets'], [targets[0]])
                    self.assertNotEqual(recipes['debug']['workspace'], recipes['beta']['workspace'])
                    primary = recipes['beta']['workspace']
                    secondary = str(Path(recipes['debug']['workspace']) / 'operation.lock')
                    deploy_lock = str(project.mobile / '.deploy-workspaces/deploy.lock')
                    self.assertEqual(plan.workspace, primary)
                    self.assertEqual(plan.resource_locks, (deploy_lock, secondary))
                    saved = self.root / 'legacy-plan.json'
                    legacy = replace(plan, resource_locks=(deploy_lock,))
                    legacy.save(saved)
                    restored = Plan.load(saved)
                    self.assertEqual(restored.identity, legacy.identity)
                    self.assertEqual(tuple(restored.resource_locks), (deploy_lock,))
                    self.assertEqual(restored.workspace, primary)
                    self.assertEqual([p.argv for p in restored.phases], [p.argv for p in plan.phases])
                    for recipe in recipes.values():
                        self.assertEqual(Path(recipe['workspace']).parent,
                                         project.root / 'tmp/build/mobile/android')
                    self.assertNotIn('shared_report', recipes['debug'])
                    self.assertEqual('shared_report' in recipes['beta'], release is not None)
                    names = {phase.id for phase in plan.phases}
                    self.assertTrue(all(set(phase.dependencies) <= names for phase in plan.phases))
                    installs = [phase for phase in plan.phases if phase.effect == 'deploy']
                    self.assertEqual(len(installs), 2)
                    self.assertTrue(all('Signing:' in phase.description for phase in installs))

    def test_selected_device_requires_review_and_exact_package_and_never_falls_back(self):
        from mobile_build.deployment import android_deploy as android
        with patch.object(android, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'needs manager review'):
                devices.install(self.report, 'hardware-1', self.receipt)
            with patch.dict(os.environ, self.env):
                with self.assertRaisesRegex(ValueError, 'not a reviewed recipient'):
                    devices.install(self.report, 'other-device', self.receipt)
                self.package.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'changed'):
                    devices.install(self.report, 'hardware-1', self.receipt)
            run.assert_not_called()

    def test_connection_override_is_explicit_scoped_and_does_not_change_saved_metadata(self):
        from logistics_build.manager_journeys import run_values
        values = {'devices.android':'["hardware-1"]',
                  'devices.android_connections':'{"hardware-1":"hardware-1"}'}
        run_values(values)
        self.assertEqual(devices.selected_devices(self.root, 'android', values)[0]['connection'], 'hardware-1')
        target = devices.selected_devices(self.root, 'android', values)[0]
        self.assertEqual(target['fallback_connections'], ['usb-1'])
        self.assertEqual(devices.saved_devices(self.root)['android']['hardware-1']['connection'], 'usb-1')
        for invalid in ('[]', '{"other":"usb-2"}', '{"hardware-1":12}', '{"hardware-1":""}'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                devices.selected_devices(self.root, 'android', dict(values, **{'devices.android_connections':invalid}))

    def test_install_uses_exact_bytes_on_one_target_and_retains_attempt_receipt(self):
        from mobile_build.deployment import android_deploy as android
        with patch.dict(os.environ, self.env), patch.object(android, 'tools_environment', return_value=({},'/fake/adb')), \
                patch.object(android, 'run', side_effect=['device', 'hardware-1', 'Success']) as run:
            result = devices.install(self.report, 'hardware-1', self.receipt)
            self.assertEqual(result['device'], 'hardware-1')
            self.assertEqual(run.call_args_list[-1].args[0], ['/fake/adb','-s','usb-1','install','-r',str(self.package)])
            self.assertTrue(self.receipt.with_suffix('.attempt.json').exists())
            with self.assertRaisesRegex(ValueError, 'Reconcile'):
                devices.install(self.report, 'hardware-1', self.receipt)
            self.assertEqual(run.call_count, 3)

    def test_offline_and_changed_identity_do_not_install_or_mark_attempt(self):
        from mobile_build.deployment import android_deploy as android
        with patch.dict(os.environ, self.env), patch.object(android, 'tools_environment', return_value=({},'/fake/adb')):
            for responses in (['offline', 'offline'], ['device','wrong-hardware']):
                with patch.object(android, 'run', side_effect=responses) as run, patch('mobile_build.deployment.wireless_adb.device_endpoints', return_value=[]):
                    with self.assertRaises(ValueError):devices.install(self.report, 'hardware-1', self.receipt)
                    self.assertFalse(any('install' in call.args[0] for call in run.call_args_list))
                    self.assertFalse(self.receipt.with_suffix('.attempt.json').exists())

    def test_failed_install_is_never_retried_blindly(self):
        from mobile_build.deployment import android_deploy as android
        with patch.dict(os.environ, self.env), patch.object(android, 'tools_environment', return_value=({},'/fake/adb')), \
                patch.object(android, 'run', side_effect=['device','hardware-1',RuntimeError('Interrupted')]) as run:
            with self.assertRaises(RuntimeError):devices.install(self.report, 'hardware-1', self.receipt)
            self.assertFalse(self.receipt.exists())
            with self.assertRaisesRegex(ValueError, 'Reconcile'):devices.install(self.report, 'hardware-1', self.receipt)
            self.assertEqual(run.call_count,3)

    def test_plan_has_one_preparation_and_individual_reviewed_deploys_and_hash_bound_recipe(self):
        project = LogisticsProject(self.root)
        source = dict(fingerprint='source', dirty=True, effective_settings=dict(values={'tools.mobile_python':sys.executable}))
        context = PlanningContext(str(project.root), 'working-tree', json.dumps(source))
        def snapshot(*args, **kwargs):
            (project.root / 'tmp/build/snapshots/source/mobile_build').mkdir(parents=True)
        with patch('logistics_build.build_snapshots.materialize', side_effect=snapshot):
            plan = devices.make_plan(project, 'android', [dict(id='one',name='Phone',connection='one'), dict(id='two',name='Tablet',connection='two')], context,'working-tree')
        self.assertEqual([row.effect for row in plan.phases], ['build','inspect','deploy','inspect','deploy'])
        ready = [row for row in plan.phases if row.effect == 'inspect']
        installs = [row for row in plan.phases if row.effect == 'deploy']
        self.assertEqual([row.retry_exit_codes for row in ready], [(), ()])
        self.assertEqual([row.timeout for row in ready], [90, 90])
        for check, install in zip(ready, installs):
            self.assertEqual(check.dependencies, ('prepare-device-app',))
            self.assertEqual(install.dependencies, ('prepare-device-app', check.id))
            self.assertFalse(check.resources)
            self.assertFalse(install.approval_required)
        self.assertIn('--sha256', plan.phases[0].argv)
        workspace = Path(plan.workspace)
        self.assertEqual(workspace.parent, project.root / 'tmp/build/mobile/android')
        self.assertEqual(plan.resource_locks, (str(project.mobile / '.deploy-workspaces/deploy.lock'),))
        self.assertEqual(Path(plan.phases[0].cwd), project.root / 'tmp/build/snapshots/source')
        recipe = workspace / 'recipe.json'
        self.assertEqual(json.loads(recipe.read_text())['workspace'], str(workspace))
        self.assertEqual(plan.phases[0].argv[-4:], ('--recipe', str(recipe), '--sha256', file_sha256(recipe)))
        for phase in plan.phases:
            self.assertEqual(phase.environment['LOGISTICS_DEPLOY_WORKSPACE'], str(workspace))
        self.assertIn('one', plan.phases[1].argv); self.assertNotIn('two', plan.phases[1].argv)
        self.assertEqual(len(plan.phases[0].artifacts), 2)
        self.assertEqual(plan.phases[0].environment['PATH'].split(os.pathsep)[0],
                         str(self.tools / 'go/bin'))
        self.assertEqual(plan.phases[0].environment['PIP_FIND_LINKS'],
                         str(self.tools / 'release-wheels'))

    def test_ios_plan_records_the_managers_team_and_refuses_its_problems(self):
        project = LogisticsProject(self.root)
        source = dict(fingerprint='source', dirty=True, effective_settings=dict(values={'tools.mobile_python': sys.executable}))
        context = PlanningContext(str(project.root), 'working-tree', json.dumps(source))
        def snapshot(*args, **kwargs):
            (project.root / 'tmp/build/snapshots/source/mobile_build').mkdir(parents=True, exist_ok=True)
        target = [dict(id='udid-1', name='iPhone')]
        with patch('logistics_build.build_snapshots.materialize', side_effect=snapshot), \
                patch.dict(os.environ, manager_signing()):
            plan = devices.make_plan(project, 'ios', target, context, 'working-tree')
        recipe = json.loads((Path(plan.workspace) / 'recipe.json').read_text())
        self.assertEqual(recipe['apple'], helper_values())
        self.assertEqual(recipe['apple']['authentication'], KEY)
        with patch('logistics_build.build_snapshots.materialize', side_effect=snapshot), \
                patch.dict(os.environ, manager_signing(problems=['The profile lacks com.apple.developer.networking.wifi-info.'])), \
                self.assertRaisesRegex(ValueError, r'Project settings › Apple signing\): The profile lacks'):
            devices.make_plan(project, 'ios', target, context, 'working-tree')

    def test_new_android_workspace_refuses_linked_parent(self):
        project = LogisticsProject(self.root)
        elsewhere = self.root / 'elsewhere'
        elsewhere.mkdir()
        (self.root / 'tmp').symlink_to(elsewhere, target_is_directory=True)
        source = dict(fingerprint='source', effective_settings=dict(values={'tools.mobile_python': sys.executable}))
        context = PlanningContext(str(project.root), 'HEAD', json.dumps(source))
        with patch('logistics_build.build_snapshots.materialize') as capture:
            with self.assertRaisesRegex(ValueError, 'unlinked build directory'):
                devices.make_plan(project, 'android', [dict(id='one', name='Phone')], context, 'HEAD')
        capture.assert_not_called()
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_offline_readiness_reconnects_only_selected_transport_without_installing(self):
        from logistics_build.manager_devices import DeviceUnavailable
        from mobile_build.deployment import android_deploy as android
        recipe = self.root / 'recipe.json'
        data = dict(self.data)
        data['targets'] = [dict(id='hardware-1', connection='192.0.2.1:12345', name='Tablet')]
        recipe.write_text(json.dumps(data))
        with patch.object(android, 'tools_environment', return_value=({}, '/fake/adb')), \
                patch.object(android, 'run', side_effect=['connected', 'offline', 'offline']) as run, \
                patch('mobile_build.deployment.wireless_adb.device_endpoints', return_value=[]):
            with self.assertRaises(DeviceUnavailable):
                devices.ready(recipe, file_sha256(recipe), 'hardware-1')
        self.assertEqual(run.call_args_list[0].args[0], ['/fake/adb', 'connect', '192.0.2.1:12345'])
        self.assertFalse(any('install' in call.args[0] for call in run.call_args_list))
        self.assertFalse(self.receipt.with_suffix('.attempt.json').exists())
        with patch.object(android, 'tools_environment', return_value=({}, '/fake/adb')), \
                patch.object(android, 'run', side_effect=['connected', 'device', 'wrong-device']):
            with self.assertRaisesRegex(ValueError, 'identity changed'):
                devices.ready(recipe, file_sha256(recipe), 'hardware-1')

    def test_selected_hardware_uses_usb_or_saved_wifi_without_changing_inventory(self):
        from mobile_build.deployment import android_deploy as android
        target = dict(id='hardware-1', connection='hardware-1', fallback_connections=['192.0.2.1:12345'])
        with patch.object(android, 'run', side_effect=['offline', 'connected', 'device', 'hardware-1']) as run:
            self.assertEqual(devices.android_connection(target, '/fake/adb', {}), '192.0.2.1:12345')
        self.assertFalse(any('install' in call.args[0] or 'pair' in call.args[0] for call in run.call_args_list))
        with patch.object(android, 'run', side_effect=['device', 'hardware-1']) as run:
            self.assertEqual(devices.android_connection(target, '/fake/adb', {}), 'hardware-1')
        self.assertEqual(run.call_count, 2)
        self.assertEqual(target['connection'], 'hardware-1')

    def test_wifi_discovery_filters_advertised_hardware_before_connecting(self):
        from mobile_build.deployment import wireless_adb as wifi
        output = ('adb-hardware-1-code _adb-tls-connect._tcp 192.0.2.1:12345\n'
                  'adb-other-device-code _adb-tls-connect._tcp 192.0.2.2:12345\n')
        with patch.object(wifi.platform, 'system', return_value='Linux'), \
                patch.object(wifi, '_numeric_endpoints', side_effect=lambda host, port:[f'{host}:{port}']):
            run = Mock(return_value=output)
            self.assertEqual(wifi.device_endpoints('/fake/adb', {}, run, 'hardware-1'), ['192.0.2.1:12345'])
        self.assertEqual(run.call_args.args[0], ['/fake/adb', 'mdns', 'services'])

    def test_retry_endpoint_is_saved_only_for_verified_android_device(self):
        from mobile_build.deployment import android_deploy as android
        catalog = self.mobile / '.tools/test-devices.json'
        devices.save_android_signing(self.root, 'hardware-1', 'beta', 'a' * 64)
        self.data['device_catalog'] = str(catalog)
        self.report.write_text(json.dumps(self.data))
        self.env['BUILD_MANAGER_APPROVED_ARTIFACTS'] = json.dumps([
            dict(original_path=str(self.report.resolve()), sha256=file_sha256(self.report))])
        endpoint = '[2001:db8::12]:43521'
        with patch.dict(os.environ, dict(self.env, **{devices.RETRY_CONNECTION: endpoint})), \
                patch.object(android, 'tools_environment', return_value=({}, '/adb')), \
                patch.object(android, 'run', side_effect=['connected', 'device', 'another-hardware']) as run:
            with self.assertRaisesRegex(ValueError, 'identity changed'):
                devices.install(self.report, 'hardware-1', self.receipt)
            self.assertEqual(run.call_count, 3)
        self.assertEqual(devices.saved_devices(self.root)['android']['hardware-1']['connection'], 'usb-1')
        with patch.dict(os.environ, dict(self.env, **{devices.RETRY_CONNECTION: endpoint})), \
                patch.object(android, 'tools_environment', return_value=({}, '/adb')), \
                patch.object(android, 'run', side_effect=['connected', 'device', 'hardware-1', 'Success']) as run:
            devices.install(self.report, 'hardware-1', self.receipt)
            self.assertEqual(run.call_args.args[0][:4], ['/adb', '-s', endpoint, 'install'])
        saved = devices.saved_devices(self.root)['android']['hardware-1']
        self.assertEqual(saved['connection'], endpoint)
        self.assertEqual(saved['android_signing']['certificate'], 'a' * 64)

    def test_ios_readiness_retries_absent_or_disconnected_selected_device_only(self):
        from mobile_build.deployment import device_tools as ios
        recipe = self.root / 'recipe.json'
        data = dict(self.data, platform='ios', targets=[dict(id='udid-1', name='Phone')])
        recipe.write_text(json.dumps(data))
        selected = dict(identifier='identifier-1', hardwareProperties=dict(udid='udid-1', reality='physical', deviceType='iPhone'),
                        connectionProperties=dict(pairingState='paired', tunnelState='disconnected'))
        with patch.object(ios, 'installed', return_value=[]), patch.object(ios, 'choose', return_value=('/fake/xcode', 'sdk')):
            for rows in ([], [selected]):
                with patch.object(ios, 'device_json', return_value={'devices': rows}) as native:
                    with self.assertRaises(devices.DeviceUnavailable):
                        devices.ready(recipe, file_sha256(recipe), 'udid-1')
                    self.assertEqual(native.call_args.args[0], ['list', 'devices'])
            selected['connectionProperties']['tunnelState'] = 'connected'
            with patch.object(ios, 'device_json', return_value={'devices': [selected]}):
                devices.ready(recipe, file_sha256(recipe), 'udid-1')
        self.assertFalse(self.receipt.exists())

    def test_source_or_recipe_change_blocks_preparation_before_any_tools(self):
        recipe = self.root / 'recipe.json'; recipe.write_text('{}')
        with patch.object(devices, 'check_source', side_effect=AssertionError('must not reach source')):
            with self.assertRaisesRegex(ValueError, 'recipe changed'):devices.prepare(recipe, 'wrong')

    def test_android_preparation_disables_discovery_and_builds_without_devices(self):
        from mobile_build.deployment import android_deploy as android
        workspace = self.root / 'workspace'; workspace.mkdir()
        apk = self.root / 'gradle/app/build/outputs/apk/debug/app-debug.apk'; apk.parent.mkdir(parents=True); apk.write_bytes(b'build')
        recipe = self.root / 'recipe.json'; recipe.write_text(json.dumps(dict(self.data, workspace=str(workspace), root=str(self.root))))
        with patch.object(devices, 'check_source'), patch.object(android, 'PROJECT', self.root / 'gradle'), \
                patch.object(devices, 'sign_android_debug', return_value='certificate'), patch.object(android, 'deploy') as build:
            devices.prepare(recipe, file_sha256(recipe))
        build.assert_called_once_with(build_only=True, devices=[], discover=False, skip_tests=False)
        self.assertEqual((workspace / 'app.apk').read_bytes(), b'build')
        self.assertTrue((workspace / 'prepared.json').exists())

    def test_signing_conflict_blocks_before_install_attempt_and_retires_pulled_apk(self):
        from mobile_build.deployment import android_deploy as android
        self.data.update(identity={'certificate':'prepared'}, workspace=str(self.root))
        self.report.write_text(json.dumps(self.data))
        self.env['BUILD_MANAGER_APPROVED_ARTIFACTS'] = json.dumps([
            dict(original_path=str(self.report.resolve()), sha256=file_sha256(self.report))])
        with patch.dict(os.environ, self.env), patch.object(android, 'tools_environment', return_value=({}, '/adb')), \
                patch.object(android, 'build_tools', return_value=self.root), \
                patch.object(android, 'apk_certificate', return_value='installed'), \
                patch.object(android, 'run', side_effect=['device', 'hardware-1', 'package:/installed/base.apk', 'pulled']) as run:
            with self.assertRaisesRegex(ValueError, 'signing identity differs'):
                devices.install(self.report, 'hardware-1', self.receipt)
        self.assertFalse(self.receipt.with_suffix('.attempt.json').exists())
        self.assertFalse(any('install' in call.args[0] for call in run.call_args_list))
        self.assertFalse(list(self.root.glob('signature-check-*.apk')))

    def test_beta_signing_is_selected_before_review_without_device_discovery(self):
        from mobile_build.deployment import android_deploy as android
        private = self.root / 'mobile_build/.android-beta'; private.mkdir()
        (private / 'signing.p12').write_bytes(b'fixture key')
        (private / 'signing.json').write_text(json.dumps({'password':'fixture-password'}))
        data = dict(self.data, root=str(self.root), workspace=str(self.root),
                    source={'run_overrides':{'devices.android_signing':'beta'}})
        (self.root / 'signed.apk').write_bytes(b'signed package')
        import hashlib
        certificate = hashlib.sha256(b'fixture certificate').hexdigest()
        with patch.object(android, 'tools_environment', return_value=({'JAVA_HOME':'/java'}, '/adb')), \
                patch.object(android, 'build_tools', return_value=Path('/tools')), \
                patch('subprocess.check_output', return_value=b'fixture certificate'), \
                patch.object(android, 'apk_certificate', return_value=certificate), patch.object(android, 'run') as run:
            self.assertEqual(devices.sign_android_debug(data, self.package), certificate)
        self.assertEqual(self.package.read_bytes(), b'signed package')
        self.assertIn('sign', run.call_args.args[0])
        self.assertNotIn('fixture-password', ' '.join(run.call_args.args[0]))

    def test_shared_release_apk_is_copied_exactly_without_build_or_device_discovery(self):
        from mobile_build.deployment import android_deploy as android
        workspace = self.root / 'workspace'; workspace.mkdir()
        shared = self.root / 'release.json'
        shared.write_text(json.dumps(dict(provider='Firebase', bundle_id=devices.BUNDLE, apk=str(self.package),
            apk_sha256=file_sha256(self.package), certificate='certificate')))
        data = dict(self.data, workspace=str(workspace), shared_report=str(shared))
        with patch.object(android, 'deploy', side_effect=AssertionError('Must not rebuild')), \
                patch('subprocess.run', side_effect=AssertionError('Must not contact devices')):
            devices.prepare_shared(data)
        self.assertEqual(Path(data['package']).read_bytes(), self.package.read_bytes())
        self.assertEqual(data['variant'], 'release')
        self.package.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed'):devices.prepare_shared(data)

    def test_release_device_recipe_has_shared_input_and_preserves_review_per_device(self):
        from build_manager import Phase
        project = LogisticsProject(self.root)
        source = dict(fingerprint='source', dirty=False, effective_settings=dict(values={'tools.mobile_python':sys.executable}))
        context = PlanningContext(str(project.root), 'HEAD', json.dumps(source))
        shared = Phase('release', (sys.executable,'-V'), str(self.root), artifacts=(str(self.report),))
        def snapshot(*args, **kwargs):(project.root / 'tmp/build/snapshots/source/mobile_build').mkdir(parents=True)
        with patch('logistics_build.build_snapshots.materialize', side_effect=snapshot):
            plan = devices.make_plan(project, 'android', self.data['targets'], context, 'HEAD', shared=shared)
        recipe = json.loads(Path(plan.phases[0].argv[plan.phases[0].argv.index('--recipe')+1]).read_text())
        self.assertEqual(recipe['shared_report'], str(self.report))
        self.assertEqual(Path(recipe['workspace']).parent, project.root / 'tmp/build/mobile/android')
        self.assertIn('shared Android Release', plan.phases[0].label)
        self.assertEqual(plan.phases[1].effect, 'inspect')
        self.assertEqual(plan.phases[2].effect, 'deploy')

    def test_shared_ios_release_exports_existing_archive_with_the_managers_signing(self):
        from mobile_build.deployment import device_tools as ios
        workspace = self.root / 'workspace'; workspace.mkdir()
        config = self.mobile / '.device.json'
        targets = [dict(id='udid-1',name='iPhone')]
        data = dict(self.data, platform='ios', workspace=str(workspace), shared_report='archive.json',
            config=str(config), config_sha256=file_sha256(config), targets=targets, apple=helper_values())
        identity = dict(team_id='ABCDEFGHIJ', bundle_id=devices.BUNDLE)
        def export(command, **kwargs):
            output = Path(command[command.index('-exportPath')+1]); output.mkdir(); (output / 'app.ipa').write_bytes(b'ipa')
        def ditto(command, **kwargs):
            if '-x' in command:(Path(command[-1]) / 'Payload/Logistics Mobile.app').mkdir(parents=True)
            else:Path(command[-1]).write_bytes(b'provisioned app')
        app = workspace / 'exported-app/Payload/Logistics Mobile.app'
        with patch('logistics_build.manager_packages.checked_archive', return_value=(dict(workspace=str(self.root/'release')),dict(identity=identity, build=dict(build_number='captured-123')))), \
                patch.object(ios, 'installed', return_value=[]), patch.object(ios, 'choose', return_value=('/fake/xcode','sdk')), \
                patch.object(ios, 'run', side_effect=export) as run, patch.object(ios, 'validate_app', return_value=identity) as validate, \
                patch.object(devices, 'verify_signed', return_value=SIGNED) as verify, \
                patch.object(ios, 'device_json', side_effect=AssertionError('No devices')), patch('subprocess.run', side_effect=ditto):
            devices.prepare_shared(data)
        self.assertEqual(data['build_number'], 'captured-123')
        validate.assert_called_once_with(app, 'ABCDEFGHIJ', 'udid-1', build_number='captured-123')
        verify.assert_called_once_with(app, helper_values(), targets, workspace / 'signing-verified.json')
        self.assertEqual(data['signing'], SIGNED)
        command = run.call_args.args[0]
        self.assertIn('-exportArchive', command)
        self.assertNotIn('archive', command); self.assertNotIn('build', command)
        # Xcode provisions the selected devices with the Manager's key; no build settings on an export.
        self.assertEqual(command[-len(KEY)-2:], ['-allowProvisioningUpdates', '-allowProvisioningDeviceRegistration', *KEY])
        self.assertFalse(any('=' in part for part in command))
        options = plistlib.loads((workspace / 'DeviceExportOptions.plist').read_bytes())
        self.assertEqual((options['method'], options['signingStyle'], options['teamID'], options['manageAppVersionAndBuildNumber']),
                         ('debugging', 'automatic', 'ABCDEFGHIJ', False))
        self.assertEqual(Path(data['package']).read_bytes(), b'provisioned app')
        self.assertFalse((workspace/'exported-app').exists())

    def test_device_plans_from_before_the_signing_helper_are_refused(self):
        for apple in (None, dict(team='ABCDEFGHIJ', authentication=KEY)):
            data = {} if apple is None else dict(apple=apple)
            with self.assertRaisesRegex(ValueError, 'predates the Manager'):
                devices.recipe_signing(data)

    def test_actual_ios_preparation_separates_archive_from_export_and_keeps_one_build_number(self):
        project = LogisticsProject(self.root)
        snapshot = self.root / 'snapshot'; (snapshot / 'mobile_build').mkdir(parents=True)
        options = {'tools.mobile_python':sys.executable, 'tools.xcode':'', 'tools.android_sdk':'', 'tools.java':''}
        plan = project.mobile_plan('Prepare TestFlight', 'ios', {'dirty':False}, snapshot,
                                  self.root / 'workspace', options, {}, '', '42', False)
        archive, export = plan.phases
        self.assertEqual(archive.id, 'build-release-archive')
        self.assertEqual(export.dependencies, (archive.id,))
        self.assertIn('--build-number', archive.argv); self.assertIn('42', archive.argv)
        state = archive.argv[archive.argv.index('--state')+1]
        self.assertEqual(export.argv[export.argv.index('--state')+1], state)
        self.assertIn('export-testflight', export.argv)
        self.assertTrue(all(p.effect == 'build' for p in plan.phases))
        self.assertNotIn('upload', archive.argv); self.assertNotIn('upload', export.argv)
        self.assertNotIn('--team', archive.argv)
        self.assertNotIn(devices.APPLE_SIGNING, export.environment)
        def planned(**values):
            with patch.dict(os.environ, manager_signing(**values)):
                return project.mobile_plan('Prepare TestFlight', 'ios', {'dirty':False}, snapshot,
                                           self.root / 'workspace', options, {}, '', '42', False).phases
        archive, export = planned()
        # The Manager's Apple team signs the archive; the release identity check still guards it.
        self.assertEqual(archive.argv[archive.argv.index('--team')+1], 'ABCDEFGHIJ')
        self.assertFalse([arg for arg in archive.argv if 'profile' in arg])
        # Archive and export sign and verify with the Manager's signing. Only the export, which the
        # upload and TestFlight steps copy, carries the Manager's App Store Connect key.
        for phase in (archive, export):
            self.assertEqual(json.loads(phase.environment[devices.APPLE_SIGNING])['targets'], TARGETS)
        self.assertNotIn('xcodebuild_authentication', json.loads(archive.environment[devices.APPLE_SIGNING]))
        self.assertEqual(json.loads(export.environment[devices.APPLE_SIGNING])['xcodebuild_authentication'], KEY)
        with self.assertRaisesRegex(ValueError, 'Apple signing .*No App Store profile'):
            planned(problems=['No App Store profile grants the App Group.'])

    def test_shared_archive_integrity_is_checked_before_either_export(self):
        from logistics_build import manager_packages as packages
        from mobile_build.deployment import testflight_tools as tools
        release = self.root / 'release.json'; release.write_text('{"identity":{}}')
        state = self.root / 'state.json'; state.write_text(json.dumps(dict(workspace=str(self.root),
            release_sha256=file_sha256(release), archive_sha256='archive-hash')))
        with patch.object(tools,'archive_fingerprint',return_value='archive-hash'):
            packages.checked_archive(state)
            release.write_text('{"identity":{"changed":true}}')
            with self.assertRaisesRegex(ValueError,'archive changed'):packages.checked_archive(state)
        with patch.object(tools,'archive_fingerprint',return_value='different'):
            with self.assertRaises(ValueError):packages.checked_archive(state)

    def check_ios_install_readback(self, apps=None, error=None):
        from mobile_build.deployment import device_tools as ios
        identity = dict(bundle_id=devices.BUNDLE, team_id='ABCDEFGHIJ')
        config = self.mobile / '.device.json'
        data = dict(self.data, platform='ios', workspace=str(self.root), config=str(config),
                    config_sha256=file_sha256(config), identity=identity,
                    targets=[dict(id='udid-1', connection='udid-1', name='iPhone')])
        self.report.write_text(json.dumps(data)); self.env['BUILD_MANAGER_APPROVED_ARTIFACTS'] = json.dumps([
            dict(original_path=str(self.report.resolve()), sha256=file_sha256(self.report))])
        expected = dict(bundleIdentifier=devices.BUNDLE, version='0.2.0', bundleVersion='202611043')
        def extract(command, **kwargs):
            app = Path(command[-1]) / 'Logistics Mobile.app'; app.mkdir()
            (app / 'Info.plist').write_bytes(plistlib.dumps(dict(CFBundleIdentifier=devices.BUNDLE,
                CFBundleShortVersionString='0.2.0', CFBundleVersion='202611043')))
        responses = [{'devices': []}, {'installed': True}, error if error is not None else {'apps': apps}]
        with patch.dict(os.environ, self.env), patch.object(ios, 'installed', return_value=[]), \
                patch.object(ios, 'choose', return_value=('/fake/xcode','sdk')), \
                patch.object(ios, 'device_json', side_effect=responses) as native, \
                patch.object(ios, 'select_device', return_value=({},'udid-1',{})), \
                patch.object(ios, 'validate_app', return_value=identity), patch('subprocess.run', side_effect=extract):
            try:
                result = devices.install(self.report, 'udid-1', self.receipt)
            finally:
                self.assertEqual(native.call_args_list[1].args[0][:5],
                                 ['device','install','app','--device','udid-1'])
                self.assertEqual(native.call_args_list[2].args[0],
                                 ['device','info','apps','--device','udid-1'])
                self.assertFalse(list(self.root.glob('install-*')))
        self.assertEqual(result['installed_identity'], dict(device='udid-1', **expected))
        return result

    def test_ios_installs_and_reads_back_exact_package_on_only_selected_udid(self):
        result = self.check_ios_install_readback([dict(bundleIdentifier=devices.BUNDLE,
            version='0.2.0', bundleVersion='202611043')])
        self.assertEqual(result['device'], 'udid-1')
        self.assertEqual(json.loads(self.receipt.read_text())['installed_identity'], result['installed_identity'])

    def test_ios_missing_duplicate_wrong_version_build_or_malformed_readback_never_reports_installed(self):
        expected = dict(bundleIdentifier=devices.BUNDLE, version='0.2.0', bundleVersion='202611043')
        for apps in ([], [expected, expected], [dict(expected, version='0.1.0')],
                     [dict(expected, bundleVersion='202611042')], [dict(expected, bundleIdentifier='other')],
                     None, ['malformed']):
            with self.subTest(apps=apps):
                attempt = self.receipt.with_suffix('.attempt.json')
                attempt.unlink(missing_ok=True)
                with self.assertRaisesRegex(RuntimeError, 'installation is unverified'):
                    self.check_ios_install_readback(apps)
                self.assertFalse(self.receipt.exists())
                self.assertEqual(json.loads(attempt.read_text())['status'], 'unknown')

    def test_ios_postinstall_query_failure_preserves_primary_and_unresolved_attempt(self):
        primary = RuntimeError('device became locked after install')
        with self.assertRaises(RuntimeError) as caught:
            self.check_ios_install_readback(error=primary)
        self.assertIs(caught.exception, primary)
        self.assertFalse(self.receipt.exists())
        self.assertEqual(json.loads(self.receipt.with_suffix('.attempt.json').read_text())['status'], 'unknown')

    def test_ios_preparation_builds_generic_target_without_contacting_devices(self):
        from mobile_build.deployment import device_tools as ios
        workspace = self.root / 'workspace'; workspace.mkdir()
        config = self.mobile / '.device.json'
        data = dict(self.data, platform='ios', root=str(self.root), workspace=str(workspace), config=str(config),
                    config_sha256=file_sha256(config), targets=[dict(id='udid-1',name='iPhone')], apple=helper_values())
        recipe = self.root / 'recipe.json'; recipe.write_text(json.dumps(data))
        def archive(command, **kwargs):Path(command[-1]).write_bytes(b'archive')
        with patch.object(devices, 'check_source'), patch.object(ios, 'installed', return_value=[]), \
                patch.object(ios, 'choose', return_value=('/fake/xcode','sdk')), \
                patch.object(ios, 'refresh_sources'), patch.object(ios, 'prepare_project'), \
                patch.object(ios, 'run') as build, patch.object(ios, 'device_json', side_effect=AssertionError('No devices')), \
                patch.object(devices, 'verify_signed', return_value=SIGNED), \
                patch.object(ios, 'validate_app', return_value={'team_id':'ABCDEFGHIJ'}), patch('subprocess.run', side_effect=archive):
            devices.prepare(recipe, file_sha256(recipe))
        command = build.call_args.args[0]
        self.assertIn('generic/platform=iOS', command)
        self.assertNotIn('udid-1', command)


KEY = ['-authenticationKeyPath', '/protected/AuthKey.p8', '-authenticationKeyID', 'KEYID',
       '-authenticationKeyIssuerID', 'issuer']


GROUP = 'group.' + devices.BUNDLE
SIGNED = dict(certificate='A' * 40, bundles=[dict(bundle_id=devices.BUNDLE, profile='uuid', kind='development')])
TARGETS = [dict(name=name, bundle_id=devices.BUNDLE + suffix, platform=platform, profile=name + '-profile', app_groups=[GROUP])
           for name, suffix, platform in (('inbox', '.inbox', 'ios'), ('widgets', '.widgets', 'ios'),
                                          ('widget_actions', '.widget-actions', 'ios'), ('watch', '.watchkitapp', 'watchos'),
                                          ('watch_widgets', '.watchkitapp.widgets', 'watchos'))]


def manager_signing(**values):
    """The Manager's resolved apple_signing for a request, as the bridge receives it."""
    signing = dict(team='ABCDEFGHIJ', bundle_id=devices.BUNDLE, profile='uuid', icloud_container='',
                   entitlements=['com.apple.developer.networking.wifi-info'], app_groups=[GROUP],
                   targets=TARGETS, problems=[], xcodebuild_authentication=KEY)
    return {devices.APPLE_SIGNING: json.dumps(dict(signing, **values))}


def helper_values(**values):
    from build_manager.buildkit import signing as apple
    return apple.values(json.loads(manager_signing(**values)[devices.APPLE_SIGNING]))


class ManagerAppleSigningTests(unittest.TestCase):
    """The Manager's shared Apple signing and its helper sign device builds; Logistics still verifies."""

    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop(devices.APPLE_SIGNING, None)

    def test_manager_values_reach_the_device_recipe(self):
        os.environ.update(manager_signing())
        values = devices.ios_signing(dict(bundle_id=devices.BUNDLE))
        self.assertEqual(values, helper_values())
        self.assertEqual((values['team'], values['authentication']), ('ABCDEFGHIJ', KEY))
        self.assertEqual([row['bundle_id'] for row in values['targets']], [row['bundle_id'] for row in TARGETS])

    def test_problems_refuse_the_device_build_and_name_the_setting(self):
        os.environ.update(manager_signing(team='', problems=['Enter the Apple development team ID.']))
        with self.assertRaisesRegex(ValueError, r'^Apple signing \(Build Manager › Project settings › Apple signing\): '
                                                r'Enter the Apple development team ID\.$'):
            devices.ios_signing(dict(bundle_id=devices.BUNDLE, team_id='ABCDEFGHIJ'))

    def test_a_missing_team_names_the_setting(self):
        os.environ.update(manager_signing(team=''))
        with self.assertRaisesRegex(ValueError, 'Enter the Apple development team in the Build Manager › Project settings › Apple signing'):
            devices.ios_signing({})

    def test_a_team_other_than_the_installed_apps_is_refused(self):
        os.environ.update(manager_signing(team='ZZZZZZZZZZ'))
        with self.assertRaisesRegex(ValueError, 'refusing to change the app identity'):
            devices.ios_signing(dict(bundle_id=devices.BUNDLE, team_id='ABCDEFGHIJ'))

    def test_another_app_is_refused(self):
        os.environ.update(manager_signing(bundle_id='org.example.other'))
        with self.assertRaisesRegex(ValueError, 'another app'):
            devices.ios_signing({})

    def test_without_a_request_the_helpers_own_settings_sign(self):
        own = json.loads(manager_signing()[devices.APPLE_SIGNING])
        with patch.dict(os.environ, BUILD_MANAGER_SETTINGS=json.dumps({'apple.' + key: value for key, value in own.items()})):
            self.assertEqual(devices.ios_signing(dict(team_id='ABCDEFGHIJ')), helper_values())
        with patch.dict(os.environ, BUILD_MANAGER_SETTINGS='{}'), \
                self.assertRaisesRegex(ValueError, 'Enter the Apple development team'):
            devices.ios_signing({})

    def test_ios_preparation_signs_with_the_helpers_arguments_and_verifies(self):
        from mobile_build.deployment import device_tools as ios
        with TemporaryDirectory() as folder:
            root = Path(folder); workspace = root / 'workspace'; workspace.mkdir()
            config = root / '.device.json'
            config.write_text(json.dumps(dict(bundle_id=devices.BUNDLE, device_id='udid-1')))
            targets = [dict(id='udid-1', name='iPhone')]
            data = dict(schema=1, platform='ios', root=str(root), workspace=str(workspace), config=str(config),
                        config_sha256=file_sha256(config), source={}, targets=targets, apple=helper_values())
            recipe = root / 'recipe.json'; recipe.write_text(json.dumps(data))
            def archive(command, **kwargs):Path(command[-1]).write_bytes(b'archive')
            with patch.object(devices, 'check_source'), patch.object(ios, 'installed', return_value=[]), \
                    patch.object(ios, 'choose', return_value=('/fake/xcode', 'sdk')), \
                    patch.object(ios, 'refresh_sources'), patch.object(ios, 'prepare_project') as prepare_project, \
                    patch.object(ios, 'run') as build, patch.object(ios, 'device_json', side_effect=AssertionError('No devices')), \
                    patch.object(ios, 'validate_app', return_value={'team_id': 'ABCDEFGHIJ'}) as validate, \
                    patch.object(devices, 'verify_signed', return_value=SIGNED) as verify, \
                    patch('subprocess.run', side_effect=archive):
                prepared = devices.prepare(recipe, file_sha256(recipe))
        prepare_project.assert_called_once_with('ABCDEFGHIJ')
        self.assertEqual(validate.call_args.args[1], 'ABCDEFGHIJ')
        verify.assert_called_once_with(ios.APP, helper_values(), targets, workspace / 'signing-verified.json')
        # The certificate and each bundle's profile travel with the reviewed package.
        self.assertEqual(prepared['signing'], SIGNED)
        command = build.call_args.args[0]
        for argument in ('-allowProvisioningUpdates', '-allowProvisioningDeviceRegistration', 'CODE_SIGN_STYLE=Automatic',
                         'DEVELOPMENT_TEAM=ABCDEFGHIJ', 'BUILD_MANAGER_BUNDLE_ID_WIDGET_ACTIONS=' + devices.BUNDLE + '.widget-actions'):
            self.assertIn(argument, command)
        self.assertEqual(command[command.index('-authenticationKeyPath') + 1], KEY[1])
        self.assertEqual(command[command.index('-authenticationKeyID') + 1], 'KEYID')
        self.assertEqual(command[-1], 'build')

    def test_signed_app_is_verified_per_bundle_against_the_selected_devices(self):
        import inspect
        from build_manager.buildkit import signing as apple
        values = helper_values()
        newest = 'A' * 40
        row = dict(bundle_id=devices.BUNDLE, profile='refreshed', kind='development', team='ABCDEFGHIJ', problems=[])
        clean = dict(bundles=[row], missing_targets=[], problems=[])
        folder = TemporaryDirectory(); self.addCleanup(folder.cleanup)
        record = Path(folder.name) / 'signing-verified.json'
        with patch.object(apple, 'identity', return_value=(newest, 'Apple Development: Fixture')) as identity, \
                patch.object(apple, 'verify', return_value=clean) as verify:
            summary = devices.verify_signed('/built.app', values, [dict(id='udid-1'), dict(id='udid-2')], record)
        identity.assert_called_once_with(purpose='development', team='ABCDEFGHIJ')
        app, checked = verify.call_args.args
        self.assertEqual(app, '/built.app')
        # Xcode may refresh a profile while building; the helper still checks everything else, and
        # every bundle, framework and library must carry the Manager's one development certificate.
        self.assertEqual(verify.call_args.kwargs, dict(automatic=True, devices=['udid-1', 'udid-2'], certificate=newest))
        self.assertEqual(checked, values)
        self.assertEqual(summary, dict(certificate=newest, bundles=[dict(bundle_id=devices.BUNDLE, profile='refreshed',
                                                                          kind='development')]))
        self.assertIn(newest, record.read_text())  # The whole report, with the certificate, is kept.
        self.assertTrue({'automatic', 'certificate'} <= set(inspect.signature(apple.verify).parameters))
        self.assertIn('team', inspect.signature(apple.identity).parameters)
        older = devices.BUNDLE + '.app/Frameworks/Python.framework: It does not satisfy certificate leaf = H"' + newest + '".'
        for report, message in ((dict(clean, problems=[devices.BUNDLE + '.inbox: The signed app lacks ' + GROUP + '.']), 'lacks'),
                                (dict(clean, missing_targets=[devices.BUNDLE + '.widgets']), 'Missing signed target'),
                                (dict(clean, problems=[older]), 'certificate leaf')):
            with patch.object(apple, 'identity', return_value=(newest, 'Apple Development: Fixture')), \
                    patch.object(apple, 'verify', return_value=report), self.assertRaisesRegex(ValueError, message):
                devices.verify_signed('/built.app', values, [dict(id='udid-1')])
