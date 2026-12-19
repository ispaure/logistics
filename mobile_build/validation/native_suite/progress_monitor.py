"""Follow a native run's log, host memory and emulator diagnostics while it runs."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import os
from pathlib import Path
import subprocess
import sys
import time

from commonUtils.runtime.diagnostics import Severity, log
from mobile_build.validation.native_suite.stall_capture import (dismiss_hosted_system_anr, hide_hosted_error_dialogs,
                                                              record_android_stall, record_ios_stall)

HOST_MEMORY_INTERVAL_S = 30
SYSTEM_ANR_INTERVAL_S = 3
PROCESS_MARKER = 'LOGISTICS_NATIVE_PROCESS='
CASE_MARKER = 'LOGISTICS_NATIVE_CASE='
DETAIL_MARKER = 'LOGISTICS_NATIVE_DETAIL='
WEBVIEW_STALL_MARKER = 'LOGISTICS_NATIVE_WEBVIEW_STALL='
ANDROID_STALL_MARKER = 'LOGISTICS_NATIVE_ANDROID_STALL='
TIMING_MARKER = 'LOGISTICS_NATIVE_TIMING='
LOGGED_SECTIONS = {'navigation', 'documents', 'readers', 'scenes', 'chat', 'connections', 'localcrypt',
                   'ui-review', 'rotation-panel'}


def linux_host_memory(proc=Path('/proc')):
    """Read public memory counters and process names, never command lines/env."""
    values = {line.split(':', 1)[0]: int(line.split()[1])
              for line in (proc / 'meminfo').read_text().splitlines()
              if line.startswith(('MemTotal:', 'MemAvailable:', 'SwapFree:'))}
    counters = dict(line.split() for line in (proc / 'vmstat').read_text().splitlines())
    processes = []
    for entry in proc.iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            status = dict(line.split(':', 1) for line in (entry / 'status').read_text().splitlines() if ':' in line)
            rss = int(status.get('VmRSS', '0').split()[0])
            processes.append(dict(pid=int(entry.name), name=status.get('Name', '').strip(), rss_kib=rss))
        except (OSError, ValueError, IndexError):
            continue  # Processes may exit between directory and status reads.
    return dict(memory_mib={key: value // 1024 for key, value in values.items()},
                oom_kill=int(counters.get('oom_kill', 0)),
                processes=sorted(processes, key=lambda row: row['rss_kib'], reverse=True)[:8])


def record_host_memory(path):
    """Append a hosted Linux runner's memory sample beside the native log."""
    if not (sys.platform.startswith('linux') and os.environ.get('GITHUB_ACTIONS') == 'true'):
        return
    try:
        row = dict(time=time.time(), **linux_host_memory())
        log(Severity.INFO, 'Native host memory', json.dumps(row))
        sys.stdout.flush()
        with path.with_name('native-host-memory.jsonl').open('a') as stream:
            stream.write(json.dumps(row) + '\n')
    except (OSError, ValueError, IndexError):
        pass  # Diagnostics must never change native test acceptance.


def record_android_emulator(logs):
    """Retain the configured SDK revision alongside hosted renderer diagnostics."""
    sdk = os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
    if not sdk:
        return
    try:
        properties = Path(sdk) / 'emulator/source.properties'
        values = {key.strip(): value.strip() for key, value in
                  (line.split('=', 1) for line in properties.read_text().splitlines() if '=' in line)}
        revision = values.get('Pkg.Revision', '').strip()
        if not revision:
            raise ValueError('Emulator revision is missing')
        row = dict(revision=revision, renderer='software')
        (logs / 'android-emulator.json').write_text(json.dumps(row) + '\n')
        log(Severity.INFO, 'Android emulator', json.dumps(row))
        sys.stdout.flush()
    except (OSError, ValueError) as error:
        log(Severity.WARNING, 'Android emulator diagnostics', str(error))


def follow_native_log(path, stopped):
    """Tail checkpoints and preserve an explicitly signalled iOS stall."""
    last_memory = last_anr_check = 0
    android = path.name.startswith('android-')
    with path.open(errors='replace') as stream:
        while True:
            if time.monotonic() - last_memory >= HOST_MEMORY_INTERVAL_S:
                last_memory = time.monotonic()
                record_host_memory(path)
            if android and time.monotonic() - last_anr_check >= SYSTEM_ANR_INTERVAL_S:
                last_anr_check = time.monotonic()
                try:
                    dismiss_hosted_system_anr(path)
                except (OSError, subprocess.SubprocessError):
                    pass  # Diagnostic observers must not stop checkpoint/RPC progress.
            line = stream.readline()
            if not line:
                if stopped.wait(.1):
                    return
                continue
            handle_native_log_line(path, line)
            sys.stdout.flush()


def _marker_value(line, marker):
    return line.split(marker, 1)[1]


def handle_native_log_line(path, line):
    """Log one checkpoint, detail or section timing, or capture a signalled process/stall."""
    ios_log = path.name.startswith('ios-')
    if ios_log and PROCESS_MARKER in line:
        try:
            from mobile_build.validation.native_suite.ios_failure_diagnostics import record_original_process
            record_original_process(path.parent, json.loads(_marker_value(line, PROCESS_MARKER)))
        except Exception:
            pass  # Diagnostic observers must not stop checkpoint/RPC progress.
    elif CASE_MARKER in line:
        log(Severity.INFO, 'Native checkpoint', _marker_value(line, CASE_MARKER).strip())
        if path.name.startswith('android-'):
            # The first checkpoint proves the emulator is up; later calls return at once.
            try:
                hide_hosted_error_dialogs(path)
            except OSError:
                pass  # Diagnostic observers must not stop checkpoint/RPC progress.
    elif DETAIL_MARKER in line:
        log(Severity.INFO, 'Native detail', _marker_value(line, DETAIL_MARKER).strip())
    elif ios_log and WEBVIEW_STALL_MARKER in line:
        try:
            record_ios_stall(path, json.loads(_marker_value(line, WEBVIEW_STALL_MARKER)))
        except (ValueError, AttributeError):
            pass
    elif path.name.startswith('android-') and ANDROID_STALL_MARKER in line:
        try:
            record_android_stall(path, json.loads(_marker_value(line, ANDROID_STALL_MARKER)))
        except (ValueError, AttributeError, OSError):
            pass
    elif TIMING_MARKER in line:
        _log_section_timing(_marker_value(line, TIMING_MARKER))


def _log_section_timing(payload):
    """Log a top-level section's elapsed time; other timing rows stay in the report."""
    try:
        row = json.loads(payload)
    except ValueError:
        return
    if row.get('name') in LOGGED_SECTIONS:
        log(Severity.INFO, 'Native section',
            row['name'] + ' ' + json.dumps(row.get('details', {})) + ' ' + str(round(row['elapsed_s'], 2)) + 's')
