"""Socket and source retirement contracts for the two video HTTP listeners."""

from contextlib import closing, contextmanager, nullcontext
from http.client import HTTPConnection, IncompleteRead
from io import BytesIO
import json
from pathlib import Path
from selectors import DefaultSelector
from socket import create_connection
import sys
from threading import Event, Thread, enumerate as live_threads
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from commonUtils.testing.stages import TestStage
from features.video.playback.mobile.mkv import MKVStream
from features.video.playback.transport import VideoHTTPServer, VideoTransport


TEST_STAGE = TestStage.REGRESSION
DATA = b'0123456789'


class VideoHTTPListenerTests(unittest.TestCase):
    def start_owner(self, kind, *, enter_source=lambda: None, leave_source=lambda: None):
        revoked = Event()

        class Content:
            path, size, remote = 'movie.mkv', len(DATA), True

            def check(self):
                if revoked.is_set():
                    raise PermissionError('Revoked test source.')

            check_access = check

            @contextmanager
            def open(self):
                class Source(BytesIO):
                    def read(self, *args):
                        enter_source()
                        return super().read(*args)

                with Source(DATA) as source:
                    try:
                        yield source
                    finally:
                        leave_source()

        class Remux:
            def streamAddress(self):
                return '127.0.0.1'

            def alloc(self):
                return self

            def initWithPath(self, path, *, bounds):
                return self

            def renditionsJSON(self):
                return json.dumps(dict(boundaries=[0, 1000, 2000], defaultAudio=1, text=[],
                    audio=[dict(id=1, name='', codec='aac', channels=2, language='eng', configuration='EhA=')],
                    video=dict(codec='h264', configuration='AWQAHw==', width=640, height=360, frameRate=24)))

            def initializationForTrack(self, track):
                return DATA

            def fragment(self, index, *, track):
                try:
                    enter_source()
                    return DATA if index == 0 else DATA[::-1]
                finally:
                    leave_source()

        content = Content()
        if kind == 'loopback':
            owner = VideoTransport(content)
            stopped, path = owner.closed, owner.route
        else:
            objc = SimpleNamespace(ObjCClass=lambda name: Remux(), py_from_ns=lambda value: value)
            runtime = SimpleNamespace(autoreleasepool=nullcontext)
            self.enterContext(patch.dict(sys.modules, {'rubicon.objc': objc, 'rubicon.objc.runtime': runtime}))
            source_owner = SimpleNamespace(content=content, subtitles=[], allowed=lambda *, external: not revoked.is_set())
            owner = MKVStream(source_owner, Path(content.path), Event())
            stopped, path = owner.stopped, owner.route + 'video/segment-0.m4s'
        self.addCleanup(owner.close)
        return owner, path, revoked, stopped

    def request(self, owner, path, method='GET', byte_range=None):
        url = urlsplit(owner.url)
        with closing(HTTPConnection(url.hostname, url.port, timeout=3)) as connection:
            headers = {'Range': byte_range} if byte_range is not None else {}
            connection.request(method, path, headers=headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()

    def assert_retired(self, owner):
        self.assertFalse(owner.thread.is_alive())
        self.assertEqual(owner.server.socket.fileno(), -1)
        self.assertEqual(owner.server._wake_reader.fileno(), -1)
        self.assertEqual(owner.server._wake_writer.fileno(), -1)
        self.assertFalse(owner.server._requests)
        with self.assertRaises(ConnectionRefusedError):
            with create_connection(owner.server.server_address, timeout=3):
                self.fail('Listener still accepts connections after close.')

    def assert_disconnected(self, client):
        try:
            self.assertEqual(client.recv(1), b'')
        except ConnectionResetError:
            pass

    def test_idle_wait_only_returns_for_close(self):
        for kind in ('loopback', 'hls'):
            with self.subTest(kind=kind):
                listening, returned = Event(), Event()
                calls, ready_counts = [], []

                class ObservedSelector(DefaultSelector):
                    def select(self, timeout=None):
                        calls.append(timeout)
                        listening.set()
                        ready = super().select(timeout)
                        ready_counts.append(len(ready))
                        returned.set()
                        return ready

                with patch('features.video.playback.transport.DefaultSelector', ObservedSelector):
                    owner, _, _, _ = self.start_owner(kind)
                    self.assertTrue(listening.wait(2))
                    self.assertFalse(returned.wait(.2))
                    owner.close()
                    self.assertEqual(calls, [None])
                    self.assertEqual(ready_counts, [1])
                    self.assert_retired(owner)

    def test_close_before_listener_enters_wait(self):
        entered, release = Event(), Event()
        serve = VideoHTTPServer._serve

        def delayed_serve(server):
            entered.set()
            if release.wait(3):
                serve(server)

        with patch.object(VideoHTTPServer, '_serve', delayed_serve):
            owner, _, _, _ = self.start_owner('loopback')
            self.assertTrue(entered.wait(2))
            closer = Thread(target=owner.close)
            closer.start()
            try:
                self.assertTrue(owner.server._stopping.wait(2))
            finally:
                release.set()
                closer.join(3)
            self.assertFalse(closer.is_alive())
            owner.close()
            self.assert_retired(owner)

    def test_close_rejects_a_connection_between_accept_and_admission(self):
        owner, _, _, _ = self.start_owner('loopback')
        accepted, release = Event(), Event()
        admit = owner.server.process_request

        def delayed_admission(request, address):
            accepted.set()
            release.wait(3)
            admit(request, address)

        with patch.object(owner.server, 'process_request', side_effect=delayed_admission), \
                patch.object(owner.server, 'finish_request', wraps=owner.server.finish_request) as handled, \
                create_connection(owner.server.server_address, timeout=3) as client:
            self.assertTrue(accepted.wait(2))
            closer = Thread(target=owner.close)
            closer.start()
            try:
                self.assertTrue(owner.server._stopping.wait(2))
            finally:
                release.set()
                closer.join(3)
            self.assertFalse(closer.is_alive())
            self.assert_disconnected(client)
            handled.assert_not_called()
        self.assert_retired(owner)

    def test_close_interrupts_clients_with_incomplete_headers(self):
        for kind in ('loopback', 'hls'):
            with self.subTest(kind=kind):
                owner, path, _, _ = self.start_owner(kind)
                accepted = Event()
                admitted = owner.server.process_request
                clients = []

                def observe(request, address):
                    clients.append(request)
                    admitted(request, address)
                    if len(clients) == 3:
                        accepted.set()

                with patch.object(owner.server, 'process_request', side_effect=observe), \
                        patch.object(owner.server, 'handle_error') as logged, \
                        create_connection(owner.server.server_address, timeout=3) as first, \
                        create_connection(owner.server.server_address, timeout=3) as second, \
                        create_connection(owner.server.server_address, timeout=3) as third:
                    for client in (first, second, third):
                        client.sendall(f'GET {path} HTTP/1.1\r\n'.encode())
                    self.assertTrue(accepted.wait(2))
                    closer = Thread(target=owner.close)
                    closer.start()
                    closer.join(2)
                    self.assertFalse(closer.is_alive(), 'Close waited for clients to finish their headers.')
                    for client in (first, second, third):
                        self.assert_disconnected(client)
                    logged.assert_not_called()
                self.assertEqual([client.fileno() for client in clients], [-1, -1, -1])
                self.assert_retired(owner)

    def test_all_close_callers_wait_for_active_source_and_workers(self):
        for kind in ('loopback', 'hls'):
            with self.subTest(kind=kind):
                entered, release, left = Event(), Event(), Event()
                finished = [Event(), Event()]
                before = set(live_threads())

                def block():
                    entered.set()
                    release.wait(3)

                owner, path, _, stopped = self.start_owner(kind, enter_source=block, leave_source=left.set)

                def request():
                    try:
                        self.request(owner, path)
                    except (OSError, IncompleteRead):
                        pass  # Shutdown interrupts the connection before publication.

                def close(done):
                    owner.close()
                    if left.is_set():
                        done.set()

                client = Thread(target=request)
                client.start()
                closers = [Thread(target=close, args=(done,)) for done in finished]
                try:
                    self.assertTrue(entered.wait(2))
                    for closer in closers:
                        closer.start()
                    self.assertTrue(stopped.wait(2))
                    for closer in closers:
                        closer.join(.1)
                        self.assertTrue(closer.is_alive(), 'Close returned while a source read was active.')
                    if kind == 'hls':
                        self.assertIsNotNone(owner.remux)
                finally:
                    release.set()
                    client.join(3)
                    for closer in closers:
                        if closer.ident is not None:
                            closer.join(3)
                self.assertFalse(client.is_alive())
                self.assertTrue(all(done.is_set() for done in finished))
                self.assertEqual(set(live_threads()) - before, set())
                self.assert_retired(owner)
                if kind == 'hls':
                    self.assertIsNone(owner.remux)

    def test_hls_head_ranges_seek_and_grant_revocation(self):
        entered, release = Event(), Event()
        def block():
            entered.set()
            release.wait(3)

        owner, path, revoked, _ = self.start_owner('hls', enter_source=block)
        release.set()
        self.assertEqual(self.request(owner, owner.route + 'video.m3u8')[0], 200)
        for fragment, expected in ((0, DATA), (1, DATA[::-1]), (0, DATA)):
            segment = owner.route + f'video/segment-{fragment}.m4s'
            status, headers, data = self.request(owner, segment, byte_range='bytes=2-4')
            self.assertEqual((status, headers['Content-Range'], data), (206, 'bytes 2-4/10', expected[2:5]))
        self.assertEqual(self.request(owner, path, 'HEAD', 'bytes=-2')[::2], (206, b''))
        self.assertEqual(self.request(owner, path, byte_range='bytes=99-')[0], 416)

        entered.clear()
        release.clear()
        results = []
        # The last cached segment is 0. Request 1 to force a new remux read.
        target = owner.route + 'video/segment-1.m4s'
        client = Thread(target=lambda: results.append(self.request(owner, target)))
        client.start()
        try:
            self.assertTrue(entered.wait(2))
            revoked.set()
            self.assertEqual(self.request(owner, path, 'HEAD')[0], 404)
        finally:
            release.set()
            client.join(3)
        self.assertEqual([status for status, _, _ in results], [404])
        owner.close()
        self.assert_retired(owner)
