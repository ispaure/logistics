"""Run the native iOS file intake acceptance cases on a fresh, owned sender/receiver simulator pair."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import re

from mobile_build.validation.file_sharing.evidence import evidence_directory
from mobile_build.validation.file_sharing.incoming.ios_cases import (
    ACCEPTANCE_CASES, run_xctest_case, save_window_delivery_observation, verify_window_routing)
from mobile_build.validation.file_sharing.incoming.ios_provider import ProviderObservation
from mobile_build.validation.file_sharing.incoming.ios_receiver import (
    RECEIVER_BUNDLE, file_digest, snapshot_receiver, verify_publication, verify_share_handoff)
from mobile_build.validation.file_sharing.incoming.ios_sender import (
    relay_fixtures, sender_app_matches, verify_relayed_fixtures)
from mobile_build.validation.file_sharing.incoming.ios_sender_project import (
    RUNNER_BUNDLE, SENDER_BUNDLE, SENDER_SOURCE_FILES)

IPHONE_SENDER_MODEL = 'com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro'
PROVIDER_CASES = ('cancel', 'provider-failure')
SIMULATOR_WORKSPACE_PARENTS = {('.tools', 'build-manager', 'workspaces', 'ios'),
                               ('tmp', 'build', 'workspaces', 'ios')}


def _require_simulator_workspace(workspace):
    workspace = Path(workspace).absolute()
    if (any(path.is_symlink() for path in (workspace, *workspace.parents))
            or not re.fullmatch(r'simulators-[0-9a-f]{32}', workspace.name)
            or tuple(workspace.parent.parts[-4:]) not in SIMULATOR_WORKSPACE_PARENTS):
        raise ValueError('Choose a fresh workspace under the manager’s iOS simulator workspace directory.')
    return workspace


def _freeze_sender_sources(project, sender, output):
    """Copy the sender sources into evidence after checking them against the build receipt."""
    source_output = output / 'sender-sources'
    source_output.mkdir()
    for filename in SENDER_SOURCE_FILES:
        source = (project.parent / filename).read_bytes()
        if sha256(source).hexdigest() != sender['sources'][filename]:
            raise ValueError(f'Frozen sender source differs from its build receipt: {filename}')
        (source_output / filename).write_bytes(source)


def _verified_suite_artifacts(receiver, sender, scratch, output):
    """Check both build receipts against the retained apps; return (receiver app, sender app, project)."""
    from logistics_build.incoming_acceptance import verify_ios
    from logistics_build.ios_backend import bundle_digest

    if (receiver['platform'] != 'ios' or receiver['bundle'] != RECEIVER_BUNDLE
            or receiver['status'] != 'built' or receiver.get('workspace_removed')):
        raise ValueError('The receiver build receipt must identify a retained normal-entry iOS QA app.')
    if sender['sender_bundle'] != SENDER_BUNDLE or sender['runner_bundle'] != RUNNER_BUNDLE:
        raise ValueError('The sender build receipt must identify the disposable source app and UI runner.')
    receiver_app = Path(receiver['app']).resolve(strict=True)
    sender_app = Path(sender['app']).resolve(strict=True)
    project = Path(sender['project']).resolve(strict=True)
    if not all(path.is_relative_to(scratch) for path in (receiver_app, sender_app, project)):
        raise ValueError('The suite build receipts must share the retained receiver scratch workspace.')
    if verify_ios(receiver_app) != receiver['identity'] or bundle_digest(receiver_app) != receiver['bundle_sha256']:
        raise ValueError('The receiver app no longer matches its normal-entry build receipt.')
    sender_info = plistlib.loads((sender_app / 'Info.plist').read_bytes())
    if (not sender_app_matches(sender_info)
            or file_digest(sender_app / sender_info['CFBundleExecutable'])['sha256'] != sender['executable_sha256']):
        raise ValueError('The sender app no longer matches its build receipt.')
    _freeze_sender_sources(project, sender, output)
    return receiver_app, sender_app, project


def _verify_case_outcome(report, row, provider, source, destination, case, before, output, environment):
    """Run the provider, handoff or publication checks that accept one passing XCTest case."""
    if provider:
        row['provider_verification'] = str(output / f'{case}-provider-verification.json')
        provider.verify(row['xctest'])
    if case == 'share':
        row['verification'] = str(output / 'share-handoff.json')
        verify_share_handoff(source, destination, before, output, environment)
    else:
        row['verification'] = str(output / f'{case}-publication.json')
        publication = verify_publication(source, destination, case, before, output, environment)
        if report['profile'] == 'ipad' and case == 'files-open':
            row['window_routing'] = str(output / 'window-routing.json')
            verify_window_routing(row['xctest'], publication, output)
            report['window_routing'] = 'passed'


def _save_case_after_state(row, provider, destination, case, output, environment, save):
    """Save provider and receiver after-state; a snapshot error fails an otherwise passing case."""
    try:
        if provider:
            provider.save()
            row['provider_observation'] = str(output / f'{case}-provider-observation.json')
        snapshot_receiver(destination, output, environment, checkpoint=f'{case}-after')
        row['after'] = str(output / f'{case}-after.json')
    except Exception as snapshot_error:
        row['snapshot_error'] = repr(snapshot_error)
        if row['status'] == 'passed':
            row.update(status='failed', error=repr(snapshot_error))
            raise
    finally:
        save()


def _run_suite_case(report, save, project, source, destination, case, output, environment):
    row = dict(case=case, status='running')
    report['cases'].append(row)
    report['pending_cases'].remove(case)
    save()
    print(f'Running iOS {report["profile"]} case: {case}', flush=True)
    ipad_files_open = report['profile'] == 'ipad' and case == 'files-open'
    provider = None
    try:
        before = snapshot_receiver(destination, output, environment, checkpoint=f'{case}-before')
        row['before'] = str(output / f'{case}-before.json')
        if case in PROVIDER_CASES:
            provider = ProviderObservation(destination, case, report['transfer']['fixtures'], before, output, environment)
        row['xctest'] = run_xctest_case(project, destination, case, output, environment,
                                        observe=provider.observe if provider else None)
        if ipad_files_open:
            save_window_delivery_observation(row['xctest'], output)
        if row['xctest']['returncode'] or not row['xctest']['result_bundle']:
            raise RuntimeError(f'XCTest failed for {case}. See {row["xctest"]["log"]}')
        _verify_case_outcome(report, row, provider, source, destination, case, before, output, environment)
        row['status'] = 'passed'
    except BaseException as error:
        row.update(status='failed', error=repr(error))
        if ipad_files_open:
            report['window_routing'] = 'failed'
        raise
    finally:
        _save_case_after_state(row, provider, destination, case, output, environment, save)


def _report_saver(path, report):
    """Return save(), which atomically rewrites path with the current report."""
    def save():
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        temporary.replace(path)

    return save


def _start_simulators(client, workspace, report, save, roles, runtime, sender_app, receiver_app):
    """Borrow (or create and boot) both simulators and install; return (sender UDID, receiver UDID)."""
    from logistics_build.incoming_acceptance import create_ios

    for role, device_model in roles:
        row = create_ios(client, workspace, role, device_model, runtime)
        report['devices'].append(row)
        save()
        if row.get('shared'):
            print(f'Borrowed shared iOS {role}: {row["name"]} ({row["device"]})', flush=True)
        else:
            print(f'Booting owned iOS {role}: {row["device"]}', flush=True)
            client.boot(row['device'], name=row['name'])
        client.invoke('install', row['device'], str(sender_app), timeout=180)
    source, destination = (row['device'] for row in report['devices'])
    client.invoke('install', destination, str(receiver_app), timeout=180)
    return source, destination


def _note_failure(failure, error, label):
    """Keep the first failure; attach a later one to it as a note."""
    if failure is None:
        return error
    failure.add_note(f'{label}: {error}')
    return failure


def _postcheck_sources(report, source, destination, output, environment, failure):
    try:
        if 'transfer' in report:
            report['source_postcheck'] = verify_relayed_fixtures(source, destination, output, environment)
            if report['source_postcheck'] != report['transfer']:
                raise ValueError('One or both source-app copies differ from the initial transfer.')
    except Exception as error:
        report.update(source_postcheck_error=repr(error), status='failed')
        failure = _note_failure(failure, error, 'Source postcheck failed')
    return failure


def _cleanup_simulators(client, workspace, output, report, failure):
    """Remove every acquired simulator, recording any cleanup receipt even when removal fails."""
    from logistics_build.incoming_acceptance import cleanup_ios

    try:
        report['cleanup'] = cleanup_ios(client, workspace, output / 'cleanup.json')
        cleaned = {row['device'] for row in report['cleanup']
                   if row['removed'] and not row.get('temporary_apps_remaining')}
        if any(row['device'] not in cleaned for row in report['devices']):
            raise RuntimeError('Cleanup did not verify removal of every acquired simulator.')
    except Exception as error:
        cleanup_path = output / 'cleanup.json'
        if 'cleanup' not in report and cleanup_path.is_file():
            try:
                report['cleanup'] = json.loads(cleanup_path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as receipt_error:
                report['cleanup_receipt_error'] = repr(receipt_error)
        report.update(cleanup_error=repr(error), status='failed')
        failure = _note_failure(failure, error, 'Simulator cleanup failed')
    return failure


def _finish_suite(client, workspace, report, save, source, destination, output, environment, failure):
    """Always postcheck the sources, then clean up the simulators, then save; return the first failure."""
    try:
        failure = _postcheck_sources(report, source, destination, output, environment, failure)
    finally:
        try:
            failure = _cleanup_simulators(client, workspace, output, report, failure)
        finally:
            save()
    return failure


def run_suite(receiver, sender, workspace, output, *, profile='iphone', model, runtime, environment=None):
    """Run the native file intake cases on a fresh, owned simulator pair."""
    from build_manager.apple_simulators import AppleSimulators
    from build_manager.locking import operation_lock_path, workspace_lock
    from build_manager.retention import lease
    from logistics_build.build_retention import owned_scratch

    if profile not in ACCEPTANCE_CASES:
        raise ValueError('Choose the iphone or ipad receiver profile.')
    cases = ACCEPTANCE_CASES[profile]
    workspace = _require_simulator_workspace(workspace)
    scratch = Path(receiver['workspace']).resolve(strict=True)
    output = evidence_directory(output)
    result_path = output / 'result.json'
    if result_path.exists():
        raise ValueError(f'Choose a fresh suite evidence location: {output}')
    env = dict(os.environ, **(environment or {}))
    client = AppleSimulators(env)
    source_model = model if profile == 'iphone' else IPHONE_SENDER_MODEL
    report = dict(schema=1, profile=profile, model=model, sender_model=source_model, runtime=runtime,
                  workspace=str(workspace), receiver=receiver, sender=sender, status='running',
                  window_routing='pending' if profile == 'ipad' else 'not_applicable',
                  window_routing_profile='ipad',
                  devices=[], cases=[], pending_cases=list(cases))
    save = _report_saver(result_path, report)

    with workspace_lock(operation_lock_path(workspace)), lease(scratch):
        if not owned_scratch(scratch):
            raise ValueError('The suite requires a retained Logistics build workspace.')
        if result_path.exists():
            raise ValueError(f'Choose a fresh suite evidence location: {output}')
        if workspace.exists() and any(workspace.iterdir()):
            raise ValueError(f'Choose a fresh suite simulator workspace: {workspace}')
        save()
        failure = None
        source = destination = None
        try:
            receiver_app, sender_app, project = _verified_suite_artifacts(receiver, sender, scratch, output)
            report['toolchain'] = client.toolchain()
            report['developer_dir'] = env.get('DEVELOPER_DIR')
            source, destination = _start_simulators(client, workspace, report, save,
                                                    (('sender', source_model), (profile, model)),
                                                    runtime, sender_app, receiver_app)
            client.invoke('launch', source, SENDER_BUNDLE, '--export-fixtures')
            report['transfer'] = relay_fixtures(source, destination, output, env)
            save()
            for case in cases:
                _run_suite_case(report, save, project, source, destination, case, output, env)
            report['status'] = 'passed'
        except BaseException as error:
            failure = error
            report.update(status='cancelled' if isinstance(error, KeyboardInterrupt) else 'failed', error=repr(error))
            raise
        finally:
            failure = _finish_suite(client, workspace, report, save, source, destination, output, env, failure)
        if failure is not None:
            raise failure
    return report
