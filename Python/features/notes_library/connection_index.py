"""Bounded session-only parsed connections, shared by a library's documents."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from collections import deque
from pathlib import PurePosixPath
from threading import Lock, RLock
from commonUtils.runtime.operations import check_cancelled
from .notes import operation

MAX_RETAINED = 8 * 1024 * 1024


class ConnectionIndex:
    def __init__(self):
        self._lock, self._reading = RLock(), Lock()
        self._rows, self._bytes = {}, 0
        self._closed = False
        self._generation = 0
        self._changes = deque(maxlen=64)
        self._watchers = set()

    def watch(self, event):
        with self._lock:
            if not self._closed:
                self._watchers.add(event)

    def unwatch(self, event):
        with self._lock:
            self._watchers.discard(event)

    def invalidate(self, path=None):
        with self._lock:
            self._generation += 1
            self._changes.append((self._generation, path))
            for event in self._watchers:
                event.set()
            # Inventory changes revalidate revisions on the next scan. Retain
            # parsed metadata for unaffected files and evict removed names then.
            if path is not None and (previous := self._rows.pop(path, None)):
                self._bytes -= previous[2]

    def prune(self, admitted):
        with self._lock:
            for path in self._rows.keys() - admitted:
                self._bytes -= self._rows.pop(path)[2]

    def changes(self, since):
        with self._lock:
            if since is None or (self._changes and since < self._changes[0][0] - 1):
                return self._generation, None
            paths = {p for n, p in self._changes if n > since}
            return self._generation, None if None in paths else paths

    def files(self, library, *, visible, cancelled):
        from .catalog import Catalog

        catalog = Catalog(library, visible).scan(cancelled)
        return [catalog.file(path) for path in catalog.rows]

    def close(self):
        with self._lock:
            self._closed = True
            self.invalidate()
            self._rows.clear()
            self._bytes = 0
            self._changes.clear()
            self._watchers.clear()

    @contextmanager
    def reading(self, cancelled):
        # Coalesce simultaneous body reads without blocking UI retirement.
        while not self._reading.acquire(timeout=0.05):
            check_cancelled(lambda: self._closed or cancelled())
        try:
            check_cancelled(lambda: self._closed or cancelled())
            yield
        finally:
            self._reading.release()

    def note(self, library, path, *, entry=None, cancelled=lambda: False):
        from .catalog import canvas_content, markdown_metadata

        requested = cancelled
        cancelled = lambda: self._closed or library._links_closed or requested()
        with self.reading(cancelled), operation(library.provider, cancelled):
            check_cancelled(cancelled)
            # Completed inventory results already carry the provider's checked
            # revision. Name-only listings still require an individual stat.
            if entry is None or entry.get("revision") is None:
                entry = library.entry(path)
            before = entry.get("revision")
            with self._lock:
                generation = self._generation
                cached = self._rows.get(path)
                if before is not None and cached is not None and cached[0] == before:
                    return cached[1]
            if PurePosixPath(path).suffix.lower() == ".canvas":
                text, targets, size = canvas_content(library, path, cancelled)
                value = dict(
                    file_targets=targets,
                    targets=frozenset(),
                    size=size,
                    unreadable_text=text is None,
                    words=len((text or "").split()),
                    characters=len(text or ""),
                )
            else:
                try:
                    data = library.read(path, cancelled=cancelled)
                    value = markdown_metadata(data.decode("utf-8-sig"))
                    value["size"] = len(data)
                except UnicodeDecodeError:
                    value = dict(
                        targets=frozenset(),
                        words=0,
                        characters=0,
                        size=entry.get("size") or 0,
                        unreadable_text=True,
                    )
            value["revision"] = before
            check_cancelled(cancelled)
            # No note bodies are retained. Providers without revisions are read
            # afresh; changing files and invalidated scans never populate cache.
            cost = (
                len(repr(value).encode("utf-8")) * 2 + len(path.encode("utf-8")) + 384
            )
            after = library.entry(path).get("revision")
            if before != after:
                raise ValueError(
                    "A file changed during indexing. Refresh to use its new revision."
                )
            with self._lock:
                check_cancelled(cancelled)
                if (
                    generation == self._generation
                    and before is not None
                    and before == after
                    and cost <= MAX_RETAINED
                ):
                    previous = self._rows.pop(path, None)
                    if previous is not None:
                        self._bytes -= previous[2]
                    while self._rows and (
                        self._bytes + cost > MAX_RETAINED or len(self._rows) >= 10000
                    ):
                        self._bytes -= self._rows.pop(next(iter(self._rows)))[2]
                    self._rows[path] = before, value, cost
                    self._bytes += cost
            return value
