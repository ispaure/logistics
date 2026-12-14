"""Bounded session-only parsed connections, shared by a library's documents."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from collections import OrderedDict, deque
from pathlib import PurePosixPath
from threading import Lock, RLock
from commonUtils.runtime.operations import check_cancelled
from ..core.documents import CANVAS
from services.documents.storage import document_operation

MAX_RETAINED = 8 * 1024 * 1024
MAX_RESOLUTIONS = 16384


class ConnectionIndex:
    def __init__(self, provider=None):
        self._lock, self._reading = RLock(), Lock()
        self._rows, self._bytes = OrderedDict(), 0
        self._closed = False
        self._generation = 0
        self._changes = deque(maxlen=64)
        self._watchers = set()
        self._inventory = None
        self._resolutions = {}
        self._unsubscribe = []
        if provider is not None:
            from services.documents.protection import document_protections

            for protection in document_protections(provider):
                release = protection.on_revoke(self.close)
                with self._lock:
                    if not self._closed:
                        self._unsubscribe.append(release)
                        continue
                release()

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

    def seed(self, rows):
        """Add saved (path, revision, value) rows without replacing live ones.

        note() reuses a row only while the file keeps that exact revision, so a
        saved row for a file changed since is simply read again.
        """
        with self._lock:
            if self._closed:
                return
            for path, revision, value in rows:
                if revision is None or path in self._rows or not isinstance(value, dict):
                    continue
                cost = len(repr(value).encode("utf-8")) * 2 + len(path.encode("utf-8")) + 384
                if self._bytes + cost > MAX_RETAINED or len(self._rows) >= 10000:
                    break
                value = dict(value, revision=revision)
                self._rows[path] = revision, value, cost
                self._bytes += cost

    def export(self):
        """Retained rows, oldest first, for a persistent cache."""
        with self._lock:
            return [(path, revision, value) for path, (revision, value, _cost) in self._rows.items()]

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

    def inventory(self, root, paths):
        """Reuse link resolutions only for the same checked, visible inventory."""
        inventory = root, frozenset(paths)
        with self._lock:
            if self._closed:
                return None
            if inventory != self._inventory:
                self._inventory = inventory
                self._resolutions.clear()
            return self._inventory

    def resolve(self, inventory, source, target, lookup, cancelled):
        # A relative link resolves the same way for every note in one directory.
        key = (str(PurePosixPath(source).parent), target)
        with self._lock:
            check_cancelled(lambda: self._closed or cancelled())
            if inventory is self._inventory and key in self._resolutions:
                return self._resolutions[key]
        result = lookup()
        with self._lock:
            check_cancelled(lambda: self._closed or cancelled())
            if inventory is self._inventory and len(key[0]) + len(target) <= 512:
                if len(self._resolutions) >= MAX_RESOLUTIONS:
                    self._resolutions.pop(next(iter(self._resolutions)))
                self._resolutions[key] = result
        return result

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self.invalidate()
            self._rows.clear()
            self._bytes = 0
            self._changes.clear()
            self._watchers.clear()
            self._inventory = None
            self._resolutions.clear()
            releases, self._unsubscribe = self._unsubscribe, []
        for release in releases:
            release()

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
        with self.reading(cancelled), document_operation(library.provider, cancelled):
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
                    self._rows.move_to_end(path)
                    return cached[1]
            if PurePosixPath(path).suffix.lower() in CANVAS:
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
                        self._bytes -= self._rows.popitem(last=False)[1][2]
                    self._rows[path] = before, value, cost
                    self._bytes += cost
            return value
