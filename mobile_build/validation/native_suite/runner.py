"""Bounded native app launch and strict test-mode UI evidence verification."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Event, Thread
import time
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[3]
# Direct CI script execution does not inherit the application's source path.
# The pinned external manager imports commonUtils from its consumer checkout.
sys.path.insert(0, str(REPO / 'Python'))
sys.path.insert(0, str(REPO))
from commonUtils.runtime.diagnostics import Severity, log
from mobile_build.validation.native_suite.evidence_retention import (
    collect_owned_ios_evidence, finish_native_evidence)
from mobile_build.validation.native_suite.ios_failure_diagnostics import collect_ios_failure_diagnostics
from mobile_build.validation.native_suite.ios_simulators import (
    cleanup_owned_ios_device, find_available_ios_device, leased_ios_device, owned_ios_device)
from mobile_build.validation.native_suite.prebuilt_apps import verify_prebuilt_android, verify_prebuilt_ios
from mobile_build.validation.native_suite.progress_monitor import (
    PROCESS_MARKER, follow_native_log, record_android_emulator, record_host_memory)
from mobile_build.validation.native_suite.report_verification import (
    collect_android_report, contract, read_logged_report, read_simulator_report, validate_report_identity, verify_duo_rotation,
    verify_logged_report, verify_native_diagnostics, verify_report)

# Include cold startup, installation, all native cases and the visual audit.
# Software-rendered Android audits need the published 40-minute budget.
# iOS also exercises the added rotation matrix; allow 30 minutes per device.
ANDROID_RUN_TIMEOUT_S = 2400
IOS_RUN_TIMEOUT_S = 1800
LOCAL_IOS_LAUNCH_TIMEOUT_S = 120
IOS_LAUNCH_STARTED = 'Launching test suite... started'
IOS_LAUNCH_FINISHED = 'Launching test suite... done'
HOSTED_EMULATOR_FLAGS = ('--Xemulator=-no-window', '--Xemulator=-no-audio', '--Xemulator=-no-snapshot-load',
                         '--Xemulator=-gpu', '--Xemulator=software', '--shutdown-on-exit')
ACCEPTED_IOS_EXIT_CODES = (0, 200)  # Briefcase can lose its exit marker after a report.
SOURCE_MANIFEST = Path('payload/source.json')
DEVICE_COMMANDS = ('ios-device', 'ios-ipad', 'ios-duo')


class SimulatorLaunchTimeout(RuntimeError):
    """Briefcase is waiting for the local simulator's app launch RPC."""


def clear_run_reports(logs, target):
    """A new device must never inherit another device's success or crash report."""
    names = [target + '-native-ui' + suffix for suffix in (
        '.json', '-local.json', '-stdout.json', '-cached.json',
        '-error.txt', '-fault.log', '-timings.json')]
    if target == 'ios':
        names.extend(('ios-report-transport.json', 'ios-native-ui-process.json',
                      'ios-original-process-diagnostics.json', 'ios-original-process.sample.txt',
                      'ios-native-ui-rotation-failure.json', 'ios-native-ui-reader-edge-timers.json'))
    for name in names:
        (logs / name).unlink(missing_ok=True)


def run(target, device, *, local=False, require_independent_windows=False, require_duo=False, no_update=False,
        evidence_collector=None, logs=Path('logs')):
    """Run the native UI suite on device, always collecting its owned evidence afterwards."""
    logs = Path(logs)
    def run_suite_and_collect_evidence():
        started_ns = time.time_ns()
        primary = None
        try:
            return _run_once(target, device, local=local,
                require_independent_windows=require_independent_windows, require_duo=require_duo,
                no_update=no_update, logs=logs)
        except BaseException as error:
            primary = error
            raise
        finally:
            collector = evidence_collector or (collect_owned_ios_evidence if target == 'ios' else None)
            if collector is not None:
                finish_native_evidence(collector, device, started_ns, logs, primary)
    if target == 'ios' and no_update and not local and os.environ.get('GITHUB_ACTIONS') == 'true':
        from mobile_build.validation.native_suite.ios_startup_recovery import run_with_starvation_recovery
        return run_with_starvation_recovery(run_suite_and_collect_evidence, device,
                                            checks=_startup_recovery_checks(), logs=logs)
    return run_suite_and_collect_evidence()


def _startup_recovery_checks():
    """The verifications startup recovery repeats before it may admit a second attempt."""
    return SimpleNamespace(verify_prebuilt_ios=verify_prebuilt_ios,
                           verify_native_diagnostics=verify_native_diagnostics,
                           read_simulator_report=read_simulator_report, contract=contract)


