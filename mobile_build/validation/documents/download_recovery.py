"""Exercise selected-file recovery across actual process exits on managed local storage."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import asyncio
from contextlib import ExitStack
from hashlib import file_digest, sha1, sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote, unquote, urlsplit
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[3]
MIB = 1024 * 1024
FIXTURE_NAME = 'selected.bin'
PACKAGE_PASSWORD = 'public-generated-fixture'
LAST_MODIFIED = 'Tue, 10 Nov 2026 12:00:00 GMT'
# Exit status of a worker that killed itself at the requested checkpoint.
KILLED_AT_CHECKPOINT = 73
MODES = ('desktop-http', 'desktop-crypt', 'desktop-saved', 'desktop-unsupported',
         'native-local', 'native-crypt', 'native-plain', 'native-saved', 'native-unsupported')
# Native modes whose remote is the encrypted 'Secret' crypt remote.
NATIVE_CRYPT_MODES = ('native-crypt', 'native-local')
# Modes that also store an independently encrypted ciphertext copy.
CRYPT_MODES = (*NATIVE_CRYPT_MODES, 'desktop-crypt')
# Modes served by an ownCloud WebDAV fixture that advertises SHA-1 checksums.
CHECKSUM_MODES = ('native-plain', 'native-saved')


def fixture_blocks(seed, offset, length):
    """Yield the deterministic fixture bytes for ``seed`` from ``offset`` in 1 MiB blocks."""
    from Cryptodome.Cipher import AES
    # Counter-mode fixture bytes depend on every absolute block position,
    # including positions within a download range or encrypted data block.
    counter, skip = divmod(offset, AES.block_size)
    cipher = AES.new(sha256(seed.encode()).digest(), AES.MODE_CTR, nonce=b'', initial_value=counter)
    cipher.encrypt(bytes(skip))
    zeroes = bytes(MIB)
    while length:
        count = min(length, MIB)
        yield cipher.encrypt(zeroes[:count])
        length -= count


class FixtureRequestHandler(BaseHTTPRequestHandler):
    """Serve the fixture files over HTTP/WebDAV and record each streamed response.

    The server carries ``items`` (path -> (size, tag, source file or None)),
    ``checksums`` (path -> SHA-1), ``ranged`` and ``counts``, a list of
    ``[start, bytes sent, finished Event]`` entries, one per body response.
    """

    def log_message(self, *_):
        pass

    def requested_item(self):
        return self.server.items.get(unquote(urlsplit(self.path).path))

    def do_PROPFIND(self):
        path = unquote(urlsplit(self.path).path).rstrip('/')
        items = self.server.items
        prefix = path + '/'
        children = {prefix + key[len(prefix):].split('/')[0] for key in items if key.startswith(prefix)}
        if path not in items and not children:
            return self.send_error(404)
        paths = [path, *sorted(children)] if self.headers.get('Depth') != '0' else [path]
        body = ('<D:multistatus xmlns:D="DAV:">' + ''.join(map(self.propfind_response, paths))
                + '</D:multistatus>').encode()
        self.send_response(207)
        self.send_header('Content-Type', 'application/xml')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def propfind_response(self, key):
        """Describe one fixture file or collection as a WebDAV multistatus response."""
        items = self.server.items
        is_file = key in items
        kind = '<D:resourcetype/>' if is_file else '<D:resourcetype><D:collection/></D:resourcetype>'
        href = quote(key if is_file else key + '/')
        sha1_value = self.server.checksums.get(key)
        checksum = (f'<oc:checksums xmlns:oc="http://owncloud.org/ns"><oc:checksum>SHA1:{sha1_value}</oc:checksum></oc:checksums>'
                    if sha1_value else '')
        length = f'<D:getcontentlength>{items[key][0]}</D:getcontentlength>' if is_file else ''
        return (f'<D:response><D:href>{escape(href)}</D:href><D:propstat><D:prop>{kind}{length}'
                f'<D:getlastmodified>{LAST_MODIFIED}</D:getlastmodified>'
                f'{checksum}</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>')

    def do_HEAD(self):
        self.serve_path(include_body=False)

    def do_GET(self):
        self.serve_path(include_body=True)

    def serve_path(self, include_body):
        # The rclone HTTP backend discovers files from the root index before
        # Logistics opens its own conditional range reader for the selected file.
        if urlsplit(self.path).path != '/':
            return self.serve_file(include_body)
        body = ('<html><body>' + ''.join(
            f'<a href="{quote(key)}">{escape(key.lstrip("/"))}</a>' for key in self.server.items if key.count('/') == 1
        ) + '</body></html>').encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if include_body:
            self.wfile.write(body)

    def serve_file(self, include_body):
        """Answer a whole-file or single byte-range request, honouring If-Match."""
        item = self.requested_item()
        if item is None:
            return self.send_error(404)
        size, tag, source = item
        etag = '"' + tag + '"'
        if self.headers.get('If-Match', etag) != etag:
            return self.send_error(412)
        requested_range = self.headers.get('Range')
        start, end = 0, size-1
        if requested_range:
            match = re.fullmatch(r'bytes=(\d+)-(\d*)', requested_range)
            if not match:
                return self.send_error(416)
            start, end = int(match[1]), min(int(match[2] or end), end)
        self.send_response(206 if requested_range else 200)
        self.send_header('ETag', etag)
        self.send_header('Accept-Ranges', 'bytes' if self.server.ranged else 'none')
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('Last-Modified', LAST_MODIFIED)
        self.send_header('Content-Length', str(end-start+1))
        if requested_range:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.end_headers()
        if include_body:
            self.send_body(start, end + 1, source, tag)

    def send_body(self, start, stop, source, tag):
        """Stream bytes ``start:stop`` and record how many reached the socket."""
        if start == stop:
            return
        response = [start, 0, Event()]
        self.server.counts.append(response)
        try:
            with ExitStack() as stack:
                if source is None:
                    chunks = fixture_blocks(tag, start, stop - start)
                else:
                    stream = stack.enter_context(source.open('rb'))
                    stream.seek(start)
                    chunks = (stream.read(min(MIB, stop - offset)) for offset in range(start, stop, MIB))
                for block in chunks:
                    self.wfile.write(block)
                    response[1] += len(block)
        except OSError:
            # Killing a streaming client closes an unfinished HTTP response.
            # Keep the bytes sent before the disconnect for the probe report.
            pass
        finally:
            response[2].set()


def write_localhost_certificate(key, certificate):
    """Create a one-day self-signed certificate for 127.0.0.1."""
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
        '-subj', '/CN=localhost', '-addext', 'subjectAltName=IP:127.0.0.1', '-keyout', key, '-out', certificate],
        check=True, capture_output=True)


def serve_over_tls(server, certificate, key):
    """Wrap the fixture server's listening socket in server-side TLS."""
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certificate, key)
    server.socket = tls.wrap_socket(server.socket, server_side=True)


