"""Project-owned combined plans; native tools/providers never run in these tests."""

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
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from build_manager import Executor, Phase, Plan
from build_manager.test_manifest import resolve_test_group_suites as _resolve_suites
from build_manager.journeys import for_host, validate_plan
from build_manager.workflows import transitive_dependency_ids, approve
from logistics_build.build_project import LogisticsProject
from logistics_build.manager_journeys import PlanningContext

ROOT = Path(__file__).resolve().parents[3]


class FixtureProject(LogisticsProject):
    def __init__(self, root):
        super().__init__(root)
        self.calls = []
        self.interpreter = Path(sys.executable)

    def _make_plan(self, operation, target, backend, *, _context=None, revision='working-tree', include_ipad=False, **options):
        self.calls.append((operation, target, _context, include_ipad))
        source = _context.source(self, revision)
        workspace = self.private / 'workspaces' / target
        env = {'FIXTURE': 'non-secret'}
        def phase(name, kind='test', deps=(), always=False):
            return Phase(name, (sys.executable, '-c', 'pass'), str(self.root), dependencies=deps,
                         kind=kind, always=always, environment=env,
                         artifacts=() if always else (str(workspace / (name + '.json')),))
        if operation == 'Test':
            names = ('android-native', 'android-runtime') if target == 'android' else (
                ('iphone', 'duo', 'ipad', 'ios-runtime') if include_ipad else ('iphone', 'duo', 'ios-runtime')) if target == 'ios' else ('desktop',)
            phases = (phase('build', 'build'), *(phase(name, deps=('build',)) for name in names),
                      phase('cleanup', 'cleanup', always=True))
            return Plan('Logistics', 'Test', source, phases, str(workspace), backend=backend)
        if operation == 'Release':
            return Plan('Logistics', operation, source, (phase('release-source-and-gates'),), str(workspace), backend='GitHub', effect='publish')
        preparation = phase('prepare-verified-artifact', 'build', deps=('build-release-archive',) if target == 'ios' else ())
        phases = (phase('build-release-archive', 'build'), preparation) if target == 'ios' else (preparation,)
        return Plan('Logistics', operation, source, phases, str(workspace), backend=backend, effect='build')


class JourneyAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory(); self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        descriptor = json.loads((ROOT / 'build-project.json').read_text())
        (self.root / 'build-project.json').write_text(json.dumps(descriptor))
        (self.root / 'build-tests.json').write_text((ROOT / 'build-tests.json').read_text())
        self.values = {'tools.desktop_python': sys.executable, 'tools.mobile_python': sys.executable,
                       'auth.github_reference': 'GH_TOKEN', 'github.repository': 'fixture/repo',
                       'testflight.app_id': 'fixture-ios', 'testflight.external_group': 'Fixture testers',
                       'firebase.app_id': 'fixture-android', 'firebase.group': 'Fixture testers'}
        self.source = dict(logistics_commit='a' * 40, commonUtils_commit='b' * 40, dirty=False, fingerprint='fixture', selection='HEAD')
        # These adapter tests exercise scheduling and reviewed delivery, not
        # checkout identity. Keep the engine fixed across pause/resume even
        # when the editable manager or commonUtils is being developed locally.
        engine = dict(api=1,
                      manager=dict(commit='c' * 40, dirty=False, fingerprint='manager-fixture'),
                      commonUtils=dict(commit='b' * 40, dirty=False, fingerprint='commonutils-fixture'))
        # Posing as macOS below changes sys.platform for every module. Load what the executor imports
        # lazily first: urllib.request reads the platform on import and needs a macOS-only module there.
        import build_manager.host_tools  # noqa: F401
        for target, options in (
                ('build_manager.identity.capture_engine_source_identity', {'return_value': engine}),
                ('build_manager.resources.default_directory', {'return_value': self.root / 'resources'}),
                ('build_manager.test_manifest.resolve_test_group_suites', {'side_effect': lambda root, group: _resolve_suites(ROOT, group)}),
                ('logistics_build.build_retention.clean', {'return_value': []}),
                ('logistics_build.build_project.identity', {'return_value': self.source}),
                ('logistics_build.build_project.manager_settings.settings', {'side_effect': lambda *_, **kwargs: (dict(self.values, **kwargs.get('overrides', {})), {})}),
                ('logistics_build.build_project.manager_settings.defaults', {'side_effect': lambda *_: dict(self.values)}),
                ('logistics_build.build_project.manager_settings.app_version', {'return_value': '1.2.3'}),
                ('logistics_build.release_naming.source_version', {'return_value': '1.2.3'}),
                ('logistics_build.build_project.sys.platform', {'new': 'darwin'})):
            patcher = patch(target, **options); patcher.start(); self.addCleanup(patcher.stop)
        # Resolve capability defaults under the same declared host used below.
        # Constructing first captured Linux/Windows backends on those CI hosts.
        self.project = FixtureProject(self.root)

    def make(self, goal='deliver', platforms=None, destinations=None, **options):
        return self.project.make_journey(goal, platforms or ['android', 'ios'],
            destinations if destinations is not None else ['firebase', 'testflight'], revision='HEAD', **options)

    def test_development_device_destination_is_scoped_and_allows_captured_local_edits(self):
        self.source['dirty'] = True
        def device_plan(project, target, recipients, context, revision, *, shared, skip_tests):
            build = Phase('prepare-device-app', (sys.executable, '-c', 'pass'), str(self.root), effect='build', kind='build')
            install = Phase('install-phone', (sys.executable, '-c', 'pass'), str(self.root), effect='deploy', dependencies=(build.id,))
            return Plan('Logistics', 'Device app', context.source(project, revision), (build, install), str(self.root / 'devices'))
        with patch('logistics_build.manager_devices.make_plan', side_effect=device_plan) as make:
            plan = self.make(platforms=['android'], destinations=['android-devices'], run_overrides={'devices.android':'["serial-1"]'})
        self.assertIn('android.validated', transitive_dependency_ids(plan, 'android.devices.install-phone'))
        self.assertEqual(plan.journey['destinations']['android-devices']['platforms'], ['android'])
        self.assertEqual(make.call_args.args[2][0]['id'], 'serial-1')
        self.assertFalse(make.call_args.kwargs['skip_tests'])
        self.assertTrue(plan.source['dirty'])
        self.assertNotIn('android.validation.release-acceptance', {phase.id for phase in plan.phases})
        validate_plan(plan)

    def test_explicit_debug_device_only_plan_omits_tests_but_keeps_reviewed_install(self):
        def device_plan(project, target, recipients, context, revision, *, shared, skip_tests):
            build = Phase('prepare-device-app', (sys.executable, '-c', 'pass'), str(self.root), effect='build', kind='build')
            install = Phase('install-phone', (sys.executable, '-c', 'pass'), str(self.root), effect='deploy', dependencies=(build.id,))
            return Plan('Logistics', 'Device app', context.source(project, revision), (build, install), str(self.root / 'devices'))
        with patch('logistics_build.manager_devices.make_plan', side_effect=device_plan) as make:
            plan = self.project.make_journey('deliver', [], ['android-devices'], revision='HEAD',
                run_overrides={'devices.android': '["serial-1"]'})
        self.assertTrue(make.call_args.kwargs['skip_tests'])
        self.assertEqual(self.project.calls, [])
        self.assertEqual(plan.journey['platforms'], {})
        self.assertEqual([p.effect for p in plan.phases], ['build', 'deploy'])
        self.assertEqual(plan.phases[-1].dependencies, ('android.devices.prepare-device-app',))
        validate_plan(plan)
        with self.assertRaisesRegex(ValueError, 'native test platform'):
            self.project.make_journey('deliver', [], ['android-devices'], revision='HEAD',
                run_overrides={'devices.android': '["serial-1"]', 'devices.android_variant': 'release'})

    def test_mixed_signing_locks_both_recipe_workspaces_through_execution(self):
        from build_manager.locking import workspace_lock
        from logistics_build.manager_devices import make_plan

        targets = [dict(id=mode, name=mode, android_signing=dict(mode=mode, certificate=cert * 64))
                   for mode, cert in (('debug', 'a'), ('beta', 'b'))]
        source = dict(self.source, effective_settings=dict(values=self.values))
        context = PlanningContext(str(self.root), 'HEAD', json.dumps(source))

        def capture_snapshot(root, destination, revision, **kwargs):
            (destination / 'mobile_build').mkdir(parents=True, exist_ok=True)

        with patch('logistics_build.build_snapshots.materialize', side_effect=capture_snapshot), \
                patch('logistics_build.manager_devices.selected_devices', return_value=targets):
            direct = make_plan(self.project, 'android', targets, context, 'HEAD')
            journey = self.project.make_journey('deliver', [], ['android-devices'], revision='HEAD',
                run_overrides={'devices.android': '["debug", "beta"]'})
        validate_plan(journey)

        for name, plan in (('direct', direct), ('journey', journey)):
            with self.subTest(plan=name):
                workspaces = [Path(phase.environment['LOGISTICS_DEPLOY_WORKSPACE'])
                              for phase in plan.phases if phase.effect == 'build']
                self.assertEqual(len(workspaces), 2)
                primary, secondary = (path / 'operation.lock' for path in workspaces)
                deploy = self.project.mobile / '.deploy-workspaces/deploy.lock'
                expected = {str(deploy), str(secondary)}
                if name == 'journey':
                    expected.add(str(primary))
                self.assertEqual(set(plan.resource_locks), expected)

                marker = self.root / (name + '-ran')
                probe = Phase('probe', (sys.executable, '-c',
                    'from pathlib import Path; import sys; Path(sys.argv[1]).touch()', str(marker)),
                    str(self.root), effect='inspect')
                executable = replace(plan, phases=(probe,), journey={}, effect='inspect')
                runner = Executor(resource_directory=self.root / 'slots', evidence_directory=self.root / 'evidence')
                for index, lock in enumerate((primary, secondary)):
                    with workspace_lock(lock):
                        blocked = runner.run(executable, self.root / f'{name}-blocked-{index}')
                    self.assertEqual(blocked['status'], 'failed')
                    self.assertIn('Another operation owns this workspace', blocked['error'])
                    self.assertFalse(marker.exists())

                # Inspect the locks from a separate thread while a phase is
                # running, using the same API as retention and other runs.
                observed = []
                launch = runner.run_phase

                def observe(*args, **kwargs):
                    for lock in (primary, secondary, deploy):
                        with self.assertRaisesRegex(RuntimeError, 'Another operation owns this workspace'):
                            with workspace_lock(lock):
                                self.fail(f'Execution released {lock} too early')
                        observed.append(lock)
                    return launch(*args, **kwargs)

                with patch.object(runner, 'run_phase', side_effect=observe):
                    completed = runner.run(executable, self.root / (name + '-completed'))
                self.assertEqual(completed['status'], 'passed', completed.get('error'))
                self.assertTrue(marker.is_file())
                self.assertEqual(observed, [primary, secondary, deploy])

    def test_release_device_reuses_one_preparation_regardless_of_destination_order(self):
        def device_plan(project, target, recipients, context, revision, *, shared, skip_tests):
            prepare = Phase('prepare-device-app', (sys.executable, '-c', 'pass'), str(self.root), effect='build', kind='build')
            install = Phase('install-phone', (sys.executable, '-c', 'pass'), str(self.root), effect='deploy', dependencies=(prepare.id,))
            return Plan('Logistics', 'Release device', context.source(project, revision), (prepare, install), str(self.root / 'devices'))
        for target, service in (('android','firebase'), ('ios','testflight')):
            self.project.calls.clear()
            with patch('logistics_build.manager_devices.make_plan', side_effect=device_plan) as make:
                plan = self.make(platforms=[target], destinations=[target+'-devices', service], run_overrides={
                    'devices.'+target:'["phone"]', 'devices.'+target+'_variant':'release'})
            shared = make.call_args.kwargs['shared']
            expected = target + '.preparation.' + ('build-release-archive' if target == 'ios' else 'prepare-verified-artifact')
            self.assertEqual(shared.id, expected)
            self.assertIn(shared.id, transitive_dependency_ids(plan, target+'.devices.install-phone'))
            self.assertEqual(sum(call[0].startswith('Prepare ') for call in self.project.calls), 1)
            validate_plan(plan)

    def test_release_only_ios_devices_do_not_export_or_upload_testflight(self):
        def device_plan(project, target, recipients, context, revision, *, shared, skip_tests):
            install = Phase('install-phone', (sys.executable, '-c', 'pass'), str(self.root), effect='deploy')
            return Plan('Logistics', 'Release device', context.source(project, revision), (install,), str(self.root / 'devices'))
        with patch('logistics_build.manager_devices.make_plan', side_effect=device_plan):
            plan = self.make(platforms=['ios'], destinations=['ios-devices'], run_overrides={
                'devices.ios':'["phone"]', 'devices.ios_variant':'release'})
        self.assertIn('ios.preparation.build-release-archive', transitive_dependency_ids(plan, 'ios.devices.install-phone'))
        self.assertFalse(any(p.effect == 'upload' or p.id.endswith('prepare-verified-artifact') for p in plan.phases))

    def test_release_device_accepts_captured_working_source(self):
        self.source['dirty'] = True
        with patch('logistics_build.manager_devices.make_plan') as device:
            device.return_value = Plan('Logistics', 'Device', self.source,
                (Phase('install', (sys.executable, '-c', 'pass'), str(self.root), effect='deploy'),), str(self.root/'devices'))
            plan = self.make(platforms=['android'], destinations=['android-devices'], run_overrides={
                'devices.android':'["phone"]', 'devices.android_variant':'release'})
            self.assertTrue(plan.source['dirty'])
            self.assertIn('android.validated', transitive_dependency_ids(plan, 'android.devices.install'))


    def test_shared_tester_message_maps_to_both_owned_service_fields(self):
        from logistics_build.manager_journeys import run_values
        self.assertEqual(run_values({'testers.message': 'Try search'}),
            {'firebase.release_notes': 'Try search', 'google_play.release_notes': 'Try search',
             'testflight.what_to_test': 'Try search'})
        for message in ('', '  \n '):
            with self.subTest(message=message):
                self.assertEqual(run_values({'testers.message': message}), {})

    def test_restored_blank_shared_message_preserves_captured_service_defaults(self):
        self.values.update({'testflight.what_to_test': 'Check received files',
                            'firebase.release_notes': 'Check Android navigation'})
        for message in ('', '  \n '):
            with self.subTest(message=message):
                plan = self.make(run_overrides={'testers.message': message})
                captured = plan.source['effective_settings']['values']
                self.assertEqual(captured['testflight.what_to_test'], 'Check received files')
                self.assertEqual(captured['firebase.release_notes'], 'Check Android navigation')
                self.assertEqual(plan.source['run_overrides'], {})

    def test_blank_saved_shared_message_preserves_distinct_service_notes(self):
        from logistics_build.manager_journeys import run_values
        saved = {'testers.message': '', 'testflight.what_to_test': 'Check received files',
                 'firebase.release_notes': 'Check Android navigation'}
        expected = {key: value for key, value in saved.items() if key != 'testers.message'}
        self.assertEqual(run_values(saved), expected)
        saved['testers.message'] = 'Check both platforms'
        self.assertEqual(run_values(saved), {
            'testflight.what_to_test': 'Check both platforms',
            'firebase.release_notes': 'Check both platforms', 'google_play.release_notes': 'Check both platforms'})

    def test_shared_capture_and_destination_platform_gates_precede_their_delivery(self):
        plan = self.make()
        validate_plan(plan)
        contexts = [call[2] for call in self.project.calls]
        self.assertTrue(all(context is contexts[0] for context in contexts))
        self.assertIsInstance(contexts[0], PlanningContext)
        self.assertTrue(next(call[3] for call in self.project.calls if call[:2] == ('Test', 'ios')))
        names = {phase.id for phase in plan.phases}
        self.assertIn('ios.validation.ipad', names)
        for target in ('ios', 'android'):
            for consumer in ('portable-contracts', 'desktop-ui', 'mobile-host'):
                self.assertIn(target + '.validation.commonutils', transitive_dependency_ids(plan, target + '.validation.' + consumer))
            self.assertIn(target + '.validation.commonutils', transitive_dependency_ids(plan, target + '.validated'))
        self.assertIn('android.validation.release-acceptance', names)
        self.assertIn('ios.validation.release-acceptance', names)
        for name, target in (('firebase.upload', 'android'), ('testflight.upload', 'ios')):
            self.assertIn(target + '.validated', transitive_dependency_ids(plan, name))
            other = 'ios' if target == 'android' else 'android'
            self.assertNotIn(other + '.validated', transitive_dependency_ids(plan, name))
        self.assertEqual(sum(phase.id.endswith('.prepare-verified-artifact') for phase in plan.phases), 2)
        for phase in plan.phases:
            if '.preparation.' in phase.id:
                target = phase.id.split('.')[0]
                self.assertIn(target + '.validated', transitive_dependency_ids(plan, phase.id))
        self.assertNotIn('android.validated', transitive_dependency_ids(plan, 'ios.validation.build'))
        self.assertFalse(any('.admit-validation' in phase.id for phase in plan.phases))
        for target, other in (('ios', 'android'), ('android', 'ios')):
            for phase in plan.phases:
                if phase.id.startswith(target + '.validation.'):
                    self.assertFalse(any(name.startswith(other + '.') for name in (*phase.dependencies, *phase.waits_for)))
        self.assertNotIn('host.mobile-device-session', plan.resources)
        self.assertIn(str(self.project.private / 'workspaces/android/operation.lock'), plan.resource_locks)

    def test_mobile_branches_overlap_but_shared_build_steps_do_not(self):
        from build_manager.scheduler import configure as admission
        from build_manager.test_workers import configure
        resources = self.root / 'resources'
        configure(dict(per_platform=1, host=2), resources)
        # A line of its own with no load-gated class: the overlap must not depend on how busy the host is.
        admission(directory=resources, admission={'heavy': [], 'min_free_gb': 0})
        plan = self.make('validate', platforms=['ios', 'android'], destinations=[])
        ready = {target: self.root / (target + '-ready.json') for target in ('ios', 'android')}
        def command(phase):
            target = phase.id.split('.')[0]
            report = self.root / (phase.id + '.json')
            if phase.id in {'ios.validation.commonutils', 'android.validation.commonutils'}:
                other = 'ios' if target == 'android' else 'android'
                code = ('import time,json;from pathlib import Path;start=time.perf_counter_ns();'
                        f'Path({str(ready[target])!r}).write_text(str(start));'
                        'deadline=time.monotonic()+5\n'
                        f'while not Path({str(ready[other])!r}).exists():\n'
                        '    assert time.monotonic()<deadline, "Mobile branches were serialized"\n'
                        '    time.sleep(.01)\n'
                        'time.sleep(.1)\n'
                        f'Path({str(report)!r}).write_text(json.dumps([start,time.perf_counter_ns()]))')
            elif phase.id in {'ios.validation.build', 'android.validation.build'}:
                code = ('import time,json;from pathlib import Path;start=time.perf_counter_ns();time.sleep(.2);'
                        f'Path({str(report)!r}).write_text(json.dumps([start,time.perf_counter_ns()]))')
            else:
                code = 'pass'
            return (sys.executable, '-c', code)
        phases = tuple(replace(phase, argv=command(phase), artifacts=(), artifact_types={}, environment={k: v for k, v in phase.environment.items() if k.startswith('BUILD_MANAGER_TEST_')}) for phase in plan.phases)
        result = Executor(resource_directory=resources).run(replace(plan, phases=phases), self.root / 'result')
        self.assertEqual(result['status'], 'passed',
                         [(row['id'], row.get('error')) for row in result['phases'] if row['status'] != 'passed'])
        checks = [json.loads((self.root / (target + '.validation.commonutils.json')).read_text()) for target in ('ios', 'android')]
        self.assertLess(max(row[0] for row in checks), min(row[1] for row in checks))
        builds = [json.loads((self.root / (target + '.validation.build.json')).read_text()) for target in ('ios', 'android')]
        self.assertTrue(builds[0][1] <= builds[1][0] or builds[1][1] <= builds[0][0])

    def test_mobile_delivery_has_worker_priority_without_dropping_desktop_gates(self):
        with patch.object(self.project, 'backend_options', return_value=['This Mac', 'Fedora container', 'Windows VM']):
            plan = self.make(platforms=['macos', 'linux', 'windows', 'ios', 'android'],
                             backends={'macos': 'This Mac', 'linux': 'Fedora container', 'windows': 'Windows VM',
                                       'ios': 'This Mac', 'android': 'This Mac'})
        mobile = ('ios.', 'android.', 'testflight.', 'firebase.')
        mobile_positions = [i for i, phase in enumerate(plan.phases) if phase.id.startswith(mobile)]
        desktop_positions = [i for i, phase in enumerate(plan.phases)
                             if phase.id.startswith(('macos.', 'linux.', 'windows.'))]
        self.assertLess(max(mobile_positions), min(desktop_positions))
        self.assertEqual(set(plan.journey['platforms']), {'macos', 'linux', 'windows', 'ios', 'android'})
        for step, own_gate in (('firebase.upload', 'android.validated'), ('testflight.upload', 'ios.validated')):
            dependencies = transitive_dependency_ids(plan, step)
            self.assertIn(own_gate, dependencies)
            self.assertFalse(any(gate in dependencies for gate in ('macos.validated', 'linux.validated', 'windows.validated')))

    def test_validation_has_no_preparation_or_external_effects_and_no_cleanup_deadlock(self):
        plan = self.make('validate', destinations=[])
        self.assertEqual(plan.journey['destinations'], {})
        self.assertFalse(any(p.effect in {'publish', 'upload', 'deploy'} for p in plan.phases))
        self.assertFalse(any('.preparation.' in p.id for p in plan.phases))
        self.assertTrue(next(p for p in plan.phases if p.id == 'android.validation.cleanup').dependencies)
        self.assertFalse(any(call[0] != 'Test' for call in self.project.calls))

    def test_actual_dependency_graph_pauses_and_reuses_preparation_for_reviewed_delivery(self):
        plan = self.make()
        # Exercise the real produced graph/scheduler with harmless commands,
        # removing native expected reports rather than fabricating native evidence.
        def command(phase):
            if phase.effect == 'upload':
                target = self.root / (phase.id + '.json')
                # Both uploads must enter before either can finish. A fixed
                # sleep can miss overlap when a busy host delays child startup.
                ready = [self.root / (name + '.ready') for name in ('firebase', 'testflight')]
                own = ready[0 if phase.id == 'firebase.upload' else 1]
                script = ('import json,time\nfrom pathlib import Path\n'
                    # Windows wall-clock timestamps can share a coarse tick.
                    # QPC-backed integer intervals retain the strict overlap check.
                    'start=time.perf_counter_ns()\ndeadline=time.monotonic()+30\n'
                    f'Path({str(own)!r}).touch()\n'
                    f'while not all(Path(p).exists() for p in {[str(p) for p in ready]!r}):\n'
                    '    assert time.monotonic()<deadline, "Uploads did not execute concurrently"\n'
                    '    time.sleep(.01)\n'
                    f'Path({str(target)!r}).write_text(json.dumps([start,time.perf_counter_ns()]))')
                return (sys.executable, '-c', script)
            return (sys.executable, '-c', 'pass')
        phases = tuple(replace(p, argv=command(p), artifacts=(), artifact_types={}, environment={k: v for k, v in p.environment.items() if k.startswith('BUILD_MANAGER_TEST_')}) for p in plan.phases)
        plan = replace(plan, phases=phases)
        executor = Executor(resource_directory=self.root / 'resources')
        first = executor.run(plan, self.root / 'result')
        self.assertEqual(first['status'], 'awaiting_review')
        self.assertEqual(first['phases'][-1]['status'], 'awaiting_review')
        approvals = tuple(approve(plan, name, first) for name in ('firebase.upload', 'testflight.upload'))
        last = executor.run(plan, self.root / 'result', resume=True, approvals=approvals)
        self.assertEqual(last['status'], 'passed')
        a, b = [json.loads((self.root / (name + '.upload.json')).read_text()) for name in ('firebase', 'testflight')]
        self.assertLess(max(a[0], b[0]), min(a[1], b[1]))
        retained = {row['id']: row for row in first['phases'] if row['status'] == 'passed'}
        self.assertTrue(all(row['started_at'] == retained[row['id']]['started_at'] for row in last['phases'] if row['id'] in retained))

    def test_failed_android_blocks_firebase_but_ios_can_prepare_and_deliver(self):
        plan = self.make()
        phases = tuple(replace(p, argv=(sys.executable, '-c', 'raise SystemExit(1)' if p.id == 'android.validation.android-native' else 'pass'),
                               artifacts=(), artifact_types={}, environment={k: v for k, v in p.environment.items() if k.startswith('BUILD_MANAGER_TEST_')}) for p in plan.phases)
        report = Executor(resource_directory=self.root / 'resources').run(replace(plan, phases=phases), self.root / 'result')
        states = {row['id']: row['status'] for row in report['phases']}
        self.assertEqual(states['android.validation.cleanup'], 'passed')
        self.assertEqual(states['ios.validated'], 'passed')
        self.assertEqual(states['firebase.upload'], 'skipped')
        self.assertEqual(states['testflight.upload'], 'awaiting_review')
        scoped_plan = replace(plan, phases=phases)
        approval = approve(scoped_plan, 'testflight.upload', report)
        final = Executor(resource_directory=self.root / 'resources').run(scoped_plan, self.root / 'result',
            resume=True, approvals=(approval,))
        self.assertEqual(next(row['status'] for row in final['phases'] if row['id'] == 'testflight.upload'), 'passed')

    def test_github_publication_requires_desktop_platforms_and_has_exact_tag(self):
        with patch('logistics_build.build_snapshots.git', side_effect=lambda _, *args: '' if args[0] == 'status' else self.source['logistics_commit']):
            plan = self.make(platforms=['macos', 'linux', 'windows', 'android', 'ios'],
                destinations=['github', 'firebase', 'testflight'], release_tag='v1.2.3-alpha.1')
        self.assertEqual(set(plan.journey['destinations']), {'github', 'firebase', 'testflight'})
        step = next(p for p in plan.phases if p.id == 'github.delivery.release-source-and-gates')
        self.assertEqual(step.effect, 'publish')
        required = {gate for target in ('macos', 'linux', 'windows') for gate in plan.journey['platforms'][target]}
        self.assertTrue(required.issubset(transitive_dependency_ids(plan, step.id)))
        self.assertNotIn('ios.validated', transitive_dependency_ids(plan, step.id))
        self.assertNotIn('android.validated', transitive_dependency_ids(plan, step.id))
        self.assertIn('v1.2.3-alpha.1', plan.journey['destinations']['github']['identity'])

    def test_hosted_bypass_choice_does_not_remove_full_local_validation(self):
        with patch('logistics_build.build_snapshots.git', side_effect=lambda _, *args: '' if args[0] == 'status' else self.source['logistics_commit']):
            plan = self.make(platforms=['macos', 'linux', 'windows', 'android', 'ios'],
                destinations=['github'], release_tag='v1.2.3-alpha.1',
                run_overrides={'testing.github_validation': 'off'})
        self.assertEqual(plan.source['run_overrides']['testing.github_validation'], 'off')
        for target in ('macos', 'linux', 'windows', 'android', 'ios'):
            self.assertIn(target + '.validated', {phase.id for phase in plan.phases})
        self.assertEqual({call[1] for call in self.project.calls if call[0] == 'Test'},
                         {'macos', 'linux', 'windows', 'android', 'ios'})

    def test_dirty_source_missing_platform_focused_tests_and_changed_settings_fail_before_delivery(self):
        with self.assertRaisesRegex(ValueError, 'requires: android'):
            self.make(platforms=['ios'], destinations=['firebase'])
        with self.assertRaisesRegex(ValueError, 'complete project suites'):
            self.make(pattern='test_example.py')
        with patch('logistics_build.build_project.identity', return_value=dict(self.source, dirty=True)):
            plan = self.make()
            self.assertTrue(plan.source['dirty'])
            self.assertEqual(set(plan.journey['destinations']), {'firebase', 'testflight'})
            with self.assertRaisesRegex(ValueError, 'committed source'):
                self.make(platforms=['macos', 'linux', 'windows'], destinations=['github'])
        with patch('logistics_build.release_naming.suggest_tag', return_value='v1.2.3-alpha.7'), patch('logistics_build.build_snapshots.git', side_effect=['','a'*40]):
            automatic = self.make(platforms=['macos', 'linux', 'windows'], destinations=['github'])
            self.assertIn('v1.2.3-alpha.7',automatic.journey['destinations']['github']['identity'])
        with patch('logistics_build.manager_journeys.capture') as captured:
            baseline = dict(self.source, app_version='1.2.3', effective_settings=dict(values=self.values, origins={}))
            changed = dict(baseline, app_version='2.0.0')
            captured.side_effect = [PlanningContext(str(self.root), 'HEAD', json.dumps(value)) for value in (baseline, changed)]
            with self.assertRaisesRegex(ValueError, 'changed during combined planning'):
                self.make('validate', destinations=[])

    def test_direct_adapter_and_registered_descriptor_share_explicit_host_mapping(self):
        descriptor = json.loads((ROOT / 'build-project.json').read_text())
        linux = for_host(descriptor['journey'], 'linux')
        self.assertEqual(linux['platforms']['linux']['backend'], 'This Linux host')
        self.assertEqual(linux['platforms']['windows']['backend'], 'Local Parallels VM')
        with patch('logistics_build.build_project.sys.platform', 'linux'):
            project = LogisticsProject(self.root)
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                project.make_journey('validate', ['windows'], [], revision='HEAD')

    def test_context_rejects_cross_checkout_reuse_and_external_material_in_settings(self):
        context = PlanningContext('/another/checkout', 'HEAD', '{}')
        with self.assertRaisesRegex(ValueError, 'different source'):
            context.source(self.project, 'HEAD')
        self.values['auth.password'] = 'synthetic'
        with self.assertRaisesRegex(ValueError, 'secret values'):
            self.make('validate', destinations=[])

    def test_actual_source_planner_uses_shared_context_without_recapturing(self):
        project = LogisticsProject(self.root)
        source = dict(self.source, app_version='1.2.3', effective_settings=dict(values=self.values, origins={}))
        context = PlanningContext(str(self.root), 'HEAD', json.dumps(source))
        expected = Plan('Logistics', 'Test', source,
            (Phase('fixture', (sys.executable, '-c', 'pass'), str(self.root)),), str(self.root / 'workspace'))
        with patch('logistics_build.build_project.identity', side_effect=AssertionError('must use shared context')), \
                patch('logistics_build.build_project.manager_settings.settings', side_effect=AssertionError('must use frozen settings')), \
                patch('logistics_build.build_project.materialize') as materialize, \
                patch.object(project, 'mobile_plan', return_value=expected) as mobile:
            result = project._make_plan('Test', 'android', 'This Mac — Android Emulator', revision='HEAD', _context=context)
        self.assertEqual(result.source['fingerprint'], source['fingerprint'])
        self.assertEqual(mobile.call_args.args[2], source)
        self.assertEqual(mobile.call_args.args[5], self.values)
        materialize.assert_called_once()

    def test_working_manager_source_cannot_authorize_delivery_or_hosted_testing(self):
        for options in ({'goal': 'deliver', 'destinations': ['firebase']},
                        {'goal': 'validate', 'platforms': ['ios'], 'destinations': [], 'backends': {'ios': 'GitHub'}}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, 'local validation only'):
                self.make(run_overrides={'testing.manager_source': 'working-tree-local'}, **options)
        plan = self.make(goal='validate', destinations=[],
                         run_overrides={'testing.manager_source': 'working-tree-local'})
        self.assertEqual(plan.source['run_overrides']['testing.manager_source'], 'working-tree-local')

    def test_validation_only_journey_keeps_all_three_native_ios_families(self):
        plan = self.make(goal='validate', platforms=['ios'], destinations=[])
        self.assertTrue(next(call[3] for call in self.project.calls if call[1] == 'ios'))
        phases = {phase.id for phase in plan.phases}
        self.assertTrue({'ios.validation.iphone', 'ios.validation.duo', 'ios.validation.ipad'} <= phases)
        self.assertFalse(any(phase.effect in {'upload', 'publish', 'dispatch'} for phase in plan.phases))

    def test_real_bridge_action_serializes_the_integrated_plan_without_native_commands(self):
        import subprocess
        driver = '''import runpy,sys
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=[str(Path.cwd()),str(Path.cwd()/'Python/tests/tooling')]
from test_manager_journeys import JourneyAdapterTests
case=JourneyAdapterTests();case.setUp()
try:
 with patch('logistics_build.build_project.LogisticsProject',return_value=case.project):
  runpy.run_path(str(Path.cwd()/'logistics_build/manager_bridge.py'),run_name='__main__')
finally:
 case.doCleanups()
'''
        payload = dict(schema=1, action='journey_plan', values=dict(revision='HEAD',
            intent=dict(schema=1, goal='validate', platforms=['android', 'ios'], destinations=[])))
        result = subprocess.run([sys.executable, '-c', driver], cwd=ROOT, input=json.dumps(payload),
            text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        response = json.loads(result.stdout)
        self.assertEqual(response['schema'], 1)
        plan = Plan.from_data(response['result'])
        self.assertEqual(set(plan.journey['platforms']), {'android', 'ios'})
        self.assertEqual(plan.journey['destinations'], {})

    def test_unknown_declared_destination_cannot_fall_back_to_firebase(self):
        self.project.journey_capability['destinations']['new-provider'] = dict(label='Future provider', platforms=['android'])
        with self.assertRaisesRegex(ValueError, 'no reviewed integrated delivery'):
            self.make(destinations=['new-provider'])
        self.assertEqual(self.project.calls, [])

    def test_older_manager_retains_legacy_operations_and_explains_missing_journey_support(self):
        with patch.dict(sys.modules, {'build_manager.journeys': None}):
            project = LogisticsProject(self.root)
        self.assertIsNone(project.journey_capability)
        self.assertIn('Test', project.operations_for('android'))
        with self.assertRaisesRegex(RuntimeError, 'Install the reviewed local'):
            project.make_journey('validate', ['android'], [], revision='HEAD')