def _run_once(target, device, *, logs, local=False, require_independent_windows=False, require_duo=False,
              no_update=False):
    """Run Briefcase's test mode once and return its verified report."""
    from logistics_build.suite_structure import inventory
    inventory(REPO)
    if no_update:
        _verify_cached_app(target, local=local)
    command = _briefcase_command(target, device, local=local, no_update=no_update)
    logs.mkdir(parents=True, exist_ok=True)
    clear_run_reports(logs, target)
    if target == 'android' and not local:
        record_android_emulator(logs)
    log_path = logs / (target + '-native-ui.log')
    started_ns = time.time_ns()
    if target == 'ios':
        _record_ios_run(logs, device, started_ns)
    exit_code = _run_briefcase(command, log_path, target, local=local, logs=logs)
    report = _accepted_report(target, device, log_path, exit_code, started_ns, local=local, logs=logs)
    if require_independent_windows and report.get('independent_windows_tested') is not True:
        raise ValueError('This run did not verify independent system windows.')
    if require_duo:
        verify_duo_rotation(report)
    verify_native_diagnostics(log_path)
    return report


def _verify_cached_app(target, *, local):
    """Refuse to reuse a cached test application that does not match this source."""
    if target == 'ios':
        verify_prebuilt_ios(local=local)
    elif target == 'android':
        verify_prebuilt_android(local=local)
    else:
        raise ValueError('Unsupported cached native test target.')


def _briefcase_command(target, device, *, local, no_update):
    command = [sys.executable, '-u', '-m', 'briefcase', 'run', 'android' if target == 'android' else 'iOS',
               '--test', '--no-input', '--device', device]
    if no_update:
        command.append('--no-update')
    if target == 'android' and not local:
        command.extend(HOSTED_EMULATOR_FLAGS)
    return command


def _record_ios_run(logs, device, started_ns):
    """Bind this run's device, start time and prepared source for later diagnostics."""
    source = json.loads(SOURCE_MANIFEST.read_text()) if SOURCE_MANIFEST.is_file() else {}
    (logs / 'ios-native-ui-device.json').write_text(json.dumps(dict(
        device=device, started_ns=started_ns, source=source)) + '\n')


def _run_briefcase(command, log_path, target, *, local, logs):
    """Run Briefcase into log_path while following its progress; return the exit code."""
    timeout = ANDROID_RUN_TIMEOUT_S if target == 'android' else IOS_RUN_TIMEOUT_S
    with log_path.open('w') as stream:
        stopped = Event()
        progress = Thread(target=follow_native_log, args=(log_path, stopped), daemon=True)
        progress.start()
        process = None
        try:
            process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
            if local and target == 'ios':
                return _wait_for_local_ios(process, log_path, timeout)
            return process.wait(timeout=timeout)
        except BaseException as error:
            if process is None:
                raise
            timed_out = isinstance(error, subprocess.TimeoutExpired)
            _stop_process_group(process, grace=10 if timed_out or isinstance(error, SimulatorLaunchTimeout) else 1)
            if timed_out:
                raise RuntimeError(f'Native app UI run exceeded {timeout // 60} minutes; see retained logs.') from None
            raise
        finally:
            stopped.set()
            progress.join(timeout=65 if target == 'ios' else 2)
            record_host_memory(log_path)
            if target == 'android' and not local:
                record_android_emulator(logs)


def _wait_for_local_ios(process, log_path, timeout):
    """Give the simulator launch its own deadline inside the full native-suite budget."""
    deadline = time.monotonic() + timeout
    launch_deadline = None
    with log_path.open(errors='replace') as stream:
        while (code := process.poll()) is None:
            for line in stream:
                message = line.strip()
                if message == IOS_LAUNCH_STARTED and launch_deadline is None:
                    launch_deadline = time.monotonic() + LOCAL_IOS_LAUNCH_TIMEOUT_S
                elif message == IOS_LAUNCH_FINISHED or PROCESS_MARKER in message:
                    return process.wait(timeout=max(0, deadline - time.monotonic()))
                elif message == 'Launching test suite... errored':
                    launch_deadline = None
            now = time.monotonic()
            if launch_deadline is not None and now >= launch_deadline and process.poll() is None:
                raise SimulatorLaunchTimeout(
                    f'Local Simulator app launch exceeded {LOCAL_IOS_LAUNCH_TIMEOUT_S} seconds before starting the suite.')
            if now >= deadline:
                return process.wait(timeout=0)
            try:
                wait_until = min(deadline, launch_deadline or deadline)
                return process.wait(timeout=max(0, min(1, wait_until - now)))
            except subprocess.TimeoutExpired:
                continue
    return code


def _stop_process_group(process, *, grace):
    """Terminate Briefcase's whole session, then kill whatever outlives the grace period."""
    # macOS answers EPERM, not ESRCH, for a group whose members have all
    # exited but are not yet reaped; that must not hide the run's own error.
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        process.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    process.wait()