def serve_in_background(stack, server):
    """Serve on a thread that ``stack`` shuts down and joins on exit."""
    thread = Thread(target=server.serve_forever)
    thread.start()
    stack.callback(thread.join)
    stack.callback(server.shutdown)


# Worker side: one process that unlocks the fixture package and downloads or
# resumes the selected file, optionally dying at a byte checkpoint.

def exit_at_checkpoint(stop):
    """Return a progress callback that kills this process once ``stop`` bytes are done."""
    def progress(done):
        if stop > 0 and done >= stop:
            os._exit(KILLED_AT_CHECKPOINT)  # A real lost process, including live handles and locks.
    return progress


def run_recovery_worker(workspace, mode, stop):
    """Download in this process, resuming any interrupted job left by an earlier worker."""
    if mode.startswith('native'):
        return verify_native_recovery(Path(workspace), mode, stop)
    return verify_desktop_recovery(Path(workspace), mode, stop)


def fixture_device_vault(root):
    """Substitute only the hardware key lookup of the native credential vault."""
    import base64
    # The native vault and the production AES-GCM journal still run in
    # separate processes.
    key = (root/'fixture-device-key').read_bytes()
    return SimpleNamespace(unlock=lambda **_: dict(path=str(root/'credentials.bin'),
        id=sha256(key).hexdigest()[:32], key=base64.b64encode(key).decode()))


