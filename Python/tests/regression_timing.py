"""Timing evidence for the host unittest runner; no application dependencies."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import sys
from time import monotonic, perf_counter
import unittest


def emit_progress(kind, **fields):
    """Optional manager progress; ordinary standalone test runs stay independent."""
    if os.environ.get('BUILD_MANAGER_TEST_PROGRESS') != '1':
        return
    try:
        from build_manager.test_progress import emit_test_progress
    except ImportError:
        return
    fields.setdefault('file', os.environ.get('BUILD_MANAGER_TEST_FILE', ''))
    emit_test_progress(kind, **fields)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def default_report(directory):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    root = Path(__file__).resolve().parents[2]
    destination = Path(os.environ.get('LOGISTICS_TEST_TIMING_DIRECTORY') or
                       root / 'tmp/evidence/test-timings')
    return destination / f'{directory.name}-{stamp}-{os.getpid()}.json'


class TimingReport:
    def __init__(self, path, directory, pattern, isolated, junit=None):
        self.path = path.resolve()
        self.started = perf_counter()
        self.junit = junit
        self.data = {
            'schema_version': 1, 'started_at': timestamp(), 'finished_at': None,
            'directory': str(directory.resolve()), 'pattern': pattern,
            'isolated': isolated, 'python': sys.executable,
            'platform': platform.platform(), 'complete': False,
            'test_environment': {key: os.environ.get(key) for key in ('QT_QPA_PLATFORM', 'TOGA_BACKEND')},
            'tests': [], 'modules': [],
        }

    def owner(self, name):
        """The feature or central owner of a reported file, cached per name."""
        owners = self.__dict__.setdefault('_owners', {})
        if name not in owners:
            try:
                from suite_roots import owner
            except ImportError:  # Imported as a package module rather than from the runner.
                from .suite_roots import owner
            owners[name] = owner(name, Path(self.data['directory']))
        return owners[name]

    def annotate_owners(self):
        """Give every file-bearing row the owner its location implies."""
        for key, field in (('tests', 'file'), ('modules', 'path'), ('not_run', 'file')):
            for row in self.data.get(key, []):
                if row.get(field) and 'owner' not in row:
                    row['owner'] = self.owner(row[field])

    def owner_summary(self):
        """Per owner: files, total seconds of whole-file processes, and the slowest file."""
        owners = {}
        for row in self.data['modules']:
            entry = owners.setdefault(row.get('owner') or self.owner(row['path']),
                                      dict(files=set(), seconds=0.0, slowest=None, slowest_seconds=-1.0))
            entry['files'].add(row['path'])
            entry['seconds'] += row['duration_seconds']
            if row['duration_seconds'] > entry['slowest_seconds']:
                entry.update(slowest=row['path'], slowest_seconds=row['duration_seconds'])
        return sorted(((name, dict(entry, files=len(entry['files']))) for name, entry in owners.items()),
                      key=lambda item: item[1]['seconds'], reverse=True)

    def save(self, *, complete=False, exit_code=None, compact=False):
        self.data.update(duration_seconds=perf_counter() - self.started,
                         complete=complete, exit_code=exit_code)
        self.annotate_owners()
        if complete:
            self.data['finished_at'] = timestamp()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        indent = None if compact else 2
        temporary.write_text(json.dumps(self.data, indent=indent) + '\n', encoding='utf-8')
        temporary.replace(self.path)
        if self.junit is not None:
            from build_manager.reporting import write_junit
            outcomes = {'passed': 'passed', 'failed': 'failed', 'error': 'error', 'skipped': 'skipped',
                        'expected_failure': 'skipped', 'unexpected_success': 'failed', 'incomplete': 'error'}
            cases = []
            for row in self.data['tests']:
                classname, _, name = row['id'].rpartition('.')
                cases.append(dict(name=name, classname=classname, status=outcomes[row['outcome']],
                                  seconds=row['duration_seconds'], message=row.get('message', ''), stage=row.get('stage'), file=row.get('file')))
            for row in self.data['modules']:
                if row['outcome'] != 'passed' or not row['test_report_complete']:
                    cases.append(dict(name=row['path'], classname='Logistics.runner', status='error',
                                      seconds=row['duration_seconds'], stage=row.get('stage'), file=row['path'],
                                      message='Isolated module: ' + row['outcome'] +
                                      (': ' + row['evidence_error'] if row.get('evidence_error') else '')))
            for row in self.data.get('not_run', []):
                names = ([row['id']] if row.get('id') else [case['case'] for case in row.get('cases', [])]
                         or [row.get('file', 'unstarted')])
                for name in names:
                    cases.append(dict(name=name, classname='Logistics.not_run',
                                      status='skipped', message='Not run: ' + row['reason'],
                                      stage=row.get('stage'), file=row.get('file')))
            if not self.data['complete'] or not cases or (exit_code and all(row['status'] == 'passed' for row in cases)):
                cases.append(dict(name='suite_completion', classname='Logistics.runner', status='error',
                                  message='The suite did not complete successfully with case evidence.'))
            write_junit(self.junit, self.data['directory'], cases)
            if any(case.get('file') for case in cases):
                import re
                import xml.etree.ElementTree as ET
                from commonUtils.persistence import atomic_write_bytes
                tree = ET.parse(self.junit)
                for node, case in zip(tree.getroot().findall('testcase'), cases):
                    if case.get('file'):
                        node.set('file', re.sub('[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\ud800-\\udfff]', '', case['file']))
                atomic_write_bytes(Path(self.junit), ET.tostring(tree.getroot(), encoding='utf-8', xml_declaration=True))

    def summarize(self):
        for key, title, name in (('tests', 'Slowest tests (setup, body and cleanup)', 'id'),
                                 ('modules', 'Slowest files (whole process)', 'path')):
            rows = sorted(self.data[key], key=lambda row: row['duration_seconds'], reverse=True)[:10]
            if rows:
                print(f'\n{title}:', flush=True)
                for row in rows:
                    label = row[name]
                    if key == 'modules' and row.get('stage'):
                        label += f" [stage={row['stage']}]"
                    print(f"  {row['duration_seconds']:8.3f}s  {row['outcome']:18} {label}", flush=True)
        if owners := self.owner_summary():
            print('\nTime by owner (files, whole-file seconds, slowest file):', flush=True)
            for name, entry in owners:
                print(f"  {entry['seconds']:9.3f}s  {entry['files']:4} files  {name:32} "
                      f"slowest {entry['slowest']} ({entry['slowest_seconds']:.3f}s)", flush=True)
        print(f'Timing report: {self.path}', flush=True)


class TimedResult(unittest.TextTestResult):
    """Include setup/teardown/cleanups, with fixture errors and subtest failures."""
    def startTest(self, test):
        if checkpoint := getattr(self.report, 'timeout_checkpoint', None):
            checkpoint('case-started', test.id())
        self._timing = {'id': test.id(), 'started_at': timestamp(), 'outcome': 'incomplete'}
        if hasattr(self, 'test_stages'):
            self._timing['stage'] = self.test_stages[test.id()]
        self._started = perf_counter()
        self.status.update(test=test.id(), started=monotonic())
        classname, _, name = test.id().rpartition('.')
        emit_progress('test_started', name=name, classname=classname, stage=self._timing.get('stage'))
        super().startTest(test)

    def stopTest(self, test):
        classname, _, name = test.id().rpartition('.')
        outcomes = {'expected_failure': 'skipped', 'unexpected_success': 'failed', 'incomplete': 'error'}
        emit_progress('test_finished', name=name, classname=classname,
                      stage=self._timing.get('stage'),
                      status=outcomes.get(self._timing['outcome'], self._timing['outcome']),
                      seconds=perf_counter() - self._started, message=self._timing.get('message', '')[:8000])
        self.report.data['tests'].append(dict(
            self._timing, duration_seconds=perf_counter() - self._started,
            finished_at=timestamp()))
        if getattr(self.report, 'checkpoint_cases', False):
            self.report.save()
        if checkpoint := getattr(self.report, 'timeout_checkpoint', None):
            checkpoint('case-finished', test.id())
        self._timing = None
        self.status['completed'] += 1
        self.status.update(test='between tests / class or module fixtures', started=monotonic())
        super().stopTest(test)

    def _outcome(self, test, outcome):
        if getattr(self, '_timing', None) is not None:
            if self._timing['outcome'] not in ('failed', 'error'):
                self._timing['outcome'] = outcome
        else:
            # unittest represents class/module fixture failures as synthetic tests.
            self.report.data['tests'].append({
                'id': test.id(), 'outcome': outcome, 'started_at': timestamp(),
                'finished_at': timestamp(), 'duration_seconds': 0.0,
                'fixture_event': True, 'stage': self.fixture_stage,
            })

    def addFailure(self, test, err):
        self._outcome(test, 'failed')
        self._detail(test, self._exc_info_to_string(err, test))
        super().addFailure(test, err)

    def addSuccess(self, test):
        self._outcome(test, 'passed')
        super().addSuccess(test)

    def addError(self, test, err):
        self._outcome(test, 'error')
        self._detail(test, self._exc_info_to_string(err, test))
        super().addError(test, err)

    def addSkip(self, test, reason):
        self._outcome(test, 'skipped')
        self._detail(test, reason)
        super().addSkip(test, reason)

    def addExpectedFailure(self, test, err):
        self._outcome(test, 'expected_failure')
        self._detail(test, 'Expected failure: ' + self._exc_info_to_string(err, test))
        super().addExpectedFailure(test, err)

    def addUnexpectedSuccess(self, test):
        self._outcome(test, 'unexpected_success')
        self._detail(test, 'Unexpected success: update the declared expectation.')
        super().addUnexpectedSuccess(test)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self._outcome(test, 'failed' if issubclass(err[0], test.failureException) else 'error')
            self._detail(test, str(subtest) + '\n' + self._exc_info_to_string(err, test))
        super().addSubTest(test, subtest, err)

    def _detail(self, test, message):
        row = self._timing if getattr(self, '_timing', None) is not None else self.report.data['tests'][-1]
        row['message'] = row.get('message', '') + message
        if getattr(self, '_timing', None) is None and getattr(self.report, 'checkpoint_cases', False):
            # Fixture errors have no startTest/stopTest pair. Keep their complete
            # diagnostic even if module teardown subsequently stalls.
            self.report.save()
