"""Host lifecycle for process-shared indexing, independent of browser ownership."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

from commonUtils.filesystem.index import directory_cache
from commonUtils.filesystem.index.coordinator import IndexCoordinator
from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operations import Operation
from services.directory_index import ScanPolicy, register, unregister

HOST_LOG_LIMIT = 1024 * 1024  # The index host's log is rotated past this many bytes.


class _PublishOnly:
    """The GUI publishes its own priorities; only the runner applies shared ones."""
    @staticmethod
    def set_priority_folders(owner, paths=()):
        pass


class IndexService(qt.QObject):
    """Host the process-shared index.

    With separate_process, scanning runs in ``services.folders.index_host`` so
    its CPU-bound Python never competes with Qt callbacks for this process's
    interpreter lock. A light thread here publishes this window's priority
    folders, relays activity and restarts the host; if the host keeps failing,
    the in-process runner takes over.
    """
    activity = qt.Signal(object)
    MAX_HOST_FAILURES = 3

    def __init__(self, *, separate_process=False):
        super().__init__()
        self.separate_process = separate_process
        self.host = None
        self.host_failures = []
        self.policy = ScanPolicy(directory_cache, prioritize_refresh=True)
        self.coordinator = IndexCoordinator(directory_cache, notify=self._activity,
                                            set_priority=self._set_priority,
                                            select_job=self.policy.select_job, should_yield=self.policy.should_yield)
        self.policy.coordinator = self.coordinator
        self.worker = Operation(lambda: (self._supervise() if self.separate_process else
                                         self.coordinator.run(self.worker.isInterruptionRequested)))

    def _activity(self, job):
        # A filename validation is not the browser's full metadata check.
        if not job.get('names_only'):
            self.activity.emit(job)

    def _start_host(self):
        root = Path(__file__).resolve().parents[2]
        environment = dict(os.environ)
        environment['PYTHONPATH'] = os.pathsep.join(
            filter(None, (str(root), environment.get('PYTHONPATH'))))
        log = directory_cache.database.with_suffix('.host.log')
        log.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            if log.stat().st_size > HOST_LOG_LIMIT:
                os.replace(log, log.with_suffix('.log.1'))  # One earlier log is kept, then dropped.
        except FileNotFoundError:
            pass
        with log.open('ab') as output:
            flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            return subprocess.Popen(
                [sys.executable, '-m', 'services.folders.index_host', str(directory_cache.database)],
                cwd=root, env=environment, stdin=subprocess.PIPE, stdout=output, stderr=output,
                close_fds=True, creationflags=flags)

    def _supervise(self):
        stopping = self.worker.isInterruptionRequested
        published = None
        while not stopping():
            if self.host is None or self.host.poll() is not None:
                if self.host is not None:
                    now = monotonic()
                    self.host_failures = [stamp for stamp in self.host_failures if now - stamp < 60] + [now]
                    if len(self.host_failures) >= self.MAX_HOST_FAILURES:
                        # Keep indexing available even if a helper cannot run here.
                        self.host = None
                        return self.coordinator.run(stopping)
                    sleep(min(5, .5 * 2 ** len(self.host_failures)))
                try:
                    self.host = self._start_host()
                except OSError:
                    self.host = None
                    return self.coordinator.run(stopping)
            with directory_cache._state_lock:
                current = {owner: paths for owner, paths in directory_cache._priority_folders.items()}
            if current != published:
                # Publish a newly focused folder now, not at the next 1 s tick.
                published = current
                self.coordinator._last_priority = 0.
            try:
                self.coordinator._priorities(_PublishOnly)
            except Exception:
                pass  # Hints are advisory; the runner still progresses.
            sleep(.1)
        self._stop_host()

    def _stop_host(self):
        host, self.host = self.host, None
        if host is None or host.poll() is not None:
            return
        try:
            host.stdin.close()  # The host finishes its transaction and exits.
            host.wait(10)
        except (OSError, subprocess.TimeoutExpired):
            host.terminate()
            try:
                host.wait(5)
            except subprocess.TimeoutExpired:
                host.kill()
                host.wait()

    def _set_priority(self, background):
        self.worker.setPriority(qt.QThread.Priority.LowPriority if background else qt.QThread.Priority.NormalPriority)

    def start(self):
        register(self.coordinator, self.policy)
        directory_cache.coordinator = self.coordinator
        directory_cache.shared_activity = self.activity
        self.worker.start(qt.QThread.Priority.LowPriority)

    def stop(self):
        unregister(self.coordinator)
        self.worker.requestInterruption()
        # The index closes its transaction/connection before another host takes
        # ownership. Never destroy a running QThread on event-loop shutdown.
        self.worker.wait()
        if directory_cache.coordinator is self.coordinator:
            directory_cache.coordinator = None
            directory_cache.shared_activity = None
