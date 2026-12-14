"""Session-owned graph feed. Provider I/O, parsing, diffs and encoding run off the UI thread."""

import json
import logging
import posixpath
import secrets
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from pkgutil import get_data
from threading import Condition, Event, Thread
from time import monotonic

from commonUtils.runtime.operations import OperationCancelled, check_cancelled
from services.documents.storage import DocumentResource

from .links.catalog import Catalog, allowed, canvas_content, markdown_scopes
from services.documents.storage import document_operation

CHUNK = 32 * 1024
log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def template():
    def asset(name):
        data = get_data(__package__, "graph_view/" + name)
        if data is None:
            raise ValueError("The packaged graph viewer could not be loaded.")
        return data.decode("utf-8")

    from services.web_assets import editor_chrome_css, smooth_zoom_script
    from services.documents.keymap import web_keys

    html = asset("view.html").replace("/*EDITOR_CHROME*/", editor_chrome_css(), 1)
    for name in ("query", "worker", "draw", "view"):
        code = asset(name + ".js")
        # The page script (not the worker) gets the editors' shared smooth zoom.
        if name == "draw":
            code = web_keys(__package__) + smooth_zoom_script() + "\n" + code
        html = html.replace("/* " + name + ".js */", code)
    return html


def graph_html(
    token, active=None, *, dark=None, reduced=False, mobile=False, host_chrome=False
):
    theme = "auto" if dark is None else "dark" if dark else "light"
    return (
        template()
        .replace("GRAPH_TOKEN", token)
        .replace("GRAPH_THEME", theme)
        .replace("GRAPH_LAYOUT", "mobile" if mobile else "desktop")
        # True: the host draws the whole header. An embedded mobile graph
        # keeps its filter and panel buttons together at the top of the page.
        .replace("GRAPH_CHROME", "host" if host_chrome is True else host_chrome or "page")
        .replace("GRAPH_REDUCED", json.dumps(bool(reduced)))
        .replace(
            "GRAPH_ACTIVE",
            json.dumps(active, ensure_ascii=True).replace("<", "\\u003c"),
        )
    )


def vault_exclusions(library, cancelled):
    """Read only the vault's explicit graph/search exclusions, under the provider lease."""
    path = posixpath.join(library.root, ".obsidian", "app.json")
    try:
        with DocumentResource(
            library.provider, path, independent=False, max_bytes=256 * 1024
        ) as resource:
            value = json.loads(resource.read(cancelled=cancelled))
    except (FileNotFoundError, NotADirectoryError):
        return []
    if not isinstance(value, dict):
        raise ValueError("Cannot read the vault exclusion settings.")
    patterns = value.get("userIgnoreFilters", [])
    if not isinstance(patterns, list) or any(not isinstance(s, str) for s in patterns):
        raise ValueError("Cannot read the vault exclusion settings.")
    return patterns


@dataclass
class GraphMessage:
    kind: str
    text: str
    last: bool