def verify_native_recovery(root, mode, stop):
    """Run the mobile download path through the Go bridge and print its JSON report."""
    from features.rclone.remote.access import NativeRemoteLocation
    from features.rclone.remote.mobile.cloud_bridge import CloudClient
    from features.rclone.remote.mobile.download_recovery import available_jobs, restored_destination
    from features.rclone.remote.mobile.downloads import RemoteDownload
    from features.rclone.mobile.service import native_service
    from features.rclone.localcrypt.mobile.resources import encrypted_storage
    from services.documents.collection_drive import CollectionFiles
    import base64
    accept_restart = stop == -1
    package = root / 'Fixture.zip'
    saved = mode == 'native-saved'
    client = CloudClient(library=str(root / 'bridge.dylib'), vault=fixture_device_vault(root) if saved else None)
    app = SimpleNamespace(private_root=root/'App', cloud_client=client)
    assert not available_jobs(app), 'locked transfer visible'
    if not saved or not client.restore(create=True):
        client.request('import', package=base64.b64encode(package.read_bytes()).decode(),
                       password=PACKAGE_PASSWORD, package_name=package.name, session_only=not saved)
    assert client.package_records[0]['saved'] == saved
    remote = 'Secret' if mode in NATIVE_CRYPT_MODES else 'Server'
    source = native_service(client).remotes.open(NativeRemoteLocation(remote))
    jobs = available_jobs(app)
    local = CollectionFiles(app.private_root)
    app.ordinary_file_roots = lambda: {'Local files': local}
    destination = (restored_destination(app, source, jobs[0][1]) if jobs else
                   encrypted_storage(app.private_root, client, remote) if mode == 'native-crypt' else local)
    controls = []
    progress = exit_at_checkpoint(stop)
    if jobs and not stop:
        resume_from_native_transfers(app, client, controls)
    elif mode == 'native-unsupported':
        if not restart_native_download(app, client, source, destination, accept_restart, controls):
            return
    else:
        RemoteDownload(source, FIXTURE_NAME, False).execute(client, destination, FIXTURE_NAME, lambda: False,
            lambda **v: progress(v['done']), root=app.private_root,
            resume_key=jobs[0][1]['id'] if jobs else None)
    assert not available_jobs(app)
    with destination.open(FIXTURE_NAME) as stream:
        digest = sha256()
        while block := stream.read(MIB):
            digest.update(block)
    print(json.dumps(dict(digest=digest.hexdigest(), restored=bool(jobs), accepted_restart=accept_restart,
                          controls=controls)))


def resume_from_native_transfers(app, client, controls):
    """Press Resume under Interrupted downloads in the mobile Transfers view."""
    from mobile_build.tests.support.app import mobile_app
    with mobile_app(root=app.private_root) as host:
        host.show_cloud(present=False)
        host.cloud_client = client
        host.show_workspaces()
        host.show_transfers()

        def controls_in(widget):
            yield widget
            for child in getattr(widget, 'children', ()):
                yield from controls_in(child)

        async def resume():
            surface = host.transfer_controller().transfer_view
            async with asyncio.timeout(5):
                while not surface.model.get('downloads'):
                    await asyncio.sleep(.01)
            widgets = list(controls_in(surface.native_fallback.history))
            assert any(getattr(widget, 'text', None) == 'Interrupted downloads' for widget in widgets)
            button = next(widget for widget in widgets if getattr(widget, 'text', None) == 'Resume')
            controls.extend(('Interrupted downloads', button.text))
            await button.on_press()
            assert host.transfer_complete, host.transfer_message
        host.loop.run_until_complete(resume())


