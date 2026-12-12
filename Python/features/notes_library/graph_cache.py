"""Persistent per-library cache that lets the graph reopen quickly.

The graph's slow part is reading every note to find its links, tags and
properties. ConnectionIndex already keeps that metadata in memory, keyed by
each file's revision. This cache saves it, and the last settled node
positions, in the app's private cache folder. On the next open the index is
seeded from it: unchanged files reuse their saved metadata and only changed
files are read again, because a changed file has a different revision. The
graph also starts in its previous arrangement instead of a fresh layout.

The cache lives outside the library, so it never adds files to a synced vault
or needs write access there. Encrypted or credential-protected libraries are
not cached, since saving their metadata would put note names, links and
properties on disk in plain form. Shared by desktop and mobile.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
import json
import zlib

VERSION = 1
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


def cache_path(library):
    """Return this library's cache file, or None when it must not be cached."""
    try:
        from commonUtils.filesystem.storage import cache_directory
        from services.documents.progress_identity import progress_source
        identity, protected, _ = progress_source(library.provider, library.root or ".")
    except Exception:
        return None
    if protected is not None or not identity or identity[0] != "local":
        return None
    key = sha256(json.dumps(identity, default=str).encode()).hexdigest()
    try:
        return cache_directory() / "NotesGraph" / (key + ".json.z")
    except Exception:
        return None


class GraphCache:
    """Load once when the graph opens; save from the graph's worker thread."""

    def __init__(self, library):
        self.library = library
        self.path = cache_path(library)
        self.positions = {}

    def load(self):
        """Seed the connection index; return saved positions (id -> [x, y])."""
        if self.path is None:
            return {}
        try:
            data = json.loads(zlib.decompress(self.path.read_bytes()))
            if data.get("version") != VERSION or data.get("root") != self.library.root:
                return {}
            rows = [(path, _decode(revision), _decode(value))
                    for path, revision, value in data.get("notes", ())]
            positions = {key: value for key, value in data.get("positions", {}).items()
                         if isinstance(value, list) and len(value) == 2
                         and all(isinstance(v, (int, float)) for v in value)}
        except (OSError, ValueError, TypeError, zlib.error):
            return {}
        self.library.connection_index.seed(rows)
        self.positions = positions
        return positions

    def save(self, *, positions=None):
        if self.path is None:
            return
        if positions is not None:
            self.positions = positions
        notes = []
        for path, revision, value in self.library.connection_index.export():
            try:
                notes.append([path, _encode(revision), _encode(value)])
            except _Unsupported:
                continue
        data = json.dumps(dict(version=VERSION, root=self.library.root, notes=notes,
                               positions=self.positions), separators=(",", ":")).encode()
        if len(data) > MAX_BYTES:
            return
        try:
            from commonUtils.persistence import atomic_write_bytes
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            atomic_write_bytes(self.path, zlib.compress(data, 6), file_mode=0o600)
        except OSError:
            pass  # A cache is optional; the next open reads the library again.
