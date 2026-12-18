"""Exercise native selected-file sharing on one Manager-owned iPhone simulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import plistlib
import shutil
import signal
import time
from uuid import uuid4

from build_manager.apple_simulators import AppleSimulators
from logistics_build.build_retention import scratch
from logistics_build.incoming_acceptance import ios_apps
from logistics_build.ios_backend import bundle_digest
from logistics_build.environment_matrix import load, runtime_id
from mobile_build.build_support import incoming_build
from mobile_build.deployment import manager_settings
from mobile_build.validation.probe_runner.ios import run_ios, select_simulator_model
from mobile_build.validation.file_sharing.evidence import write_json
from mobile_build.validation.file_sharing.incoming.ios_receiver import queue_state
from mobile_build.validation.file_sharing.incoming.ios_sender import app_container
from mobile_build.validation.file_sharing.incoming.ios_sender_project import (
    RUNNER_BUNDLE, SENDER_BUNDLE, SOURCES, run_logged, write_sender_project, xcodebuild_command)
from mobile_build.validation.file_sharing.outbound.staging import (
    PROBE_RESULT, ROOT, copy_mobile_pyproject, probe_environment, stage_payload)

PROBE = 'tests.logisticsmobile.outbound_ios_probe'
RECEIVER_GROUP = 'group.io.github.ispaure.logisticsoutgoingqa'
RECEIVER_DISPLAY_NAME = 'Outbound QA Receiver'
REPRESENTATION_FILES = ('representation-types.txt', 'representation-load.txt')
# Instrumentation added to the copied Share extension so evidence shows which
# representation it chose and how loading it went.
TYPE_CHOICE_LINE = '        NSString *type = nil;'
TYPE_INVENTORY_CODE = '''
        NSString *inventory = [[queue stringByDeletingLastPathComponent]
            stringByAppendingPathComponent:@"representation-types.txt"];
        [([provider.registeredTypeIdentifiers componentsJoinedByString:@"\\n"])
            writeToFile:inventory atomically:YES encoding:NSUTF8StringEncoding error:nil];
'''
SCOPED_LOAD_LINE = '            // The representation URL is valid only during this callback.'
LOAD_DETAILS_CODE = '''
            NSString *details = [NSString stringWithFormat:@"type=%@ file=%d error=%@/%ld",
                type, url.isFileURL, error.domain, (long)error.code];
            [details writeToFile:[[queue stringByDeletingLastPathComponent]
                stringByAppendingPathComponent:@"representation-load.txt"]
                atomically:YES encoding:NSUTF8StringEncoding error:nil];
'''


def _set_display_name(plist_path, name):
    metadata = plistlib.loads(plist_path.read_bytes())
    metadata['CFBundleDisplayName'] = name
    plist_path.write_bytes(plistlib.dumps(metadata))


def _write_endpoint_project(work):
    """Generate the sender project with the outbound UI test and the installer's normal-app placeholders."""
    work.mkdir()
    project = write_sender_project(work)
    _set_display_name(work / 'Sender-Info.plist', RECEIVER_DISPLAY_NAME)
    shutil.copyfile(SOURCES / 'OutboundShareUITests.swift', work / 'IncomingFilesUITests.swift')
    # The shared installer locates the normal app's metadata and scene launcher.
    dummy = work / 'LogisticsMobile'
    dummy.mkdir()
    (dummy / 'main.m').write_text('#import <UIKit/UIKit.h>\n')
    (dummy / 'LogisticsMobile-Info.plist').write_bytes(plistlib.dumps(
        dict(CFBundleShortVersionString='1.0', CFBundleVersion='1')))
    incoming_build.configure_ios(work)
    return project


def _instrument_share_controller(implementation):
    source = implementation.read_text()
    if source.count(TYPE_CHOICE_LINE) != 1:
        raise ValueError('Expected the native receiver to choose a content representation.')
    source = source.replace(TYPE_CHOICE_LINE, TYPE_INVENTORY_CODE + TYPE_CHOICE_LINE)
    if source.count(SCOPED_LOAD_LINE) != 1:
        raise ValueError('Expected the native receiver to load a scoped file.')
    implementation.write_text(source.replace(SCOPED_LOAD_LINE, LOAD_DETAILS_CODE + SCOPED_LOAD_LINE))