def restart_native_download(app, client, source, destination, accept_restart, controls):
    """Answer the mobile restart-from-zero prompt; return False after printing a declined report."""
    from mobile_build.tests.support.app import mobile_app
    from features.rclone.remote.mobile.downloads import RemoteDownload
    import toga
    with mobile_app(root=app.private_root) as host:
        host.show_cloud(present=False)
        host.cloud_client = client
        host.show_workspaces()
        host.main_window._impl.dialog_responses['ConfirmDialog'] = [accept_restart]
        with patch.object(toga, 'ConfirmDialog', wraps=toga.ConfirmDialog) as dialog:
            completed = host.loop.run_until_complete(
                RemoteDownload(source, FIXTURE_NAME, False).complete(host, destination, FIXTURE_NAME))
            assert bool(completed) == accept_restart, host.transfer_message
            title, message = dialog.call_args.args
            assert not host.main_window._impl.dialog_responses['ConfirmDialog']
            if not accept_restart:
                print(json.dumps(dict(fallback=message, control=title)))
                return False
            controls.append(title)
    return True


def verify_desktop_recovery(root, mode, stop):
    """Run the desktop rclone download path and print its JSON report."""
    from features.rclone.credentials import application_session as session
    from features.rclone.remote.resources import RemoteResources
    from features.rclone.transfers.desktop_download_source import desktop_queue
    from features.rclone.transfers.remote_download import download_remote_item
    from features.rclone.remote.executable import get_rclone_path
    accept_restart = stop == -1
    package = root / 'Fixture.zip'
    config = root/'Fixture.session'
    try:
        RemoteResources(config, 'Server', binary=get_rclone_path())
    except ValueError:
        pass
    else:
        raise AssertionError('Locked source admitted')
    if mode == 'desktop-saved':
        config = root/'Fixture.conf'
    else:
        session.remember(config, session.read_package(package, PACKAGE_PASSWORD), package_path=package,
                         state_password=PACKAGE_PASSWORD, state_identity=sha256(package.read_bytes()).hexdigest())
    with patch('features.rclone.transfers.desktop_download_source.application_root', return_value=root/'App'), \
            patch('features.rclone.localcrypt.storage_locations.crypt_root', return_value=root/'LocalCrypt'):
        source = RemoteResources(config, 'Secret' if mode == 'desktop-crypt' else 'Server', binary=get_rclone_path())
        release = source.acquire()
        jobs = desktop_queue(source).jobs()
        controls = []
        progress = exit_at_checkpoint(stop)
        if (jobs and not stop) or mode == 'desktop-unsupported':
            if not complete_through_desktop_window(root, mode, config, source, jobs, accept_restart, controls):
                return
        else:
            download_remote_item(source, FIXTURE_NAME, root/FIXTURE_NAME, cancelled=lambda: False,
                progress=lambda stats: progress(stats['bytes']),
                resume_key=jobs[0]['id'] if jobs else None)
        assert not desktop_queue(source).jobs()
        release()
        with (root/FIXTURE_NAME).open('rb') as stream:
            print(json.dumps(dict(digest=file_digest(stream, 'sha256').hexdigest(), restored=bool(jobs),
                                  accepted_restart=accept_restart, controls=controls)))


def resume_from_desktop_menu(config, source, controls):
    """Trigger Resume under Interrupted downloads in a remote browser; return the view and its published list."""
    from features.rclone.remote.desktop.browser import RemoteBrowserView, RemoteLocation
    published = []
    view = RemoteBrowserView(RemoteLocation(config, source.remote), published=published.append)
    menu = view.menuBar().actions()[0].menu()
    menu.aboutToShow.emit()
    interrupted = next(a for a in menu.actions() if a.text() == 'Interrupted downloads')
    item = interrupted.menu().actions()[0]
    resume = next(a for a in item.menu().actions() if a.text() == 'Resume')
    controls.extend([interrupted.text(), resume.text()])
    resume.trigger()
    return view, published


