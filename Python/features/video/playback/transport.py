"""Revocable loopback range transport. No plaintext staging or directory serving."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import ExitStack, contextmanager
from queue import Queue, Empty, Full
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from select import select
from selectors import EVENT_READ, DefaultSelector
from socket import SHUT_RDWR, socket, socketpair
from socketserver import TCPServer
import sys
from commonUtils.runtime.operations import OperationCancelled
from secrets import token_urlsafe
from threading import BoundedSemaphore, Event, Lock, Thread
from time import monotonic
from .buffering import DEFAULT_BUFFERING


def byte_range(value, size):
    if value is None:
        return 0, size - 1
    if not value.startswith('bytes=') or ',' in value:
        raise ValueError('One byte range is required.')
    left, separator, right = value[6:].partition('-')
    if not separator or (not left and not right):
        raise ValueError('Invalid byte range.')
    if left and (not left.isascii() or not left.isdecimal()):
        raise ValueError('Invalid range start.')
    if right and (not right.isascii() or not right.isdecimal()):
        raise ValueError('Invalid range end.')
    if not left:
        count = int(right)
        if count <= 0:
            raise ValueError('Invalid suffix range.')
        return max(0, size - count), size - 1
    start, end = int(left), min(int(right), size - 1) if right else size - 1
    if start > end or start >= size:
        raise ValueError('Unsatisfiable byte range.')
    return start, end


@contextmanager
def read_ahead(stream, remaining, check, *, waiting=lambda active: None, stall_after=None, policy=DEFAULT_BUFFERING, stop_read=lambda: None):
    """Overlap remote fetches with decoder reads using a bounded queue.

    The caller keeps the stream alive until the producer has stopped. Queued
    plaintext remains memory-only and is checked again before publication.
    """
    stall_after = policy.stall_seconds if stall_after is None else stall_after
    pending, stopped, starved = Queue(maxsize=policy.read_ahead_chunks), Event(), Event()

    def set_waiting(active):
        if active != starved.is_set():
            starved.set() if active else starved.clear()
            waiting(active)

    def publish(value):
        while not stopped.is_set():
            try:
                pending.put(value, timeout=.05)
                return True
            except Full:
                pass
        return False

    def produce():
        left = remaining
        try:
            while left and not stopped.is_set():
                check()
                data = stream.read(min(policy.chunk_bytes, left))
                check()
                if not data:
                    raise OSError('Incomplete video range.')
                left -= len(data)
                if not publish(data):
                    return
            publish(None)
        except Exception as error:
            publish(error)

    def consume():
        idle_since = monotonic()
        while True:
            check()
            try:
                value = pending.get(timeout=.05)
            except Empty:
                if monotonic() - idle_since >= stall_after:
                    set_waiting(True)
                continue
            check()
            set_waiting(False)
            idle_since = monotonic()
            if value is None:
                return
            if isinstance(value, Exception):
                raise value
            yield value

    worker = Thread(target=produce, name='video-read-ahead', daemon=True)
    worker.start()
    try:
        yield consume()
    finally:
        stopped.set()
        stop_read()
        set_waiting(False)
        worker.join()  # Never close a provider while its reader is still using it.
        while not pending.empty():
            pending.get_nowait()


class _VideoRequestSocket(socket):
    def recv_into(self, buffer, nbytes=0, flags=0):
        # A pending header read must wake even if shutdown does not make the
        # accepted socket readable. The server leaves its wake byte queued.
        readable, _, _ = select([self, self.wake_reader], [], [], self.gettimeout())
        if self.wake_reader in readable:
            raise ConnectionAbortedError('Video listener closed.')
        if not readable:
            raise TimeoutError('Video request read timed out.')
        return super().recv_into(buffer, nbytes, flags)


class VideoHTTPServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, address, handler):
        super().__init__(address, handler)
        with ExitStack() as opening:
            opening.callback(self.server_close)
            self._closing = Lock()
            self._stopping = Event()
            self._requests_lock = Lock()
            self._requests = set()
            self._wake_reader, self._wake_writer = socketpair()
            opening.enter_context(self._wake_reader)
            opening.enter_context(self._wake_writer)
            self._selector = opening.enter_context(DefaultSelector())
            self._selector.register(self.socket, EVENT_READ)
            self._selector.register(self._wake_reader, EVENT_READ)
            self.thread = Thread(target=self._serve, name='video-http-listener', daemon=True)
            self.thread.start()
            opening.pop_all()

    def server_bind(self):
        # HTTPServer resolves a display hostname even for a literal IP
        # bind. Keep startup independent of the system reverse-DNS resolver.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def _serve(self):
        while not self._stopping.is_set():
            # The wake socket is written only after admission has stopped.
            if self._selector.select() and not self._stopping.is_set():
                self._handle_request_noblock()

    def get_request(self):
        request, address = super().get_request()
        if sys.platform != 'win32':
            return request, address
        client = _VideoRequestSocket(request.family, request.type, request.proto, fileno=request.detach())
        client.wake_reader = self._wake_reader
        return client, address

    def process_request(self, request, address):
        with self._requests_lock:
            if not self._stopping.is_set():
                self._requests.add(request)
                try:
                    super().process_request(request, address)
                except BaseException:
                    self._requests.discard(request)
                    raise
                return
        self.shutdown_request(request)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            with self._requests_lock:
                self._requests.discard(request)

    def finish_request(self, request, address):
        try:
            super().finish_request(request, address)
        except ConnectionError:
            # A header or error response can race with socket shutdown.
            if not self._stopping.is_set():
                raise

    def handle_error(self, request, address):
        # socketserver would print the client and a full traceback: the video can be session-only,
        # and a provider or remux error can name it. Only the error's kind is reported.
        import sys
        print('Video request failed: ' + type(sys.exc_info()[1]).__name__, file=sys.stderr)

    def close(self):
        # Every caller must wait for the same drain before releasing a source.
        with self._closing:
            if self._stopping.is_set():
                return
            with self._requests_lock:
                self._stopping.set()
            self._wake_writer.sendall(b'\0')
            self.thread.join()
            self._selector.close()
            with self._requests_lock:
                requests = tuple(self._requests)
            for request in requests:
                # Interrupt network reads/writes. The handler still owns the
                # accepted socket and joins its read-ahead worker on unwind.
                try:
                    request.shutdown(SHUT_RDWR)
                except OSError:
                    pass  # The handler may have already closed this socket.
            try:
                self.server_close()
            finally:
                self._wake_reader.close()
                self._wake_writer.close()


class VideoTransport:
    """Expose only explicitly admitted resources under unguessable URLs.

    The transport stays on loopback even during renderer playback: VLC owns
    the receiver transport. Neither credentials nor storage paths reach VLC.
    """
    def __init__(self, content, *, waiting=lambda token, active: None, failed=lambda category: None):
        self.content = content
        self.waiting, self.failed = waiting, failed
        self.closed = Event()
        self.paused = Event()
        self.slots = BoundedSemaphore(4)
        self.range_lock = Lock()
        self.latest_range = None
        self.route = '/' + token_urlsafe(32) + '/video' + content.path[content.path.rfind('.'):].lower()
        self.resources = {self.route: content}
        transport = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def setup(self):
                super().setup()
                self.connection.settimeout(10)

            def log_message(self, *args):
                pass  # Capability URLs and private names must never enter logs.

            def do_HEAD(self):
                self.serve(False)

            def do_GET(self):
                self.serve(True)

            def serve(self, body):
                resource = transport.resources.get(self.path)
                if resource is None:
                    self.send_error(404)
                    return
                # AVI demuxers open replacement ranges before old requests have
                # finished unwinding their read-ahead workers. Queue that burst
                # instead of turning ordinary seeks into a playback-ending 503.
                transfer = body and getattr(resource, 'transfer_range', None)
                request_id = object()
                request_ended = Event()
                value = self.headers.get('Range')
                try:
                    requested = byte_range(value, resource.size)
                except (ValueError, OverflowError):
                    requested = None
                if transfer and requested is not None:
                    with transport.range_lock:
                        transport.latest_range = request_id
                def superseded():
                    return transfer and requested is not None and transport.latest_range is not request_id

                def retired():
                    return (request_ended.is_set() or transport.closed.is_set() or transport.paused.is_set()
                            or superseded())

                deadline = monotonic() + 10
                while not transport.slots.acquire(timeout=.05):
                    if retired():
                        self.send_error(403)
                        return
                    if monotonic() >= deadline:
                        if resource is transport.content:
                            transport.failed('busy')
                        self.send_error(503)
                        return
                provider_io = True
                try:
                    transport.check(resource)
                    if requested is None:
                        provider_io = False
                        self.send_response(416)
                        self.send_header('Content-Range', f'bytes */{resource.size}')
                        self.send_header('Content-Length', '0')
                        self.end_headers()
                        return
                    start, end = requested
                    # Open and seek before sending success. Credential failures
                    # must never turn into a successful response with zero bytes.
                    with (resource.open_request(retired) if transfer else resource.open()) as stream:
                        stream.seek(start)
                        provider_io = False
                        self.send_response(206 if value is not None else 200)
                        from mimetypes import guess_type
                        mime = guess_type(resource.path)[0] or 'application/octet-stream'
                        self.send_header('Content-Type', mime if resource is transport.content else 'application/octet-stream')
                        self.send_header('Content-Length', str(end - start + 1))
                        self.send_header('Accept-Ranges', 'bytes')
                        self.send_header('Cache-Control', 'no-store')
                        self.send_header('Connection', 'close')
                        if value is not None:
                            self.send_header('Content-Range', f'bytes {start}-{end}/{resource.size}')
                        self.end_headers()
                        self.close_connection = True
                        if not body:
                            return
                        remaining = end - start + 1
                        if getattr(resource, 'remote', False):
                            provider_io = True
                            token = object()
                            notify = (lambda active: transport.waiting(token, active)) if resource is transport.content else (lambda active: None)
                            def check_request():
                                if transfer and retired():
                                    raise OperationCancelled()
                                transport.check(resource, metadata=False)
                            with read_ahead(stream, remaining,
                                    check_request, waiting=notify,
                                    policy=getattr(resource, 'buffering', DEFAULT_BUFFERING),
                                    stop_read=request_ended.set) as chunks:
                                for data in chunks:
                                    check_request()
                                    provider_io = False
                                    self.wfile.write(data)
                                    provider_io = True
                            return
                        while remaining:
                            provider_io = True
                            transport.check(resource, metadata=False)
                            data = stream.read(min(256 * 1024, remaining))
                            transport.check(resource, metadata=False)
                            if not data:
                                raise OSError('Incomplete video range.')
                            provider_io = False
                            self.wfile.write(data)
                            remaining -= len(data)
                except (TimeoutError, ConnectionError):
                    if (provider_io and resource is transport.content and not
                            (transport.closed.is_set() or transport.paused.is_set() or superseded())):
                        transport.failed('read')
                    self.close_connection = True
                except OperationCancelled:
                    self.close_connection = True
                except (OSError, ValueError, PermissionError) as error:
                    if (resource is transport.content and not
                            (transport.closed.is_set() or transport.paused.is_set() or superseded())):
                        transport.failed('access' if isinstance(error, PermissionError) else
                                         'changed' if isinstance(error, ValueError) else 'read')
                    self.close_connection = True
                finally:
                    transport.slots.release()

        self.server = VideoHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = self.server.thread

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server.server_port}{self.route}'

    def check(self, resource=None, *, metadata=True):
        if self.closed.is_set() or self.paused.is_set():
            raise PermissionError('Video transport is suspended.')
        # Revision validation belongs at range admission/open, and the provider
        # validates each remote range. Per-chunk metadata requests serialize
        # cloud RTTs ahead of every 256 KiB write and can starve the decoder.
        self.content.check() if metadata or not getattr(self.content, 'remote', False) else self.content.check_access()
        if resource is not None and resource is not self.content:
            resource.check() if metadata or not getattr(resource, 'remote', False) else resource.check_access()

    def add_subtitle(self, resource):
        self.check(resource)
        route = '/' + token_urlsafe(32) + '/subtitle' + resource.path[resource.path.rfind('.'):].lower()
        self.resources[route] = resource
        return f'http://127.0.0.1:{self.server.server_port}{route}'

    def suspend(self):
        self.paused.set()

    def resume(self):
        self.content.check_access()
        self.paused.clear()

    def close(self):
        self.closed.set()
        self.server.close()
