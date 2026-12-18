"""Run every SendFile06 case on a fresh pair of manager-owned headless Android emulators and retire them."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil

from mobile_build.validation.file_sharing.evidence import require, write_json
from mobile_build.validation.file_sharing.incoming import android_cases
from mobile_build.validation.file_sharing.incoming.android_cases import CASES, relay_fixtures, run_case
from mobile_build.validation.file_sharing.incoming.android_device import (
    MAIN_PACKAGE, RECEIVER, SENDER, content_digest)

REPOSITORY = Path(__file__).resolve().parents[4]
MODELS = {'phone': 'pixel_9', 'tablet': 'pixel_tablet'}
SUITE_MARKER = 'sendfile06-android-suite.json'
WORKSPACE_PARENTS = (('tmp', 'build', 'workspaces', 'android'),
                     ('mobile_build', '.tools', 'build-manager', 'workspaces', 'android'))


def _roles(profile):
    return ('sender', profile)


def _owned_emulators(sender, workspace, profile, environment):
    """Return the sender and receiver-profile emulators for workspace, refusing linked workspaces or leases."""
    from build_manager.android_emulators import AndroidEmulator
    from build_manager.retention import linked

    require(profile in MODELS, f'Unknown Android receiver profile: {profile}')
    env = dict(environment or {}, JAVA_HOME=sender['java'])
    env['PATH'] = str(Path(sender['java']) / 'bin') + os.pathsep + env.get('PATH', os.environ['PATH'])
    require(not any(linked(workspace / role) for role in _roles(profile)),
            f'Linked Android emulator workspace under {workspace}')
    require(not any(linked(workspace / role / 'lease.json') for role in _roles(profile)),
            f'Linked Android emulator lease under {workspace}')
    return {role: AndroidEmulator(sender['sdk'], workspace / role, environment=env)
            for role in _roles(profile)}


def _canonical_workspace(workspace):
    """Accept only an unlinked `incoming-<hex>` folder under a manager Android workspace root."""
    from build_manager.retention import linked

    workspace = Path(workspace).absolute()
    require(any(workspace.parent.parts[-len(suffix):] == suffix for suffix in WORKSPACE_PARENTS)
            and re.fullmatch(r'incoming-[a-f0-9]{32}', workspace.name)
            and '..' not in workspace.parts
            and not any(linked(path) for path in (workspace, *workspace.parents)),
            f'Expected a canonical disposable Android workspace: {workspace}')
    return workspace.resolve()


def _installed_packages(emulator, record):
    emulator.verify(record)
    report = emulator.invoke('-s', record['serial'], 'shell', 'pm', 'list', 'packages')
    packages = {line.removeprefix('package:') for line in report.splitlines() if line.startswith('package:')}
    require(packages, f'No package inventory returned by {record["serial"]}')
    return packages


def _install_apk(emulator, record, apk, package, output):
    """Install apk on an emulator without the main app and confirm package registered."""
    require(MAIN_PACKAGE not in _installed_packages(emulator, record), 'The main Logistics app is on this emulator')
    serial = record['serial']
    log = emulator.invoke('-s', serial, 'install', str(apk), timeout=180)
    output.mkdir(parents=True, exist_ok=True)
    (output / f'install-{package}.log').write_text(log + '\n', encoding='utf-8')
    require(package in _installed_packages(emulator, record), f'Installed APK did not register as {package}')


def _emulator_files_remain(emulator):
    return any(path.exists() for path in (emulator.marker, emulator.workspace / 'avds', emulator.workspace / 'user'))


def _retire_emulator(emulator, role, output):
    """Uninstall the fixture apps and delete the owned AVD, keeping its log; never touch the main app."""
    result = dict(role=role, workspace=str(emulator.workspace), removed=False, uninstalled=[])
    record = packages = None
    preserve = False
    try:
        if emulator.marker.is_file():
            record = json.loads(emulator.marker.read_text())
            result.update(serial=record['serial'], name=record['name'])
            packages = _installed_packages(emulator, record)
            if MAIN_PACKAGE in packages:
                preserve = True
                raise RuntimeError('Main Logistics app detected; the emulator and its data were preserved')
            for package in (RECEIVER, SENDER):
                if package in packages:
                    emulator.invoke('-s', record['serial'], 'uninstall', package)
                    result['uninstalled'].append(package)
    except Exception as error:
        result['package_cleanup_error'] = str(error)
    finally:
        if packages is not None:
            _record_remaining_fixture_apps(emulator, record, result)
        if not preserve:
            _remove_emulator(emulator, result)
        _copy_emulator_log(emulator, role, output, result)
    return result


def _record_remaining_fixture_apps(emulator, record, result):
    try:
        remaining = _installed_packages(emulator, record) & {SENDER, RECEIVER}
        result['temporary_apps_remaining'] = sorted(remaining)
        require(not remaining, f'Temporary packages remain on {record["serial"]}: {sorted(remaining)}')
    except Exception as error:
        result['package_verification_error'] = str(error)


def _remove_emulator(emulator, result):
    removed_lease = emulator.workspace / 'removed-lease.json'
    try:
        emulator.cleanup()
        result['removed'] = not _emulator_files_remain(emulator)
        if removed_lease.is_file():
            result['removed_lease'] = json.loads(removed_lease.read_text())
    except Exception as error:
        result['lease_cleanup_error'] = str(error)


def _copy_emulator_log(emulator, role, output, result):
    log = emulator.workspace / 'emulator.log'
    try:
        if log.is_file():
            shutil.copyfile(log, output / f'{role}-emulator.log')
    except OSError as error:
        result['evidence_error'] = str(error)


def _retire_suite_emulators(emulators, profile, output):
    """Retire both emulators, skipping one an earlier cleanup.json already shows fully removed."""
    output.mkdir(parents=True, exist_ok=True)
    receipt = output / 'cleanup.json'
    try:
        previous = {entry['role']: entry for entry in json.loads(receipt.read_text())} if receipt.is_file() else {}
    except (OSError, ValueError, KeyError, TypeError):
        previous = {}  # A hard stop can interrupt the receipt before both devices retire.
    outcomes = []
    for role in (profile, 'sender'):
        emulator = emulators[role]
        outcome = previous.get(role)
        if (not outcome or outcome.get('workspace') != str(emulator.workspace) or not outcome['removed']
                or _emulator_files_remain(emulator)):
            outcome = _retire_emulator(emulator, role, output)
        outcomes.append(outcome)
    write_json(receipt, outcomes)
    return outcomes


def _cleanup_succeeded(outcomes):
    return all(row['removed'] and not any(key.endswith('_error') for key in row)
               for row in outcomes)


def _suite_binding(profile, sender):
    return dict(profile=profile, sdk=sender['sdk'], sender_sha256=sender['sha256'])


def cleanup(workspace, sender, output, *, profile='phone', environment=None):
    """Retire this suite's verified disposable emulators after an interrupted run."""
    from build_manager.locking import operation_lock_path, workspace_lock
    from build_manager.retention import linked

    require(profile in MODELS, f'Unknown Android receiver profile: {profile}')
    workspace, output = _canonical_workspace(workspace), Path(output)
    marker = workspace / SUITE_MARKER
    with workspace_lock(operation_lock_path(workspace)):
        require(not linked(marker), f'Linked Android suite binding: {marker}')
        if not marker.exists():
            require(not any((workspace / role).exists() for role in _roles(profile)),
                    f'No Android suite binding for existing emulators under {workspace}')
            write_json(output / 'cleanup.json', [])
            return []
        binding = json.loads(marker.read_text())
        require(binding == _suite_binding(profile, sender),
                'Android suite binding differs from the requested cleanup')
        emulators = _owned_emulators(sender, workspace, profile, environment)
        outcomes = _retire_suite_emulators(emulators, profile, output)
        require(_cleanup_succeeded(outcomes), f'Android emulator cleanup incomplete: {output}')
        return outcomes


