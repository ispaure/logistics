"""Notes Library playlists, saved in the library's .playlist folder with their playback checkpoints."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath
import posixpath
from threading import RLock
from time import time_ns
from uuid import uuid4

from commonUtils.runtime.resources.paths import resource_path
from services.documents.credential_state import sources
from services.documents.progress import _credential_revocation
from services.documents.progress_identity import progress_source
from services.documents.mutations import delete_document_tree
from services.documents.storage import DocumentResource, check_document_access, create_document_folder

from .notes import LIBRARY_MARKER, MARKDOWN

# Playlists live inside their library's own settings folder (.noteslibrary),
# so they follow it when it is moved, synced or copied, and a LocalCrypt
# library encrypts them like its notes. An Obsidian vault's .obsidian folder
# is never read or changed for this.
FOLDER = 'playlists'
MAX_PLAYLISTS = 100
MAX_ENTRIES = 200
MAX_NAME = 120
MAX_PATH = 4096
MAX_BYTES = 256 * 1024
# Playlists live in the library (often a synced share or LocalCrypt), so the
# reading position is saved every so often while speaking, and at once on
# pause, stop or close, rather than on every word.
CHECKPOINT_SECONDS = 30
_lock = RLock()
_memory = {}
_listeners = {}


@dataclass(frozen=True)
class PlaylistEntry:
    id: str
    path: str


@dataclass(frozen=True)
class Playlist:
    id: str
    name: str
    entries: tuple[PlaylistEntry, ...]
    active_id: str | None
    position: int
    revision: str
    observed: int
    scope: str
    bucket: str
    session_only: bool


def _identifier(value):
    return isinstance(value, str) and len(value) == 32 and all(char in '0123456789abcdef' for char in value)


def _name(name):
    name = name.strip()
    if not name or len(name) > MAX_NAME or any(ord(char) < 32 for char in name):
        raise ValueError('Enter a playlist name up to 120 characters.')
    return name


def _markdown_path(path):
    if not isinstance(path, str) or len(path) > MAX_PATH or resource_path(path) != path:
        raise ValueError('Choose a Markdown document in this library.')
    if PurePosixPath(path).suffix.lower() not in MARKDOWN:
        raise ValueError('Choose a Markdown document.')
    return path


def _join(root, path):
    return posixpath.join(root, path) if root else path


def _inside(root, path):
    """A note's path from the library root, as saved in the playlist file."""
    return posixpath.relpath(path, root) if root else path


def decode(data, *, root, scope, revision=''):
    """One playlist file as a record whose entries name notes in the provider."""
    try:
        raw = json.loads(data)
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError('Playlist could not be read.') from error
    if not isinstance(raw, dict) or raw.get('version') != 1:
        raise ValueError('Playlist could not be read.')
    try:
        entries = tuple(PlaylistEntry(entry['id'], _join(root, _markdown_path(entry['path'])))
                        for entry in raw['entries'])
        record = Playlist(raw['id'], raw['name'], entries, raw['active_id'], raw['position'],
                          raw['revision'], raw['observed'], scope, 'library', False)
    except (AttributeError, TypeError, KeyError) as error:
        raise ValueError('Invalid playlist record.') from error
    ids = {entry.id for entry in entries}
    if (not _identifier(record.id) or not isinstance(record.name, str) or _name(record.name) != record.name
            or len(entries) > MAX_ENTRIES or len(ids) != len(entries)
            or any(not _identifier(entry.id) for entry in entries)
            or (record.active_id is not None and record.active_id not in ids)
            or type(record.position) is not int or not 0 <= record.position <= 32 * 1024 * 1024
            or type(record.observed) is not int or record.observed < 0
            or not isinstance(record.revision, str) or len(record.revision) not in (0, 64)):
        raise ValueError('Invalid playlist record.')
    return record


def encode(record, *, root):
    row = asdict(record)
    for name in ('scope', 'bucket', 'session_only'):
        del row[name]
    row['entries'] = [dict(id=entry.id, path=_inside(root, entry.path)) for entry in record.entries]
    return json.dumps(dict(version=1, **row), ensure_ascii=False, indent=1).encode()


class PlaylistStore:
    """Opens each library's playlists; ``root`` is app storage, for session-only rows."""

    def __init__(self, root=None, *, app=None):
        self.root = Path(root).resolve() if root is not None else None
        self.app = app

    def for_library(self, library):
        return LibraryPlaylists(self, library)

    def notify(self, scope):
        with _lock:
            callbacks = tuple(_listeners.get(scope, ()))
        for callback in callbacks:
            callback()


