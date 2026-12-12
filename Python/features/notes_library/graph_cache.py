"""Persistent per-library cache that lets the graph reopen quickly.

The graph's slow part is reading every note to find its links, tags and
properties. ConnectionIndex already keeps that metadata in memory, keyed by
each file's revision. This cache saves it, the graph rows last shown and the
last settled node positions. On the next open the saved graph is drawn at
once, the index is seeded so only changed files are read again, and the
fresh scan then sends just what changed.

The cache lives in Location Data (services.location_data), never inside the
library, so it adds nothing to a synced vault. Encrypted and credential
locations are sealed with their credential key, like their directory index;
when no key is available nothing is saved. Shared by desktop and mobile.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import zlib

VERSION = 2
# Bound the saved file; a larger library keeps its most recent metadata only.
MAX_BYTES = 24 * 1024 * 1024


class _Unsupported(Exception):
    pass


def _encode(value):
    """JSON form that restores tuples, frozensets and sets exactly."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, tuple):
        return {"t": [_encode(v) for v in value]}
    if isinstance(value, (frozenset, set)):
        return {"f" if isinstance(value, frozenset) else "s": [_encode(v) for v in value]}
    if isinstance(value, list):
        return [_encode(v) for v in value]
    if isinstance(value, dict):
        if not all(isinstance(k, str) for k in value):
            raise _Unsupported
        return {"d": {k: _encode(v) for k, v in value.items()}}
    # Dates and other parsed property types are read again from the file.
    raise _Unsupported


def _decode(value):
    if isinstance(value, list):
        return [_decode(v) for v in value]
    if isinstance(value, dict):
        (kind, inner), = value.items()
        if kind == "t":
            return tuple(_decode(v) for v in inner)
        if kind == "f":
            return frozenset(_decode(v) for v in inner)
        if kind == "s":
            return {_decode(v) for v in inner}
        if kind == "d":
            return {k: _decode(v) for k, v in inner.items()}
        raise ValueError("Unknown cached value")
    return value


class GraphCache:
    """Load once when the graph opens; save from the graph's worker thread."""

    NAME = "graph.z"

    def __init__(self, library, *, root=None, app=None):
        from services.location_data import default_root, locate
        self.library = library
        self.positions, self.rows, self.ignores = {}, [], None
        self.location = None
        if root is False:
            return  # The host keeps no graph cache.
        from services.location_data import note
        try:
            self.location = locate(library.provider, library.root, root=root or default_root(), app=app)
        except Exception as error:
            note(f'graph cache unavailable: {type(error).__name__}: {error}')
            self.location = None
        else:
            note(f'graph cache for {type(library.provider).__name__}: '
                 + (f'{self.location.kind} location' if self.location is not None else 'not kept'))

    def load(self):
        """Seed the connection index; return saved positions (id -> [x, y])."""
        if self.location is None:
            return {}
        try:
            raw = self.location.read(self.NAME)
            if raw is None:
                return {}
            data = json.loads(zlib.decompress(raw))
            if data.get("version") not in (1, VERSION) or data.get("root") != self.library.root:
                return {}
            rows = [(path, _decode(revision), _decode(value))
                    for path, revision, value in data.get("notes", ())]
            positions = {key: value for key, value in data.get("positions", {}).items()
                         if isinstance(value, list) and len(value) == 2
                         and all(isinstance(v, (int, float)) for v in value)}
            shown = [row for row in data.get("rows", ()) if isinstance(row, dict) and isinstance(row.get("id"), str)]
            ignores = data.get("ignores")
        except (OSError, ValueError, TypeError, zlib.error, PermissionError):
            return {}
        self.library.connection_index.seed(rows)
        self.positions, self.rows = positions, shown
        self.ignores = ignores if isinstance(ignores, list) else None
        return positions

    def save(self, *, positions=None, rows=None, ignores=None):
        if self.location is None:
            return
        if positions is not None:
            self.positions = positions
        if rows is not None:
            self.rows = rows
        if ignores is not None:
            self.ignores = ignores
        notes = []
        for path, revision, value in self.library.connection_index.export():
            try:
                notes.append([path, _encode(revision), _encode(value)])
            except _Unsupported:
                continue
        data = json.dumps(dict(version=VERSION, root=self.library.root, notes=notes,
                               positions=self.positions, rows=self.rows, ignores=self.ignores),
                          separators=(",", ":"), default=str).encode()
        if len(data) > MAX_BYTES:
            data = json.dumps(dict(version=VERSION, root=self.library.root, notes=notes,
                                   positions=self.positions), separators=(",", ":")).encode()
            if len(data) > MAX_BYTES:
                return
        try:
            self.location.write(self.NAME, zlib.compress(data, 6))
        except (OSError, ValueError, PermissionError, RuntimeError):
            pass  # A cache is optional; the next open reads the library again.
