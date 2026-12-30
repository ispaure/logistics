"""Check Logistics manager suite routing, selected test files and acceptance evidence."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from build_manager.test_manifest import resolve_test_group_suites as _resolve_suites
"""Named suite routing and required release evidence; no live provider/device work."""
import json
from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from build_manager import Phase, Plan
from build_manager.test_results import read_junit
from logistics_build import manager_suites as suites
from logistics_build.build_project import LogisticsProject
from logistics_build.simulator_leases import MANAGER_CLI

ROOT = Path(__file__).resolve().parents[3]


class ManagerSuiteTests(unittest.TestCase):
    def test_subtitle_pip_presets_use_one_managed_build_and_serial_owned_probes(self):
        from logistics_build import video_pip_validation
        project = LogisticsProject(ROOT)
        with TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            build = Phase('ios-build', (sys.executable, '-m', 'logistics_build.ios_backend'),
                          str(ROOT), kind='build', artifacts=(str(workspace / 'build.json'),))
            prepared = Plan('Logistics', 'Build', {}, (build,), str(workspace), backend='This Mac')
            app = workspace / 'Build/Products/Debug-iphonesimulator/Logistics Mobile.app'
            for baseline, expected in ((True, ['pip-sdr', 'pip-pq']),
                                       (False, ['pip-controls', 'pip-sdr', 'pip-pq'])):
                with (self.subTest(baseline=baseline), patch.object(project, 'mobile_plan', return_value=prepared),
                      patch.object(video_pip_validation, 'build_paths', return_value=(None, None, app))):
                    result = video_pip_validation.plan(project, {}, ROOT, workspace, {}, {}, baseline=baseline)
                    self.assertEqual(result.phases[0], build)
                    self.assertEqual(result.effect, 'test')
                    await_cleanup = build.id
                    for name, probe, cleanup in zip(expected, result.phases[1::2], result.phases[2::2], strict=True):
                        self.assertEqual(probe.id, name)
                        self.assertIn(str(app.with_name('VLCKit.framework')), probe.argv)
                        self.assertEqual('--pip-pause-baseline' in probe.argv, baseline)
                        self.assertEqual(probe.dependencies, (await_cleanup,))
                        self.assertEqual(cleanup.dependencies, (name,))
                        self.assertTrue(cleanup.always)
                        self.assertEqual(probe.argv[probe.argv.index('--recovery-lease') + 1], cleanup.argv[-1])
                        await_cleanup = cleanup.id

    def test_worker_budget_preserves_native_and_historical_runners(self):
        from build_manager import test_workers
        with TemporaryDirectory() as temporary, patch.object(sys, 'platform', 'darwin'):
            directory = Path(temporary) / 'resources'
            test_workers.configure(dict(per_platform=4, host=8), directory)
            desktop = Phase('desktop', (sys.executable, 'Python/tests/run_regressions.py', 'Python/tests',
                '--isolate-modules'), str(ROOT), environment={'QT_QPA_PLATFORM': 'offscreen'})
            mobile = replace(desktop, id='mobile', argv=(*desktop.argv[:2], 'mobile_build/tests', '--isolate-modules'),
                             environment={'TOGA_BACKEND': 'toga_dummy'})
            shared = replace(desktop, id='shared', argv=(*desktop.argv[:2], 'Python/commonUtils/tests', '--isolate-modules'))
            replay = replace(shared, id='replay', environment={'TOGA_BACKEND': 'toga_dummy'})
            native = Phase('native', (sys.executable, 'ui_tools.py'), str(ROOT), resources={'device:fixture': 1})
            plan = Plan('Fixture', 'Test', {}, (desktop, mobile, shared, replay, native), temporary)
            budgeted = suites.with_worker_budget(plan, 'android', directory=directory)
            self.assertEqual([p.resources.get(test_workers.HOST) for p in budgeted.phases], [4, 4, 4, 1, None])
            self.assertEqual(budgeted.phases[0].stop_grace, 6)
            self.assertEqual(budgeted.phases[-1], native)
            for backend in ('GitHub', 'Local Parallels VM'):
                remote = replace(plan, backend=backend)
                self.assertEqual(suites.with_worker_budget(remote, 'android', directory=directory), remote)
            historical = replace(plan, phases=(replace(desktop, cwd=temporary),))
            self.assertEqual(suites.with_worker_budget(historical, 'macos', directory=directory).phases[0].resources[test_workers.HOST], 1)

    def test_file_groups_split_the_inventory_and_only_the_pooled_step_reserves_workers(self):
        from build_manager import test_workers
        with TemporaryDirectory() as temporary, patch.object(sys, 'platform', 'darwin'):
            directory = Path(temporary) / 'resources'
            test_workers.configure(dict(per_platform=4, host=8), directory)
            whole = Phase('whole', (sys.executable, 'Python/tests/run_regressions.py', 'Python/tests',
                '--isolate-modules'), str(ROOT), environment={'QT_QPA_PLATFORM': 'offscreen'}, kind='test')
            pooled, exclusive = (replace(whole, id=group, argv=(*whole.argv, '--file-group', group))
                                 for group in ('pooled', 'exclusive'))
            plan = suites.with_reports(Plan('Fixture', 'Test', {}, (whole, pooled, exclusive), temporary), 'macos')
            whole, pooled, exclusive = suites.with_worker_budget(plan, 'macos', directory=directory).phases
        self.assertEqual([phase.resources[test_workers.HOST] for phase in (whole, pooled, exclusive)], [4, 4, 1])
        self.assertIn('ui_toolkit/test_code_font.py', pooled.test_files)
        self.assertFalse(set(pooled.test_files) & set(exclusive.test_files))
        self.assertEqual(sorted((*pooled.test_files, *exclusive.test_files)), sorted(whole.test_files))

    def test_worker_budget_matches_reviewed_files_without_importing_them(self):
        from build_manager import test_workers
        with TemporaryDirectory() as temporary, patch.object(sys, 'platform', 'darwin'):
            directory = Path(temporary) / 'resources'
            test_workers.configure(dict(per_platform=4, host=8), directory)
            for root, extra, count in (
                    ('Python/commonUtils/tests/index', (), 4),
                    ('Python/features/notes_library/tests/desktop/browser', (), 4),
                    ('Python/tests/tooling', (), 1),
                    ('Python/tests', ('--pattern', 'test_video*'), 1),
                    ('Python/commonUtils/tests', ('--pattern', 'test_markdown*', '--include-pattern', '*speech*'), 4),
                    ('Python/tests', ('--exact-file', 'ui_toolkit/test_code_font.py'), 4),
                    ('Python/tests', ('--exact-file',
                                      'Python/features/notes_library/tests/desktop/browser/test_notes_library_desktop.py'), 4),
                    ('Python/tests', ('--exact-file',
                                      'Python/features/notes_library/subfeatures/obsidian_compat/tests/desktop/test_text_editor_dataview.py'), 1)):
                with self.subTest(root=root, extra=extra):
                    phase = Phase('tests', (sys.executable, 'Python/tests/run_regressions.py', root,
                        '--isolate-modules', *extra), str(ROOT), environment={'QT_QPA_PLATFORM': 'offscreen'})
                    plan = Plan('Fixture', 'Test', {}, (phase,), temporary)
                    result = suites.with_worker_budget(plan, 'macos', directory=directory).phases[0]
                    self.assertEqual(result.resources[test_workers.HOST], count)
                    self.assertEqual(result.resources[test_workers.PLATFORM + 'macos'], count)

    def test_windows_and_linux_budget_reviewed_files_for_each_platform(self):
        from build_manager import test_workers
        with TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'resources'
            test_workers.configure(dict(per_platform=4, host=4), directory)
            for host, target in (('win32', 'windows'), ('linux', 'linux')):
                with patch.object(sys, 'platform', host):
                    for root, pattern, count in (
                            ('Python/commonUtils/tests', 'test*.py', 4),
                            ('Python/commonUtils/tests/runtime', 'test_streams.py', 4),
                            ('Python/commonUtils/tests/index', 'test_persistent_directory_index.py', 4 if host == 'win32' else 1),
                            ('Python/commonUtils/tests/markdown', 'test*.py', 1),
                            ('Python/tests', 'test*.py', 4 if host == 'win32' else 1)):
                        with self.subTest(host=host, root=root, pattern=pattern):
                            phase = Phase('tests', (sys.executable, 'Python/tests/run_regressions.py', root,
                                '--isolate-modules', '--pattern', pattern), str(ROOT),
                                environment={'QT_QPA_PLATFORM': 'offscreen'})
                            plan = Plan('Fixture', 'Test', {}, (phase,), temporary)
                            result = suites.with_worker_budget(plan, target, directory=directory).phases[0]
                            self.assertEqual(result.resources[test_workers.HOST], count)
                            self.assertEqual(result.resources[test_workers.PLATFORM + target], count)

    def setUp(self):
        temporary = TemporaryDirectory(prefix='manager-suite-contracts-')
        self.addCleanup(temporary.cleanup)
        initialize = LogisticsProject.__init__
        def isolated(project, root):
            initialize(project, root)
            from uuid import uuid4
            project.private = Path(temporary.name) / uuid4().hex
        initialization = patch.object(LogisticsProject, '__init__', isolated)
        initialization.start()
        self.addCleanup(initialization.stop)
        # These contracts cover owned simulators. A Manager-run suite inherits its
        # lending CLI, which would otherwise ask the real Manager for fixture models.
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(MANAGER_CLI, None)

    def test_host_report_plan_declares_files_without_running_discovery(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            suite = root / 'suite'
            (suite / 'nested').mkdir(parents=True)
            (suite / 'test_live_one.py').write_text('# TEST_STAGE = TestStage.SMOKE\nraise AssertionError("inventory must not import tests")')
            (suite / 'nested/test_live_two.py').write_text('# TEST_STAGE = TestStage.REGRESSION\nraise AssertionError("inventory must not import tests")')
            (suite / 'test_other.py').write_text('')
            phase = Phase('shared', (sys.executable, 'Python/tests/run_regressions.py', 'suite',
                '--isolate-modules', '--include-pattern', 'test_live*'), str(root))
            plan = Plan('Fixture', 'Test', {}, (phase,), str(root))
            planned = suites.with_reports(plan, 'android')
            reported = planned.phases[0]
            self.assertEqual(reported.test_files, ('nested/test_live_two.py', 'test_live_one.py'))
            junit, timing = reported.artifacts
            self.assertEqual(reported.argv[-4:], ('--junit', junit, '--report', timing))
            self.assertEqual(reported.artifact_types, {junit: 'junit', timing: 'json'})
            smoke = replace(phase, argv=(*phase.argv, '--profile', 'smoke'))
            self.assertEqual(suites.with_reports(replace(plan, phases=(smoke,)), 'android').phases[0].test_files,
                             ('test_live_one.py',))

    def test_mobile_broad_phase_requires_a_matching_canonical_smoke_dependency(self):
        from logistics_build.validation_plans import REMAINING_STAGES, SMOKE_ARGS

        broad = Phase('mobile-host', (sys.executable, 'Python/tests/run_regressions.py', 'mobile_build/tests',
                      '--isolate-modules'), str(ROOT), dependencies=('mobile-host.smoke',))
        smoke = replace(broad, id='mobile-host.smoke', argv=(*broad.argv, *SMOKE_ARGS), dependencies=())
        self.assertEqual(tuple(suites.remaining_mobile_stages((smoke, broad))),
                         (smoke, replace(broad, argv=(*broad.argv, *REMAINING_STAGES))))
        for other_smoke, other_broad in (
                (smoke, replace(broad, dependencies=())),
                (replace(smoke, required=False), broad),
                (replace(smoke, argv=(*smoke.argv, '--pattern', 'test_example.py')), broad),
                (replace(smoke, argv=('different-python', *smoke.argv[1:])), broad),
                (replace(smoke, environment={'TOGA_BACKEND': 'toga_dummy'}), broad)):
            with self.subTest(smoke=other_smoke, broad=other_broad):
                original = (other_smoke, other_broad)
                self.assertEqual(tuple(suites.remaining_mobile_stages(original)), original)

    def test_catalog_selection_rejects_unknown_inapplicable_and_remote_suites(self):
        suites.selection(ROOT, 'portable.contracts', 'Test', 'macos', 'This Mac', 'test_manager*.py')
        for suite, operation, target, backend, pattern in (
            ('unknown', 'Test', 'macos', 'This Mac', ''),
            ('ios.native', 'Test', 'android', 'This Mac', ''),
            ('portable.contracts', 'Test', 'macos', 'GitHub', ''),
            ('release.acceptance', 'Reviewed Firebase workflow', 'android', 'This Mac', 'test_*.py')):
            with self.subTest(suite=suite, backend=backend), self.assertRaises(ValueError):
                suites.selection(ROOT, suite, operation, target, backend, pattern)

    def test_android_suites_keep_shared_emulator_lifecycle_with_one_setup_dependency(self):
        project = LogisticsProject(ROOT)
        with TemporaryDirectory() as temporary:
            command = (sys.executable, '-c', 'pass')
            phases = (
                Phase('android-build', command, temporary, kind='build'),
                Phase('android-runtime-tools', command, temporary, kind='setup'),
                Phase('android-ready', command, temporary, kind='setup',
                      dependencies=('android-build', 'android-runtime-tools')),
                *(Phase('android-' + name, command, temporary, dependencies=('android-ready',),
                        artifacts=(str(Path(temporary) / (name + '.json')),)) for name in ('native', 'runtime')),
                Phase('android-cleanup', command, temporary, always=True, kind='cleanup'),
            )
            full = Plan('Logistics', 'Test', {}, phases, temporary)
            with patch.object(project, '_make_plan', return_value=full), patch('logistics_build.build_retention.clean'):
                for name, setup in (('native', 'android-build'), ('runtime', 'android-runtime-tools')):
                    with self.subTest(suite=name):
                        suite = 'android.' + name
                        plan = project.make_plan('Test', 'android', 'This Mac — Android Emulator', suite=suite)
                        rows = {phase.id: phase for phase in plan.phases}
                        self.assertEqual(tuple(rows), ('test-structure', 'native-prerequisites', setup,
                                                      'android-ready', 'android-' + name, 'android-cleanup'))
                        self.assertEqual(rows['android-ready'].dependencies, (setup, 'native-prerequisites'))
                        gate = rows['native-prerequisites']
                        self.assertEqual(gate.argv[gate.argv.index('--capability') + 1], name)
                        self.assertEqual(rows['android-cleanup'].dependencies, ())
                        self.assertEqual(plan.source['test_suite'], suite)

    def test_ios_runtime_suite_keeps_only_core_gates_and_generated_receipt(self):
        project = LogisticsProject(ROOT)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            phases = (
                Phase('ios-build', (sys.executable, '-c', 'pass'), str(root), kind='build'),
                Phase('iphone', (sys.executable, '-c', 'pass'), str(root), dependencies=('ios-build',), artifacts=(str(root/'iphone.json'),)),
                Phase('iphone-cleanup', (sys.executable, '-c', 'pass'), str(root), dependencies=('iphone',), always=True, kind='cleanup'),
                Phase('ios-runtime-tools', (sys.executable, '-c', 'pass'), str(root), kind='setup'),
                Phase('ios-runtime', (sys.executable, '-c', 'pass'), str(root), dependencies=('ios-runtime-tools','iphone-cleanup'), artifacts=(str(root/'core.json'),)),
                Phase('ios-runtime-cleanup', (sys.executable, '-c', 'pass'), str(root), dependencies=('ios-runtime',), always=True, kind='cleanup'))
            full = Plan('Logistics', 'Test', {}, phases, str(root))
            with patch.object(project, '_make_plan', return_value=full), patch('logistics_build.build_retention.clean'):
                core = project.make_plan('Test', 'ios', 'This Mac — iOS Simulators', suite='ios.runtime')
                native = project.make_plan('Test', 'ios', 'This Mac — iOS Simulators', suite='ios.native')
            self.assertEqual([p.id for p in core.phases], ['test-structure','native-prerequisites','ios-runtime-tools','ios-runtime','ios-runtime-cleanup'])
            core_rows = {phase.id: phase for phase in core.phases}
            self.assertEqual(core_rows['native-prerequisites'].dependencies, ('test-structure',))
            gate = core_rows['native-prerequisites']
            self.assertEqual(gate.argv[gate.argv.index('--capability') + 1], 'runtime')
            self.assertEqual(gate.effect, 'inspect')
            self.assertEqual(core_rows['ios-runtime-cleanup'].dependencies, ('ios-runtime',))
            self.assertEqual(core_rows['ios-runtime'].dependencies,
                             ('ios-runtime-tools', 'test-structure', 'native-prerequisites'))
            self.assertIn('--runtime', core_rows['ios-runtime'].argv)
            self.assertEqual([p.id for p in native.phases], ['test-structure','native-prerequisites','ios-build','iphone','iphone-cleanup'])
            native_rows = {phase.id: phase for phase in native.phases}
            native_gate = native_rows['native-prerequisites']
            self.assertEqual(native_gate.argv[native_gate.argv.index('--capability') + 1], 'native')
            self.assertIn(native_gate.id, native_rows['ios-build'].dependencies)
            self.assertEqual(native_rows['iphone-cleanup'].dependencies, ('iphone',))
            with patch.dict('os.environ', LOGISTICS_IOS_RUNTIME_EVIDENCE='wrong-external-receipt.json'):
                gate = suites.acceptance_phase(core, 'ios')
            self.assertEqual(gate.argv[gate.argv.index('--runtime-report')+1], str(root/'core.json'))
            self.assertIn('ios-runtime-cleanup', gate.dependencies)

    def test_selected_desktop_suite_reaches_only_its_declared_directory_and_pattern(self):
        project = LogisticsProject(ROOT)
        from mobile_build.deployment.manager_settings import defaults
        values = defaults(project.mobile)
        values['tools.desktop_python'] = sys.executable
        identity = dict(logistics_commit='a', commonUtils_commit='b', fingerprint='fixture', dirty=False)
        with patch('logistics_build.build_project.sys.platform', 'darwin'), patch('logistics_build.build_retention.clean'), patch('logistics_build.build_project.identity', return_value=identity), \
                patch('logistics_build.build_project.materialize'), patch('logistics_build.build_project.manager_settings.settings', return_value=(values, {})), \
                patch('logistics_build.build_project.manager_settings.app_version', return_value='1.0.0'), \
                patch('build_manager.local.inspect_python', return_value={
                    'system': 'Darwin', 'python': values['testing.python_version']}), \
                patch('logistics_build.build_project.platform.system', return_value='Darwin'):
            plan = project.make_plan('Test', 'macos', 'This Mac', suite='portable.contracts', pattern='test_manager*.py')
        phase = plan.phases[-1]
        self.assertEqual([row.id for row in plan.phases], ['test-structure', 'environment', 'portable.contracts'])
        self.assertIn('Python/tests/tooling', phase.argv)
        self.assertIn('test_manager*.py', phase.argv)
        self.assertIn('junit', phase.artifact_types.values())
        self.assertEqual(plan.source['test_suite'], 'portable.contracts')

    def test_real_isolated_runner_retains_failure_skip_and_duration(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test_fixture.py').write_text('# TEST_STAGE = TestStage.REGRESSION\n' 'import unittest\nclass Cases(unittest.TestCase):\n'
                ' def test_pass(self): pass\n def test_fail(self): self.fail("expected evidence")\n'
                ' @unittest.skip("host absent")\n def test_skip(self): pass\n')
            output = root / 'cases.xml'
            result = subprocess.run([sys.executable, str(ROOT / 'Python/tests/run_regressions.py'), str(root),
                '--isolate-modules', '--junit', str(output), '--report', str(root / 'timing.json')],
                capture_output=True, text=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            cases = read_junit(output)
            self.assertIn('failed', [case['status'] for case in cases])
            self.assertIn('skipped', [case['status'] for case in cases])
            self.assertIn('expected evidence', '\n'.join(case['message'] for case in cases))
            self.assertTrue(all(case['seconds'] is not None for case in cases))

    def fixtures(self, root, target='android'):
        source = dict(logistics_commit='a', commonUtils_commit='b', dirty=False)
        (root / '.manager-source.json').write_text(json.dumps({'source': source}))
        path = root / 'mobile_build/native_tests/tests/logisticsmobile/__init__.py'
        path.parent.mkdir(parents=True)
        path.write_text("CASES=('native_one','native_two')\n")
        path = root / 'Python/tests/mobile_runtime_smoke.py'
        path.parent.mkdir(parents=True)
        path.write_text("EXPECTED_TESTS=('runtime_one','runtime_two')\n")
        native = dict(schema=1, suite='logistics-native-ui', target=target, source=source, success=True,
                      cases=['native_one','native_two'], expected_cases=['native_one','native_two'])
        runtime = dict(schema=1, suite='logistics-mobile-documents', target=target, sys_platform=target, source=source,
                       success=True, expected_tests=['runtime_one','runtime_two'], tests_run=2, failures=0, errors=0, skipped=0)
        a, b = root / 'native.json', root / 'runtime.json'
        a.write_text(json.dumps(native));b.write_text(json.dumps(runtime))
        return a, b, native, runtime

    def test_complete_android_evidence_passes_but_missing_skips_or_wrong_source_fail(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            a, b, native, runtime = self.fixtures(root)
            self.assertEqual(suites.release_evidence(root, 'android', [a], b)['status'], 'passed')
            for field, value in [('skipped', 1), ('tests_run', 1), ('sys_platform', 'darwin')]:
                changed = dict(runtime, **{field: value})
                b.write_text(json.dumps(changed))
                with self.assertRaises(ValueError):
                    suites.release_evidence(root, 'android', [a], b)
            b.unlink()
            with self.assertRaisesRegex(ValueError, 'runtime evidence'):
                suites.release_evidence(root, 'android', [a], b)
            self.assertTrue(all(case['seconds'] is None for case in suites.native_cases(native, root, 'android')))

    def test_captured_dirty_release_evidence_requires_exact_snapshot_fingerprint(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            a, b, native, runtime = self.fixtures(root)
            source = dict(logistics_commit='a', commonUtils_commit='b', dirty=True, fingerprint='c'*64)
            (root/'.manager-source.json').write_text(json.dumps({'source':source}))
            staged = dict(source, manager_source_fingerprint='c'*64, source_sha256='d'*64)
            native['source'] = staged
            runtime['source'] = staged
            a.write_text(json.dumps(native)); b.write_text(json.dumps(runtime))
            self.assertEqual(suites.release_evidence(root, 'android', [a], b)['status'], 'passed')
            for bad in (dict(staged, manager_source_fingerprint='e'*64),
                        dict(staged, manager_source_fingerprint=''),
                        dict(staged, source_sha256=''),
                        dict(staged, logistics_commit='wrong')):
                runtime['source'] = bad
                b.write_text(json.dumps(runtime))
                with self.assertRaisesRegex(ValueError, 'Runtime source'):
                    suites.release_evidence(root, 'android', [a], b)

    def test_staging_binds_only_unchanged_manager_snapshot(self):
        from mobile_build.tools import captured_source_fingerprint
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertIsNone(captured_source_fingerprint(root))
            (root/'.manager-source.json').write_text(json.dumps(dict(
                source={'fingerprint':'a'*64}, snapshot_fingerprint='b'*64)))
            with patch('logistics_build.build_snapshots.identity', return_value={'fingerprint':'b'*64}):
                self.assertEqual(captured_source_fingerprint(root), 'a'*64)
            with patch('logistics_build.build_snapshots.identity', return_value={'fingerprint':'c'*64}):
                with self.assertRaisesRegex(ValueError, 'Captured source changed'):
                    captured_source_fingerprint(root)

    def test_ios_acceptance_requires_all_device_families_cleanup_and_actual_runtime(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            a, runtime, native, _ = self.fixtures(root, 'ios')
            paths = []
            for kind in ('iphone', 'duo'):
                path = root / (kind + '.json')
                path.write_text(json.dumps(dict(kind=kind, status='passed', owned_simulator_removed=True, report=native)))
                paths.append(path)
            self.assertEqual(suites.release_evidence(root, 'ios', paths, runtime)['status'], 'passed')
            with self.assertRaisesRegex(ValueError, 'device-family'):
                suites.release_evidence(root, 'ios', paths[:1], runtime)
            with self.assertRaisesRegex(ValueError, 'device-family'):
                suites.release_evidence(root, 'ios', paths, runtime, require_ipad=True)
            record = json.loads(paths[0].read_text());record['owned_simulator_removed'] = False
            paths[0].write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, 'cleanup'):
                suites.release_evidence(root, 'ios', paths, runtime)

    def test_reviewed_workflow_depends_on_native_runtime_gate_and_prepared_artifact(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'build-tests.json').write_text((ROOT / 'build-tests.json').read_text())
            (root / 'build-project.json').write_text((ROOT / 'build-project.json').read_text())
            project = LogisticsProject(root)
            source = dict(logistics_commit='a', commonUtils_commit='b', fingerprint='fixed', dirty=False)
            build = Phase('prepare-verified-artifact', (sys.executable, '-c', 'pass'), str(root), kind='build', artifacts=(str(root/'prepared.json'),))
            native = Phase('android-native', (sys.executable, '-c', 'pass'), str(root), artifacts=(str(root/'native.json'),))
            runtime = Phase('android-runtime', (sys.executable, '-c', 'pass'), str(root), artifacts=(str(root/'runtime.json'),))
            prepared = Plan('Logistics', 'Prepare Firebase', source, (build,), str(root/'workspace'), effect='build')
            tests = Plan('Logistics', 'Test', source, (native, runtime), str(root/'workspace'))
            with patch('build_manager.test_manifest.resolve_test_group_suites', side_effect=lambda root, group: _resolve_suites(ROOT, group)), patch('logistics_build.build_retention.clean'), patch.object(project, '_make_plan', side_effect=[prepared, tests]):
                plan = project.make_plan('Reviewed Firebase workflow', 'android', 'This Mac')
            rows = {phase.id: phase for phase in plan.phases}
            host_gates = ('test-structure', 'source-architecture', 'source-toolchain', 'source-hygiene', 'source-lint', 'mobile-browser-prerequisites', 'commonutils.smoke', 'portable-contracts.smoke',
                          'desktop-ui.smoke', 'mobile-host.smoke',
                          'commonutils', 'portable-contracts', 'desktop-ui', 'mobile-host')
            self.assertEqual(rows['release-acceptance'].dependencies, (*host_gates, 'android-native', 'android-runtime', 'native-prerequisites'))
            self.assertEqual(rows['android-native'].dependencies, (*host_gates, 'native-prerequisites'))
            self.assertEqual(rows['android-runtime'].dependencies, (*host_gates, 'native-prerequisites'))
            self.assertIn('Python/tests/tooling', rows['portable-contracts'].argv)
            self.assertIn('Python/tests/desktop_shell', rows['desktop-ui'].argv)
            self.assertIn('mobile_build/tests', rows['mobile-host'].argv)
            for name in ('commonutils', 'portable-contracts', 'desktop-ui', 'mobile-host'):
                broad, smoke = rows[name], rows[name + '.smoke']
                self.assertEqual(broad.argv[-8:-4], ('--stage', 'regression', '--stage', 'extended'))
                self.assertEqual(smoke.argv[-8:-4], ('--profile', 'smoke', '--mode', 'fast'))
                self.assertIn(smoke.id, broad.dependencies)
                self.assertFalse(smoke.reuse_key)
            self.assertIn('release-acceptance', rows['prepare-verified-artifact'].dependencies)
            self.assertEqual(rows['reviewed-distribution'].dependencies, ('prepare-verified-artifact', 'native-prerequisites'))
            self.assertEqual(rows['reviewed-distribution'].effect, 'upload')
            self.assertNotIn('host.mobile-device-session', plan.resources)
            device_resource = 'android.device-workspace:' + plan.workspace
            for name in ('android-native', 'android-runtime'):
                self.assertEqual(rows[name].resources[device_resource], 1)
            self.assertEqual(rows['portable-contracts'].resources,
                {'test-workers:host': 1, 'test-workers:platform:android': 1})
            self.assertEqual(rows['prepare-verified-artifact'].resources['host.mobile-build'], 1)
            self.assertEqual(rows['prepare-verified-artifact'].resources['host.signing-keychain'], 1)
            self.assertEqual(rows['reviewed-distribution'].resources['provider.destination:firebase:Logistics'], 1)

    def test_reviewed_ios_forces_required_ipad_coverage(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'build-tests.json').write_text((ROOT / 'build-tests.json').read_text())
            (root / 'build-project.json').write_text((ROOT / 'build-project.json').read_text())
            project = LogisticsProject(root)
            source = dict(logistics_commit='a', commonUtils_commit='b', fingerprint='fixed', dirty=False)
            build = Phase('prepare-verified-artifact', (sys.executable,'-c','pass'),str(root),kind='build',artifacts=(str(root/'prepared.json'),))
            phases = tuple(Phase(kind,(sys.executable,'-c','pass'),str(root),artifacts=(str(root/(kind+'.json')),)) for kind in ('iphone','duo','ipad'))
            prepared = Plan('Logistics','Prepare TestFlight',source,(build,),str(root/'workspace'),effect='build')
            native = Plan('Logistics','Test',source,phases,str(root/'workspace'))
            with patch('build_manager.test_manifest.resolve_test_group_suites', side_effect=lambda root, group: _resolve_suites(ROOT, group)), patch('logistics_build.build_retention.clean'), patch.object(project,'_make_plan',side_effect=[prepared,native]) as make:
                plan = project.make_plan('Reviewed TestFlight workflow','ios','This Mac',include_ipad=False)
            self.assertTrue(make.call_args_list[1].kwargs['include_ipad'])
            gate = next(phase for phase in plan.phases if phase.id=='release-acceptance')
            self.assertIn('--require-ipad',gate.argv)

    def test_ios_backend_can_retry_into_retained_result_directory_with_fresh_owned_devices(self):
        from logistics_build import ios_backend
        with TemporaryDirectory() as directory:
            root = Path(directory);(root/'mobile_build').mkdir()
            (root/'.manager-source.json').write_text(json.dumps({'source':{'commit':'fixed'}}))
            result, lease = root/'retained/result.json',root/'device-lease.json'
            old_logs = root / 'mobile_build/logs'
            old_logs.mkdir()
            (old_logs / 'ios-stale.log').write_text('prior run')

            def run(*args, logs, **kwargs):
                (logs / 'ios-native-ui.log').write_text(str(logs))
                return {'success': True}

            with patch.object(ios_backend,'AppleSimulators') as clients, patch.object(ios_backend.os,'chdir'), \
                    patch('mobile_build.validation.native_suite.runner.run',side_effect=run):
                clients.return_value.create.return_value='owned-fixture-device'
                attempts = []
                for _ in range(2):
                    ios_backend.test(root,result,'iphone','fixture-model','fixture-runtime',lease)
                    report = json.loads(result.read_text())
                    self.assertEqual(report['status'],'passed')
                    attempts.append(Path(report['diagnostics']))
                    self.assertFalse(lease.exists())
                self.assertNotEqual(*attempts)
                for logs in attempts:
                    self.assertEqual(logs.parent, result.parent)
                    self.assertEqual(list(logs.iterdir()), [logs / 'ios-native-ui.log'])
                    self.assertEqual((logs / 'ios-native-ui.log').read_text(), str(logs))
                self.assertEqual(list(old_logs.iterdir()), [old_logs / 'ios-stale.log'])
                self.assertEqual(clients.return_value.create.call_count,2)
                self.assertEqual(clients.return_value.remove.call_count,2)

    def test_ios_retries_one_launch_stall_and_preserves_its_result(self):
        from logistics_build import ios_backend
        from mobile_build.validation.native_suite.runner import SimulatorLaunchTimeout
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'mobile_build').mkdir()
            (root / '.manager-source.json').write_text(json.dumps({'source': {'commit': 'fixed'}}))
            result, lease = root / 'result.json', root / 'lease.json'
            with patch.object(ios_backend, 'AppleSimulators') as clients, patch.object(ios_backend.os, 'chdir'), \
                    patch('logistics_build.simulator_leases.lending_manager', return_value=None), \
                    patch('mobile_build.validation.native_suite.runner.run',
                          side_effect=[SimulatorLaunchTimeout('stalled launch'), {'success': True}]) as launch:
                client = clients.return_value
                client.create.side_effect = ['first-owned-device', 'second-owned-device']
                ios_backend.test(root, result, 'iphone', 'fixture-model', 'fixture-runtime', lease)
            report = json.loads(result.read_text())
            first = json.loads(Path(report['previous_launch_attempt']).read_text())
            self.assertEqual(first['error'], 'stalled launch')
            self.assertEqual(first['device'], 'first-owned-device')
            self.assertEqual(report['device'], 'second-owned-device')
            self.assertEqual(report['status'], 'passed')
            self.assertEqual(launch.call_count, 2)
            self.assertEqual(client.remove.call_count, 2)
            self.assertFalse(lease.exists())

    def test_ios_ui_failure_is_not_retried_as_a_launch_stall(self):
        from logistics_build import ios_backend
        with patch.object(ios_backend, '_test_once', side_effect=RuntimeError('native assertion')) as attempt:
            with self.assertRaisesRegex(RuntimeError, 'native assertion'):
                ios_backend.test(Path('root'), Path('result'), 'iphone', 'model', 'runtime', Path('lease'))
        attempt.assert_called_once()

    def test_ios_retry_retires_existing_lease_or_stops_without_overwriting_it(self):
        from logistics_build import ios_backend
        for blocked in (False, True):
            with self.subTest(cleanup_blocked=blocked), TemporaryDirectory() as directory:
                root=Path(directory);(root/'mobile_build').mkdir()
                (root/'.manager-source.json').write_text(json.dumps({'source':{'commit':'fixed'}}))
                result,lease=root/'retained/result.json',root/'device-lease.json'
                previous={'device':'previous-owned-uuid','name':'Build Manager previous-owned-token'}
                lease.write_text(json.dumps(previous))
                with patch.object(ios_backend,'AppleSimulators') as clients, patch.object(ios_backend.os,'chdir'), \
                     patch('mobile_build.validation.native_suite.runner.run',return_value={'success':True}):
                    clients.return_value.create.return_value='new-owned-uuid'
                    if blocked:
                        clients.return_value.remove.side_effect=RuntimeError('verified cleanup blocked')
                        with self.assertRaisesRegex(RuntimeError,'cleanup blocked'):
                            ios_backend.test(root,result,'iphone','fixture-model','fixture-runtime',lease)
                        clients.return_value.create.assert_not_called()
                        self.assertEqual(json.loads(lease.read_text()),previous)
                    else:
                        ios_backend.test(root,result,'iphone','fixture-model','fixture-runtime',lease)
                        self.assertEqual(clients.return_value.remove.call_args_list[0].args,
                                         ('previous-owned-uuid','Build Manager previous-owned-token'))
                        self.assertFalse(lease.exists())

    def test_ios_boot_timeout_captures_known_lease_before_strict_cleanup(self):
        from logistics_build import ios_backend
        with TemporaryDirectory() as directory:
            root=Path(directory);(root/'mobile_build').mkdir()
            (root/'.manager-source.json').write_text(json.dumps({'source':{'commit':'fixed'}}))
            result,lease=root/'result.json',root/'lease.json'
            timeout=subprocess.TimeoutExpired(['xcrun','simctl','bootstatus','owned-fixture-device','-b'],60,output=b'Boot phase',stderr=b'boot stderr')
            with patch.object(ios_backend,'AppleSimulators') as clients, \
                    patch('mobile_build.validation.native_suite.runner.run') as launch:
                client=clients.return_value;client.create.return_value='owned-fixture-device'
                client.boot.side_effect=timeout
                with self.assertRaises(subprocess.TimeoutExpired) as caught:
                    ios_backend.test(root,result,'duo','fixture-model','fixture-runtime',lease)
                self.assertIs(caught.exception,timeout)
                name=client.create.call_args.args[0]
                client.boot.assert_called_once_with('owned-fixture-device',name=name)
                client.remove.assert_called_once_with('owned-fixture-device',name)
                launch.assert_not_called()
            data=json.loads(result.read_text());proof=data['boot_timeout']
            self.assertEqual(proof['stage'],'bootstatus');self.assertEqual(proof['command'],timeout.cmd)
            self.assertEqual(proof['lease_record']['name'],name)
            self.assertEqual(proof['lease_record']['device'],'owned-fixture-device')
            self.assertGreaterEqual(proof['elapsed_seconds'],0)
            self.assertTrue(data['owned_simulator_removed']);self.assertFalse(lease.exists())
