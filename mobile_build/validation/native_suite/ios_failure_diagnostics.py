"""Read-only evidence from the original hosted Native Gate iOS test process.

This collector requires its Native Gate lease and Python startup marker. A crash
before that marker has no verified original PID here: retain explicit unavailable
metadata and host evidence, without claiming PID-bound IPS coverage. The local
manager backend owns a different lease/collector and is outside this module.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from mobile_build.validation.native_suite.report_verification import read_simulator_report

BUNDLE = 'io.github.ispaure.logisticsmobile'
SOURCE_KEYS = ('logistics_commit', 'commonUtils_commit', 'source_sha256')
SYSTEM_LOG_PREDICATE = 'process == "Logistics Mobile" OR eventMessage CONTAINS "io.github.ispaure.logisticsmobile"'
# Retained host evidence file and the read-only command that writes it.
HOST_STATE_COMMANDS = (
    ('host-memory.txt', ['sysctl', 'hw.memsize', 'hw.ncpu']),
    ('host-vm.txt', ['vm_stat']))
HOST_PROCESS_NAMES = ('WebKit', 'Simulator', 'Logistics Mobile')
CRASH_REPORT_LIMIT = 10 * 1024 * 1024


def _save_json(path, value):
    """Replace path atomically with value as indented JSON."""
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def process_identity(pid):
    """Return the start time and executable of pid, or None when it is not running."""
    result = subprocess.run(['ps', '-ww', '-p', str(pid), '-o', 'lstart=', '-o', 'comm='],
                            capture_output=True, text=True, timeout=5, check=False)
    if result.returncode:
        return None
    match = re.fullmatch(r'(.{24})\s+(.+)', result.stdout.strip())
    if match is None:
        return None
    started = time.mktime(datetime.strptime(match[1], '%a %b %d %H:%M:%S %Y').timetuple())
    return dict(started_ns=int(started * 1e9), executable=match[2])


def read_owned_run(logs):
    """Return the run receipt when it belongs to a live, owned native-gate simulator."""
    record = json.loads((logs / 'ios-native-ui-device.json').read_text())
    owner = json.loads((logs / 'ios-native-ui-owned.json').read_text())
    if not isinstance(record, dict) or not isinstance(owner, dict):
        raise ValueError('Invalid original native run ownership record.')
    if (not isinstance(owner.get('name'), str)
            or not owner['name'].startswith('Logistics Native Gate ')
            or owner.get('removed') or owner.get('device') != record.get('device')
            or type(record.get('started_ns')) is not int):
        raise ValueError('Original owned native test run is unavailable.')
    return record


def record_original_process(logs, marker):
    """Bind the original startup marker before any failure-time collection."""
    logs = Path(logs)
    path = logs / 'ios-native-ui-process.json'
    if path.exists():
        return  # A later startup/relaunch must never replace the original identity.
    evidence = dict(status='identity-unverified', marker=marker)
    try:
        record = read_owned_run(logs)
        pid, started = _verified_marker(record, marker)
        evidence.update(device=record['device'], run_started_ns=record['started_ns'], pid=pid)
        result = subprocess.run(['xcrun', 'simctl', 'get_app_container', record['device'], BUNDLE, 'app'],
                                capture_output=True, text=True, timeout=10, check=False)
        if result.returncode or not result.stdout.strip():
            raise ValueError('Original installed application is unavailable.')
        executable = str(Path(result.stdout.strip()) / 'Logistics Mobile')
        current = process_identity(pid)
        if current is None:
            evidence['status'] = 'original-process-unavailable'
        elif (current['executable'] != executable or current['started_ns'] < record['started_ns'] - 2_000_000_000
              or current['started_ns'] > started + 2_000_000_000):
            raise ValueError('Original process executable/start identity does not match.')
        else:
            evidence.update(status='original-process-verified', identity=current)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        evidence['error'] = type(error).__name__
    _save_json(path, evidence)


def _verified_marker(record, marker):
    """Return the marker's (pid, started_ns) once it matches this run and source."""
    if not isinstance(marker, dict):
        raise ValueError('Invalid original process marker.')
    expected = record.get('source') or {}
    if not isinstance(expected, dict) or not isinstance(marker.get('source'), dict):
        raise ValueError('Invalid original process source identity.')
    pid, started = marker.get('pid'), marker.get('started_ns')
    if (type(pid) is not int or pid <= 1 or type(started) is not int
            or started < record['started_ns'] or any(not expected.get(key)
                or marker.get('source', {}).get(key) != expected[key] for key in SOURCE_KEYS)):
        raise ValueError('Original startup marker does not match this run/source.')
    return pid, started