def _retarget_share_extension(extension):
    """Move the copied Share extension to the receiver's own app group and label, and instrument it."""
    for name in ('Main.entitlements', 'Share.entitlements', 'IncomingFiles.m'):
        path = extension / name
        path.write_text(path.read_text().replace(incoming_build.GROUP, RECEIVER_GROUP))
    _instrument_share_controller(extension / 'ShareViewController.m')
    _set_display_name(extension / 'Info.plist', RECEIVER_DISPLAY_NAME)


def build_receiving_endpoint(work, output, env):
    """Use the native ingestion extension in a separate disposable endpoint."""
    project = _write_endpoint_project(work)
    _retarget_share_extension(work / 'IncomingShare')
    command = xcodebuild_command(project, 'generic/platform=iOS Simulator')
    command.remove('CODE_SIGNING_ALLOWED=NO')
    command.extend(('CODE_SIGNING_ALLOWED=YES', 'CODE_SIGN_IDENTITY=-',
                    'CODE_SIGN_STYLE=Manual', 'DEVELOPMENT_TEAM=', 'build-for-testing'))
    if run_logged(command, env, output / 'receiver-build.log', timeout=300):
        raise RuntimeError('Could not build the disposable iOS receiving endpoint.')
    app = work / 'DerivedData/Build/Products/Debug-iphonesimulator/Sender.app'
    extension_info = plistlib.loads((app / 'PlugIns/LogisticsInbox.appex/Info.plist').read_bytes())
    if (extension_info['CFBundleDisplayName'] != RECEIVER_DISPLAY_NAME
            or extension_info['CFBundleIdentifier'] != SENDER_BUNDLE + '.inbox'):
        raise ValueError('Generated Share extension identity differs.')
    write_json(output / 'receiver-build.json', dict(bundle=SENDER_BUNDLE,
               extension=extension_info['CFBundleIdentifier'], sha256=bundle_digest(app),
               driver_sha256=sha256((work / 'IncomingFilesUITests.swift').read_bytes()).hexdigest()))
    return project, app


def _run_outbound_xctest(project, udid, output, env):
    command = xcodebuild_command(project, f'platform=iOS Simulator,id={udid}')
    command.extend(('-collect-test-diagnostics', 'never', '-resultBundlePath', str(output / 'outbound.xcresult'),
                    '-only-testing:IntakeTests/OutboundShareUITests/testSelectedFileShare', 'test-without-building'))
    return run_logged(command, env, output / 'outbound-xctest.log', timeout=360)


def _wait_for_probe_report(report_file, xctest):
    """After a passing XCTest, allow the app 10 s to write its report; never wait after a failure."""
    deadline = time.monotonic() + (10 if xctest == 0 else 0)
    while not report_file.exists() and time.monotonic() < deadline:
        time.sleep(.2)


def _save_recipient_evidence(report_file, queue, output):
    """Copy the probe report, receiver queue state and representation notes into output; return the queue state."""
    if report_file.exists():
        shutil.copyfile(report_file, output / 'ios-result.json')
    state = queue_state(queue)
    write_json(output / 'recipient.json', state)
    for name in REPRESENTATION_FILES:
        if (queue.parent / name).is_file():
            shutil.copyfile(queue.parent / name, output / name)
    return state


def _verify_recipient(xctest, report_file, state, cache):
    if xctest or not report_file.exists():
        raise RuntimeError(f'iOS outbound XCTest did not pass (exit {xctest}); see outbound-xctest.log.')
    report = json.loads(report_file.read_bytes())
    if not report['success']:
        raise RuntimeError(report.get('error') or 'The iOS test app did not complete its checks.')
    expected = dict(name=report['filename'], raw_name=report['filename'],
                    length=report['bytes'], sha256=report['sha256'])
    if (list(state['ready'].values()) != [expected]
            or state['partial'] or state['failure']
            or list((cache / 'OutgoingShares').glob('share-*'))):
        raise RuntimeError('Recipient bytes or staging cleanup differ; see iOS and receiver reports.')


