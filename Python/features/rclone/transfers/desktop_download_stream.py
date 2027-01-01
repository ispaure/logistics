"""Bounded, cancellable stdout for one version-checked desktop download."""

from contextlib import contextmanager
from queue import Empty, Full, Queue
import subprocess
from threading import Event
from time import monotonic, sleep

from commonUtils.integrations.wrappers.cmdShellWrapper.binary import BinaryCommandError
from commonUtils.integrations.wrappers.cmdShellWrapper.process import ProcessSupervisor, get_process_group_kwargs
from commonUtils.runtime.platform.capabilities import Capability, require_capability
from features.rclone.credentials import application_session as session
from features.rclone.remote.failures import RemoteCommandError


class DownloadInterrupted(ConnectionError):
    """The source transport stopped before returning a complete range."""


def write_selection(stream, data, failures):
    try:
        with stream:
            stream.write(data)
    except (OSError, ValueError):
        failures.append(True)


class RcloneDownloadStream:
    def __init__(self, child, supervisor, check, selection):
        self.child = child
        self.check = check
        self.stopped = Event()
        self.blocks = Queue(maxsize=8)
        self.pending = b''
        self.diagnostics = bytearray()
        self.input_failures = []
        self.stdin = supervisor.start(write_selection, args=(child.stdin, selection, self.input_failures))
        supervisor.start(self._pump)
        self.stderr = supervisor.start(self._diagnostics)

    def _queue(self, block):
        while not self.stopped.is_set():
            try:
                self.blocks.put(block, timeout=.1)
                return
            except Full:
                continue

    def _pump(self):
        try:
            while not self.stopped.is_set() and (block := self.child.stdout.read(256 * 1024)):
                self._queue(block)
        except (OSError, ValueError):
            self._queue(DownloadInterrupted('The remote download stream was interrupted.'))
        finally:
            self._queue(None)

    def _diagnostics(self):
        try:
            while block := self.child.stderr.read(8192):
                self.diagnostics.extend(block)
                del self.diagnostics[:-65536]
        except (OSError, ValueError):
            pass

    def _next(self):
        deadline = monotonic() + 60
        while monotonic() < deadline:
            self.check()
            try:
                block = self.blocks.get(timeout=.1)
            except Empty:
                continue
            if isinstance(block, Exception):
                raise block
            return block
        raise TimeoutError('The remote download stopped sending data.')

    def _finish_process(self):
        deadline = monotonic() + 15
        while self.child.poll() is None or self.stderr.is_alive() or self.stdin.is_alive():
            self.check()
            if monotonic() >= deadline:
                raise TimeoutError('The remote download did not finish cleanly.')
            sleep(.02)
        self.check()
        if self.child.returncode:
            error = BinaryCommandError(self.child.returncode, bytes(self.diagnostics))
            raise RemoteCommandError(error) from None
        if self.input_failures:
            raise DownloadInterrupted('The remote download did not receive its complete file selection.')

    def read(self, count):
        data = bytearray()
        while len(data) < count:
            if not self.pending:
                self.pending = self._next()
                if self.pending is None:
                    self._finish_process()
                    raise DownloadInterrupted('The remote connection ended before the requested bytes arrived.')
            take = min(len(self.pending), count - len(data))
            data.extend(self.pending[:take])
            self.pending = self.pending[take:]
        return data

    def finish(self):
        if self.pending or self._next() is not None:
            raise ValueError('The remote download returned more data than requested.')
        self._finish_process()


@contextmanager
def open_rclone_stream(provider, path, offset, count, check):
    require_capability(Capability.SUBPROCESS, 'remote download')
    check()
    folder, _, name = provider.relative(path).rpartition('/')
    if not name or '\n' in name or '\r' in name:
        raise ValueError('Remote returned an invalid filename.')
    launched = session.launch(provider.context, f'{provider.remote}:{folder}', '', whole=True)
    if launched is None:
        raise ValueError('The remote credential session has ended.')
    environment, remote, _ = launched
    arguments = [str(provider.binary), '--config', session.NULL_CONFIG, '--log-level', 'ERROR',
                 '--retries', '1', '--low-level-retries', '3', '--contimeout', '15s', '--timeout', '30s',
                 'cat', '--files-from-raw', '-', '--offset', str(offset), '--count', str(count), '--', remote]
    child = subprocess.Popen(arguments, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, **get_process_group_kwargs())
    with ProcessSupervisor(child) as supervisor:
        stream = RcloneDownloadStream(child, supervisor, check, (name + '\n').encode())
        try:
            yield stream
        finally:
            stream.stopped.set()
