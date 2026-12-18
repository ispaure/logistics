"""Read the native UI suite's report and verify its source, cases and backend."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

REPO = Path(__file__).resolve().parents[3]
APP_BUNDLE_ID = 'io.github.ispaure.logisticsmobile'
REPORT_PREFIX = 'LOGISTICS_NATIVE_UI_RESULT='
REPORT_CHUNK_PREFIX = 'LOGISTICS_NATIVE_UI_CHUNK='
REJECTED_REPORT = 'Native app UI checks failed or came from a different source/backend.'
UNHANDLED_ERROR_MARKERS = (
    'Error in handler:', 'Error in handler cleanup:',
    'Exception ignored on calling ctypes callback function:',
    'Error in async handler:', 'Error in async handler cleanup:',
    'Task exception was never retrieved', 'Task was destroyed but it is pending',
    'Exception in callback ', 'message sent to deallocated instance')
# (app cache file, retained evidence file); fatal native crashes cannot write
# the final JSON, so their partial files are retained beside it.
SIMULATOR_DIAGNOSTIC_FILES = tuple(
    ('logistics-native-ui-' + name if name != 'cached.json' else 'logistics-native-ui-result.json',
     'ios-native-ui-' + name)
    for name in ('cached.json', 'error.txt', 'fault.log', 'timings.json', 'webview-counts.json',
                 'rotation-failure.json', 'reader-edge-timers.json')) + (
    ('logistics-preview-diagnostics.json', 'ios-preview-diagnostics.json'),)
DUO_ROTATION_PANELS = {'workspaces', 'folder', 'comic', 'documentation'}
DUO_ORIENTATIONS = {'portrait', 'landscape-left', 'landscape-right'}


def _load_native_ui_contract():
    """Load the in-app suite's case list and helpers by path, without the app package."""
    spec = importlib.util.spec_from_file_location('native_ui_contract',
        Path(__file__).resolve().parents[2] / 'native_tests/tests/logisticsmobile/__init__.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


contract = _load_native_ui_contract()


def checkout_commits(repo=None):
    """Return the Logistics and commonUtils HEAD commits of the checkout."""
    repo = REPO if repo is None else repo
    root = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    shared = subprocess.check_output(['git', '-C', str(repo / 'Python/commonUtils'), 'rev-parse', 'HEAD'],
                                     text=True).strip()
    return root, shared


def read_logged_report(path):
    """Return the single report a native run printed, whole or as base64 chunks."""
    reports = []
    chunks = []
    for line in Path(path).read_text(errors='replace').splitlines():
        if REPORT_CHUNK_PREFIX in line:
            chunks.append(json.loads(line.split(REPORT_CHUNK_PREFIX, 1)[1]))
        if REPORT_PREFIX in line:
            reports.append(json.loads(line.split(REPORT_PREFIX, 1)[1]))
    if chunks:
        if reports or not _complete_chunks(chunks):
            raise ValueError('Incomplete or duplicate native report chunks.')
        reports.append(json.loads(base64.b64decode(''.join(item['data'] for item in chunks), validate=True)))
    if len(reports) != 1:
        raise ValueError('Expected one native app UI report.')
    return reports[0]


def _complete_chunks(chunks):
    """True when the chunks are one ordered, complete base64 sequence."""
    return all(item.get('index') == index and item.get('count') == len(chunks)
               and item.get('encoding') == 'base64' and isinstance(item.get('data'), str)
               for index, item in enumerate(chunks))


def verify_logged_report(path, target, output, *, local_manifest=None):
    """Verify the report printed in a native run log and save it to output."""
    return verify_report(read_logged_report(path), target, output, local_manifest=local_manifest)


def verify_native_diagnostics(path):
    """Reject a native run log that records any unhandled app error."""
    with Path(path).open(errors='replace') as stream:
        for number, line in enumerate(stream, 1):
            if any(marker in line for marker in UNHANDLED_ERROR_MARKERS):
                raise ValueError(f'Unhandled native app error in {path}:{number}: {line.strip()[:500]}')


def validate_report_identity(report, target, *, local_manifest=None, partial=False):
    """Validate provenance and inventory, including diagnostic-only failed prefixes."""
    if not isinstance(report, dict):
        raise ValueError('Invalid native app UI report.')
    source = report.get('source', {})
    if not isinstance(source, dict):
        raise ValueError('Invalid native app source manifest.')
    expected_root, expected_shared = checkout_commits()
    if (not _matches_suite(report, target, partial=partial)
            or (local_manifest is None and source.get('dirty') is not False)
            or source.get('logistics_commit') != expected_root or source.get('commonUtils_commit') != expected_shared):
        raise ValueError(REJECTED_REPORT)
    if local_manifest is not None:
        expected = json.loads(Path(local_manifest).read_text())
        if source != expected or len(source.get('source_sha256', '')) != 64:
            raise ValueError('Local native report came from a different staged snapshot.')
    return report


def _matches_suite(report, target, *, partial):
    """True when schema, target, backend and case inventory match this suite."""
    backend = 'toga_android.' if target == 'android' else 'toga_iOS.'
    expected_cases = list(contract.CASES)
    cases = report.get('cases')
    valid_cases = (isinstance(cases, list) and cases == expected_cases[:len(cases)]
                   if partial else cases == expected_cases)
    return not (report.get('schema') != 1 or report.get('suite') != 'logistics-native-ui'
                or report.get('target') != target
                or not isinstance(report.get('backend'), str) or not report['backend'].startswith(backend)
                or not valid_cases or report.get('expected_cases') != expected_cases
                or (partial and (report.get('success') is not False or not isinstance(report.get('error'), str))))


def verify_report(report, target, output, *, local_manifest=None):
    """Accept only a complete, successful report from this source, then save it."""
    validate_report_identity(report, target, local_manifest=local_manifest)
    if report.get('success') is not True or report.get('error'):
        raise ValueError(REJECTED_REPORT)
    Path(output).write_text(json.dumps(report, indent=2) + '\n')
    return report


def collect_android_report(path, code, output, *, local_manifest=None):
    """Retain a source-verified failed report without treating it as acceptance."""
    path, output = Path(path), Path(output)
    incoming = _read_source_verified_android_report(path, code, local_manifest)
    completed, expected = len(incoming['cases']), len(incoming['expected_cases'])
    detail = _last_error_line(incoming)
    failed = code != 0 or incoming.get('success') is not True or bool(incoming.get('error'))
    if failed and not detail:
        detail = ('process failed after reporting' if incoming.get('success') is True
                  else 'native checks failed without an exception summary')
    verified = None if failed else verify_report(incoming, 'android', output, local_manifest=local_manifest)
    (path.parent / 'android-native-ui-stdout.json').write_text(json.dumps(incoming, indent=2) + '\n')
    (path.parent / 'android-report-transport.json').write_text(json.dumps(dict(
        transport='stdout', briefcase_exit_code=code, status='failed' if failed else 'passed',
        completed_cases=completed, expected_cases=expected, error=detail), indent=2) + '\n')
    if failed:
        raise RuntimeError(f'Native app UI run failed ({code}); completed {completed}/{expected} cases: '
                           f'{detail}. See retained report {path.parent / "android-native-ui-stdout.json"}.')
    return verified


def _read_source_verified_android_report(path, code, local_manifest):
    """Return the logged Android report once its source and case prefix are trusted."""
    try:
        incoming = read_logged_report(path)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise RuntimeError(f'Native app UI run failed ({code}): native report unavailable or invalid '
                           f'({type(error).__name__}); see retained log {path}.') from None
    try:
        validate_report_identity(incoming, 'android', local_manifest=local_manifest,
                                 partial=isinstance(incoming, dict) and incoming.get('success') is False)
        if incoming.get('success') is not True and incoming.get('success') is not False:
            raise ValueError('Invalid native report success state.')
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise RuntimeError(f'Native app UI run failed ({code}): native report rejected: {error}; '
                           f'see retained log {path}.') from None
    return incoming


def _last_error_line(report):
    """Return the last non-blank line of the report's error, bounded for messages."""
    return next((line.strip()[:600] for line in reversed(str(report.get('error') or '').splitlines())
                 if line.strip()), '')


def read_simulator_report(device, started_ns, *, diagnostics=None):
    """Read only a result written during this run, never a previous success."""
    result = subprocess.run(['xcrun', 'simctl', 'get_app_container', device,
        APP_BUNDLE_ID, 'data'], capture_output=True, text=True,
        timeout=30, check=False)
    if result.returncode:
        return None
    path = Path(result.stdout.strip()) / 'Library/Caches/logistics-native-ui-result.json'
    if diagnostics is not None:
        _retain_fresh_simulator_diagnostics(path.parent, Path(diagnostics), started_ns)
    if not path.is_file() or path.stat().st_mtime_ns < started_ns:
        return None
    return json.loads(path.read_text())


def _retain_fresh_simulator_diagnostics(cache, diagnostics, started_ns):
    """Copy this run's cache diagnostics, so a crash stack survives a missing report."""
    diagnostics.mkdir(exist_ok=True)
    for source_name, target_name in SIMULATOR_DIAGNOSTIC_FILES:
        # Never leave the previous device's result here.
        target = diagnostics / target_name
        target.unlink(missing_ok=True)
        source = cache / source_name
        if source.is_file() and source.stat().st_mtime_ns >= started_ns:
            shutil.copyfile(source, target)


def verify_duo_rotation(report):
    """Require native Duo observations and both rotation directions per panel."""
    review = report.get('ui_review') or {}
    samples = review.get('rotation_samples', [])
    panels = {row.get('panel') for row in samples}
    if (not DUO_ROTATION_PANELS <= panels
            or not all(row.get('pose', {}).get('duo_capable') for row in samples)
            or any(not DUO_ORIENTATIONS <= {row.get('orientation') for row in samples if row.get('panel') == panel}
                   for panel in panels)):
        raise ValueError('This run did not verify the native iPhone Duo rotation matrix.')