def _remove_simulator(client, udid, token, lease, temporary, booted, output, simulator=None):
    """Uninstall the temporary apps, delete the leased simulator (or give a shared one back) and require both to settle."""
    cleanup = dict(lease, removed=False, uninstalled=[], errors=[])
    try:
        if booted and client.matching(udid, token):
            apps = ios_apps(client, udid)
            for bundle_id in temporary:
                if bundle_id in apps:
                    client.invoke('uninstall', udid, bundle_id, timeout=30)
                    cleanup['uninstalled'].append(bundle_id)
            cleanup['remaining'] = sorted(set(temporary).intersection(ios_apps(client, udid)))
    except Exception as error:
        cleanup['errors'].append(str(error))
    finally:
        try:
            if simulator is not None and simulator.shared:
                simulator.release()   # the Manager uninstalls the rest and shuts it down
                cleanup.update(removed=True, returned=True)
            else:
                client.remove(udid, token)
                cleanup['removed'] = client.matching(udid, token) is None
        finally:
            write_json(output / 'ios-cleanup.json', cleanup)
    if not cleanup['removed'] or cleanup.get('remaining'):
        raise RuntimeError('Owned iOS cleanup did not settle.')


def share_to_generated_receiver(sender, output, env, *, receiver, project, bundle, result_name, runtime_id,
                                **_options):
    """run_ios exercise: lease an iPhone simulator, share to the generated receiver and verify what arrived."""
    client = AppleSimulators(env)
    runtime, model = select_simulator_model(client.devices()['devices'], 'iPhone', runtime_id)
    write_json(output / 'ios-build.json', dict(bundle=bundle, sha256=bundle_digest(sender)))
    from logistics_build.simulator_leases import Simulator
    simulator = Simulator(client, 'Build Manager Outbound QA ' + uuid4().hex, model, runtime,
                          purpose='Logistics outbound sharing', environment=env)
    udid = simulator.acquire()
    token = simulator.name
    lease = simulator.record(model=model, runtime=runtime, bundle=bundle)
    temporary = (RUNNER_BUNDLE, bundle, SENDER_BUNDLE)
    booted = False
    try:
        write_json(output / 'ios-lease.json', lease)
        simulator.boot()
        booted = True
        if not client.matching(udid, token):
            raise RuntimeError('Simulator lease identity changed.')
        for app in (sender, receiver):
            client.invoke('install', udid, str(app), timeout=180)
        cache = Path(client.invoke('get_app_container', udid, bundle, 'data')) / 'Library/Caches'
        queue = app_container(udid, SENDER_BUNDLE, RECEIVER_GROUP, env) / 'Incoming'
        xctest = _run_outbound_xctest(project, udid, output, env)
        report_file = cache / result_name
        _wait_for_probe_report(report_file, xctest)
        state = _save_recipient_evidence(report_file, queue, output)
        _verify_recipient(xctest, report_file, state, cache)
    finally:
        _remove_simulator(client, udid, token, lease, temporary, booted, output, simulator)


def exercise_outbound_share_on_simulator(output):
    """Build the generated receiver and run the outbound-share probe on an owned iPhone simulator."""
    output.mkdir(parents=True)
    options, _ = manager_settings.settings(ROOT / 'mobile_build')
    with scratch(ROOT) as work:
        env = probe_environment(work, DEVELOPER_DIR=options['tools.xcode'])
        payload = stage_payload(work, output)
        project, receiver = build_receiving_endpoint(work / 'endpoint', output, env)
        copy_mobile_pyproject(work)
        run_ios(work, payload, output, env, entry_point=PROBE, result_name=PROBE_RESULT,
                runtime_id=runtime_id(load(ROOT), 'iphone'),
                exercise=partial(share_to_generated_receiver, receiver=receiver, project=project))


def main():
    from build_manager.native_commands import interrupt
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, interrupt)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    exercise_outbound_share_on_simulator(parser.parse_args().output.resolve())


if __name__ == '__main__':
    main()