def _require_acceptance_receipts(receiver, sender, scratch, output):
    from logistics_build.build_retention import owned_scratch

    require(receiver.get('platform') == 'android' and receiver.get('status') == 'built'
            and receiver['identity']['bundle'] == RECEIVER and receiver['identity']['main_module'] == 'logisticsmobile'
            and sender['package'] == SENDER and owned_scratch(scratch), 'Invalid Android acceptance build receipts')
    require(not output.is_relative_to(scratch), 'Retain Android evidence outside the disposable build workspace')


def _require_unchanged_apks(apks, hashes):
    for package, path in apks.items():
        with path.open('rb') as stream:
            require(file_digest(stream, 'sha256').hexdigest() == hashes[package],
                    f'APK changed before install: {package}')


def _start_emulators(emulators, image, profile, apks, result, receipt, output):
    """Boot both headless emulators, install the sender on each and the receiver on the profile device."""
    for role, emulator in emulators.items():
        print(f'Starting owned headless Android {role}', flush=True)
        model = MODELS['phone' if role == 'sender' else profile]
        record = emulator.start(image, model)
        result['devices'][role] = record
        write_json(receipt, result)
        command = record.get('process_started', '').split()
        require('-no-window' in command and '-no-audio' in command,
                f'Android {role} emulator is missing the headless process arguments')
        _install_apk(emulator, record, apks[SENDER], SENDER, output / role)
    source, target = (result['devices'][role] for role in _roles(profile))
    emulator = emulators[profile]
    _install_apk(emulator, target, apks[RECEIVER], RECEIVER, output / profile)
    return dict(sender_serial=source['serial'], receiver_serial=target['serial'], adb=emulator.adb,
                sender_avd=source['name'], receiver_avd=target['name'])