class GraphFeed:
    def __init__(self, library, visible=lambda path, **kw: True, *, cache_root=None, app=None):
        self.library, self.visible = library, visible
        self.cache_root, self.app = cache_root, app
        # Rows the view holds, saved so the next open can draw them at once.
        self._shown, self._ignores = {}, None
        self.token = secrets.token_hex(16)
        self._output = deque()
        self.stopped, self.wake = Event(), Event()
        self._lock = Condition()
        self._refresh = True
        self._restart = self._timeline = False
        self._text = self._scopes = False
        self._admitted = frozenset()
        self._layout = None  # Settled positions waiting to be saved.
        self._release = getattr(library.provider, "acquire", lambda: lambda: None)()
        library.connection_index.watch(self.wake)
        self.thread = Thread(target=self._run, name="Notes graph index", daemon=True)
        self.thread.start()

    def cancelled(self):
        return (
            self.stopped.is_set()
            or self.library._links_closed
            or getattr(self.library.provider, "closed", False) is True
        )

    def openable(self, path):
        with self._lock:
            return (
                not self.cancelled()
                and isinstance(path, str)
                and path in self._admitted
                and allowed(self.library, path, self.visible)
            )

    def request(self, kind):
        with self._lock:
            if kind in ("refresh", "reload"):
                self._refresh = True
            if kind == "reload":
                self._restart = True
            if kind in ("contents", "contexts"):
                self._text = True
            if kind == "contexts":
                self._scopes = True
            if kind == "timeline":
                self._timeline = True
        self.wake.set()

    def remember_layout(self, positions):
        """Keep the view's settled positions for the next open (saved off the UI thread)."""
        if not isinstance(positions, dict) or len(positions) > 200000:
            return
        positions = {key: [float(value[0]), float(value[1])] for key, value in positions.items()
                     if isinstance(key, str) and isinstance(value, list) and len(value) == 2
                     and all(isinstance(v, (int, float)) and v == v and abs(v) < 1e7 for v in value)}
        with self._lock:
            self._layout = positions
        self.wake.set()

    def _save_cache(self, cache):
        with self._lock:
            positions, self._layout = self._layout, None
        cache.save(positions=positions, rows=list(self._shown.values()), ignores=self._ignores)

    def close(self):
        self.stopped.set()
        self.library.connection_index.unwatch(self.wake)
        self.wake.set()
        with self._lock:
            self._admitted = frozenset()
            self._output.clear()
            self._lock.notify_all()

    def pop(self):
        with self._lock:
            if self.cancelled() or not self._output:
                return None
            message = self._output.popleft()
            self._lock.notify()
            return message

    def _send(self, kind, value):
        payload = json.dumps(
            value, ensure_ascii=True, separators=(",", ":"), default=str
        )
        for start in range(0, len(payload), CHUNK):
            message = GraphMessage(
                kind, payload[start : start + CHUNK], start + CHUNK >= len(payload)
            )
            with self._lock:
                while len(self._output) >= 4 and not self.cancelled():
                    self._lock.wait(0.1)
                check_cancelled(self.cancelled)
                self._output.append(message)

    def _rows(self, catalog, paths, *, bodies=False, scopes=False):
        batch, size = [], 0
        total, last_report = len(paths), monotonic()
        if bodies:
            self._progress("contents", done=0, total=total)
        for done, path in enumerate(paths, 1):
            check_cancelled(self.cancelled)
            row = catalog.rows[path]
            if bodies:
                now = monotonic()
                if now - last_report >= .25:
                    self._progress("contents", done=done - 1, total=total)
                    last_report = now
                if row["unreadable_text"]:
                    continue
                if row["kind"] == "note":
                    text = self.library.read(path, cancelled=self.cancelled).decode(
                        "utf-8-sig"
                    )
                elif row["kind"] == "canvas":
                    text = canvas_content(self.library, path, self.cancelled)[0] or ""
                else:
                    continue
                context = (
                    markdown_scopes(text) if scopes and row["kind"] == "note" else None
                )
                data = [path, text, context]
                size += len(text)
            else:
                data = self._row_data(catalog, path)
                self._shown[path] = data
            batch.append(data)
            if len(batch) >= 64 or size >= CHUNK:
                self._send("bodies" if bodies else "rows", batch)
                batch, size = [], 0
        if batch:
            self._send("bodies" if bodies else "rows", batch)

    def _row_data(self, catalog, path):
        """The row the view draws, in the form it arrives (and is cached) in."""
        row = catalog.rows[path]
        data = dict(
            id=path,
            path=posixpath.relpath(path, self.library.root or "."),
            kind=row["kind"],
            tags=row["tags"],
            properties=row["properties"],
            links=row["links"],
            missing=[
                posixpath.relpath(dest, self.library.root or ".")
                for _, dest in row["unresolved"]
            ],
            created=row["ctime"],
        )
        return json.loads(json.dumps(data, default=str))

    def _preview(self, cache):
        """Draw the saved graph before the library is scanned again."""
        rows = cache.rows
        if not rows:
            return None
        self._send("reset", cache.ignores or [])
        for start in range(0, len(rows), 256):
            self._send("rows", rows[start:start + 256])
        self._send("complete", {"bodies": False, "scopes": False})
        self._shown = {row["id"]: row for row in rows}
        self._ignores = cache.ignores
        return dict(self._shown)

    def _progress(self, phase, **counts):
        self._send("progress", dict(phase=phase, **counts))

    def _run(self):
        from .graph_cache import GraphCache

        catalog, generation, text_ready, scopes_ready = None, None, False, False
        cache = GraphCache(self.library, root=self.cache_root, app=self.app)
        try:
            # Saved metadata lets unchanged notes skip reading; saved positions
            # let the graph reopen in its last arrangement.
            positions = cache.load()
            if positions:
                self._send("positions", positions)
            preview = self._preview(cache)
            while not self.cancelled():
                with self._lock:
                    refresh, self._refresh = self._refresh, False
                    text_requested = self._text
                    scopes_requested = self._scopes
                    timeline, self._timeline = self._timeline, False
                    if self._restart:
                        catalog, text_ready, scopes_ready, self._restart = (
                            None,
                            False,
                            False,
                            False,
                        )
                stamp, changed = self.library.connection_index.changes(generation)
                if (
                    not refresh
                    and not timeline
                    and changed == set()
                    and text_requested == text_ready
                    and scopes_requested == scopes_ready
                    and catalog is not None
                ):
                    if self._layout is not None:
                        self._save_cache(cache)
                    self.wake.wait(0.25)
                    self.wake.clear()
                    continue
                try:
                    with document_operation(self.library.provider, self.cancelled):
                        full = refresh or changed is None or catalog is None
                        edits = (
                            None if full else catalog.update(changed, self.cancelled)
                        )
                        rescan = full or edits is None
                        if rescan:
                            replacement = Catalog(self.library, self.visible).scan(
                                self.cancelled, progress=self._progress
                            )
                            ignores = vault_exclusions(self.library, self.cancelled)
                            self._ignores = ignores
                            if catalog is None and preview is not None:
                                # Correct the saved graph in place: no reset,
                                # so the view keeps showing it while updating.
                                self._send("exclusions", ignores)
                                gone = list(preview.keys() - replacement.rows.keys())
                                self._send("remove", gone)
                                for path in gone:
                                    self._shown.pop(path, None)
                                edits = [path for path in replacement.rows
                                         if preview.get(path) != self._row_data(replacement, path)]
                                preview = None
                            elif catalog is None:
                                self._send("reset", ignores)
                                self._shown = {}
                                edits = replacement.rows.keys()
                            else:
                                self._send("exclusions", ignores)
                                gone = list(catalog.rows.keys() - replacement.rows.keys())
                                self._send("remove", gone)
                                for path in gone:
                                    self._shown.pop(path, None)
                                edits = [
                                    path
                                    for path, row in replacement.rows.items()
                                    if row != catalog.rows.get(path)
                                    or row["revision"] is None
                                ]
                            catalog = replacement
                            self._progress("building")
                        else:
                            # Backlinks are derived from outgoing edges in the worker.
                            edits = changed
                        if edits:
                            self._rows(catalog, edits)
                        new_search_data = (
                            text_requested != text_ready
                            or scopes_requested != scopes_ready
                        )
                        if text_requested and (edits or new_search_data):
                            self._rows(
                                catalog,
                                catalog.rows if new_search_data else edits,
                                bodies=True,
                                scopes=scopes_requested,
                            )
                            text_ready = True
                            scopes_ready = scopes_requested
                        if rescan or edits or new_search_data:
                            if rescan:
                                admitted = frozenset(catalog.rows)
                                with self._lock:
                                    if self.cancelled():
                                        return
                                    self._admitted = admitted
                            self._send(
                                "complete",
                                {"bodies": text_ready, "scopes": scopes_ready},
                            )
                            if rescan or edits:
                                # Persist freshly read metadata for the next open.
                                self._save_cache(cache)
                        if timeline:
                            self._send("timeline", self.chronology(catalog))
                except OperationCancelled:
                    return
                except (OSError, ValueError, ImportError, RuntimeError) as error:
                    catalog = None
                    # The view clears itself on error; the next scan starts afresh.
                    preview, self._shown = None, {}
                    text_ready = scopes_ready = False
                    with self._lock:
                        self._admitted = frozenset()
                    self._send("error", str(error))
                    # Wait for an explicit refresh after an incomplete scan.
                    while not self.cancelled():
                        self.wake.wait(0.25)
                        self.wake.clear()
                        with self._lock:
                            if self._refresh:
                                break
                generation = stamp
                self.wake.wait(0.25)
                self.wake.clear()
        except OperationCancelled:
            return
        except Exception:
            log.exception("Notes graph index stopped")
            try:
                self._send("error", "The graph index stopped. Close the graph and reopen it to try again.")
                with self._lock:
                    while self._output and not self.cancelled():
                        self._lock.wait(.1)
            except OperationCancelled:
                pass
        finally:
            if self._layout is not None and catalog is not None:
                try:
                    self._save_cache(cache)
                except Exception:
                    log.exception("Notes graph cache was not saved")
            with self._lock:
                self._output.clear()
                self._admitted = frozenset()
            self._release()

    def chronology(self, catalog):
        from services.documents.collection_drive import ordinary_index_provider

        provider = self.library.provider
        ordinary = ordinary_index_provider(provider)
        dated = []
        for path, row in catalog.rows.items():
            check_cancelled(self.cancelled)
            stamp = row["ctime"]
            if stamp is None and ordinary:
                try:
                    stamp = getattr(
                        provider.transfer_location(path).stat(), "st_birthtime", None
                    )
                except FileNotFoundError:
                    continue
            if stamp is not None:
                dated.append([path, stamp])
        return dated

    def script(self, message):
        return (
            "window.notesGraph?.receive("
            + json.dumps(self.token)
            + ","
            + json.dumps(message.kind)
            + ","
            + json.dumps(message.text)
            + ","
            + json.dumps(message.last)
            + ")"
        )
