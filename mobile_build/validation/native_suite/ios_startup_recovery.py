"""One complete-suite retry for evidenced Swift pool starvation on an owned CI simulator.

Screen Time's synchronous XPC can occupy every cooperative Swift worker. WebKit's
ExtensionKit launch then cannot run, although the application's UI loop continues.
Qualification requires that exact sampled stack, a zero-process private WebView,
the current failed native report, and an unchanged prebuilt test application.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from uuid import UUID

ALREADY_ADMITTED = 'iOS startup recovery was already admitted; preserve its evidence before a new run.'
RECOVERABLE_FAILURE_PREFIX = 'Native app UI run failed ('
OWNED_SIMULATOR_NAME = r'Logistics Native Gate [a-f0-9]{32}'
ATTEMPT_EVIDENCE_PREFIXES = ('ios-native-ui', 'ios-webview-stall-', 'ios-webkit-live', 'ios-screen-time-rpc-')
ATTEMPT_FILE_LIMIT = 32 * 1024 * 1024
ATTEMPT_TOTAL_LIMIT = 128 * 1024 * 1024
# Every frame a Swift task worker shows while synchronously blocked in Screen Time RPC.
SCREEN_TIME_RPC_FRAMES = ('ScreenTimeWebBrowserSettings.XPCClient', 'completeTaskWithClosure',
                          'ScreenTimeSettingsServices', 'xpc_connection_send_message_with_reply_sync',
                          'mach_msg2_trap')
QUALIFICATION_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, RecursionError)


def read_bounded(path, limit=4 * 1024 * 1024):
    """Read an unlinked evidence file, refusing one larger than limit bytes."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Recovery evidence cannot be linked.')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Recovery evidence exceeds its bound.')
    return data


def screen_time_blocked_workers(sample):
    """Count distinct Swift task workers synchronously blocked in Screen Time RPC."""
    workers = set()
    for block in re.split(r'(?=^\s+\d+ Thread_)', sample, flags=re.MULTILINE):
        thread = re.match(r'\s+\d+ Thread_(\d+)', block)
        if thread and all(frame in block for frame in SCREEN_TIME_RPC_FRAMES):
            workers.add(int(thread[1]))
    return sorted(workers)


def is_processless_webview_stall(error):
    """A failed DOM assertion or a live/unattached process is never infrastructure proof."""
    for line in error.splitlines():
        notebook = "RuntimeError: Notebook canvas did not finish mounting; phase='LocalCrypt:reopen', native="
        if line.startswith(notebook):
            try:
                state = ast.literal_eval(line.removeprefix(notebook))
            except (ValueError, SyntaxError, RecursionError):
                return False
            return (_is_attached_loading_without_process(state)
                    and state.get('allowed_url') == 'app-document://logistics.invalid/notebooks/'
                    and state.get('load_events') == [] and 'diagnostic_error' not in state)
        if not line.startswith('RuntimeError: WebView did not render '):
            continue
        report, separator, native = line.partition(', native=')
        _, _, live_url = report.rpartition(', url=')
        if not separator or (not live_url.startswith("'app-document://") and live_url != 'None'):
            continue
        try:
            state = ast.literal_eval(native)
        except (ValueError, SyntaxError, RecursionError):
            return False
        if not _is_attached_loading_without_process(state):
            return False
        if live_url != 'None':
            return True
        # Before its first commit, the generated Documentation view can have
        # an approved navigation target without a current URL.
        allowed_url = state.get('allowed_url')
        return (report == "RuntimeError: WebView did not render 'Retain the current help page.'; last value=None, url=None"
                and isinstance(allowed_url, str)
                and re.fullmatch(r'app-document://markdown\.invalid/wiki/[a-f0-9]{32}/docs\.md', allowed_url) is not None
                and state.get('load_events') == []
                and 'url_error' not in state)
    return False


def _is_attached_loading_without_process(state):
    """True for an attached iOS WebView still at its first progress with no web process."""
    return (isinstance(state, dict) and state.get('platform_backend') == 'toga_iOS.widgets.webview'
            and state.get('parent') is True and state.get('window') is True
            and state.get('loading') is True and state.get('progress') == .1
            and type(state.get('web_process_pid')) is int and state['web_process_pid'] == 0
            and type(state.get('provisional_process_pid')) is int and state['provisional_process_pid'] == 0)


