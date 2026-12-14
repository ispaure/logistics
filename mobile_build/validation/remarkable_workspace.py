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

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = 'io.github.ispaure.logisticsmobile'
DEVICE_PROOF = 'cache/remarkable-workspace-proof'
SCREENS = ('computer.png', 'notebook.png', 'destination.png')


@contextmanager
def fixture(directory, output):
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
            deadline = time.monotonic() + 120
            while not (directory / 'peer.json').is_file():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError('The loopback SSH fixture did not start.')
                time.sleep(0.2)
            peer = json.loads((directory / 'peer.json').read_text())
            (output / 'peer.json').write_text(json.dumps(peer, indent=2))
            yield peer
        finally:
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


def completed_report(result):
    # ADB exec-out can return zero and put run-as/cat diagnostics in stdout.
    try:
        value = json.loads(result.stdout)
    except (ValueError, UnicodeError):
        return None
    if result.returncode == 0 and isinstance(value, dict) and type(value.get('success')) is bool:
        return value
    return None


def check_form(adb, proof, peer, *, decline=False):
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
        if ('Fixture notebook' in labels and any('Drawings' in label for label in labels)
                and not (proof / 'browse.png').exists()):
            (proof / 'browse.png').write_bytes(adb('exec-out', 'screencap', '-p').stdout)
            adb('shell', 'run-as', BUNDLE, 'touch', DEVICE_PROOF + '/notebook-visible')
        for title, button in [
            ('Trust this tablet for this session?', 'Trust once'),
            ('Download to unencrypted storage?', 'OK'),
        ]:
            if title not in labels or title in approvals:
                continue
            if button == 'Trust once' and not any(peer['fingerprint'] in label for label in labels):
                raise RuntimeError('The displayed fingerprint differs from the disposable peer.')
            if decline and button == 'Trust once':
                button = 'Cancel'
            control = next(node for node in nodes if node.get('text', '').casefold() == button.casefold())
            left, top, right, bottom = map(int, re.findall(r'\d+', control.get('bounds')))
            (proof / ('trust.png' if 'tablet' in title else 'confirm.png')).write_bytes(
                adb('exec-out', 'screencap', '-p').stdout
            )
            adb('shell', 'input', 'tap', str((left + right) // 2), str((top + bottom) // 2))
            approvals.add(title)
        time.sleep(0.3)
    else:
        raise TimeoutError('The native tablet workflow did not finish.')
    if decline:
        if (
            report['success']
            or 'Connection cancelled' not in report.get('error', '')
            or approvals != {'Trust this tablet for this session?'}
        ):
            raise AssertionError(report)
        (proof / 'declined.json').write_text(json.dumps({'declined': True, 'status': 'Connection cancelled'}))
        return
    if not report['success'] or report['member_sha256'] != peer['member_sha256'] or len(approvals) != 2:
        raise AssertionError(report)


def run(build, output, expected_sha256):
    receipt = json.loads(build.read_text())
    # The preset's retained copy survives turnover of the provider workspace.
    retained = build.with_name('android-build-1.apk')
    apk = retained if retained.is_file() else Path(receipt['apk'])
    with apk.open('rb') as file:
        if (
            receipt['status'] != 'passed'
            or receipt['apk_sha256'] != expected_sha256
            or hashlib.file_digest(file, 'sha256').hexdigest() != receipt['apk_sha256']
        ):
            raise ValueError('The APK differs from the successful build receipt.')
    output.mkdir(parents=True, exist_ok=False)
    options, _ = manager_settings.settings(ROOT / 'mobile_build')
    with scratch(ROOT) as directory:
        env = dict(JAVA_HOME=options['tools.java'])
        device = AndroidEmulator(options['tools.android_sdk'], directory / 'device', environment=env)
        try:
            values = load(ROOT)
            record = device.start(android_image(values), values['android_model'])
            device.verify(record)

            def adb(*args, check=True):
                return subprocess.run(
                    [device.adb, '-s', record['serial'], *args], check=check, capture_output=True, timeout=90
                )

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
            with fixture(directory, output) as peer:
                adb('reverse', 'tcp:25222', f'tcp:{peer["port"]}')
                try:
                    errors = []
                    for pose, size in [('decline', '800x1600'), ('phone', '800x1600'), ('tablet', '1600x2400')]:
                        proof = output / pose
                        proof.mkdir()
                        print('Running the ' + pose + ' fixture.', flush=True)
                        adb('shell', 'am', 'force-stop', BUNDLE)
                        adb('shell', 'wm', 'size', size)
                        adb('shell', 'wm', 'density', '320')
                        previous = [DEVICE_PROOF + '/' + name for name in ('result.json', 'notebook-visible', *SCREENS)]
                        adb('shell', 'run-as', BUNDLE, 'rm', '-f', *previous)
                        try:
                            check_form(adb, proof, peer, decline=pose == 'decline')
                        except (AssertionError, TimeoutError) as error:
                            errors.append((pose, str(error)))
                            (proof / 'last-screen.png').write_bytes(adb('exec-out', 'screencap', '-p').stdout)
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
                    if errors:
                        raise RuntimeError(errors)
                finally:
                    adb('reverse', '--remove', 'tcp:25222', check=False)
                    reverse = adb('reverse', '--list').stdout.decode()
                    adb('shell', 'am', 'force-stop', BUNDLE)
                    adb('uninstall', BUNDLE)
                    assert BUNDLE not in adb('shell', 'pm', 'list', 'packages', BUNDLE).stdout.decode()
                    assert 'tcp:25222' not in reverse
                    (output / 'guest-cleanup.json').write_text(
                        json.dumps({'app_removed': True, 'reverse_removed': True})
                    )
        finally:
            device.cleanup()
            removed = device.workspace / 'removed-lease.json'
            if removed.is_file():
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
    if directory.exists():
        raise RuntimeError('Managed scratch still exists after the Android probe.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build_receipt', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--expect-sha256', required=True, help='SHA-256 of the assigned build')
    args = parser.parse_args()
    run(args.build_receipt, args.output, args.expect_sha256)
