"""Check an existing Build Manager test APK against a disposable loopback SSH peer."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import socket
import subprocess
import time
from xml.etree import ElementTree

from build_manager.android_emulators import AndroidEmulator
from logistics_build.locations import go_executable
from logistics_build.build_retention import scratch
from logistics_build.environment_matrix import android_image, load
from mobile_build.deployment import manager_settings

ROOT = Path(__file__).resolve().parents[3]
BUNDLE = 'io.github.ispaure.logisticsmobile'
DEVICE_PROOF = 'cache/remarkable-workspace-proof'
SCREENS = ('computer.png', 'notebook.png', 'destination.png')
REVERSE_PORT = 'tcp:25222'
# Pose evidence folder -> emulator screen size; the decline pass runs first.
POSES = (('decline', '800x1600'), ('phone', '800x1600'), ('tablet', '1600x2400'))
TRUST_PROMPT = 'Trust this tablet for this session?'
# Native prompt title -> (button the workflow taps, screenshot captured just before the tap).
PROMPTS = (
    (TRUST_PROMPT, 'Trust once', 'trust.png'),
    ('Download to unencrypted storage?', 'OK', 'confirm.png'),
)


def _wait_for_peer(process, directory):
    """Wait until the Go fixture publishes peer.json; fail if it exits or takes over two minutes."""
    deadline = time.monotonic() + 120
    while not (directory / 'peer.json').is_file():
        if process.poll() is not None or time.monotonic() >= deadline:
            raise RuntimeError('The loopback SSH fixture did not start.')
        time.sleep(0.2)
    return json.loads((directory / 'peer.json').read_text())


def _stop_fixture(process, directory, output):
    """Ask the fixture to stop, reap it and prove its loopback listener is closed."""
    (directory / 'stop').touch()
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    if (directory / 'peer.json').is_file():
        port = json.loads((directory / 'peer.json').read_text())['port']
        with socket.socket() as probe:
            probe.settimeout(2)
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                raise RuntimeError('The fixture port is still accepting connections.')
        (output / 'peer-cleanup.json').write_text(json.dumps({'port': port, 'listener_closed': True}))


@contextmanager
def loopback_ssh_peer(directory, output):
    """Run the disposable Go loopback SSH tablet fixture and yield its peer description."""
    with (output / 'loopback.log').open('w') as log:
        process = subprocess.Popen(
            [
                go_executable(),
                'test',
                '-v',
                '-count=1',
                '-run',
                '^TestRemarkableLoopbackDeviceFixture$',
                '.',
            ],
            cwd=ROOT / 'mobile_build/rclone_bridge',
            stdout=log,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, LOGISTICS_TABLET_FIXTURE_DIR=str(directory)),
        )
        try:
            peer = _wait_for_peer(process, directory)
            (output / 'peer.json').write_text(json.dumps(peer, indent=2))
            yield peer
        finally:
            _stop_fixture(process, directory, output)


def completed_report(result):
    """Return the app's result report from an ``adb exec-out cat`` run, or None if it is not ready."""
    # ADB exec-out can return zero and put run-as/cat diagnostics in stdout.
    try:
        value = json.loads(result.stdout)
    except (ValueError, UnicodeError):
        return None
    if result.returncode == 0 and isinstance(value, dict) and type(value.get('success')) is bool:
        return value
    return None


def screenshot(adb):
    """PNG bytes of the emulator screen."""
    return adb('exec-out', 'screencap', '-p').stdout


def _launch_fixture_session(adb):
    """Start the app with the reMarkable fixture and capture switches."""
    env = shlex.quote(json.dumps({'LOGISTICS_REMARKABLE_FIXTURE': '1', 'LOGISTICS_REMARKABLE_CAPTURE': '1'}))
    adb(
        'shell',
        'am',
        'start',
        '-n',
        BUNDLE + '/org.beeware.android.MainActivity',
        '--es',
        'org.beeware.ENVIRON',
        env,
    )


def _capture_browse_screen_once(adb, proof, labels):
    """Screenshot the tablet browser once it lists the fixture notebook, then tell the app it was seen."""
    if ('Fixture notebook' in labels and any('Drawings' in label for label in labels)
            and not (proof / 'browse.png').exists()):
        (proof / 'browse.png').write_bytes(screenshot(adb))
        adb('shell', 'run-as', BUNDLE, 'touch', DEVICE_PROOF + '/notebook-visible')