def _accepted_report(target, device, log_path, exit_code, started_ns, *, local, logs):
    """Return the run's verified report, raising with the native failure when it failed."""
    output = logs / (target + ('-native-ui-local.json' if local else '-native-ui.json'))
    manifest = SOURCE_MANIFEST if local else None
    report = None
    if target == 'android':
        report = collect_android_report(log_path, exit_code, output, local_manifest=manifest)
    if target == 'ios':
        report = _accepted_ios_report(device, log_path, exit_code, started_ns, output, logs=logs, manifest=manifest)
    if report is None:
        if exit_code:
            log(Severity.ERROR, 'Native app output', log_path.read_text(errors='replace')[-10000:])
            sys.stdout.flush()
            raise RuntimeError(f'Native app UI run failed ({exit_code}); see retained logs.')
        report = verify_logged_report(log_path, target, output, local_manifest=manifest)
    return report


def _accepted_ios_report(device, log_path, exit_code, started_ns, output, *, logs, manifest):
    """Verify the iOS report from stdout or, after an accepted exit, the fresh app cache.

    Failed reports are retained too: the actual assertion belongs in the CLI
    failure, not just a generic process exit. Accepted exits still require
    complete case/source verification.
    """
    try:
        incoming = read_logged_report(log_path)
    except ValueError:
        incoming = None
    if incoming is not None:
        (logs / 'ios-native-ui-stdout.json').write_text(json.dumps(incoming, indent=2) + '\n')
        transport = 'stdout'
    elif exit_code in ACCEPTED_IOS_EXIT_CODES:
        # The cache is atomic and fresh for this device/run; it still has
        # to satisfy the same complete case, backend and source contract.
        incoming = read_simulator_report(device, started_ns, diagnostics=logs)
        transport = 'simulator-file'
    if incoming is None:
        return None
    if exit_code not in ACCEPTED_IOS_EXIT_CODES:
        detail = incoming.get('error') or 'process failed after reporting'
        raise RuntimeError(f'Native app UI run failed ({exit_code}): {detail}')
    if incoming.get('success') is False and incoming.get('error'):
        validate_report_identity(incoming, 'ios', local_manifest=manifest, partial=True)
        raise RuntimeError(f"Native app UI run failed ({exit_code}): {incoming['error']}")
    if incoming.get('error'):
        log(Severity.ERROR, 'Native iOS report', str(incoming['error']))
        sys.stdout.flush()
    report = verify_report(incoming, 'ios', output, local_manifest=manifest)
    (logs / 'ios-report-transport.json').write_text(json.dumps(dict(
        transport=transport, device=device, briefcase_exit_code=exit_code)) + '\n')
    return report


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('run', *DEVICE_COMMANDS, 'ios-diagnostics', 'ios-cleanup'))
    parser.add_argument('--owned', action='store_true', help='Create a fresh leased simulator in the selected SDK major series')
    parser.add_argument('target', choices=('android', 'ios'), nargs='?')
    parser.add_argument('--device', help='Simulator or device UDID; without it, iOS borrows a shared simulator '
                        'from the Build Manager (BUILD_MANAGER_CLI)')
    parser.add_argument('--family', choices=('iphone', 'ipad', 'duo'), default='iphone',
                        help='Which simulator to borrow for run ios without --device')
    parser.add_argument('--local', action='store_true', help='Verify this exact local payload; not release evidence')
    parser.add_argument('--require-independent-windows', action='store_true')
    parser.add_argument('--require-duo', action='store_true')
    parser.add_argument('--no-update', action='store_true', help='Reuse an already built test application')
    parser.add_argument('--logs', type=Path, default=Path('logs'), help='Native test evidence and simulator lease directory')
    return parser


def main():
    """Select or clean up an iOS simulator, collect iOS diagnostics, or run the native suite."""
    parser = _parser()
    args = parser.parse_args()
    lease = args.logs / 'ios-native-ui-owned.json'
    if args.command in DEVICE_COMMANDS:
        options = dict(ipad=args.command == 'ios-ipad', duo=args.command == 'ios-duo')
        print(owned_ios_device(lease, recover_boot=os.environ.get('GITHUB_ACTIONS') == 'true', **options)
              if args.owned else find_available_ios_device(**options))
    elif args.command == 'ios-cleanup':
        cleanup_owned_ios_device(lease)
    elif args.command == 'ios-diagnostics':
        collect_ios_failure_diagnostics(args.logs)
    else:
        lends = args.target == 'ios' and not args.device and bool(os.environ.get('BUILD_MANAGER_CLI'))
        if not args.target or not args.device and not lends:
            parser.error('run requires a target and --device (iOS borrows one when BUILD_MANAGER_CLI is set)')
        options = dict(local=args.local, require_independent_windows=args.require_independent_windows,
                       require_duo=args.require_duo, no_update=args.no_update, logs=args.logs)
        if args.device:
            run(args.target, args.device, **options)
        else:
            with leased_ios_device(ipad=args.family == 'ipad', duo=args.family == 'duo') as device:
                run('ios', device, **options)


if __name__ == '__main__':
    main()