def complete_through_desktop_window(root, mode, config, source, jobs, accept_restart, controls):
    """Resume from the browser menu or restart from byte zero in the progress window.

    Returns False after printing the report of a declined restart.
    """
    from time import monotonic, sleep
    from commonUtils.ui import pyside as qt
    from commonUtils.ui.tasks.process_progress import ProcessProgressWindow
    from features.rclone.transfers.desktop.progress import open_download_progress
    app = qt.QApplication.instance() or qt.QApplication([])

    def process_events_until(finished):
        while not finished() and monotonic() < deadline:
            app.processEvents()
            sleep(.01)

    if jobs:
        view, published = resume_from_desktop_menu(config, source, controls)
        window = next(w for w in app.topLevelWidgets() if isinstance(w, ProcessProgressWindow))
    else:
        window = open_download_progress(source, FIXTURE_NAME, root/FIXTURE_NAME, published=lambda dest: None)
    deadline = monotonic() + 600
    process_events_until(lambda: window.result is not None)
    assert window.result is not None, 'Timed out waiting for selected-file transfer'
    if mode == 'desktop-unsupported':
        button = next(b for b in window.findChildren(qt.QPushButton) if b.text() == 'Download from byte zero')
        if not accept_restart:
            print(json.dumps(dict(fallback=window.details.text(), control=button.text())))
            window.close()
            return False
        controls.append(button.text())
        button.click()
        restarted = next(w for w in app.topLevelWidgets() if isinstance(w, ProcessProgressWindow) and w is not window)
        process_events_until(lambda: restarted.result is not None)
        assert restarted.result and restarted.result.succeeded, restarted.details.text()
        restarted.close()
    else:
        assert window.result.succeeded and published == [root/FIXTURE_NAME], window.details.text()
        window.close()
        process_events_until(view.prepare_close)
        assert view.prepare_close()
        view.close()
    app.processEvents()
    return True


# Host side: serve the fixture, then run workers that die at checkpoints and
# resume, checking how many bytes crossed the wire for each process.

def publish_fixture(server, mode, size, seed):
    """Expose the plaintext fixture on ``server`` and return its expected SHA-256."""
    expected, checksum = sha256(), sha1()
    for block in fixture_blocks(seed, 0, size):
        expected.update(block)
        if mode in CHECKSUM_MODES:
            checksum.update(block)
    server.items = {'/'+FIXTURE_NAME: (size, seed, None)}
    server.checksums = {'/'+FIXTURE_NAME: checksum.hexdigest()} if mode in CHECKSUM_MODES else {}
    server.ranged = not mode.endswith('unsupported')
    server.counts = []
    return expected.hexdigest()


def build_native_bridge(root, mode):
    """Compile the Go bridge as a host shared library for native workers."""
    from logistics_build.locations import go_executable
    from mobile_build.cloud_build import run
    run(str(go_executable()), 'build', '-buildmode=c-shared', '-o', str(root/'bridge.dylib'), '.')
    if mode == 'native-saved':
        (root/'fixture-device-key').write_bytes(os.urandom(32))


def write_fixture_package(root, mode, url, *, rclone, webdav, server, seed, size):
    """Write the password-protected remote package (and the crypt ciphertext when needed)."""
    from commonUtils.archives.zip_access import open_archive
    with open_archive(root/'Fixture.zip', 'w', password=PACKAGE_PASSWORD) as archive:
        if webdav:
            archive.writestr('server.txt', f'[Server]\ntype=webdav\nurl={url}\nvendor={"owncloud" if server.checksums else "other"}\n')
        else:
            config = f'[Server]\ntype=http\nurl={url}\n'
            archive.writestr('server.txt', config)
            if mode == 'desktop-saved':
                (root/'Fixture.conf').write_text(config)
        if mode in CRYPT_MODES:
            password = subprocess.check_output([rclone, 'obscure', PACKAGE_PASSWORD], text=True).strip()
            archive.writestr('secret.txt', f'[Secret]\ntype=crypt\nremote=Server:objects\npassword={password}\n')
            stored = encrypt_fixture(root, rclone, password, seed, size)
            server.items['/objects/'+stored.name] = stored.stat().st_size, seed, stored


