"""Host side of the disposable Android ranged-download acceptance."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import ExitStack, contextmanager
from hashlib import file_digest, shake_256
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
from threading import Event
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch
from xml.etree import ElementTree

from mobile_build.validation.documents.download_recovery import (
    MIB, ROOT, FixtureRequestHandler, serve_in_background, serve_over_tls, write_localhost_certificate)

BUNDLE = 'io.github.ispaure.logisticsnotebookqa'
MAIN_ACTIVITY = BUNDLE + '/org.beeware.android.MainActivity'
SIZE = 20 * MIB + 137
STOP = 16 * MIB
CASES = ('session', 'saved', 'localcrypt')
UI_DUMP = '/data/local/tmp/recovery-ui.xml'


def file_hexdigest(path, algorithm='sha256'):
    with path.open('rb') as stream:
        return file_digest(stream, algorithm).hexdigest()


def stored_offset(logical, crypt):
    """Map a plaintext offset to its rclone crypt ciphertext offset (header plus one tag per 64 KiB)."""
    return 32 + logical + 16 * ((logical + 65535) // 65536) if crypt else logical


def recorded_ranges(server):
    """Return ``(offset, bytes sent)`` for each response body the fixture server streamed."""
    return [(start, sent) for start, sent, _ in server.counts]


def assert_contiguous_ranges(ranges, start, end, crypt):
    """Assert that ``ranges`` cover the stored bytes for ``start:end`` exactly once, in order."""
    cursor = stored_offset(start, crypt)
    for offset, length in ranges:
        if crypt and (offset, length) == (0, 32):
            continue  # The crypt provider revalidates the nonce on each open.
        assert offset == cursor and length > 0, ranges
        cursor += length
    assert cursor == stored_offset(end, crypt), ranges


class CheckpointRequestHandler(FixtureRequestHandler):
    """Fixture handler that, once armed, holds a response open at the stored checkpoint."""

    def send_body(self, start, stop, source, tag):
        checkpoint = getattr(self.server, 'stop', None)
        if not self.server.armed or checkpoint is None or not start <= checkpoint < stop:
            return super().send_body(start, stop, source, tag)
        # The response is already open. Deliver exactly the bytes the app
        # can persist, then hold the unread tail for the process boundary.
        super().send_body(start, checkpoint, source, tag)
        self.wfile.flush()
        self.server.blocked.set()
        self.server.release.wait(100)
        self.close_connection = True


def start_fixture_server(stack, certificate, key, payload, *, ranged):
    """Serve ``payload`` over TLS as a ranged (checksummed) or a restart-only WebDAV file."""
    server = ThreadingHTTPServer(('127.0.0.1', 0), CheckpointRequestHandler)
    stack.callback(server.server_close)
    name = 'selected.bin' if ranged else 'restart.bin'
    server.items = {'/' + name: (SIZE, 'qa-fixture', payload)}
    server.checksums = {'/' + name: file_hexdigest(payload, 'sha1')} if ranged else {}
    server.ranged = ranged
    server.counts = []
    server.armed = False
    server.blocked, server.release = Event(), Event()
    serve_over_tls(server, certificate, key)
    serve_in_background(stack, server)
    stack.callback(server.release.set)
    return server


def dump_ui_nodes(adb):
    """Return the current uiautomator nodes, or None while a dump is unavailable."""
    try:
        adb('shell', 'uiautomator', 'dump', UI_DUMP)
        xml = adb('exec-out', 'cat', UI_DUMP)
        return list(ElementTree.fromstring(xml).iter('node'))
    except (subprocess.CalledProcessError, ElementTree.ParseError):
        return None


def answer_restart_dialog(adb, title, accept, capture):
    """Tap the positive or negative button of the dialog titled ``title``; return its label."""
    deadline = monotonic() + 30
    labels = []
    while monotonic() < deadline:
        nodes = dump_ui_nodes(adb)
        if nodes is None:
            sleep(0.2)
            continue
        labels = [node.get('text') for node in nodes if node.get('text')]
        if title in labels:
            identity = 'android:id/button1' if accept else 'android:id/button2'
            button = next(node for node in nodes if node.get('resource-id') == identity)
            left, top, right, bottom = map(int, re.findall(r'\d+', button.get('bounds')))
            if not accept:
                capture('restart-prompt')
            adb('shell', 'input', 'tap', str((left + right) // 2), str((top + bottom) // 2))
            return button.get('text')
        sleep(0.2)
    raise AssertionError((title, labels))


@contextmanager
def android_fixture(workspace, output):
    """Yield the probe observer for one disposable Android download-recovery run."""
    if shutil.disk_usage(workspace).free < 12 * 1024**3:
        raise OSError('Insufficient free capacity for the disposable Android probe')
    with TemporaryDirectory(prefix='ranged-fixture-', dir=workspace) as directory:
        with prepared_fixture(Path(directory), output) as observe:
            yield observe


def trusted_bridge_overlay(root):
    """Return an environment patch that compiles a QA-only CA lookup into the Go bridge."""
    # Android c-shared Go starts with an empty environment. Add only a
    # private QA trust-file lookup to the disposable bridge compilation.
    extra = root / 'fixture_ca.go'
    extra.write_text(
        'package main\nimport "os"\nfunc init() { os.Setenv("SSL_CERT_FILE", '
        + json.dumps('/data/data/' + BUNDLE + '/cache/recovery/ca.pem')
        + ') }\n'
    )
    overlay = root / 'overlay.json'
    overlay.write_text(
        json.dumps({'Replace': {str(ROOT / 'mobile_build/rclone_bridge/fixture_ca.go'): str(extra)}})
    )
    return patch.dict(os.environ, GOFLAGS=(os.getenv('GOFLAGS', '') + ' "-overlay=' + str(overlay) + '"').strip())


def build_recovery_package(root, password, ranged, unsupported):
    """Write Recovery.zip and the crypt ciphertext in the desktop environment."""
    urls = {
        name: f'https://127.0.0.1:{server.server_port}/'
        for name, server in (('Ranged', ranged), ('Unsupported', unsupported))
    }
    subprocess.run(
        [ROOT / '.venv/bin/python', '-m', 'mobile_build.validation.documents.download_recovery_android', str(root)],
        cwd=ROOT,
        input=json.dumps(dict(password=password, urls=urls)),
        text=True,
        check=True,
        env=dict(os.environ, PYTHONPATH=str(ROOT / 'Python')),
    )


def publish_ciphertext(root, ranged):
    """Serve the crypt ciphertext from the ranged server and return its file."""
    (encrypted,) = (root / 'objects').iterdir()
    ranged.items['/objects/' + encrypted.name] = encrypted.stat().st_size, 'encrypted-fixture', encrypted
    ranged.checksums['/objects/' + encrypted.name] = file_hexdigest(encrypted, 'sha1')
    return encrypted


def assert_every_case_resumed(evidence):
    """Check each case resumed exactly the tail and the unsupported server sent no payload."""
    for mode, case in evidence['cases'].items():
        assert_contiguous_ranges(case['resumed_ranges'], STOP, SIZE, mode == 'localcrypt')
    assert (
        set(evidence['cases']) == set(CASES)
        and evidence['unsupported_payload_bytes'] == 0
    )


@contextmanager
def prepared_fixture(root, output):
    """Serve both fixtures and the probe configuration, yield the observer, then check the cases."""
    certificate, key, payload = root / 'ca.pem', root / 'key.pem', root / 'payload'
    seed = os.urandom(24)
    payload.write_bytes(shake_256(seed).digest(SIZE))
    expected_digest = file_hexdigest(payload)
    write_localhost_certificate(key, certificate)
    with ExitStack() as stack:
        stack.enter_context(trusted_bridge_overlay(root))
        ranged = start_fixture_server(stack, certificate, key, payload, ranged=True)
        unsupported = start_fixture_server(stack, certificate, key, payload, ranged=False)
        password = secrets.token_urlsafe(24)
        build_recovery_package(root, password, ranged, unsupported)
        encrypted = publish_ciphertext(root, ranged)
        config = dict(
            size=SIZE, stop=STOP, sha256=expected_digest, ciphertext_sha256=file_hexdigest(encrypted), password=password
        )
        (root / 'config.json').write_text(json.dumps(config))
        evidence = dict(
            expected_sha256=expected_digest,
            expected_ciphertext_sha256=config['ciphertext_sha256'],
            bytes=SIZE,
            checkpoint=STOP,
            cases={},
            controls=[],
        )
        observer = RecoveryObserver(root, output, ranged, unsupported, evidence)
        yield observer.observe
        assert_every_case_resumed(evidence)


class RecoveryObserver:
    """Drive only the leased QA package, recording the ranges across each process boundary."""

    def __init__(self, root, output, ranged, unsupported, evidence):
        self.root, self.output = root, output
        self.ranged, self.unsupported = ranged, unsupported
        self.evidence = evidence
        self.handled_tokens = set()
        self.mode = None
        self.can_stop = False
        self.command = None

    def adb(self, *args, check=True):
        process = subprocess.run([*self.command, *args], capture_output=True, check=check, timeout=35)
        return process.stdout.decode().strip() if process.returncode == 0 else ''

    def write_app_file(self, name, data):
        """Write ``data`` to the QA app's ``cache/recovery/name``."""
        subprocess.run([*self.command, 'shell', '-T', 'run-as', BUNDLE, 'tee', 'cache/recovery/' + name],
                       input=data, stdout=subprocess.DEVNULL, check=True, timeout=15)

    def save_evidence(self):
        (self.output / 'android-ranges.json').write_text(json.dumps(self.evidence, indent=2))

    def capture_screen(self, name):
        image = subprocess.check_output([*self.command, 'exec-out', 'screencap', '-p'], timeout=15)
        (self.output / (name + '.png')).write_bytes(image)

    def install_fixture(self, serial):
        """Reverse both server ports and copy the package, CA and probe configuration into the app."""
        self.adb('shell', 'run-as', BUNDLE, 'mkdir', '-p', 'cache/recovery')
        for server in (self.ranged, self.unsupported):
            port = 'tcp:' + str(server.server_port)
            self.adb('reverse', port, port)
        for name in ('Recovery.zip', 'ca.pem', 'config.json'):
            self.write_app_file(name, (self.root / name).read_bytes())
        self.evidence.update(serial=serial, android_sdk=self.adb('shell', 'getprop', 'ro.build.version.sdk'),
                             emulator=self.adb('shell', 'getprop', 'ro.kernel.qemu'),
                             abi=self.adb('shell', 'getprop', 'ro.product.cpu.abi'))
        self.save_evidence()

    def record_resumed_ranges(self):
        if self.mode:
            self.evidence['cases'][self.mode]['resumed_ranges'] = recorded_ranges(self.ranged)

    def arm_checkpoint(self, mode):
        """Start a case: hold the next ranged response open at the case's stored checkpoint."""
        self.record_resumed_ranges()
        assert mode in CASES and mode not in self.evidence['cases']
        self.mode = mode
        self.evidence['cases'][mode] = {}
        self.ranged.counts.clear()
        self.ranged.blocked.clear()
        self.ranged.release.clear()
        self.ranged.stop = stored_offset(STOP, mode == 'localcrypt')
        self.ranged.armed = True

    def force_stop_and_relaunch(self):
        """Kill the app at the held checkpoint, release the server and relaunch it to resume."""
        case = self.evidence['cases'][self.mode]
        case['initial_ranges'] = recorded_ranges(self.ranged)
        assert_contiguous_ranges(case['initial_ranges'], 0, STOP, self.mode == 'localcrypt')
        case['force_stopped_pid'] = int(self.adb('shell', 'pidof', BUNDLE))
        self.adb('shell', 'am', 'force-stop', BUNDLE)
        assert not self.adb('shell', 'pidof', BUNDLE, check=False)
        self.ranged.armed = self.can_stop = False
        self.ranged.counts.clear()
        self.ranged.release.set()
        self.write_app_file('phase', (self.mode + '-resume').encode())
        self.adb('shell', 'am', 'start', '-n', MAIN_ACTIVITY)
        self.save_evidence()

    def tap(self, request):
        if self.mode != 'session' and request['text'] == 'Resume':
            self.capture_screen(self.mode + '-restored')
        self.adb('shell', 'input', 'tap', str(request['x']), str(request['y']))
        self.evidence['controls'].append(request['text'])

    def answer_dialog(self, request):
        label = answer_restart_dialog(self.adb, request['title'], request['accept'], self.capture_screen)
        self.evidence['controls'].append([request['title'], label])

    def allow_stop(self, request):
        assert self.mode == request['mode']
        self.can_stop = True

    def handle_request(self, request):
        """Perform one action the probe asked for in ``action.json``."""
        handlers = {'tap': self.tap, 'dialog': self.answer_dialog,
                    'arm': lambda request: self.arm_checkpoint(request['mode']), 'can-stop': self.allow_stop}
        action = request['action']
        if action not in handlers:
            raise ValueError(action)
        handlers[action](request)

    def poll_probe(self):
        """Restart at a held checkpoint, or perform and acknowledge a new probe request."""
        if self.can_stop and self.ranged.blocked.is_set():
            self.force_stop_and_relaunch()
            return
        raw = self.adb('exec-out', 'run-as', BUNDLE, 'cat', 'cache/recovery/action.json', check=False)
        if raw.startswith('{'):
            request = json.loads(raw)
            token = request['token']
            if token not in self.handled_tokens:
                self.handle_request(request)
                self.handled_tokens.add(token)
                self.write_app_file('ack-' + token, b'ok')
                self.save_evidence()

    def observe(self, stage, emulator, device, output):
        """Probe-runner observer callback for the ``installed``, ``poll`` and ``result`` stages."""
        serial = device['serial']
        if not device.get('token') or not re.fullmatch(r'emulator-\d+', serial):
            raise ValueError('Download recovery requires an owned emulator lease.')
        self.command = [str(emulator.adb), '-s', serial]
        if stage == 'installed':
            self.install_fixture(serial)
        elif stage == 'result':
            self.record_resumed_ranges()
            self.evidence['unsupported_payload_bytes'] = sum(sent for _, sent in recorded_ranges(self.unsupported))
            self.save_evidence()
        elif stage == 'poll':
            self.poll_probe()


