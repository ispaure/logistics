"""Logistics portable Windows prerequisite policy; guest transport stays generic."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import signal
import subprocess
from threading import Event
import time
from uuid import uuid4

from build_manager import Phase, Plan
from build_manager.parallels import Parallels
from build_manager.windows_guest import WindowsGuest
from build_manager.guest_tools import WINDOWS_PREPARE
from build_manager.profiles import save_json
from logistics_build.build_snapshots import source_members
from logistics_build.guest_results import vm_attempt, waiting_progress
from logistics_build.windows_tool_retention import TOOL_PATHS, WindowsToolRetention


PREPARE = WINDOWS_PREPARE
SESSION_UNAVAILABLE = 'Unable to open new session in this virtual machine'


def wait_for_guest_session(client, vm, cancelled, *, timeout=120):
    """Probe a cold-booted guest before any preparation writes can start."""
    deadline = time.monotonic() + timeout
    while not cancelled.is_set() and (remaining := deadline - time.monotonic()) > 0:
        try:
            client.powershell(vm, "Write-Output 'Ready'", timeout=max(1, min(15, remaining)))
            return
        except RuntimeError as error:
            remaining = deadline - time.monotonic()
            if '(255)' not in str(error) or SESSION_UNAVAILABLE not in str(error):
                raise
        cancelled.wait(max(0, min(3, remaining)))
    if cancelled.is_set():
        raise RuntimeError('Windows guest readiness was cancelled.')
    raise TimeoutError('Windows did not open a guest session before the readiness deadline.')


def prepare(vm, output, *, architecture='x86_64', version=''):
    from build_manager.guest_workload import prepare_windows
    catalog = json.loads(Path(__file__).with_name('build_manager_tools.json').read_text())['windows_arm64']
    from logistics_build.environment_matrix import load, windows_python
    version = windows_python(load(), architecture, version)
    uv_arch = 'aarch64' if architecture == 'arm64' else 'x86_64'
    runtime = dict(catalog['runtime'], python=f'cpython-{version}-windows-{uv_arch}',
                   python_architecture=uv_arch)
    prepared = prepare_windows(Parallels(), vm, output, catalog, **runtime)
    prepared['python_architecture'] = architecture
    save_json(output, prepared)
    return prepared


def source_zip(snapshot):
    from build_manager.guest_workload import source_zip as encode
    return encode(snapshot, source_members(snapshot))


def run(args):
    from copy import copy
    from logistics_build.guest_attempts import result_attempt
    with result_attempt(args.results, args.source_identity, 'Parallels Windows') as directory:
        attempt = copy(args)
        attempt.results = directory
        return _run_attempt(attempt)


def _run_attempt(args):
    client = Parallels()
    cancelled = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: cancelled.set())
    with ExitStack() as leases, vm_attempt(args, client, cancelled, backend='Parallels Windows',
                                          workspace_key='test_workspace') as (result, lifecycle):
        if result['status'] == 'running':
            retention = leases.enter_context(WindowsToolRetention(client, result['vm']).lease())
            _run_guest(args, client, cancelled, result, lifecycle, retention)
    return int(result['status'] != 'passed')


def _run_guest(args, client, cancelled, result, lifecycle, retention):
    from logistics_build.environment_matrix import load, windows_python
    architecture = getattr(args, 'python_architecture', 'x86_64')
    version = windows_python(load(args.snapshot), architecture, getattr(args, 'python_version', ''))
    reuse_prepared = args.prepared is not None and args.prepared.is_file()
    if reuse_prepared:
        prepared = json.loads(args.prepared.read_text())
        if prepared.get('vm') != result['vm'] or prepared.get('status') != 'prepared':
            raise ValueError('Prepared tools belong to another guest or are incomplete.')
        runtime = prepared.get('runtime', {})
        # Older Logistics receipts provisioned x86_64 only. Their machine
        # field can report the ARM64 guest even for an x86_64 interpreter.
        if (prepared.get('python_architecture', 'x86_64') != architecture
                or runtime.get('version', '').split(maxsplit=1)[:1] != [version]):
            reuse_prepared = False
    if result['original_state'] == 'stopped':
        wait_for_guest_session(client, result['vm'], cancelled)
    retention.prune(preserve=prepared['token'] if reuse_prepared else None)
    disposable_receipt = None
    if not reuse_prepared:
        with retention.preparation(args.results / 'prepared.json') as disposable_receipt:
            prepared = prepare(args.vm, disposable_receipt, architecture=architecture, version=version)
    operation = uuid4().hex
    guest = WindowsGuest(client, prepared['vm'], prepared['workspace'], prepared['token'], operation)
    source = 'source-' + operation
    reports = 'reports-' + operation
    root = PureWindowsPath(prepared['workspace'])
    target = str(root / source)
    report_dir = str(root / reports)
    python = prepared['python']
    environment = dict(PYTHONPATH=target + ';' + str(root / source / 'Python'), PYTHONUNBUFFERED='1',
                       PYTHONUTF8='1', QT_QPA_PLATFORM='offscreen',
                       UV_PYTHON_INSTALL_DIR=str(root / 'python'), UV_CACHE_DIR=str(root / 'cache'),
                       UV_PYTHON_ARCH='aarch64' if architecture == 'arm64' else 'x86_64',
                       LOGISTICS_WINDOWS_VM_PYTHON=version, BROWSER_TEST_ARTIFACTS=str(root / reports / 'browser-diagnostics'))
    webengine = args.source_identity.get('windows_python', {}).get('webengine')
    if architecture == 'arm64' and webengine:
        environment['LOGISTICS_WINDOWS_ARM64_WEBENGINE'] = json.dumps(webengine)
    if getattr(args, 'manager_working_tree', None):
        environment['LOGISTICS_MANAGER_LOCAL_TEST_SOURCE'] = args.manager_working_tree
    if os.environ.get('LOGISTICS_REUSE_TEST_RESULTS') == 'off':
        environment['LOGISTICS_REUSE_TEST_RESULTS'] = 'off'
    result.update(started_at=datetime.now(timezone.utc).isoformat(), guest_architecture=prepared['guestArchitecture'],
                  runtime=prepared['runtime'], workspace=prepared['workspace'], workspace_token=prepared['token'],
                  operation=operation, public_tool_cache_retained=True, stage='guest-workspace')
    save_json(args.results / 'result.json', result)
    manager = 'manager-' + operation
    try:
        payload = source_zip(args.snapshot)
        result['transfer_sha256'] = hashlib.sha256(payload).hexdigest()
        transfer = time.monotonic()
        guest.stage(source, payload)
        result['transfer_seconds'] = time.monotonic() - transfer
        # Git's filemode setting is platform-specific in an owned copied clone.
        configure = r'''
foreach ($directory in @($p.source,(Join-Path $p.source 'Python\commonUtils'))) {
 & $p.git -C $directory config --local core.filemode false
 if ($LASTEXITCODE -ne 0) { throw 'Cannot configure owned Git workspace' }
 & $p.git -C $directory config --local core.autocrlf false
 & $p.git -C $directory config --local core.longpaths true
}
$version=& $p.python -c 'import json,platform,sysconfig,struct,sys;print(json.dumps(dict(guest=platform.machine(),python_platform=sysconfig.get_platform(),pointer_bits=8*struct.calcsize(chr(80)),version=sys.version)))'
@{runtime=($version|ConvertFrom-Json);git=[string](& $p.git --version);path=$env:PATH}|ConvertTo-Json -Compress
'''
        info = json.loads(guest.call_idempotent(configure,
            values=dict(source=target, git=prepared['git'], python=python), timeout=60))
        runtime = info['runtime']
        expected_platform = 'win-arm64' if architecture == 'arm64' else 'win-amd64'
        if runtime.get('python_platform') != expected_platform or runtime.get('version', '').split(maxsplit=1)[:1] != [version]:
            raise ValueError(f'Windows VM did not provision the reviewed Python {version} ({architecture}).')
        result.update(runtime=runtime, git=info['git'])
        environment['PATH'] = str(PureWindowsPath(prepared['git']).parent) + ';' + str(root / 'environment/Scripts') + ';' + info['path']
        manager = 'manager-' + operation
        manager_path = str(root / manager)
        if args.manager_checkout:
            from logistics_build.guest_manager import archive
            guest.stage(manager, archive(args.manager_checkout, args.snapshot, 'zip', working_tree=getattr(args, 'manager_working_tree', None)))
            guest.call_idempotent("foreach($folder in @($p.root,($p.root+'\\Python\\commonUtils'))){& $p.git -C $folder config core.fileMode false;if($LASTEXITCODE -ne 0){throw 'Manager Git setup failed'}}", values=dict(root=manager_path,git=prepared['git']))
            setup_command = ['-m','logistics_build.guest_manager','--checkout',manager_path,'--project',target]
        else:
            setup_command = ['logistics_build/install_build_manager.py','--from-pin',manager_path]
        environment['LOGISTICS_MANAGER_CHECKOUT'] = manager_path
        setup = guest.run(python, setup_command, source, reports, environment, cancelled, timeout=600,
                          progress=waiting_progress('Windows', 'manager setup'))
        if setup:
            raise RuntimeError('Guest external-manager setup failed; verify the exact pinned source is available.')
        install = (python, 'Python/tests/run_platform_checks.py', '--install', '--results-dir', report_dir)
        if args.pattern:
            from logistics_build.guest_manager import focused_command
            command = focused_command(python, args.pattern, manager_path)
            phases = (Phase('environment', (*install, '--prepare-only'), target, timeout=600, environment=environment, kind='setup'),
                      Phase('focused', command, target,
                            timeout=1200, environment=dict(environment, LOGISTICS_REQUIRE_LOCALCRYPT_TESTS='1'), dependencies=('environment',)))
        else:
            phases = (Phase('platform', install, target, timeout=5400, environment=environment),
                      Phase('release-tooling', (python, '-m', 'unittest', 'discover', '-s', '.github/scripts', '-v'),
                            target, timeout=300, environment=environment))
        if getattr(args, 'native_notebooks', False):
            from logistics_build.notebook_validation import command
            native_command, native_timeout = command(args, python, root / reports / 'notebook-native', windows=True)
            phases += (Phase('notebook-native', native_command, target, timeout=native_timeout,
                environment=environment, dependencies=('environment',)),)
        plan = Plan('Logistics', 'Focused Windows contracts' if args.pattern else 'Full local Windows platform checks',
                    args.source_identity, phases, str(root / ('operation-' + operation)), backend='Parallels Windows')
        plan_name = 'plan-' + operation + '.json'
        from build_manager.guest_workload import execute_plan
        result['stage'] = 'guest-tests'
        code = execute_plan(plan=plan, python=python,
            write=lambda data: guest.write(plan_name, data),
            execute=lambda argv, env, timeout: guest.run(argv[0], argv[1:], source, reports,
                env, cancelled, timeout=timeout, progress=waiting_progress('Windows', 'selected checks')),
            plan_path=str(root / plan_name), reports=str(root / reports / 'manager'),
            environment=environment, timeout=max(6000, sum(phase.timeout for phase in phases) + 300),
            cancel_file=str(root / ('cancel-' + operation)))
        result['status'] = 'cancelled' if cancelled.is_set() else 'passed' if code == 0 else 'failed'
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        result.update(status='failed', error=str(error))
    finally:
        def cleanup():
            paths = [source, source + '.zip', manager, manager + '.zip', reports,
                     'plan-' + operation + '.json', 'operation-' + operation, 'cancel-' + operation,
                     'evidence-' + operation + '.zip']
            if not reuse_prepared:
                paths.extend(TOOL_PATHS)
            guest.remove_paths(paths)
            result['public_tool_cache_retained'] = reuse_prepared

        lifecycle.collect(
            lambda: guest.collect([reports, source + '/test-results', source + '/tmp/test-results/test-timings',
                                   source + '/tmp/evidence/test-timings'],
                                  args.results / 'guest'),
            args.results / 'guest' / reports / 'manager/result.json',
            cleanup)
        if disposable_receipt and result.get('test_workspace_removed'):
            try:
                retention.discard(disposable_receipt)
            except OSError as error:
                print(f'Windows tool receipt cleanup will retry: {error}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vm', required=True)
    parser.add_argument('--prepare-output', type=Path)
    parser.add_argument('--snapshot', type=Path)
    parser.add_argument('--results', type=Path)
    parser.add_argument('--source-identity', type=json.loads)
    parser.add_argument('--prepared', type=Path)
    parser.add_argument('--python-architecture', choices=('x86_64', 'arm64'), default='x86_64')
    parser.add_argument('--python-version', default='')
    parser.add_argument('--pattern', default='')
    parser.add_argument('--native-notebooks', action='store_true', help='Run native notebook UI probes after focused setup')
    from logistics_build.notebook_validation import arguments
    arguments(parser, windows=True)
    parser.add_argument('--manager-checkout', type=Path)
    parser.add_argument('--manager-working-tree', help='Exact captured manager content identity for explicit local testing only')
    parser.add_argument('--shutdown', action='store_true')
    args = parser.parse_args()
    if args.native_notebooks and not args.pattern:
        parser.error('--native-notebooks requires an explicit focused test pattern')
    if args.snapshot:
        if not args.results or not args.source_identity:
            parser.error('A source snapshot requires explicit identity and result paths.')
        return run(args)
    if not args.prepare_output:
        parser.error('Select source validation or an explicit preparation output.')
    record = prepare(args.vm, args.prepare_output, architecture=args.python_architecture, version=args.python_version)
    try:
        with WindowsToolRetention(Parallels(), record['vm']).lease() as retention:
            retention.prune(preserve=record['token'])
    except (OSError, ValueError, RuntimeError) as error:
        print(f'Windows tool retention incomplete: {error}', flush=True)
    print(json.dumps(dict(status='tools prepared; tests not run', guest_architecture=record['guestArchitecture'],
                          runtime=record['runtime'], interactive_session=record['session'])))


if __name__ == '__main__':
    raise SystemExit(main())
