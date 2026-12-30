"""Run a suite with safe periodic progress and native-crash tracebacks."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from collections import Counter
import faulthandler
from fnmatch import fnmatchcase
import hashlib
import importlib.util
import json
import math
import os
import platform
import random
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
import unittest
from unittest.mock import patch

# Keep direct CI/standalone invocations on this checkout's shared source.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from regression_timing import TimedResult, TimingReport, default_report, timestamp, emit_progress
from regression_timeout import CAPTURE_DIRECTORY, child_checkpoints, monitored_child, output_root
from runner_settings import FILE_TIMEOUTS, ISOLATED_FILE_TIMEOUT, PROGRESS_INTERVAL
from suite_roots import display_name, resolve_name, suite_directories
from commonUtils.testing.stages import TestStage, STAGE_ORDER, PROFILES, validate


def reordered(rows, order, seed, *, group=None):
    """Use a private RNG; keep class fixtures contiguous when ordering cases."""
    rows = list(rows)
    if order == 'default':
        return rows
    if order == 'reverse':
        return rows[::-1]
    rng = random.Random(seed)
    if group is None:
        rng.shuffle(rows)
        return rows
    groups = {}
    for row in rows:
        groups.setdefault(group(row), []).append(row)
    batches = list(groups.values())
    rng.shuffle(batches)
    for batch in batches:
        rng.shuffle(batch)
    return [row for batch in batches for row in batch]


def matching_sources(directory, pattern, include_patterns, exact_files=()):
    """Select from the root and, for a central suite, its colocated feature tests."""
    if exact_files:
        paths = []
        for name in exact_files:
            path = resolve_name(name, directory)
            if (path is None or path.suffix != '.py' or not path.stem.isidentifier()
                    or path.is_symlink() or display_name(path, directory) != name):
                raise ValueError(f'Invalid exact test file: {name!r}')
            paths.append(path)
        if len(set(paths)) != len(paths):
            raise ValueError('Duplicate --exact-file selection.')
        return sorted(paths)
    return sorted(path for root in suite_directories(directory) for path in root.rglob(pattern)
                  if path.is_file() and all(fnmatchcase(path.name, extra) for extra in include_patterns))


def in_file_group(paths, group):
    """Keep the files reviewed for workers on this host, or every other file."""
    if group == 'all':
        return paths
    from parallel_regressions import eligible
    return [path for path in paths if eligible(path) is (group == 'pooled')]


def select_sources(paths, stages):
    if not paths:
        raise ValueError('Module isolation requires at least one matching test file.')
    selected = []
    for row in validate(paths):
        # Source classification may see no methods in a dynamically loaded module.
        available = {level for _, level, _ in row.cases} or {row.default}
        levels = tuple(level for level in stages if level in available)
        if levels:
            selected.append((row, levels))
    if not selected:
        raise ValueError('No tests selected for the requested execution stages.')
    return selected


def source_inventory(row, levels):
    stages = [level.value for level in levels]
    return dict(stage=row.default.value, stages=stages,
                cases=[case for case in row.inventory() if case['stage'] in stages])


def child_context(path, stage, order, seed):
    path = path.resolve()
    return dict(directory=str(path.parent), pattern=path.name, isolated=False,
                stages=[stage], order=order, seed=seed, python=sys.executable,
                platform=platform.platform(),
                test_environment={key: os.environ.get(key) for key in ('QT_QPA_PLATFORM', 'TOGA_BACKEND')},
                source=dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest()))


def read_child_evidence(path, stage, exit_code, expected):
    """Read a checkpoint in order, retaining validated records before a defect."""
    records, not_run = [], []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return records, not_run, False, 'Child timing report is missing.'
    except (OSError, ValueError, RecursionError) as error:
        return records, not_run, True, f'Cannot read child timing report: {error}'

    if not isinstance(data, dict) or type(data.get('schema_version')) is not int or data['schema_version'] != 1:
        return records, not_run, True, 'Invalid child timing report schema.'
    if any(key not in data or type(data[key]) is not type(value) or data[key] != value
           for key, value in expected.items()):
        return records, not_run, True, 'Child timing report does not match the launched source context.'
    if not isinstance(data.get('tests'), list):
        return records, not_run, True, 'Child timing report must contain a tests list.'
    for index, row in enumerate(data['tests'], 1):
        if (not isinstance(row, dict)
                or any(not isinstance(row.get(key), str) or not row[key]
                       for key in ('id', 'started_at', 'finished_at'))
                or row.get('outcome') not in ('passed', 'failed', 'error', 'skipped',
                                              'expected_failure', 'unexpected_success', 'incomplete')
                or type(row.get('duration_seconds')) not in (int, float)
                or not 0 <= row['duration_seconds'] <= sys.float_info.max
                or not isinstance(row.get('message', ''), str)
                or type(row.get('fixture_event', False)) is not bool
                or row.get('stage') != stage):
            return records, not_run, True, f'Invalid child test record at position {index}.'
        records.append(row)

    omitted = data.get('not_run', [])
    if not isinstance(omitted, list) or any(
            not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id']
            or row.get('stage') != stage or not isinstance(row.get('reason'), str) or not row['reason']
            for row in omitted):
        return records, not_run, True, 'Invalid child not_run evidence.'
    not_run = omitted
    if data.get('complete') is not True:
        return records, not_run, True, 'Child timing report is incomplete.'
    if type(data.get('exit_code')) is not int or data['exit_code'] != exit_code:
        return records, not_run, True, 'Child timing report exit code differs from the process exit code.'
    if not records or any(row['outcome'] == 'incomplete' for row in records):
        return records, not_run, True, 'Child timing report has no complete case evidence.'
    if exit_code == 0 and any(row['outcome'] in ('failed', 'error', 'unexpected_success') for row in records):
        return records, not_run, True, 'Successful child exit contradicts recorded test failures.'

    planned = data.get('planned_tests')
    if not isinstance(planned, list) or any(
            not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id']
            or row.get('stage') != stage for row in planned):
        return records, not_run, True, 'Invalid child planned_tests evidence.'
    accounted = Counter(row['id'] for row in records if not row.get('fixture_event'))
    accounted.update(row['id'] for row in not_run)
    if not planned or accounted != Counter(row['id'] for row in planned):
        return records, not_run, True, 'Child timing report does not account for all planned cases.'
    if exit_code == 0 and not_run:
        skips = {row['id']: 'Fixture skipped: ' + row.get('message', '')
                 for row in records if row.get('fixture_event') and row['outcome'] == 'skipped'}
        for row in not_run:
            class_name, _, _ = row['id'].rpartition('.')
            fixture_ids = [f'setUpClass ({class_name})']
            module_name, _, _ = class_name.rpartition('.')
            while module_name:
                fixture_ids.append(f'setUpModule ({module_name})')
                module_name, _, _ = module_name.rpartition('.')
            if not any(skips.get(fixture_id) == row['reason'] for fixture_id in fixture_ids):
                return records, not_run, True, 'Successful child omitted a case without matching setup fixture skip.'
    try:
        discovery = json.loads(path.with_suffix('.plan.json').read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError) as error:
        return records, not_run, True, f'Cannot read child discovery plan: {error}'
    if (not isinstance(discovery, dict) or any(key not in discovery or type(discovery[key]) is not type(value)
                                             or discovery[key] != value for key, value in expected.items())
            or discovery.get('planned_tests') != planned):
        return records, not_run, True, 'Child timing report differs from its saved runtime discovery plan.'
    return records, not_run, True, None


def run_isolated(directory, pattern, interval, include_patterns=(), report=None, *,
                 stages=STAGE_ORDER, mode='diagnostic', fail_fast=False, timings=None,
                 order='default', seed=None, exact_files=(), workers=1, cancelled=None, scheduler_cancelled=None,
                 file_group='all'):
    """Validate first, then run isolated files by stage and known duration."""
    if workers not in (1, 2, 4, 8):
        raise ValueError('Choose one, two, four or eight isolated test workers.')
    if workers > 1:
        from parallel_regressions import require_parallel_environment
        require_parallel_environment(workers)
    selected = select_sources(in_file_group(
        matching_sources(directory, pattern, include_patterns, exact_files), file_group), stages)
    durations = {}
    if timings is not None:
        previous = json.loads(Path(timings).read_text())
        if (not isinstance(previous, dict) or not isinstance(previous.get('directory'), str)
                or Path(previous['directory']).resolve() != directory.resolve()
                or previous.get('python') != sys.executable or previous.get('platform') != platform.platform()
                or previous.get('test_environment') != {key: os.environ.get(key) for key in ('QT_QPA_PLATFORM', 'TOGA_BACKEND')}):
            raise ValueError('Timing order requires the same test root, interpreter, platform and backend environment.')
        if not isinstance(previous.get('modules'), list):
            raise ValueError('Timing order requires a report with module durations.')
        for row in previous['modules']:
            if not isinstance(row, dict):
                raise ValueError('Invalid timing module record.')
            if row.get('outcome') != 'passed':
                continue
            seconds = row.get('duration_seconds')
            if (not isinstance(row.get('path'), str) or not isinstance(seconds, (int, float))
                    or not math.isfinite(seconds) or seconds < 0):
                raise ValueError('Invalid successful module duration in timing report.')
            durations[Path(row['path']).as_posix(), row.get('stage')] = seconds
    plan = [(level, row) for level in stages for row in reordered(
                sorted((r for r, levels in selected if level in levels), key=lambda r: (
                    durations.get((display_name(r.path, directory), level.value), 0), str(r.path))),
                order, seed)]
    if report is not None:
        report.data.update(stages=[s.value for s in stages], mode=mode, fail_fast=fail_fast,
                           order=order, seed=seed,
                           planned_modules=[dict(path=display_name(r.path, directory), stage=s.value) for s, r in plan],
                           classified_files=[dict(path=display_name(r.path, directory), **source_inventory(r, levels))
                                             for r, levels in selected], not_run=[], coverage_complete=True)
    if workers > 1:
        from parallel_regressions import cancellation, eligible, schedule
        with TemporaryDirectory(prefix='logistics-test-workers-') as temporary:
            def execute(index, cancel_event):
                level, row = plan[index]
                local = TimingReport(Path(temporary) / f'{index}.json', directory, pattern, True)
                code = run_isolated(directory, pattern, interval, report=local, stages=(level,),
                    mode=mode, fail_fast=fail_fast, order=order, seed=seed,
                    exact_files=[display_name(row.path, directory)],
                    cancelled=cancel_event if eligible(row.path) else None, scheduler_cancelled=cancel_event)
                local.save(complete=True, exit_code=code)
                return code, local.data
            with cancellation() as cancel_event:
                return schedule(plan, execute, report, directory, workers=workers,
                    mode=mode, fail_fast=fail_fast, cancelled=cancel_event,
                    group_eligible=mode == 'diagnostic' and not fail_fast and timings is None and order == 'default')
    failed, stop_reason, active_stage, stage_failed = [], '', None, False
    for index, (level, row) in enumerate(plan):
        if active_stage is not None and level is not active_stage:
            if mode == 'fast' and active_stage is TestStage.SMOKE and stage_failed:
                stop_reason = 'Smoke gate failed'
            stage_failed = False
        active_stage = level
        if stop_reason:
            if report is not None:
                report.data['not_run'].extend(dict(file=display_name(p.path, directory), stage=s.value,
                                                   cases=[case for case in p.inventory() if case['stage'] == s.value],
                                                   reason=stop_reason) for s, p in plan[index:])
                report.data.update(stopped_early=True, coverage_complete=False)
                report.save()
            break
        path = row.path
        started_at = timestamp()
        started = monotonic()
        relative_file = display_name(path, directory)
        print(f'Running isolated test file: {relative_file} [stage={level.value}]', flush=True)
        emit_progress('file_started', name=relative_file, stage=level.value)
        command = [sys.executable, str(Path(__file__).resolve()), str(path.parent),
                   '--pattern', path.name, '--single-file', '--traceback-after', str(interval), '--stage', level.value,
                   '--order', order]
        if seed is not None:
            command.extend(['--seed', str(seed)])
        if fail_fast:
            command.append('--fail-fast')
        windows_worker = cancelled is not None and os.name == 'nt'
        # A pooled child adds temp path components. Leave Windows fixtures
        # enough room for nested cache directories and atomic-write filenames.
        with TemporaryDirectory(prefix='lt-' if windows_worker else 'logistics-test-timing-') as temporary:
            child_report = Path(temporary) / 'timing.json'
            command.extend(['--report', str(child_report), '--timing-child'])
            expected = child_context(path, level.value, order, seed)
            try:
                environment = dict(os.environ, BUILD_MANAGER_TEST_FILE=relative_file)
                limit = FILE_TIMEOUTS.get(Path(relative_file).as_posix(), ISOLATED_FILE_TIMEOUT)
                stopped_outcome = timeout_diagnostics = None
                capture = output_root(path, level.value) if cancelled is None else None
                if capture is not None:
                    code, timeout_diagnostics = monitored_child(
                        command, environment, limit, child_report.parent / CAPTURE_DIRECTORY,
                        capture, relative_file, level.value, scheduler_cancelled)
                    if timeout_diagnostics is not None:
                        stopped_outcome = 'timeout'
                    elif code == 130 and scheduler_cancelled is not None and scheduler_cancelled.is_set():
                        stopped_outcome = 'cancelled'
                elif cancelled is None:
                    code = subprocess.run(command, timeout=limit, env=environment).returncode
                else:
                    from parallel_regressions import child
                    runtime = Path(temporary) / ('t' if windows_worker else 'runtime')
                    runtime.mkdir()
                    environment.update(TMPDIR=str(runtime), TMP=str(runtime), TEMP=str(runtime))
                    environment['LOGISTICS_TEST_CANCEL_FILE'] = str(Path(temporary) / 'cancel')
                    code, stopped_outcome = child(command, environment, limit, cancelled)
                outcome = stopped_outcome or ('passed' if code == 0 else 'preflight_error' if code == 2
                                              else 'crashed' if code < 0 else 'failed')
            except subprocess.TimeoutExpired:
                code, outcome = 124, 'timeout'
            records, not_run, available, evidence_error = read_child_evidence(child_report, level.value, code, expected)
            if evidence_error:
                print(f'{relative_file} [stage={level.value}]: {evidence_error}', file=sys.stderr, flush=True)
                if code == 0:
                    code, outcome = 2, 'preflight_error'
            if report is not None:
                report.data['not_run'].extend(dict(r, file=relative_file) for r in not_run)
                if evidence_error:
                    covered = [record['id'] for record in records
                               if not record.get('fixture_event') and record['outcome'] != 'incomplete']
                    covered.extend(record['id'] for record in not_run)
                    report.data['not_run'].append(dict(
                        file=relative_file, stage=level.value,
                        cases=[case for case in row.inventory() if case['stage'] == level.value
                               and not any(case_id.endswith('.' + case['case']) for case_id in covered)],
                        reason='Isolated module did not produce complete case evidence: ' + evidence_error))
                if not_run or evidence_error:
                    report.data.update(stopped_early=True, coverage_complete=False)
                report.data['tests'].extend(dict(r, file=relative_file, stage=level.value) for r in records)
                report.data['modules'].append(dict(
                    path=relative_file, stage=level.value, started_at=started_at, finished_at=timestamp(),
                    duration_seconds=monotonic() - started, exit_code=code, outcome=outcome,
                    test_report_available=available, test_report_complete=evidence_error is None,
                    **({'timeout_diagnostics': timeout_diagnostics} if timeout_diagnostics is not None else {}),
                    **({'evidence_error': evidence_error} if evidence_error else {})))
                report.save()
        elapsed = report.data['modules'][-1]['duration_seconds'] if report is not None else monotonic() - started
        emit_progress('file_finished', name=relative_file, status=outcome, seconds=elapsed, stage=level.value)
        if code:
            failed.append(relative_file)
            stage_failed = True
            print(f'{path.name}: FAIL ({code})', file=sys.stderr, flush=True)
            if fail_fast or mode == 'fast' and code == 2:
                stop_reason = 'Fail-fast failure' if fail_fast else 'Test discovery/preflight failed'
    print(f'Isolated test files: {len({r.path for _, r in plan})}; failures: {len(failed)}', flush=True)
    if failed:
        print('Failed isolated test files: ' + ', '.join(failed), file=sys.stderr, flush=True)
    return int(bool(failed))

def report_stalls(interval, stopped, status):
    # Native dump_traceback_later can race with frame teardown (CPython#116008).
    # Capturing Python frames in a worker can also retain Qt objects until they
    # are released off the GUI thread. Keep only immutable test names/timestamps.
    while not stopped.wait(interval):
        print(f'Regression progress: {status["test"]} '
              f'({monotonic() - status["started"]:.1f}s in this test; '
              f'{status["completed"]} completed)', file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    files = parser.add_mutually_exclusive_group()
    files.add_argument('--pattern', default='test*.py', help='unittest discovery filename pattern')
    files.add_argument('--exact-file', action='append', default=[],
                       help='Select a file relative to the test directory (repeatable)')
    parser.add_argument('--include-pattern', action='append', default=[],
                        help='Require this additional filename glob (isolated mode only)')
    parser.add_argument('--require-module', action='append', default=[],
                        help='Fail before discovery if this dependency is unavailable')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--profile', choices=tuple(PROFILES), default='full')
    selection.add_argument('--stage', choices=[s.value for s in STAGE_ORDER], action='append')
    parser.add_argument('--mode', choices=('fast', 'diagnostic'), default='diagnostic')
    parser.add_argument('--fail-fast', action='store_true')
    parser.add_argument('--inventory', action='store_true', help='List selected source classifications without importing tests')
    parser.add_argument('--timings', type=Path, help='Prior report for deterministic duration ordering on this environment')
    parser.add_argument('--order', choices=('default', 'reverse', 'random'), default='default',
                        help='Reorder files, classes and methods within each stage; class fixtures stay contiguous')
    parser.add_argument('--seed', type=int, help='Required reproducible seed for --order random')
    parser.add_argument('--single-file', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--workers', type=int, choices=(1, 2, 4, 8), default=None,
                        help='Opt in to up to eight workers for reviewed file stages; other files run exclusively')
    parser.add_argument('--file-group', choices=('all', 'pooled', 'exclusive'), default='all',
                        help='Select only the files reviewed for workers on this host, or only the others')
    parser.add_argument('--isolate-modules', action='store_true',
                        help='Run each matching test file in a fresh process, including nested directories')
    parser.add_argument('--traceback-after', type=float, default=PROGRESS_INTERVAL,
                        help='Seconds between safe progress reports; crash tracebacks remain enabled')
    parser.add_argument('--report', type=Path,
                        help='JSON timing report (default: timestamped file under tmp/evidence/test-timings)')
    parser.add_argument('--timing-child', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--junit', type=Path, help='Write measured testcase evidence for the build manager')
    args = parser.parse_args()
    if args.workers is None:
        args.workers = 1
        if args.isolate_modules and not args.timing_child and os.environ.get('BUILD_MANAGER_TEST_PROGRESS') == '1':
            reserved = os.environ.get('BUILD_MANAGER_RESERVED_TEST_WORKERS', '1')
            if not reserved.isdecimal() or not 1 <= int(reserved) <= 8:
                parser.error('Invalid Manager worker reservation')
            # Settings may be any ceiling; use the largest measured pool that fits.
            args.workers = max(count for count in (1, 2, 4, 8) if count <= int(reserved))
    if args.workers > 1 and not args.isolate_modules:
        parser.error('--workers requires --isolate-modules')
    if args.traceback_after <= 0:
        parser.error('--traceback-after must be positive')
    if args.exact_file and (not args.isolate_modules or args.include_pattern or args.single_file):
        parser.error('--exact-file requires --isolate-modules without other file filters')
    if args.include_pattern and not args.isolate_modules:
        parser.error('--include-pattern requires --isolate-modules')
    if args.file_group != 'all' and not args.isolate_modules:
        parser.error('--file-group requires --isolate-modules')
    if (args.order == 'random') != (args.seed is not None):
        parser.error('--order random requires --seed; --seed is only valid with --order random')
    if args.timings and args.order != 'default':
        parser.error('--timings cannot be combined with an order audit')
    for name in args.require_module:
        try:
            available = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            available = False
        if not available:
            parser.error(f'Required test dependency is unavailable: {name}. Use the owning suite environment.')
    args.stages = tuple(s for s in STAGE_ORDER if s.value in args.stage) if args.stage else PROFILES[args.profile]
    if args.timing_child and (not args.single_file or args.isolate_modules or len(args.stages) != 1):
        parser.error('--timing-child requires one exact file and one stage')
    exact_files = [args.pattern] if args.single_file else args.exact_file
    if args.inventory:
        try:
            paths = in_file_group(
                matching_sources(args.directory, args.pattern, args.include_pattern, exact_files), args.file_group)
            if not paths:
                raise ValueError('No matching test sources for inventory.')
            rows = select_sources(paths, args.stages)
        except (ValueError, OSError, SyntaxError) as error:
            parser.error(str(error))
        print(json.dumps([dict(file=display_name(r.path, args.directory), **source_inventory(r, levels))
                          for r, levels in rows], indent=2))
        return 0
    report = TimingReport(args.report or default_report(args.directory), args.directory,
                          args.pattern, args.isolate_modules, args.junit)
    # Only isolated children need per-case checkpoints for the parent's file
    # timeout. Avoid repeatedly rewriting a large standalone suite report.
    report.checkpoint_cases = args.timing_child
    report.data['include_patterns'] = args.include_pattern
    if args.exact_file:
        report.data['exact_files'] = args.exact_file
    if args.file_group != 'all':
        report.data['file_group'] = args.file_group
    report.data.update(order=args.order, seed=args.seed)
    if args.timing_child:
        report.child_context = child_context(args.directory / args.pattern, args.stages[0].value, args.order, args.seed)
        report.data.update(report.child_context)
    report.save()
    try:
        capture = report.path.parent / CAPTURE_DIRECTORY
        if args.timing_child and capture.is_dir():
            with child_checkpoints(capture) as checkpoint:
                report.timeout_checkpoint = checkpoint
                code = run_with_report(args, report)
        else:
            code = run_with_report(args, report)
    except ValueError as error:
        requested = exact_files or [display_name(p, args.directory)
                                       for p in in_file_group(matching_sources(
                                           args.directory, args.pattern, args.include_pattern), args.file_group)]
        report.data.update(preflight_error=str(error), coverage_complete=False,
                           not_run=[dict(file=name, reason='Preflight failed') for name in requested])
        print(str(error), file=sys.stderr, flush=True)
        code = 2
    except BaseException:
        report.save()
        raise
    report.save(complete=True, exit_code=code)
    if not args.timing_child:
        report.summarize()
    return code


def run_with_report(args, report):
    if args.isolate_modules:
        return run_isolated(args.directory.resolve(), args.pattern, args.traceback_after,
                            args.include_pattern, report, stages=args.stages, mode=args.mode,
                            fail_fast=args.fail_fast, timings=args.timings, order=args.order, seed=args.seed,
                            exact_files=args.exact_file, workers=args.workers, file_group=args.file_group)
    exact = [args.pattern] if args.single_file else []
    rows = validate(matching_sources(args.directory, args.pattern, (), exact))
    # Keep default storage and preferences away from the contributor's live data,
    # including during test discovery. Children running isolated modules create
    # their own scope; ordinary helper subprocesses inherit private cache roots.
    marker = os.environ.get('LOGISTICS_TEST_CANCEL_FILE') if args.timing_child else None
    prefix = 'ls-' if os.name == 'nt' and marker else 'logistics-test-storage-'
    with TemporaryDirectory(prefix=prefix) as temporary:
        root = Path(temporary)
        home = root / 'home'
        home.mkdir()
        environment = {
            'COMMONUTILS_STORAGE_ROOT': str(root / 'shared'),
            # A manager run's profile is input to the suite, never to its fixtures.
            'LOGISTICS_MANAGER_PROFILE': '',
            'LOGISTICS_MANAGER_ACCOUNT_DEFAULTS': '{}',
            # Likewise its simulator-lending CLI: fixtures that fake simulators
            # must not borrow real ones from the Manager running the suite.
            'BUILD_MANAGER_CLI': '',
            'XDG_CONFIG_HOME': str(home / '.config'),
            'XDG_CACHE_HOME': str(home / '.cache'),
            'APPDATA': str(home / 'AppData' / 'Roaming'),
            'LOCALAPPDATA': str(home / 'AppData' / 'Local'),
        }
        with patch.dict(os.environ, environment), patch.object(Path, 'home', return_value=home):
            if marker:
                from parallel_regressions import cooperate
                with cooperate():
                    return run_suite(args, report, rows)
            return run_suite(args, report, rows)


def run_suite(args, report, rows):
    # The runner itself lives in Python/tests. A mobile suite can contain the
    # same module name (e.g. test_pdf_reader); discovery must import its own file
    # even when its directory already appears later in PYTHONPATH.
    sys.path.insert(0, str(args.directory.resolve()))
    faulthandler.enable()
    status = {'test': 'test discovery', 'started': monotonic(), 'completed': 0}
    stage_by_id = {}

    def result_factory(*result_args, **result_kwargs):
        result = TimedResult(*result_args, **result_kwargs)
        result.report = report
        result.status = status
        result.test_stages = stage_by_id
        return result

    stopped = Event()
    reporter = Thread(target=report_stalls, args=(args.traceback_after, stopped, status), daemon=True)
    reporter.start()
    # Browser tests must not contend with a running application's persistent
    # directory index. Keep the singleton identity so already-imported aliases
    # refer to the same private cache throughout this test process.
    from importlib.util import find_spec
    cache_directory = None
    directory_cache = None
    if find_spec('commonUtils') is not None:
        from commonUtils.filesystem.index import directory_cache
        cache_directory = TemporaryDirectory(prefix='logistics-test-index-')
        directory_cache.database = Path(cache_directory.name) / 'index.sqlite3'
        directory_cache._legacy_database = None
    try:
        if args.single_file:
            # Discovery recurses into packages, so it can run another same-named
            # nested module in this process before its own isolated invocation.
            module = Path(args.pattern).stem
            package_root = args.directory.resolve()
            while (package_root / '__init__.py').is_file():
                module = package_root.name + '.' + module
                package_root = package_root.parent
            # Preserve a nested test package's relative fixture imports.
            sys.path.insert(0, str(package_root))
            try:
                spec = find_spec(module)
            except (ImportError, ValueError) as error:
                raise ValueError(f'Cannot resolve selected test module {module!r}: {error}') from error
            expected = rows[0].path.resolve()
            if spec is None or not spec.origin or Path(spec.origin).resolve() != expected:
                raise ValueError(f'Selected test module {module!r} did not resolve to {expected}.')
            suite = unittest.defaultTestLoader.loadTestsFromName(module)
        else:
            suite = unittest.defaultTestLoader.discover(str(args.directory), pattern=args.pattern)
        if suite.countTestCases() == 0:
            print('No tests discovered.', file=sys.stderr)
            return 1
        if unittest.defaultTestLoader.errors:
            raise ValueError('Test discovery failed before execution:\n' + '\n'.join(unittest.defaultTestLoader.errors))
        def flatten(tests):
            for test in tests:
                if isinstance(test, unittest.TestSuite):
                    yield from flatten(test)
                else:
                    yield test
        by_path = {r.path.resolve(): r for r in rows}
        cases = []
        for test in flatten(suite):
            module = sys.modules.get(type(test).__module__)
            source = getattr(module, '__file__', None)
            owner = by_path.get(Path(source).resolve()) if source else None
            if owner is None:
                raise ValueError('Discovered test belongs to an undeclared source: ' + test.id())
            level = owner.resolve(test)
            if not isinstance(level, TestStage):
                raise ValueError('Invalid runtime test stage: ' + test.id())
            if level in args.stages:
                cases.append((level, test))
        if not cases:
            raise ValueError('No tests selected for the requested execution stages.')
        cases.sort(key=lambda row: (STAGE_ORDER.index(row[0]), row[1].id()))
        cases = [row for level in args.stages for row in reordered(
            (row for row in cases if row[0] is level), args.order, args.seed,
            group=lambda row: type(row[1]))]
        stage_by_id.update((test.id(), level.value) for level, test in cases)
        report.data.update(stages=[s.value for s in args.stages], not_run=[],
                           planned_tests=[dict(id=t.id(), stage=s.value) for s, t in cases])
        if args.timing_child:
            # Save the existing runtime discovery once, before execution. The
            # final mutable report cannot silently lose both plan and results.
            report.path.with_suffix('.plan.json').write_text(json.dumps(dict(
                report.child_context, planned_tests=report.data['planned_tests'])), encoding='utf-8')
        class StagedSuite(unittest.TestSuite):
            def run(self, result, debug=False):
                for level in args.stages:
                    if result.shouldStop:
                        break
                    result.fixture_stage = level.value
                    unittest.TestSuite(t for s, t in cases if s is level).run(result)
                    if args.mode == 'fast' and level is TestStage.SMOKE and not result.wasSuccessful():
                        break
                return result
        result = unittest.TextTestRunner(verbosity=2, resultclass=result_factory,
                                         failfast=args.fail_fast).run(StagedSuite())
        executed = {r['id'] for r in report.data['tests']}
        fixture_skips = {(r['stage'], r['id']): 'Fixture skipped: ' + r['message']
                         for r in report.data['tests'] if r.get('fixture_event') and r['outcome'] == 'skipped'}
        default_reason = 'Fail-fast failure' if args.fail_fast else 'Smoke gate or fixture failure'
        for level, test in cases:
            if test.id() not in executed:
                module = type(test).__module__
                class_name = unittest.util.strclass(type(test))
                reason = (fixture_skips.get((level.value, f'setUpModule ({module})'))
                          or fixture_skips.get((level.value, f'setUpClass ({class_name})'))
                          or default_reason)
                report.data['not_run'].append(dict(id=test.id(), stage=level.value, reason=reason))
        report.data['coverage_complete'] = not report.data['not_run']
        report.data['stopped_early'] = bool(report.data['not_run'])
        return int(not result.wasSuccessful())
    finally:
        stopped.set()
        reporter.join(timeout=1)
        if directory_cache is not None:
            directory_cache.close()
            cache_directory.cleanup()


if __name__ == '__main__':
    raise SystemExit(main())
