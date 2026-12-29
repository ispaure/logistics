"""Logistics simulator build/cache and strict per-device native validation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

# Resolve the consumer's shared library before the external manager adds its
# own checkout to sys.path. Native contract imports belong to this snapshot.
import commonUtils
from build_manager.apple_simulators import AppleSimulators
from build_manager.native_commands import command, interrupt


def bundle_digest(root):
    digest = hashlib.sha256()
    for path in sorted(root.rglob('*')):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(str(path.lstat().st_mode & 0o777).encode())
        if path.is_symlink():
            digest.update(b'link:' + os.readlink(path).encode())
        elif path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()




def build(root, result, *, workspace=None):
    from mobile_build.validation.native_suite.prebuilt_apps import verify_prebuilt_ios
    mobile = root / 'mobile_build'
    app = mobile / 'build/logisticsmobile/ios/xcode/build/Debug-iphonesimulator/Logistics Mobile.app'
    cache = mobile / 'build/manager-ios-cache.json'
    if workspace is not None:
        from logistics_build.ios_simulator_workspace import build_paths, compile_app
        project, derived, app = build_paths(root, workspace, result)
        cache = workspace / 'build/manager-ios-cache.json'
    source = json.loads((root / '.manager-source.json').read_text())['source']
    toolchain = dict(xcode=subprocess.check_output(['xcodebuild', '-version'], text=True).strip(),
                     sdk=subprocess.check_output(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-build-version'], text=True).strip(),
                     briefcase=subprocess.check_output([sys.executable, '-m', 'briefcase', '--version'], text=True).strip())
    key = dict(source=source, toolchain=toolchain)
    started = time.monotonic()
    reused = False
    if cache.exists():
        saved = json.loads(cache.read_text())
        if saved['key'] == key and app.is_dir() and saved['bundle_sha256'] == bundle_digest(app):
            reused = True
    if not reused and workspace is not None:
        compile_app(root, workspace, project, derived)
    elif not reused:
        from logistics_build.mobile_payload import stage_payload
        stage_payload(root, sys.executable, command)
        command([sys.executable, 'cloud_build.py', 'licenses', '--platform', 'ios'], mobile)
        command([sys.executable, '-m', 'briefcase', 'create', 'iOS', '--no-input'], mobile)
        command([sys.executable, 'cloud_build.py', 'ios'], mobile)
        command([sys.executable, '-m', 'briefcase', 'build', 'iOS', '--test', '--no-input'], mobile)
    if workspace is None:
        os.chdir(mobile)
        verify_prebuilt_ios(local=True)
    else:
        verify_prebuilt_ios(local=True, workspace=workspace, app=app)
    record = dict(key=key, bundle_sha256=bundle_digest(app), reused=reused,
                  seconds=time.monotonic()-started, status='passed', app=str(app))
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(record, indent=2)+'\n')
    result.parent.mkdir(parents=True, exist_ok=True)
    result.write_text(json.dumps(record, indent=2)+'\n')


def cleanup(lease):
    """Remove the owned device a lease file names; a shared one is already back with the Manager."""
    if not lease.exists():
        return
    from logistics_build.simulator_leases import remove_recorded
    remove_recorded(AppleSimulators(), json.loads(lease.read_text()))
    lease.unlink()


def test(root, result, kind, model, runtime, lease):
    from mobile_build.validation.native_suite.runner import SimulatorLaunchTimeout
    try:
        _test_once(root, result, kind, model, runtime, lease)
    except SimulatorLaunchTimeout:
        first = json.loads(result.read_text())
        if lease.exists() or not (first.get('shared_simulator_returned') or first.get('owned_simulator_removed')):
            raise
        evidence = Path(first['diagnostics']) / 'attempt-result.json'
        evidence.write_text(json.dumps(first, indent=2) + '\n')
        print('Local Simulator launch stalled. Retrying once on a fresh owned simulator.', flush=True)
        _test_once(root, result, kind, model, runtime, lease, previous_attempt=evidence)


def _test_once(root, result, kind, model, runtime, lease, *, previous_attempt=None):
    from mobile_build.validation.native_suite import runner as native_runner
    from mobile_build.validation.native_suite.evidence_retention import collect_leased_ios_evidence
    from mobile_build.validation.native_suite.ios_simulators import boot_timeout_details
    from logistics_build.simulator_leases import Simulator
    from uuid import uuid4
    # A failed prior teardown must never lose its UUID to a fresh lease.
    if lease.exists():
        cleanup(lease)
    client = AppleSimulators()
    name = 'Build Manager ' + kind + ' ' + uuid4().hex
    logs = result.parent / ('attempt-' + uuid4().hex)
    logs.mkdir(parents=True)
    print('Native iOS evidence: ' + str(logs), flush=True)
    result.unlink(missing_ok=True)
    lease.parent.mkdir(parents=True, exist_ok=True)
    record = dict(kind=kind, model=model, runtime=runtime, status='running', diagnostics=str(logs),
                  source=json.loads((root/'.manager-source.json').read_text())['source'])
    if previous_attempt is not None:
        record['previous_launch_attempt'] = str(previous_attempt)
    started = time.monotonic()
    # Under the Manager this borrows a shared simulator, which it boots and resets;
    # elsewhere it creates, boots and removes an owned one.
    simulator = Simulator(client, name, model, runtime, purpose='Logistics native ' + kind,
                          manager=False if previous_attempt is not None else None)
    try:
        boot = time.monotonic()
        device = simulator.acquire()
        name = simulator.name
        owner = simulator.record()
        lease.write_text(json.dumps(owner))
        record.update(device=device, shared_simulator=simulator.shared)
        try:
            simulator.boot()
        except subprocess.TimeoutExpired as error:
            try:
                record['boot_timeout'] = boot_timeout_details(error, boot,
                    dict(device=device, name=name, model=model, runtime=runtime), lease)
            except Exception:
                error.add_note('Owned boot timeout diagnostics could not be captured.')
            raise
        record['startup_seconds'] = time.monotonic()-boot
        mobile = root/'mobile_build'
        os.chdir(mobile)
        launch = time.monotonic()
        report = native_runner.run('ios', device, local=True, no_update=True,
                              require_duo=kind=='duo', require_independent_windows=kind=='ipad', logs=logs,
                              evidence_collector=lambda selected, started_ns, logs: collect_leased_ios_evidence(
                                  client, lease, owner, selected, started_ns, logs))
        record.update(status='passed', native_seconds=time.monotonic()-launch, report=report)
    except BaseException as error:
        record.update(status='cancelled' if isinstance(error, KeyboardInterrupt) else 'failed', error=str(error))
        raise
    finally:
        teardown = time.monotonic()
        try:
            simulator.release()
            lease.unlink(missing_ok=True)
            record['shared_simulator_returned' if simulator.shared else 'owned_simulator_removed'] = True
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            record.update(status='failed', cleanup_error=str(error))
        record.update(teardown_seconds=time.monotonic()-teardown, seconds=time.monotonic()-started)
        result.write_text(json.dumps(record, indent=2)+'\n')
        if record['status'] != 'passed' and sys.exc_info()[0] is None:
            raise RuntimeError('Simulator test or cleanup failed; inspect per-device result.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['build', 'test', 'cleanup'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--result', type=Path)
    parser.add_argument('--workspace', type=Path)
    parser.add_argument('--kind', choices=['iphone','duo','ipad'])
    parser.add_argument('--model')
    parser.add_argument('--runtime')
    parser.add_argument('--lease', type=Path)
    args = parser.parse_args()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, interrupt)
    if args.action == 'build':
        if args.workspace is None:
            build(args.root, args.result)
        else:
            build(args.root, args.result, workspace=args.workspace)
    elif args.action == 'test':
        test(args.root, args.result, args.kind, args.model, args.runtime, args.lease)
    else:
        cleanup(args.lease)


if __name__ == '__main__':
    main()
