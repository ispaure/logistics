"""Execution profiles preserve independent diagnostics and explicit unrun coverage."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage, stage

TEST_STAGE = TestStage.REGRESSION

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

RUNNER = Path(__file__).parents[1] / 'run_regressions.py'


class TestExecutionPolicyTests(unittest.TestCase):
    def fixture(self, root, name, stage, fails=False):
        (root / name).write_text(
            '# TEST_STAGE = TestStage.' + stage + '\nimport unittest\n'
            'class Example(unittest.TestCase):\n'
            ' def test_first(self): self.assertFalse(' + repr(fails) + ')\n'
            ' def test_second(self): self.assertTrue(True)\n')

    def run_fixture(self, root, *args):
        report = root / 'result.json'
        result = subprocess.run([sys.executable, str(RUNNER), str(root), '--isolate-modules',
                                 '--report', str(report), *args], capture_output=True, text=True, timeout=30)
        return result, json.loads(report.read_text())

    @stage(TestStage.SMOKE)
    def test_fast_mode_stops_after_smoke_and_diagnostic_mode_continues(self):
        for mode in ('fast', 'diagnostic'):
            with self.subTest(mode=mode), TemporaryDirectory() as directory:
                root = Path(directory)
                self.fixture(root, 'test_z_smoke.py', 'SMOKE', fails=True)
                self.fixture(root, 'test_a_regression.py', 'REGRESSION')
                result, report = self.run_fixture(root, '--mode', mode)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(report['modules'][0]['path'], 'test_z_smoke.py')
                self.assertEqual(len(report['modules']), 1 if mode == 'fast' else 2)
                self.assertEqual(bool(report['not_run']), mode == 'fast')
                self.assertEqual(report['coverage_complete'], mode != 'fast')

    def test_fail_fast_records_unrun_methods_and_files(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root, 'test_a.py', 'REGRESSION', fails=True)
            self.fixture(root, 'test_b.py', 'REGRESSION')
            result, report = self.run_fixture(root, '--fail-fast')
            self.assertEqual(result.returncode, 1)
            self.assertEqual(len(report['tests']), 1)
            self.assertTrue(any(r.get('id', '').endswith('test_second') for r in report['not_run']))
            self.assertTrue(any(r.get('file') == 'test_b.py' for r in report['not_run']))
            self.assertFalse(report['coverage_complete'])

    def test_daily_profile_excludes_extended_and_inventory_never_imports(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root, 'test_smoke.py', 'SMOKE')
            self.fixture(root, 'test_extended.py', 'EXTENDED')
            result, report = self.run_fixture(root, '--profile', 'daily')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([r['path'] for r in report['modules']], ['test_smoke.py'])
            (root / 'test_extended.py').write_text('# TEST_STAGE = TestStage.EXTENDED\nraise RuntimeError("must not import")\n')
            result = subprocess.run([sys.executable, str(RUNNER), str(root), '--inventory'],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(json.loads(result.stdout)), 2)

    @stage(TestStage.SMOKE)
    def test_unclassified_file_blocks_every_test_before_any_process_starts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root, 'test_a.py', 'SMOKE')
            (root / 'test_unclassified.py').write_text('raise RuntimeError("must not import")')
            result, report = self.run_fixture(root)
            self.assertEqual(result.returncode, 2)
            self.assertIn('test_unclassified.py', result.stderr)
            self.assertEqual(report['modules'], [])

    def test_mixed_file_and_inherited_methods_run_in_their_stages(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test_mixed.py').write_text('''from commonUtils.testing.stages import TestStage, stage
import unittest
TEST_STAGE = TestStage.REGRESSION
class Base(unittest.TestCase):
 def test_regular(self): pass
 @stage(TestStage.SMOKE)
 def test_smoke(self): pass
@stage(TestStage.EXTENDED)
class Derived(Base): pass
''')
            result, report = self.run_fixture(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([row['stage'] for row in report['modules']], ['smoke', 'regression', 'extended'])
            self.assertEqual(len(report['tests']), 4)
            extended = [row['id'] for row in report['tests'] if row['stage'] == 'extended']
            self.assertEqual(extended, ['test_mixed.Derived.test_regular'])

    def test_fixture_failure_blocks_later_tests_and_runs_registered_cleanup(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / 'cleaned'
            (root / 'test_fixture.py').write_text(
                '# TEST_STAGE = TestStage.SMOKE\nimport unittest\nfrom pathlib import Path\n'
                'class Cases(unittest.TestCase):\n'
                ' def setUp(self):\n'
                '  self.addCleanup(lambda: Path(' + repr(str(marker)) + ').touch())\n'
                '  self.fail("fixture setup failed")\n'
                ' def test_body(self): pass\n')
            self.fixture(root, 'test_later.py', 'REGRESSION')
            result, report = self.run_fixture(root, '--mode', 'fast')
            self.assertEqual(result.returncode, 1)
            self.assertTrue(marker.exists())
            self.assertTrue(any(row.get('file') == 'test_later.py' for row in report['not_run']))

    def test_bridge_gates_later_stages_but_diagnostic_mode_continues(self):
        from logistics_build import suite_structure
        rows = [dict(owner='bridge', path=f'{stage}_test.go', stage=stage,
                     cases=[dict(case=name, stage=stage, origin='module')])
                for name, stage in [('TestSmoke', 'smoke'), ('TestRegular', 'regression')]]
        for mode, fail_fast, expected in [('fast', False, 1), ('diagnostic', False, 2), ('diagnostic', True, 1)]:
            with self.subTest(mode=mode, fail_fast=fail_fast), patch.object(suite_structure.subprocess, 'run') as run:
                run.return_value.returncode = 1
                self.assertEqual(suite_structure.run_bridge(rows, 'full', mode, fail_fast), 1)
                self.assertEqual(run.call_count, expected)
                command = run.call_args_list[0].args[0]
                self.assertIn('^(TestSmoke)$', command)
                self.assertEqual('-failfast' in command, fail_fast)

    def test_duration_order_is_optional_and_rejects_incompatible_reports(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root, 'test_a.py', 'REGRESSION')
            self.fixture(root, 'test_b.py', 'REGRESSION')
            result, report = self.run_fixture(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            report['modules'][0]['duration_seconds'] = 10
            report['modules'][1]['duration_seconds'] = 1
            history = root / 'history.json'
            history.write_text(json.dumps(report))
            result, reordered = self.run_fixture(root, '--timings', str(history))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([row['path'] for row in reordered['modules']], ['test_b.py', 'test_a.py'])
            report['platform'] = 'different host'
            history.write_text(json.dumps(report))
            result, rejected = self.run_fixture(root, '--timings', str(history))
            self.assertEqual(result.returncode, 2)
            self.assertEqual(rejected['modules'], [])

    def test_order_audit_replays_seed_and_preserves_stage_and_class_fixtures(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name, stage in [('test_a.py', 'REGRESSION'), ('test_b.py', 'REGRESSION'),
                                ('test_z.py', 'SMOKE')]:
                source = '# TEST_STAGE = TestStage.' + stage + '\nimport unittest\n'
                for owner in ('First', 'Second'):
                    source += (f'class {owner}(unittest.TestCase):\n'
                               ' starts = 0\n'
                               ' @classmethod\n'
                               ' def setUpClass(cls):\n'
                               '  cls.starts += 1\n'
                               '  if cls.starts != 1: raise RuntimeError("class fixture restarted")\n'
                               ' def test_a(self): pass\n'
                               ' def test_b(self): pass\n'
                               ' def test_c(self): pass\n')
                (root / name).write_text(source)
            orders = []
            for options in [(), ('--order', 'reverse'), ('--order', 'random', '--seed', '7'),
                            ('--order', 'random', '--seed', '7'), ('--order', 'random', '--seed', '99')]:
                result, report = self.run_fixture(root, *options)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(report['coverage_complete'])
                self.assertEqual(report['modules'][0]['stage'], 'smoke')
                self.assertEqual(report['planned_modules'], [
                    dict(path=row['path'], stage=row['stage']) for row in report['modules']])
                orders.append([row['id'] for row in report['tests']])
            self.assertEqual(orders[2], orders[3])
            self.assertNotEqual(orders[0], orders[1])
            self.assertNotEqual(orders[2], orders[4])
            for order in orders:
                self.assertEqual(set(order), set(orders[0]))
                self.assertEqual(len(order), 18)
            self.assertEqual(report['order'], 'random')
            self.assertEqual(report['seed'], 99)

    def test_order_audit_exposes_a_case_state_leak_and_preserves_failure(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test_leak.py').write_text(
                '# TEST_STAGE = TestStage.REGRESSION\nimport unittest\nstate = []\n'
                'class Cases(unittest.TestCase):\n'
                ' def test_a_requires_clean(self): self.assertEqual(state, [])\n'
                ' def test_b_leaks_state(self): state.append("leaked")\n')
            normal, baseline = self.run_fixture(root)
            self.assertEqual(normal.returncode, 0, normal.stderr)
            reverse, report = self.run_fixture(root, '--order', 'reverse')
            self.assertEqual(reverse.returncode, 1, reverse.stderr)
            self.assertTrue(report['coverage_complete'])
            self.assertEqual([row['id'] for row in report['tests']],
                             [row['id'] for row in baseline['tests']][::-1])
            self.assertEqual(report['tests'][-1]['outcome'], 'failed')

    def test_project_inventory_rejects_malformed_roots_and_never_imports_sources(self):
        from logistics_build.suite_structure import inventory
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'tests').mkdir()
            (root / 'tests/test_source.py').write_text(
                '# TEST_STAGE = TestStage.SMOKE\nraise RuntimeError("inventory must not import")\n')
            manifest = root / 'test-structure.json'
            row = dict(owner='fixture', directory='tests', patterns=['test*.py'])
            manifest.write_text(json.dumps(dict(schema=1, roots=[row])))
            self.assertEqual(inventory(root)[0]['stage'], 'smoke')
            for field, value in [('directory', '/tmp'), ('patterns', 'test*.py'), ('owner', None)]:
                with self.subTest(field=field), self.assertRaises(ValueError):
                    manifest.write_text(json.dumps(dict(schema=1, roots=[dict(row, **{field: value})])))
                    inventory(root)
            manifest.write_text(json.dumps(dict(schema=1, roots=[dict(row, patterns=['test*.py', '*_test.go'])])))
            (root / 'tests/test_source.py').write_text('raise RuntimeError("inventory must not import")\n')
            (root / 'tests/source_test.go').write_text('// TEST_STAGE = TestStage.UNKNOWN\npackage main\n')
            with self.assertRaises(ValueError) as error:
                inventory(root)
            self.assertIn('source_test.go: invalid TestStage member UNKNOWN', str(error.exception))
            self.assertIn('test_source.py: declare exactly one TEST_STAGE', str(error.exception))

    @stage(TestStage.SMOKE)
    def test_successful_process_exit_without_case_evidence_is_a_failure(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test_early_exit.py').write_text(
                '# TEST_STAGE = TestStage.SMOKE\nimport os\nos._exit(0)\n')
            self.fixture(root, 'test_later.py', 'REGRESSION')
            result, report = self.run_fixture(root, '--mode', 'fast')
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(report['coverage_complete'])
            self.assertTrue(report['not_run'])
            self.assertEqual(len(report['modules']), 1)

    def test_fixture_skips_explain_unstarted_methods_without_counting_them(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test_class.py').write_text(
                '# TEST_STAGE = TestStage.REGRESSION\nimport unittest\n'
                'class Skipped(unittest.TestCase):\n'
                ' @classmethod\n def setUpClass(cls): raise unittest.SkipTest("missing class fixture")\n'
                ' def test_never_started(self): pass\n'
                'class Broken(unittest.TestCase):\n'
                ' @classmethod\n def setUpClass(cls): raise RuntimeError("broken class fixture")\n'
                ' def test_never_started(self): pass\n'
                'class Working(unittest.TestCase):\n def test_runs(self): pass\n')
            (root / 'test_module.py').write_text(
                '# TEST_STAGE = TestStage.REGRESSION\nimport unittest\n'
                'def setUpModule(): raise unittest.SkipTest("missing module fixture")\n'
                'class Skipped(unittest.TestCase):\n def test_never_started(self): pass\n')
            result, report = self.run_fixture(root)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertTrue(all(module['test_report_complete'] for module in report['modules']))
            self.assertFalse(report['coverage_complete'])
            self.assertEqual([(row['id'], row['reason']) for row in report['not_run']], [
                ('test_class.Broken.test_never_started', 'Smoke gate or fixture failure'),
                ('test_class.Skipped.test_never_started', 'Fixture skipped: missing class fixture'),
                ('test_module.Skipped.test_never_started', 'Fixture skipped: missing module fixture'),
            ])
            self.assertEqual([r['id'] for r in report['tests'] if not r.get('fixture_event')],
                             ['test_class.Working.test_runs'])
            self.assertTrue(any('broken class fixture' in r.get('message', '') for r in report['tests']))
            self.assertEqual(report['modules'][1]['outcome'], 'passed')

    def test_junit_and_live_progress_preserve_each_cases_stage(self):
        from build_manager.test_results import read_junit
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root, 'test_smoke.py', 'SMOKE')
            self.fixture(root, 'test_regular.py', 'REGRESSION')
            junit = root / 'result.xml'
            with patch.dict(os.environ, BUILD_MANAGER_TEST_PROGRESS='1'):
                result, _ = self.run_fixture(root, '--junit', str(junit))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([case['stage'] for case in read_junit(junit)],
                             ['smoke', 'smoke', 'regression', 'regression'])
            events = [json.loads(line.removeprefix('@@BUILD_MANAGER_TEST@@'))
                      for line in result.stdout.splitlines() if line.startswith('@@BUILD_MANAGER_TEST@@')]
            cases = [event for event in events if event['kind'] == 'test_finished']
            self.assertEqual([event['stage'] for event in cases],
                             ['smoke', 'smoke', 'regression', 'regression'])