def find_starvation_proof(logs, device, started_ns, source, read_report, *, cpus, expected_cases):
    """Read fresh evidence only; no repair or app launch happens during diagnosis."""
    if type(cpus) is not int or not 1 <= cpus <= 512:
        return None
    metadata = json.loads(read_bounded(logs / 'ios-native-ui-device.json'))
    if metadata.get('device') != device or metadata.get('started_ns', 0) < started_ns:
        return None
    incoming = read_report(device, metadata['started_ns'], diagnostics=logs)
    if not _is_failed_suite_report(incoming, source, expected_cases):
        return None
    error = read_bounded(logs / 'ios-native-ui-error.txt', 64 * 1024).decode()
    if not is_processless_webview_stall(error) or read_bounded(logs / 'ios-native-ui-fault.log', 1024):
        return None
    for receipt in logs.glob('ios-webview-stall-*.json'):
        row = json.loads(read_bounded(receipt, 16 * 1024))
        if not _is_fresh_app_sample(row, device, metadata['started_ns']):
            continue
        pid = row['pid']
        sample_path = receipt.with_suffix('.sample.txt')
        sample = read_bounded(sample_path).decode()
        workers = screen_time_blocked_workers(sample)
        if f'(pid {pid})' in sample and len(workers) >= cpus:
            return dict(reason='swift-screen-time-worker-starvation', cpus=cpus,
                blocked_workers=workers, pid=pid, sample=sample_path.name,
                sample_sha256=hashlib.sha256(sample.encode()).hexdigest())
    return None


def _is_failed_suite_report(incoming, source, expected_cases):
    """True for this source's failed iOS suite report with an in-order case prefix."""
    return not (not isinstance(incoming, dict) or incoming.get('schema') != 1
                or incoming.get('suite') != 'logistics-native-ui' or incoming.get('target') != 'ios'
                or incoming.get('backend', '').startswith('toga_iOS.') is not True
                or incoming.get('success') is not False or incoming.get('source') != source
                or incoming.get('expected_cases') != list(expected_cases)
                or incoming.get('cases') != list(expected_cases)[:len(incoming.get('cases', []))])


def _is_fresh_app_sample(row, device, run_started_ns):
    """True for a stack sample of this device's test app, signalled and taken during this run."""
    pid = row.get('pid')
    executable = row.get('executable', '')
    return not (row.get('status') != 'sampled' or row.get('sample_exit_code') != 0
                or row.get('thread_stacks_present') is not True or type(pid) is not int
                or f'/Devices/{device}/'.lower() not in executable.lower()
                or not executable.endswith('/Logistics Mobile.app/Logistics Mobile')
                or not run_started_ns <= row.get('sent_ns', 0)
                    <= row.get('received_ns', 0) <= time.time_ns())


def preserve_attempt(logs, target):
    """Keep each attempt independently, including its original failed native report."""
    target.mkdir()
    hashes = {}
    total = 0
    for path in logs.iterdir():
        if not (path.name.startswith(ATTEMPT_EVIDENCE_PREFIXES)
                or path.name == 'ios-report-transport.json') or not path.is_file():
            continue
        data = read_bounded(path, ATTEMPT_FILE_LIMIT)
        total += len(data)
        if total > ATTEMPT_TOTAL_LIMIT:
            raise ValueError('Native recovery evidence exceeds its total bound.')
        (target / path.name).write_bytes(data)
        hashes[path.name] = hashlib.sha256(data).hexdigest()
    return hashes


def process_absent(pid):
    """An uncertain or still-running first app must never be replayed."""
    result = subprocess.run(['ps', '-ww', '-p', str(pid), '-o', 'comm='],
        capture_output=True, text=True, timeout=5, check=False)
    return result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip()