def encrypt_fixture(root, rclone, password, seed, size):
    """Encrypt the fixture with the desktop rclone CLI and return the ciphertext file."""
    # The desktop CLI produces the oracle ciphertext independently of the mobile reader.
    ciphertext = root/'objects'
    ciphertext.mkdir()
    env = dict(os.environ, RCLONE_CONFIG_FIXTURE_TYPE='crypt', RCLONE_CONFIG_FIXTURE_REMOTE=str(ciphertext),
               RCLONE_CONFIG_FIXTURE_PASSWORD=password)
    with subprocess.Popen([rclone, '--config', os.devnull, 'rcat', 'Fixture:'+FIXTURE_NAME],
                          stdin=subprocess.PIPE, env=env) as child:
        for block in fixture_blocks(seed, 0, size):
            child.stdin.write(block)
        child.stdin.close()
        if child.wait():
            raise RuntimeError('Fixture encryption failed.')
    stored, = ciphertext.iterdir()
    return stored


def worker_checkpoints(mode, size, native):
    """Byte checkpoints at which successive workers die; 0 completes and -1 accepts a restart."""
    if mode.endswith('unsupported'):
        return [0, -1]
    chunk = (4 if native else 16)*MIB
    first = (size*6//7//chunk)*chunk
    second = min(first + chunk, (size-1)//chunk*chunk)
    return list(dict.fromkeys([first, second, 0]))


def launch_worker(root, mode, stop, *, native, certificate):
    """Run one worker process to completion (or to its checkpoint exit)."""
    python = ROOT/('mobile_build/.venv/bin/python' if native else '.venv/bin/python')
    return subprocess.run([python, __file__, '--worker', str(root), '--mode', mode, '--stop', str(stop)],
        env=dict(os.environ, COMMONUTILS_STORAGE_ROOT=str(root/'commonutils'),
                 **({'RCLONE_CA_CERT': str(certificate)} if certificate else {}),
                 TOGA_BACKEND='toga_dummy', QT_QPA_PLATFORM='offscreen',
                 PYTHONPATH=os.pathsep.join([str(ROOT/'Python'), str(ROOT)])),
        capture_output=True, text=True)


def check_worker_outcome(root, step, child, *, stop, fetched, size, expected):
    """Check the durable job after a checkpoint exit, or the reported digest after completion."""
    if stop > 0:
        job, = (root/'App'/'DownloadQueue').glob('*/*.job')
        assert FIXTURE_NAME.encode() not in job.read_bytes()
        assert not (root/FIXTURE_NAME).exists()
        return
    report = json.loads(child.stdout.strip().splitlines()[-1])
    step.update(report)
    if 'fallback' in report:
        assert fetched == 0 and 'byte zero' in report['fallback']
    elif stop == -1:
        assert fetched == size and report['accepted_restart'] and report['digest'] == expected, step
    else:
        assert report['digest'] == expected and report['restored']


def check_transfer_volume(mode, step, *, previous, size, responses, native, webdav):
    """Check that a ranged worker fetched only the bytes after the previous checkpoint."""
    stop, fetched = step['stop'], step['fetched']
    end = stop or size
    if native and stop > 0:
        # An open native stream sends ahead of the durable checkpoint.
        # An interrupted TLS write can also omit one partially sent block.
        encrypted = mode in NATIVE_CRYPT_MODES
        payload_start = 32 + previous + previous // 65536 * 16 if encrypted else previous
        assert step['first_payload_range'] == payload_start, step
        wire_overhead = (((size-previous+65535)//65536)*16 if encrypted else 0) + 32*responses
        assert end-previous-MIB <= fetched <= size-previous+wire_overhead, step
    elif webdav:
        # One authenticated 16-byte tag per 64 KiB block plus bounded
        # header reads during range/version validation.
        sent_until = size if stop > 0 else end
        overhead = ((sent_until-previous+65535)//65536)*16 + 32*(responses+1)
        if not native:
            expected_start = 32 + previous + previous // 65536 * 16 if previous else 0
            assert step['first_payload_range'] == expected_start, step
        assert end-previous <= fetched <= sent_until-previous+overhead, step
    else:
        assert step['first_payload_range'] == previous, step
        if stop > 0:
            assert end-previous <= fetched <= size-previous, step
        else:
            assert fetched == end-previous, step


def exercise_recovery_across_exits(root, size, mode):
    """Serve the fixture and run killed and resuming workers; return the receipt."""
    from features.rclone.remote.executable import get_rclone_path
    server = ThreadingHTTPServer(('127.0.0.1', 0), FixtureRequestHandler)
    native = mode.startswith('native')
    seed = os.urandom(16).hex()
    expected = publish_fixture(server, mode, size, seed)
    with ExitStack() as stack:
        stack.callback(server.server_close)
        certificate = root / 'ca.pem'
        rclone = str(get_rclone_path())
        webdav = native or mode == 'desktop-crypt'
        if native:
            key = root/'key.pem'
            write_localhost_certificate(key, certificate)
            serve_over_tls(server, certificate, key)
        if native:
            build_native_bridge(root, mode)
        url = f'{"https" if native else "http"}://127.0.0.1:{server.server_port}/'
        write_fixture_package(root, mode, url, rclone=rclone, webdav=webdav, server=server, seed=seed, size=size)
        serve_in_background(stack, server)
        receipt = dict(mode=mode, size=size, expected_sha256=expected, processes=[])
        for stop in worker_checkpoints(mode, size, native):
            server.counts = []
            child = launch_worker(root, mode, stop, native=native, certificate=certificate if native else None)
            if child.returncode != (KILLED_AT_CHECKPOINT if stop > 0 else 0):
                raise RuntimeError(child.stderr[-2000:] + child.stdout[-500:])
            responses = list(server.counts)
            for _, _, ended in responses:
                assert ended.wait(5), 'The fixture response stayed open after the worker exited.'
            fetched = sum(sent for _, sent, _ in responses)
            step = dict(exit=child.returncode, stop=stop, fetched=fetched, ranges=len(responses),
                        first_payload_range=next((start for start, sent, _ in responses if sent > 32), None))
            receipt['processes'].append(step)
            check_worker_outcome(root, step, child, stop=stop, fetched=fetched, size=size, expected=expected)
            if not mode.endswith('unsupported'):
                previous = receipt['processes'][-2]['stop'] if len(receipt['processes']) > 1 else 0
                check_transfer_volume(mode, step, previous=previous, size=size, responses=len(responses),
                                      native=native, webdav=webdav)
        return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', type=Path)
    parser.add_argument('--mode', required=True, choices=MODES)
    parser.add_argument('--size', type=int, default=64*MIB + 137)
    parser.add_argument('--receipt', type=Path)
    parser.add_argument('--stop', type=int, default=0)
    args = parser.parse_args()
    if args.worker:
        return run_recovery_worker(args.worker, args.mode, args.stop)
    from logistics_build.build_retention import scratch
    if not args.receipt or args.size < 4*16*MIB:
        parser.error('Provide a receipt path and at least 64 MiB.')
    with scratch() as root:
        free = shutil.disk_usage(root).free
        copies = 2 if args.mode in CRYPT_MODES else 1
        if free < copies*args.size + 12*1024**3:
            raise OSError('Insufficient free space for the selected fixture.')
        receipt = exercise_recovery_across_exits(root, args.size, args.mode)
    receipt.update(free_before=free, scratch_removed=not root.exists())
    receipt['revision'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    receipt['clean_checkout'] = not subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT)
    assert receipt['scratch_removed']
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2)+'\n')
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()
