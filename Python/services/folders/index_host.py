"""Run the shared directory index in its own process.

Scanning is CPU-bound Python. In the GUI process it competes for the
interpreter lock with every Qt callback, so each repaint waits for the scanner
and the whole application stalls. This host runs the same durable job queue
(``IndexCoordinator.run``) with its own interpreter. The GUI process keeps
submitting, following and publishing priorities through the shared queue.

The host stops when its standard input closes, which also happens when the
GUI process exits or crashes. SQLite and the runner's OS lock make an abrupt
exit safe: interrupted work stays resumable for the next runner.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import sys
from threading import Event, Thread
from time import monotonic, time

from services.directory_index import ScanPolicy


class SharedHintPolicy(ScanPolicy):
    """Scheduling hints come from other processes' published priority folders."""

    def __init__(self, cache, **options):
        super().__init__(cache, **options)
        self._hints_read = 0.

    def _choose(self, jobs):
        now = monotonic()
        if self.coordinator is not None and now - self._hints_read >= .25:
            self._hints_read = now
            try:
                with self.coordinator._connection() as db:
                    rows = db.execute('SELECT participant,paths,updated FROM priorities WHERE participant!=?',
                                      (self.coordinator.participant,)).fetchall()
            except Exception:
                rows = None
            if rows is not None:
                import json
                hints = {}
                for participant, paths, updated in rows:
                    paths = tuple(Path(path) for path in json.loads(paths))
                    if paths:
                        # Convert the wall-clock publication time to this clock.
                        hints[participant] = now - max(.15, time() - updated), paths
                self.hints = hints
        return super()._choose(jobs)


def run(database, stop):
    from commonUtils.filesystem.index import DirectoryCache
    from commonUtils.filesystem.index.coordinator import IndexCoordinator
    from commonUtils.filesystem.index.store import directory_index_path
    # The default location also migrates a legacy index, as the GUI's cache does.
    default = Path(database).absolute() == directory_index_path().absolute()
    with (DirectoryCache() if default else DirectoryCache(database=database)) as cache:
        policy = SharedHintPolicy(cache, prioritize_refresh=True)
        coordinator = IndexCoordinator(cache, select_job=policy.select_job, should_yield=policy.should_yield)
        policy.coordinator = coordinator
        coordinator.run(stop.is_set)


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        print('usage: python -m services.folders.index_host DATABASE', file=sys.stderr)
        return 2
    # This process's output goes to a log beside the index. It cannot tell whether the app holds
    # session-only content, so it always withholds error text and keeps types and locations.
    from services import log_privacy
    log_privacy.install(lambda: True)
    stop = Event()

    def watch_parent():
        # EOF means the GUI closed our pipe: a normal stop, an exit or a crash.
        try:
            while sys.stdin.buffer.read(4096):
                pass
        finally:
            stop.set()

    Thread(target=watch_parent, name='Index host parent watch', daemon=True).start()
    run(Path(arguments[0]), stop)
    return 0


if __name__ == '__main__':
    sys.exit(main())
