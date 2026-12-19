"""Capture read-only evidence when the native app signals an iOS WebView or Android focus stall."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import os
import re
from pathlib import Path
import subprocess
import sys
from threading import Thread
import time

from commonUtils.runtime.diagnostics import Severity, log

APP_EXECUTABLE_SUFFIX = '/Logistics Mobile.app/Logistics Mobile'
SERVICE_CAPTURE_JOIN_S = 5
ANDROID_CAPTURE_BUDGET_S = 14
# Evidence file suffix and adb arguments, captured in this order within the budget.
ANDROID_FOCUS_EVIDENCE = (
    ('screen.png', ['exec-out', 'screencap', '-p']),
    ('windows.txt', ['shell', 'dumpsys', 'window', 'windows']),
    ('input-method.txt', ['shell', 'dumpsys', 'input_method']),
    ('last-anr.txt', ['shell', 'dumpsys', 'activity', 'lastanr']),
    ('logcat.txt', ['logcat', '-b', 'all', '-d', '-t', '400']))
SYSTEM_UI_ANR = b'Application Not Responding: com.android.systemui}'


def record_ios_stall(path, row):
    """Sample only the identified test app, while its render deadline runs."""
    pid = row.get('pid')
    if sys.platform != 'darwin' or type(pid) is not int or pid <= 1:
        return
    receipt = path.with_name('ios-webview-stall-' + str(pid) + '.json')
    record = dict(pid=pid, received_ns=time.time_ns(), sent_ns=row.get('sent_ns'))
    service_capture = None
    try:
        if receipt.exists():
            return
        _save_stall_receipt(receipt, record, 'received')
        unavailable = _identify_app_process(pid, record)
        if unavailable:
            _save_stall_receipt(receipt, record, unavailable)
            return
        if path.with_name('ios-native-ui-owned.json').is_file():
            service_capture = _start_service_capture(path, record['executable'], pid)
        sample = path.with_name('ios-webview-stall-' + str(pid) + '.sample.txt')
        if sample.exists():
            return
        # Collect stacks before costly symbol analysis. The failed native check
        # retains its app/view long enough for analysis, without extending the
        # render acceptance deadline or accepting a late result.
        _save_stall_receipt(receipt, record, _sample_app_stacks(pid, sample, record))
    except (OSError, subprocess.TimeoutExpired) as error:
        record['error'] = type(error).__name__ + ': ' + str(error)[:500]
        _save_stall_receipt(receipt, record, 'capture-error')  # Diagnostics never alter native acceptance.
    finally:
        if service_capture is not None:
            # Start both sides together; symbolication or an unavailable
            # service must not delay collecting the app's waiting stacks.
            service_capture.join(timeout=SERVICE_CAPTURE_JOIN_S)


def _save_stall_receipt(receipt, record, status):
    record['status'] = status
    try:
        receipt.write_text(json.dumps(record, indent=2) + '\n')
    except OSError:
        pass


def _identify_app_process(pid, record):
    """Return why pid cannot be sampled, or None when it runs the test app executable."""
    process = subprocess.run(['ps', '-ww', '-p', str(pid), '-o', 'comm='],
        capture_output=True, text=True, timeout=5, check=False)
    record.update(process_exit_code=process.returncode, executable=process.stdout.strip()[:4096])
    if process.returncode:
        return 'process-unavailable'
    if not process.stdout.strip().endswith(APP_EXECUTABLE_SUFFIX):
        return 'unexpected-executable'
    return None


def _start_service_capture(path, executable, pid):
    """Capture the owned simulator's Screen Time services in a background thread."""
    from mobile_build.validation.native_suite.screen_time_rpc_capture import capture_screen_time_services
    def capture_services():
        try:
            capture_screen_time_services(path, executable, pid)
        except Exception as error:
            log(Severity.WARNING, 'Simulator service diagnostics', type(error).__name__)
    worker = Thread(target=capture_services, daemon=True)
    worker.start()
    return worker


def _sample_app_stacks(pid, sample, record):
    """Sample pid's threads into sample and return the receipt status."""
    result = subprocess.run(['sample', str(pid), '3', '-file', str(sample)],
        capture_output=True, text=True, timeout=60, check=False)
    record.update(sample_exit_code=result.returncode, sample_stderr=result.stderr[-2000:])
    captured = sample.read_text(errors='replace') if sample.is_file() else ''
    has_stacks = 'Thread_' in captured or 'DispatchQueue_' in captured
    record['thread_stacks_present'] = has_stacks
    if result.returncode:
        return 'sample-failed'
    return 'sampled' if has_stacks else 'empty-sample'