def _run_cases(profile, devices, result, receipt, output):
    for case in CASES:
        print(f'Running Android {profile} case {case}', flush=True)
        case_output = output / case
        try:
            outcome = run_case(case, output=case_output, tablet=profile == 'tablet', **devices)
        except Exception as error:
            case_receipt = case_output / 'result.json'
            result['cases'].append(json.loads(case_receipt.read_text()) if case_receipt.is_file()
                                   else dict(case=case, success=False, error=str(error)))
            raise
        else:
            result['cases'].append(outcome)
            write_json(receipt, result)


def run_suite(receiver, sender, workspace, output, *, profile='phone', environment=None):
    """Run all nine cases on one headless, manager-owned sender/receiver pair."""
    from build_manager.locking import operation_lock_path, workspace_lock
    from build_manager.retention import lease
    from logistics_build.environment_matrix import android_image, load

    workspace, output = _canonical_workspace(workspace), Path(output).resolve()
    scratch = Path(receiver['workspace']).resolve()
    _require_acceptance_receipts(receiver, sender, scratch, output)
    apks = {package: Path(build_receipt['apk']).resolve()
            for package, build_receipt in ((RECEIVER, receiver), (SENDER, sender))}
    hashes = {RECEIVER: receiver['identity']['apk_sha256'], SENDER: sender['sha256']}
    require(all(path.is_relative_to(scratch) for path in apks.values()),
            'Acceptance APKs must be inside the reviewed build workspace')
    image = android_image(load(REPOSITORY))
    emulators = _owned_emulators(sender, workspace, profile, environment)
    # The case driver also carries the debugging CLI that reruns one case by hand.
    driver = Path(android_cases.__file__).resolve()
    result = dict(status='running', profile=profile, image=image, source=receiver['source'],
                  input_apks={package: dict(path=str(path), sha256=hashes[package]) for package, path in apks.items()},
                  sender=sender, driver=dict(path=str(driver), **content_digest(driver.read_bytes())),
                  devices={}, cases=[])
    binding = workspace / SUITE_MARKER
    receipt = output / 'result.json'

    with workspace_lock(operation_lock_path(workspace)), lease(scratch):
        require(not workspace.exists() or not any(workspace.iterdir()), f'Expected a fresh workspace: {workspace}')
        require(not receipt.exists() and not (output / 'cleanup.json').exists(),
                f'Expected a new Android evidence directory: {output}')
        _require_unchanged_apks(apks, hashes)
        write_json(binding, _suite_binding(profile, sender))
        write_json(receipt, result)
        try:
            devices = _start_emulators(emulators, image, profile, apks, result, receipt, output)
            result['transfer'] = relay_fixtures(output=output / 'transfer', **devices)
            write_json(receipt, result)
            _run_cases(profile, devices, result, receipt, output)
            result['status'] = 'passed'
        except BaseException as error:
            result.update(status='failed', error=repr(error))
            raise
        finally:
            outcomes = _retire_suite_emulators(emulators, profile, output)
            result['cleanup'] = outcomes
            if not _cleanup_succeeded(outcomes):
                result['status'] = 'failed'
                result['cleanup_error'] = 'Owned Android emulator cleanup is incomplete'
            write_json(receipt, result)
    require(result['status'] == 'passed', f'Android {profile} suite did not complete; see {receipt}')
    return result
