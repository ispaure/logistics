"""iOS incoming-file case table, targeted XCTest runs and the iPad window proofs read from their logs."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
import json
from pathlib import Path
import subprocess

from mobile_build.validation.file_sharing.evidence import evidence_directory, write_json
from mobile_build.validation.file_sharing.incoming.ios_sender import simulator_udid
from mobile_build.validation.file_sharing.incoming.ios_sender_project import run_logged, xcodebuild_command

CASES = {
    'open-in': 'testOpenInActivatesMainApp',
    'files-open': 'testFilesOpenWithActivatesMainApp',
    'files-open-warm': 'testFilesOpenWithWarmMainApp',
    'files-open-resume': 'testFilesOpenWithResumesMainApp',
    'share': 'testShareExtensionReceivesTwoFiles',
    'share-open-reopen': 'testOpenAndReopenSharedFiles',
    'chooser-dismiss': 'testDismissShareChooser',
    'cancel': 'testCancelRemainingShareFiles',
    'duplicate': 'testShareKeepsBothFilesWithTheSameName',
    'provider-failure': 'testShareProviderFailsAfterFirstFile',
    'provider-retry': 'testShareRetryAfterProviderFailure',
}
# Fixture IDs each case publishes into the receiver's ordinary root.
DELIVERED = {
    'open-in': ('open-in',),
    'files-open': ('files-open',),
    'files-open-warm': ('warm',),
    'files-open-resume': ('resume',),
    'share': ('share', 'share-two'),
    'share-open-reopen': ('share', 'share-two'),
    'chooser-dismiss': (),
    'cancel': ('cancel-first',),
    'duplicate': ('duplicate-one', 'duplicate-two'),
    'provider-failure': ('failure-first',),
    'provider-retry': ('failure-second',),
}
DIRECT_OPEN_CASES = {'open-in', 'files-open', 'files-open-warm', 'files-open-resume'}
FILES_OPEN_CASES = DIRECT_OPEN_CASES - {'open-in'}
DIAGNOSTIC_CASES = {'ipad-window-controls': 'testInspectIPadWindowControls'}
ACCEPTANCE_CASES = {
    'iphone': ('chooser-dismiss', 'files-open', 'files-open-warm', 'share',
               'share-open-reopen', 'duplicate', 'cancel', 'provider-failure'),
    'ipad': ('files-open', 'share', 'share-open-reopen'),
}
XCTEST_TIMED_OUT = 124
WINDOW_ROUTING_MARKER = '[IncomingFiles] ipad-window-routing-proof'
WINDOW_DELIVERY_MARKER = '[IncomingFiles] ipad-window-delivery-proof'
EXPECTED_WINDOW_ROUTING_PROOF = dict(
    schema=3, route='files-open-with', windows_before=2, windows_after=3,
    active_window_after_delivery='new-home', primary_app_settings_preserved=True,
    secondary_app_settings_preserved=True, restart_before_read=True,
    read_window='primary-after-restart',
    opened_from_on_my_tablet=True, reopened_from_on_my_tablet=True)


def line_after_marker(lines, marker):
    """Return the line after the only line equal to marker, or None if it is missing, repeated or last."""
    indices = [index for index, line in enumerate(lines) if line == marker]
    if len(indices) != 1 or indices[0] + 1 >= len(lines):
        return None
    return lines[indices[0] + 1]


def _xctest_command(project, device, test, result_bundle, files_menu):
    # On iOS 27.0, each Files context-menu action can consume XCTest's
    # 60-second animation wait before automation proceeds normally.
    allowance = 420 if files_menu else 220
    command = [
        *xcodebuild_command(project, f'platform=iOS Simulator,id={device}'),
        '-collect-test-diagnostics', 'never',
        '-test-timeouts-enabled', 'YES', '-maximum-test-execution-time-allowance', str(allowance),
    ]
    if files_menu:
        command.extend(('-default-test-execution-time-allowance', str(allowance)))
    command.extend(('-resultBundlePath', str(result_bundle), '-only-testing:IntakeTests/IncomingFilesUITests/' + test,
                    'test-without-building'))
    return command


def run_xctest_case(project, device, case, output, environment, *, observe=None):
    """Run one named XCTest on exactly the supplied simulator and retain its result."""
    project, device = Path(project).resolve(strict=True), simulator_udid(device)
    test = (CASES | DIAGNOSTIC_CASES)[case]
    output = evidence_directory(output)
    log, bundle = output / f'{case}.log', output / f'{case}.xcresult'
    files_menu = case in FILES_OPEN_CASES
    timeout = 480 if files_menu else 300
    command = _xctest_command(project, device, test, bundle, files_menu)
    try:
        returncode = run_logged(command, environment, log, timeout=timeout, observe=observe)
    except subprocess.TimeoutExpired:
        with log.open('a', encoding='utf-8') as stream:
            stream.write(f'\nThe targeted XCTest command exceeded its {timeout}-second timeout.\n')
        returncode = XCTEST_TIMED_OUT
    result = dict(case=case, test=test, device=device, returncode=returncode,
                  log=str(log), result_bundle=str(bundle) if bundle.is_dir() else None)
    write_json(output / f'{case}.json', result)
    return result


def _proves_window_routing(xctest, proof, publication, added):
    """True for a passing files-open run whose proof matches and that published exactly one main-route file."""
    return (xctest['returncode'] == 0 and xctest['case'] == 'files-open'
            and xctest['test'] == CASES['files-open'] and proof == EXPECTED_WINDOW_ROUTING_PROOF
            and publication['passed'] and publication['queue_route_matches']
            and len(publication['expected']) == 1 and len(added) == 1
            and {item['id'] for item in publication['expected'].values()} == {'files-open'})


def verify_window_routing(xctest, publication, output):
    """Bind the iPad two-window UI proof to one verified main-route publication."""
    receipt = Path(output) / 'window-routing.json'
    result = dict(status='failed', acceptance=True, case='files-open',
                  xctest=xctest, publication=str(Path(output) / 'files-open-publication.json'))
    try:
        lines = Path(xctest['log']).read_text(encoding='utf-8').splitlines()
        proof_line = line_after_marker(lines, WINDOW_ROUTING_MARKER)
        if proof_line is None:
            raise ValueError('Expected one complete iPad window-routing proof marker.')
        proof = json.loads(proof_line)
        added = set(publication['after']['publications']) - set(publication['before']['publications'])
        if not _proves_window_routing(xctest, proof, publication, added):
            raise ValueError('Window proof requires the passing iPad UI case and one exact main-route publication.')
        result.update(status='passed', proof=proof, publication_names=sorted(added),
                      xctest_log_sha256=sha256(Path(xctest['log']).read_bytes()).hexdigest(),
                      scope='Observed OS-created main Home window and preserved original Settings windows; native callback session IDs not inferred.')
    except Exception as error:
        result['error'] = repr(error)
        raise
    finally:
        write_json(receipt, result, ensure_ascii=False)
    return result


def save_window_delivery_observation(xctest, output):
    """Keep scene observations even if a later reader check fails; never accept the case here."""
    lines = Path(xctest['log']).read_text(encoding='utf-8').splitlines()
    proof_line = line_after_marker(lines, WINDOW_DELIVERY_MARKER)
    proof = None
    if proof_line is not None:
        try:
            proof = json.loads(proof_line)
        except ValueError:
            pass
    record = dict(acceptance=False, proof=proof, xctest_returncode=xctest['returncode'],
                  xctest_log_sha256=sha256(Path(xctest['log']).read_bytes()).hexdigest(),
                  scope='Scene observation only; final routing acceptance also requires exact publication and reader/restart checks.')
    write_json(Path(output) / 'window-delivery-observation.json', record)