def record_android_stall(path, row):
    """Read failure evidence only from the hosted job's single emulator."""
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return
    sdk = os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
    if not sdk:
        return
    adb = Path(sdk) / 'platform-tools/adb'
    receipt = path.with_name('android-focus-stall.json')
    if receipt.exists():
        return
    record = dict(reason=row, status='received')
    try:
        serial = _single_hosted_emulator(adb)
        if serial is None:
            record['status'] = 'no-single-hosted-emulator'
            return
        record.update(serial=serial, commands={})
        _capture_focus_evidence(adb, serial, path, record)
        record['status'] = ('captured' if len(record['commands']) == len(ANDROID_FOCUS_EVIDENCE)
                            and not any(record['commands'].values()) else 'partial')
    except (OSError, subprocess.SubprocessError) as error:
        record.update(status='capture-error', error=str(error)[:500])
    finally:
        receipt.write_text(json.dumps(record, indent=2) + '\n')


def hide_hosted_error_dialogs(path):
    """Keep a slow hosted emulator's "System UI isn't responding" dialog off the app.

    That dialog takes window focus from the app under test, so keyboard cases
    fail for a reason outside the app. Only the hosted job's single disposable
    emulator is changed, once, and the outcome is kept beside the log.
    """
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return
    receipt = path.with_name('android-error-dialogs.json')
    sdk = os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
    if receipt.exists() or not sdk:
        return
    record = dict(setting='hide_error_dialogs', status='received')
    try:
        adb = Path(sdk) / 'platform-tools/adb'
        serial = _single_hosted_emulator(adb)
        if serial is None:
            record['status'] = 'no-single-hosted-emulator'
            return
        result = subprocess.run([str(adb), '-s', serial, 'shell', 'settings', 'put', 'global',
                                 'hide_error_dialogs', '1'], capture_output=True, timeout=10, check=False)
        record.update(serial=serial, exit_code=result.returncode,
                      status='applied' if result.returncode == 0 else 'failed')
    except (OSError, subprocess.SubprocessError) as error:
        record.update(status='error', error=str(error)[:500])
    finally:
        receipt.write_text(json.dumps(record, indent=2) + '\n')


SYSTEM_ANR_WINDOW = 'Application Not Responding: com.android.systemui'
_WAIT_BUTTON = re.compile(r'<node [^>]*(?:resource-id="android:id/aerr_wait"|text="Wait")[^>]*'
                          r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"')


def dismiss_hosted_system_anr(path):
    """Answer "Wait" when a starved hosted emulator says System UI isn't responding.

    hide_error_dialogs does not cover System UI's own ANR prompt, and while it
    is up the app under test has no window focus, so keyboard cases fail for a
    reason outside the app. Only the hosted job's single disposable emulator is
    touched, and every dismissal is kept beside the log.
    """
    sdk = os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
    if os.environ.get('GITHUB_ACTIONS') != 'true' or not sdk:
        return False
    adb = Path(sdk) / 'platform-tools/adb'
    serial = _single_hosted_emulator(adb)
    if serial is None:
        return False
    def shell(*arguments, timeout=10):
        return subprocess.run([str(adb), '-s', serial, 'shell', *arguments],
                              capture_output=True, timeout=timeout, check=False).stdout.decode(errors='replace')
    if SYSTEM_ANR_WINDOW not in shell('dumpsys', 'window', 'windows'):
        return False
    record = dict(time=time.time(), serial=serial, status='seen')
    match = _WAIT_BUTTON.search(shell('uiautomator', 'dump', '/dev/tty', timeout=20))
    if match:
        x1, y1, x2, y2 = map(int, match.groups())
        shell('input', 'tap', str((x1 + x2) // 2), str((y1 + y2) // 2))
        record['status'] = 'tapped-wait'
    with path.with_name('android-system-anr.jsonl').open('a') as stream:
        stream.write(json.dumps(record) + '\n')
    log(Severity.WARNING, 'Hosted emulator', f'System UI ANR prompt {record["status"]}')
    return record['status'] == 'tapped-wait'


def _single_hosted_emulator(adb):
    """Return the only online device when it is a hosted emulator, else None."""
    devices = subprocess.run([str(adb), 'devices'], capture_output=True, timeout=5, check=True)
    online = [line.split()[0] for line in devices.stdout.decode().splitlines()[1:]
              if len(line.split()) == 2 and line.split()[1] == 'device']
    if len(online) != 1 or not online[0].startswith('emulator-') or not online[0][9:].isdigit():
        return None
    return online[0]


def _capture_focus_evidence(adb, serial, path, record):
    """Save each focus diagnostic beside the log and record its exit code."""
    deadline = time.monotonic() + ANDROID_CAPTURE_BUDGET_S
    for name, args in ANDROID_FOCUS_EVIDENCE:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        result = subprocess.run([str(adb), '-s', serial, *args],
            capture_output=True, timeout=min(5, remaining), check=False)
        path.with_name('android-focus-stall-' + name).write_bytes(result.stdout)
        record['commands'][name] = result.returncode
        if name == 'windows.txt' and SYSTEM_UI_ANR in result.stdout:
            record['external_blocker'] = 'com.android.systemui ANR dialog'