def write_recovery_package(root, settings):
    """The desktop environment owns WinZip AES and the independent rclone writer."""
    from commonUtils.archives.zip_access import open_archive
    from features.rclone.remote.executable import get_rclone_path

    rclone = get_rclone_path()
    obscure = subprocess.check_output([rclone, 'obscure', '-'], input=secrets.token_urlsafe(24), text=True).strip()
    objects = root / 'objects'
    objects.mkdir()
    with (root / 'payload').open('rb') as stream:
        subprocess.run(
            [rclone, '--config', os.devnull, 'rcat', 'Fixture:selected.bin'],
            stdin=stream,
            check=True,
            env=dict(
                os.environ,
                RCLONE_CONFIG_FIXTURE_TYPE='crypt',
                RCLONE_CONFIG_FIXTURE_REMOTE=str(objects),
                RCLONE_CONFIG_FIXTURE_PASSWORD=obscure,
            ),
        )
    with open_archive(root / 'Recovery.zip', 'w', password=settings['password']) as archive:
        for name, url in settings['urls'].items():
            vendor = 'owncloud' if name == 'Ranged' else 'other'
            archive.writestr(name + '.txt', f'[{name}]\ntype=webdav\nurl={url}\nvendor={vendor}\n')
        archive.writestr('Secret.txt', f'[Secret]\ntype=crypt\nremote=Ranged:objects\npassword={obscure}\n')


if __name__ == '__main__':
    write_recovery_package(Path(sys.argv[1]), json.load(sys.stdin))