class LibraryPlaylists:
    """One library's playlists: a file each in its ``.playlist`` folder.

    A library that cannot be written (a read-only remote, for example) keeps
    its playlists for this session only, in memory, until its access ends.
    """

    def __init__(self, store, library):
        from hashlib import sha256

        self.store, self.library = store, library
        self.provider = library.provider
        self._grant = getattr(self.provider, 'capture_access', lambda path: lambda: None)('')
        marker = str(PurePosixPath(library.root or '.') / LIBRARY_MARKER)
        identity, _, _ = progress_source(self.provider, marker, app=store.app)
        self.scope = sha256(json.dumps(identity).encode()).hexdigest()
        self._revoked = _credential_revocation(tuple(sources(self.provider)), store.app)
        self.key = self.scope
        self.root = library.root or ''
        self.settings = _join(self.root, LIBRARY_MARKER)
        self.folder = _join(self.settings, FOLDER)
        # Speech treats playlists from protected storage as private content.
        self.private = identity[0] != 'local'

    def revoked(self):
        if self._revoked():
            return True
        try:
            self._grant()
        except (OSError, ValueError):
            return True
        return False

    def _access(self):
        if self.revoked():
            self.retire_memory()
            raise PermissionError('Playlist access ended. Reopen the library.')
        check_document_access(self.provider)

    def _storage(self):
        self._access()
        writable = all(self.library.supports(action) for action in ('create', 'rename', 'delete', 'replace'))
        return 'library' if writable else 'memory'

    def retire_memory(self):
        if self.revoked():
            with _lock:
                state = _memory.get(self.key)
                if state is not None and state[0]():
                    _memory.pop(self.key, None)

    def _file(self, playlist_id):
        return _join(self.folder, playlist_id + '.json')

    def _read(self, playlist_id):
        """(record, revision) of one saved playlist, or (None, None) when absent."""
        try:
            with DocumentResource(self.provider, self._file(playlist_id), max_bytes=MAX_BYTES,
                                  independent=False) as resource:
                data = resource.read()
                revision = resource.revision
        except (FileNotFoundError, NotADirectoryError):
            return None, None
        record = decode(data, root=self.root, scope=self.scope)
        if record.id != playlist_id:
            raise ValueError('Invalid playlist record.')
        return record, revision

    def _saved(self):
        try:
            rows = self.provider.list(self.folder)
        except (FileNotFoundError, NotADirectoryError):
            return {}
        records = {}
        for row in rows[:MAX_PLAYLISTS * 2]:
            name = PurePosixPath(str(row['name'])).name
            if row.get('directory') or not name.endswith('.json') or not _identifier(name[:-5]):
                continue
            try:
                record, _ = self._read(name[:-5])
            except (OSError, ValueError):
                continue  # A damaged file stays for the user to inspect; others still load.
            if record is not None:
                records[record.id] = record
        return records

    def _memory_rows(self):
        state = _memory.get(self.key)
        if state is not None and not state[0]():
            return state[1].copy()
        _memory.pop(self.key, None)
        return {}

    @property
    def session_only(self):
        return self._storage() == 'memory'

    def subscribe(self, callback):
        with _lock:
            _listeners.setdefault(self.key, set()).add(callback)

        def unsubscribe():
            with _lock:
                listeners = _listeners.get(self.key)
                if listeners is not None:
                    listeners.discard(callback)
                    if not listeners:
                        _listeners.pop(self.key, None)

        return unsubscribe

    def list(self):
        with _lock:
            self._access()
            rows = {**self._saved(), **self._memory_rows()}
            return tuple(sorted(rows.values(), key=lambda record: (record.name.casefold(), record.id)))

    def get(self, playlist_id):
        if not _identifier(playlist_id):
            return None
        with _lock:
            self._access()
            memory = self._memory_rows()
            if playlist_id in memory:
                return memory[playlist_id]
            try:
                return self._read(playlist_id)[0]
            except (OSError, ValueError):
                return None

    def still_saved(self, record):
        """Whether a playlist's file is still there (another device may delete it)."""
        if record.bucket == 'memory':
            return record.id in self._memory_rows()
        try:
            self.provider.entry(self._file(record.id))
        except (FileNotFoundError, NotADirectoryError):
            return False
        except (OSError, ValueError):
            return True
        return True

    def _prepare(self):
        """Make .noteslibrary a folder holding playlists/.

        Earlier libraries were marked by an empty .noteslibrary file, and an
        Obsidian vault may have no marker at all: the empty file becomes the
        folder, and a missing one is created. A marker file with content is
        left alone and saving stops with an error.
        """
        try:
            marker = self.provider.entry(self.settings)
        except FileNotFoundError:
            marker = None
        if marker is not None and not marker['directory']:
            if not self._empty_marker(marker):
                raise ValueError('This library\'s .noteslibrary file is not empty, so playlists cannot be saved.')
            # Another device may have made the folder (with its playlists) meanwhile.
            again = self.provider.entry(self.settings)
            if again['directory']:
                marker = again
            elif again.get('revision') != marker.get('revision'):
                raise ValueError('This library changed while saving; try again.')
            else:
                delete_document_tree(self.provider, self.settings)
                marker = None
        if marker is None:
            create_document_folder(self.provider, self.settings)
        try:
            self.provider.entry(self.folder)
        except FileNotFoundError:
            create_document_folder(self.provider, self.folder)

    def _empty_marker(self, marker):
        """Whether the marker file holds nothing; a provider without sizes is asked for its bytes."""
        if type(marker.get('size')) is int:
            return marker['size'] == 0
        try:
            with DocumentResource(self.provider, self.settings, max_bytes=1, independent=False) as resource:
                return not resource.read()
        except (OSError, ValueError):
            return False

    def _write(self, record, revision):
        if revision is None:
            self._prepare()
        DocumentResource.publish(self.provider, self._file(record.id), encode(record, root=self.root),
                                 max_bytes=MAX_BYTES, expected_revision=revision,
                                 validate=lambda data: self._access())

    def _remove(self, playlist_id, revision):
        self._access()
        # A playlist another device changed since it was read is not deleted.
        if revision is not None and self.provider.entry(self._file(playlist_id)).get('revision') != revision:
            raise ValueError('This playlist changed on another device; refresh before deleting.')
        delete_document_tree(self.provider, self._file(playlist_id))

    def _change(self, playlist_id, change, *, notify=True, allow_missing=False):
        with _lock:
            bucket = self._storage()
            memory = self._memory_rows()
            if playlist_id in memory:
                bucket = 'memory'
            if bucket == 'memory':
                old, revision = memory.get(playlist_id), None
            else:
                old, revision = self._read(playlist_id)
            if (old is not None and old.scope != self.scope) or (old is None and allow_missing is False):
                raise ValueError('This playlist is unavailable.')
            result = change(old, bucket)
            if old == result:
                return result
            self._access()
            if bucket == 'memory':
                if result is None:
                    memory.pop(playlist_id, None)
                else:
                    memory[playlist_id] = result
                if len(memory) > MAX_PLAYLISTS:
                    raise ValueError('Too many playlists.')
                _memory[self.key] = self.revoked, memory
            elif result is None:
                self._remove(playlist_id, revision)
            else:
                if old is None and len(self._saved()) >= MAX_PLAYLISTS:
                    raise ValueError('Too many saved playlists.')
                self._write(result, revision)
        if notify:
            self.store.notify(self.scope)
        return result

    def create(self, name):
        name = _name(name)
        identity = uuid4().hex
        return self._change(identity, lambda old, bucket: Playlist(
            identity, name, (), None, 0, '', 0, self.scope, bucket, bucket == 'memory'), allow_missing=True)

    def rename(self, playlist_id, name):
        name = _name(name)
        return self._change(playlist_id, lambda row, bucket: replace(row, name=name))

    def delete(self, playlist_id):
        self._change(playlist_id, lambda row, bucket: None)

    def _path(self, path):
        return _markdown_path(self.library.contained(path))

    def add(self, playlist_id, path):
        entry = PlaylistEntry(uuid4().hex, self._path(path))

        def append(row, bucket):
            if len(row.entries) >= MAX_ENTRIES:
                raise ValueError('A playlist can contain up to 200 documents.')
            return replace(row, entries=(*row.entries, entry))

        return self._change(playlist_id, append)

    @staticmethod
    def _entry_index(row, entry_id):
        for index, entry in enumerate(row.entries):
            if entry.id == entry_id:
                return index
        raise ValueError('This playlist entry is unavailable.')

    def move(self, playlist_id, entry_id, index):
        def reorder(row, bucket):
            entries = list(row.entries)
            entry = entries.pop(self._entry_index(row, entry_id))
            entries.insert(max(0, index), entry)
            return replace(row, entries=tuple(entries))

        return self._change(playlist_id, reorder)

    def remove(self, playlist_id, entry_id):
        def remove(row, bucket):
            index = self._entry_index(row, entry_id)
            entries = row.entries[:index] + row.entries[index + 1:]
            if row.active_id == entry_id:
                following = entries[min(index, len(entries) - 1)].id if entries else None
                return replace(row, entries=entries, active_id=following, position=0, revision='', observed=time_ns())
            return replace(row, entries=entries)

        return self._change(playlist_id, remove)

    def replace(self, playlist_id, entry_id, path):
        entry = PlaylistEntry(entry_id, self._path(path))

        def repair(row, bucket):
            index = self._entry_index(row, entry_id)
            entries = row.entries[:index] + (entry,) + row.entries[index + 1:]
            if row.active_id == entry_id:
                return replace(row, entries=entries, position=0, revision='', observed=time_ns())
            return replace(row, entries=entries)

        return self._change(playlist_id, repair)

    def checkpoint(self, playlist_id, entry, position, revision, observed):
        """Apply only a live entry's newest observation. Never recreate records."""
        def save(row, bucket):
            if row is None or entry not in row.entries or row.observed >= observed:
                return row
            return replace(row, active_id=entry.id, position=position, revision=revision, observed=observed)

        return self._change(playlist_id, save, notify=False, allow_missing=True)