def _answer_prompts(adb, proof, peer, nodes, labels, approvals, decline):
    """Answer each visible, not yet answered prompt once, checking the trust prompt's fingerprint."""
    for title, button, screen_name in PROMPTS:
        if title not in labels or title in approvals:
            continue
        if button == 'Trust once' and not any(peer['fingerprint'] in label for label in labels):
            raise RuntimeError('The displayed fingerprint differs from the disposable peer.')
        if decline and button == 'Trust once':
            button = 'Cancel'
        control = next(node for node in nodes if node.get('text', '').casefold() == button.casefold())
        left, top, right, bottom = map(int, re.findall(r'\d+', control.get('bounds')))
        (proof / screen_name).write_bytes(screenshot(adb))
        adb('shell', 'input', 'tap', str((left + right) // 2), str((top + bottom) // 2))
        approvals.add(title)


def _verify_outcome(report, approvals, peer, proof, decline):
    """Assert the finished workflow matches the expected decline or download outcome."""
    if decline:
        if (
            report['success']
            or 'Connection cancelled' not in report.get('error', '')
            or approvals != {TRUST_PROMPT}
        ):
            raise AssertionError(report)
        (proof / 'declined.json').write_text(json.dumps({'declined': True, 'status': 'Connection cancelled'}))
        return
    if not report['success'] or report['member_sha256'] != peer['member_sha256'] or len(approvals) != 2:
        raise AssertionError(report)


def exercise_tablet_workflow(adb, proof, peer, *, decline=False):
    """Drive one native tablet retrieval through its prompts until the app publishes its result."""
    _launch_fixture_session(adb)
    deadline = time.monotonic() + 150
    approvals = set()
    while time.monotonic() < deadline:
        result = adb('exec-out', 'run-as', BUNDLE, 'cat', DEVICE_PROOF + '/result.json', check=False)
        report = completed_report(result)
        if report is not None:
            (proof / 'result.json').write_bytes(result.stdout)
            break
        xml = f'/data/local/tmp/remarkable-{proof.name}.xml'
        adb('shell', 'rm', '-f', xml)
        dump = adb('shell', 'uiautomator', 'dump', xml, check=False)
        if dump.returncode:
            continue
        raw = adb('exec-out', 'cat', xml, check=False).stdout
        try:
            nodes = list(ElementTree.fromstring(raw).iter('node'))
        except ElementTree.ParseError:
            time.sleep(0.3)
            continue
        (proof / 'latest-ui.xml').write_bytes(raw)
        labels = {node.get('text', '') for node in nodes}
        _capture_browse_screen_once(adb, proof, labels)
        _answer_prompts(adb, proof, peer, nodes, labels, approvals, decline)
        time.sleep(0.3)
    else:
        raise TimeoutError('The native tablet workflow did not finish.')
    _verify_outcome(report, approvals, peer, proof, decline)


def _verified_apk(build_receipt, expected_sha256):
    """Return ``(receipt, apk)`` once the passed build's APK matches the assigned hash."""
    receipt = json.loads(build_receipt.read_text())
    # The preset's retained copy survives turnover of the provider workspace.
    retained = build_receipt.with_name('android-build-1.apk')
    apk = retained if retained.is_file() else Path(receipt['apk'])
    with apk.open('rb') as file:
        if (
            receipt['status'] != 'passed'
            or receipt['apk_sha256'] != expected_sha256
            or hashlib.file_digest(file, 'sha256').hexdigest() != receipt['apk_sha256']
        ):
            raise ValueError('The APK differs from the successful build receipt.')
    return receipt, apk


def _adb_for(device, serial):
    """Return an adb runner bound to the leased emulator ``serial``."""
    def adb(*args, check=True):
        return subprocess.run(
            [device.adb, '-s', serial, *args], check=check, capture_output=True, timeout=90
        )
    return adb


def _exercise_pose(adb, output, peer, pose, size, errors):
    """Reset the app at one screen size, run the workflow and keep its screens and logcat."""
    proof = output / pose
    proof.mkdir()
    print('Running the ' + pose + ' fixture.', flush=True)
    adb('shell', 'am', 'force-stop', BUNDLE)
    adb('shell', 'wm', 'size', size)
    adb('shell', 'wm', 'density', '320')
    previous = [DEVICE_PROOF + '/' + name for name in ('result.json', 'notebook-visible', *SCREENS)]
    adb('shell', 'run-as', BUNDLE, 'rm', '-f', *previous)
    try:
        exercise_tablet_workflow(adb, proof, peer, decline=pose == 'decline')
    except (AssertionError, TimeoutError) as error:
        errors.append((pose, str(error)))
        (proof / 'last-screen.png').write_bytes(screenshot(adb))
        print(pose, str(error), flush=True)
    finally:
        for name in SCREENS:
            capture = adb('exec-out', 'run-as', BUNDLE, 'cat',
                          DEVICE_PROOF + '/' + name, check=False)
            if capture.stdout.startswith(b'\x89PNG'):
                (proof / name).write_bytes(capture.stdout)
        (proof / 'logcat.txt').write_bytes(
            adb('logcat', '-d', '-t', '1600', check=False).stdout
        )


def _remove_guest_app(adb, output):
    """Drop the port reverse and uninstall the app, proving both are gone."""
    adb('reverse', '--remove', REVERSE_PORT, check=False)
    reverse = adb('reverse', '--list').stdout.decode()
    adb('shell', 'am', 'force-stop', BUNDLE)
    adb('uninstall', BUNDLE)
    assert BUNDLE not in adb('shell', 'pm', 'list', 'packages', BUNDLE).stdout.decode()
    assert REVERSE_PORT not in reverse
    (output / 'guest-cleanup.json').write_text(
        json.dumps({'app_removed': True, 'reverse_removed': True})
    )


def _record_emulator_retirement(device, directory, output):
    """Once the emulator lease is retired, wait for adb to drop its serial and record the cleanup."""
    removed = device.workspace / 'removed-lease.json'
    if not removed.is_file():
        return
    lease = json.loads(removed.read_text())
    deadline = time.monotonic() + 15
    while any(
        line.split()[:1] == [lease['serial']] for line in device.invoke('devices').splitlines()
    ):
        if time.monotonic() >= deadline:
            raise RuntimeError('ADB still lists the retired guest serial.')
        time.sleep(0.25)
    (output / 'cleanup.json').write_text(
        json.dumps(
            {
                'lease_retired': not device.marker.exists(),
                'serial': lease['serial'],
                'adb_serial_removed': True,
                'owned_avd_removed': not (device.workspace / 'avds').exists(),
                'guest_user_removed': not (device.workspace / 'user').exists(),
                'scratch': str(directory),
            },
            indent=2,
        )
    )


def check_remarkable_workflow(build_receipt, output, expected_sha256):
    """Run the decline/phone/tablet reMarkable workflows of a passed APK on an owned emulator."""
    receipt, apk = _verified_apk(build_receipt, expected_sha256)
    output.mkdir(parents=True, exist_ok=False)
    options, _ = manager_settings.settings(ROOT / 'mobile_build')
    with scratch(ROOT) as directory:
        env = dict(JAVA_HOME=options['tools.java'])
        device = AndroidEmulator(options['tools.android_sdk'], directory / 'device', environment=env)
        try:
            values = load(ROOT)
            record = device.start(android_image(values), values['android_model'])
            device.verify(record)
            adb = _adb_for(device, record['serial'])
            (output / 'device.json').write_text(
                json.dumps(
                    {
                        'apk_sha256': receipt['apk_sha256'],
                        'image': android_image(values),
                        'model': values['android_model'],
                        'serial': record['serial'],
                    },
                    indent=2,
                )
            )
            adb('install', str(apk))
            with loopback_ssh_peer(directory, output) as peer:
                adb('reverse', REVERSE_PORT, f'tcp:{peer["port"]}')
                try:
                    errors = []
                    for pose, size in POSES:
                        _exercise_pose(adb, output, peer, pose, size, errors)
                    if errors:
                        raise RuntimeError(errors)
                finally:
                    _remove_guest_app(adb, output)
        finally:
            device.cleanup()
            _record_emulator_retirement(device, directory, output)
    if directory.exists():
        raise RuntimeError('Managed scratch still exists after the Android probe.')


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build_receipt', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--expect-sha256', required=True, help='SHA-256 of the assigned build')
    args = parser.parse_args()
    check_remarkable_workflow(args.build_receipt, args.output, args.expect_sha256)


if __name__ == '__main__':
    main()