def sample_original_process(logs):
    """Never launch an app; unavailable/reused/unverified PIDs cannot be sampled."""
    logs = Path(logs)
    result = dict(status='identity-unverified', sampled=False)
    try:
        original = _verified_original_process(logs, read_owned_run(logs))
        pid = original['pid']
        if type(pid) is not int or pid <= 1:
            raise ValueError('Invalid original process PID.')
        current = process_identity(pid)
        result['pid'] = pid
        if current is None:
            result['status'] = 'original-process-dead'
        elif current != original['identity']:
            result['status'] = 'original-process-identity-changed'
        else:
            target = logs / 'ios-original-process.sample.txt'
            if target.exists():
                result['status'] = 'already-sampled'
            else:
                capture = subprocess.run(['sample', str(pid), '3', '-file', str(target)],
                    capture_output=True, text=True, timeout=60, check=False)
                result.update(status='sampled' if capture.returncode == 0 else 'sample-failed',
                              sampled=capture.returncode == 0, exit_code=capture.returncode)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        result['error'] = type(error).__name__
    _save_json(logs / 'ios-original-process-diagnostics.json', result)
    return result


def _verified_original_process(logs, record):
    """Return the bound original-process record once it was verified for this run."""
    original = json.loads((logs / 'ios-native-ui-process.json').read_text())
    if (not isinstance(original, dict) or not isinstance(original.get('marker'), dict)
            or not isinstance(original['marker'].get('source'), dict)
            or not isinstance(record.get('source'), dict)):
        raise ValueError('Invalid original process record.')
    expected = record.get('source', {})
    if (original.get('status') != 'original-process-verified'
            or original.get('device') != record['device']
            or original.get('run_started_ns') != record['started_ns']
            or any(not expected.get(key) or original.get('marker', {}).get('source', {}).get(key) != expected.get(key)
                   for key in SOURCE_KEYS)):
        raise ValueError('Original process identity was not verified for this run.')
    return original


def collect_ios_failure_diagnostics(logs=Path('logs')):
    """Capture original owned process/crash evidence without replaying the app."""
    logs = Path(logs).resolve()
    logs.mkdir(parents=True, exist_ok=True)
    recorded = _read_run_receipt(logs)
    device = recorded.get('device')
    try:
        read_owned_run(logs)
        owned = True
    except (OSError, ValueError, KeyError, TypeError):
        owned = False
    if owned and device:
        _capture_owned_simulator_logs(logs, device, recorded)
    sample_original_process(logs)
    _capture_host_state(logs)
    _copy_original_crash_reports(logs, recorded)


def _read_run_receipt(logs):
    """Return the run's device receipt, or {} when it is missing or unreadable."""
    receipt = logs / 'ios-native-ui-device.json'
    try:
        recorded = json.loads(receipt.read_text()) if receipt.is_file() else {}
        if not isinstance(recorded, dict):
            recorded = {}
    except (OSError, ValueError):
        recorded = {}
    return recorded


def _capture_owned_simulator_logs(logs, device, recorded):
    """Retain the owned simulator's fresh cache files and recent app system log."""
    if recorded.get('started_ns'):
        try:
            read_simulator_report(device, recorded['started_ns'], diagnostics=logs)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            (logs / 'ios-cache-capture.json').write_text(json.dumps(dict(
                status='unavailable', error=type(error).__name__)) + '\n')
    command = ['xcrun', 'simctl', 'spawn', device, 'log', 'show', '--last', '10m',
               '--style', 'compact', '--predicate', SYSTEM_LOG_PREDICATE]
    with (logs / 'ios-system.log').open('w') as output:
        try:
            subprocess.run(command, stdout=output, stderr=subprocess.STDOUT, timeout=60, check=False)
        except subprocess.TimeoutExpired:
            output.write('\nSimulator log collection timed out.\n')


def _capture_host_state(logs):
    """Retain host memory, VM statistics and WebKit/Simulator/app process rows."""
    for name, command in HOST_STATE_COMMANDS:
        with (logs / name).open('w') as stream:
            try:
                subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, timeout=15, check=False)
            except (OSError, subprocess.TimeoutExpired) as error:
                stream.write(f'\nHost diagnostic unavailable: {error}\n')
    target = logs / 'host-webkit-processes.txt'
    try:
        processes = subprocess.run(['ps', '-axo', 'pid,ppid,state,%cpu,rss,comm'],
                                   capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        target.write_text(f'Host process list unavailable: {error}\n')
    else:
        target.write_text('\n'.join(line for line in processes.stdout.splitlines()
                                    if any(name in line for name in HOST_PROCESS_NAMES)))


def _copy_original_crash_reports(logs, recorded):
    """Copy fresh Logistics crash reports whose PID is the original test process."""
    for source in (Path.home() / 'Library/Logs/DiagnosticReports').glob('*.ips'):
        if (source.stat().st_size <= CRASH_REPORT_LIMIT
                and source.stat().st_mtime_ns >= recorded.get('started_ns', time.time_ns())):
            header = source.read_text(errors='replace')[:8192]
            identity_path = logs / 'ios-native-ui-process.json'
            identity = json.loads(identity_path.read_text()) if identity_path.exists() else {}
            try:
                crash = json.loads('\n'.join(source.read_text().splitlines()[1:]))
            except ValueError:
                continue
            if ('logistics' in header.lower() and identity.get('pid')
                    and crash.get('pid', crash.get('procPid')) == identity['pid']):
                shutil.copyfile(source, logs / source.name)