def run_with_starvation_recovery(operation, device, *, checks, logs=Path('logs'),
                                 source_path=Path('payload/source.json')):
    """Retry once after the failed process exits; all native assertions run again.

    checks supplies verify_prebuilt_ios, verify_native_diagnostics,
    read_simulator_report and the native contract (for its CASES).
    """
    logs, source_path = Path(logs), Path(source_path)
    try:
        source_before = read_bounded(source_path)
    except (OSError, ValueError):
        source_before = None  # Missing recovery evidence must not change an ordinary run.
    directory = _recovery_directory(logs, device, source_before)
    if directory is not None and directory.exists():
        raise RuntimeError(ALREADY_ADMITTED)
    started_ns = time.time_ns()
    try:
        return operation()
    except RuntimeError as first:
        if directory is None or not str(first).startswith(RECOVERABLE_FAILURE_PREFIX):
            raise
        try:
            source, proof = _qualify_recovery(checks, logs, device, started_ns, source_path, source_before)
        except QUALIFICATION_ERRORS:
            raise first
        try:
            directory.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            raise RuntimeError(ALREADY_ADMITTED) from first
        journal = dict(status='admitted', device=device, source=source,
            qualification=proof, first_error=str(first), started_ns=started_ns)
        return _repeat_suite_once(operation, directory, journal, logs, source_path, source_before)


def _recovery_directory(logs, device, source_before):
    """Return the per-device, per-source recovery directory, or None when ineligible."""
    if source_before is None:
        return None
    try:
        return logs / 'ios-startup-recovery' / str(UUID(device)) / hashlib.sha256(source_before).hexdigest()
    except ValueError:
        return None


def _qualify_recovery(checks, logs, device, started_ns, source_path, source_before):
    """Return (source, proof) once owned-simulator worker starvation is proven."""
    source = json.loads(source_before)
    if read_bounded(source_path) != source_before:
        raise ValueError('Prepared native source changed.')
    checks.verify_prebuilt_ios(local=False)
    checks.verify_native_diagnostics(logs / 'ios-native-ui.log')
    proof = find_starvation_proof(logs, device, started_ns, source, checks.read_simulator_report,
        cpus=os.cpu_count(), expected_cases=checks.contract.CASES)
    owner = json.loads(read_bounded(logs / 'ios-native-ui-owned.json', 16 * 1024))
    if (not proof or owner.get('device') != device or owner.get('removed')
            or not re.fullmatch(OWNED_SIMULATOR_NAME, owner.get('name', ''))):
        raise ValueError('No current owned simulator starvation proof.')
    from build_manager.apple_simulators import AppleSimulators
    observed = AppleSimulators().matching(device, owner['name'])
    if observed is None or observed.get('state') != 'Booted':
        raise ValueError('Recorded owned simulator is missing or no longer booted.')
    if not process_absent(proof['pid']):
        raise ValueError('The first native process has not been proven stopped.')
    return source, proof


def _save_journal(directory, journal):
    temporary = directory / 'recovery.tmp'
    temporary.write_text(json.dumps(journal, indent=2) + '\n')
    temporary.replace(directory / 'recovery.json')


def _repeat_suite_once(operation, directory, journal, logs, source_path, source_before):
    """Preserve the first attempt, then run the complete suite once more and journal it."""
    _save_journal(directory, journal)
    journal['first_attempt'] = preserve_attempt(logs, directory / 'attempt-1')
    _save_journal(directory, journal)
    # Old sampler receipts must not suppress sampling if a PID is reused.
    for path in logs.glob('ios-webview-stall-*'):
        if path.name in journal['first_attempt']:
            path.unlink()
    print('Confirmed owned Simulator Swift worker starvation; preserved first attempt at '
          + str(directory) + '. Repeating the complete native suite once on the warmed simulator.', flush=True)
    try:
        if read_bounded(source_path) != source_before:
            raise ValueError('Prepared source changed before native recovery.')
        result = operation()
    except BaseException as error:
        journal['status'] = 'failed'
        journal['second_error'] = str(error)
        _save_journal(directory, journal)
        raise
    journal['second_attempt'] = preserve_attempt(logs, directory / 'attempt-2')
    journal['status'] = 'passed'
    _save_journal(directory, journal)
    return result
