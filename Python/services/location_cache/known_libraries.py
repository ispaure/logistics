"""The library cache: which Notes, Books and Comics libraries each location had last time.

Finding libraries means listing every folder of every location, which takes a
while. The Documents page shows the libraries this cache remembers at once,
then checks each location again and updates the cache with what it finds.

One file per location under ``Location Data/Libraries``:

- ``<key>.json`` for a location whose data is kept plain (On My Phone, rclone
  copies, a LocalCrypt connection whose credential is saved);
- ``<key>.zip``, sealed with the connection's key, plus a plain
  ``<key>.counts.json`` (location name and count, never folder names) for a
  session-only connection. Without its key nothing is read or written, so a
  locked connection's libraries never show until it is unlocked.

``sealing.keeping`` decides which (callers pass the ``Keeping`` it returns).
The cache holds only library folders and names; deleting it never touches a
library. ``KnownLibraries`` plugs it into Cache & history as one store for every
kind of library, per location and for all locations.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path

from commonUtils.persistence import atomic_write_bytes
from services import location_data

from .sealing import COUNTS_SUFFIX, MEMORY, PLAIN, SEALED, Keeping
from .store import MOBILE, Store, register

FOLDER = 'Libraries'
VERSION = 1
CATEGORIES = ('notes', 'books', 'comics')
MAX_ENTRIES = 2000
_FIELDS = ('category', 'source', 'folder', 'name')


def _key(kind, label):
    return location_data.key_of(['libraries', kind, label])


def _clean(entries):
    """Entries as stored: four short strings each, known categories, no duplicates."""
    seen, found = set(), []
    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        values = {field: entry.get(field) for field in _FIELDS}
        if values['category'] not in CATEGORIES or not all(isinstance(value, str) for value in values.values()):
            continue
        identity = (values['category'], values['source'], values['folder'])
        if identity in seen or len(found) >= MAX_ENTRIES:
            continue
        seen.add(identity)
        found.append(values)
    return found


class KnownLibraryIndex:
    """Read and write the library cache in one ``Location Data`` folder."""

    def __init__(self, root):
        self.folder = Path(root) / FOLDER

    def _paths(self, kind, label):
        stem = _key(kind, label)
        return (self.folder / f'{stem}.json', self.folder / f'{stem}.zip', self.folder / f'{stem}{COUNTS_SUFFIX}')

    def read(self, kind, label, keeping):
        """Every cached entry of one location, or None when it cannot be read now."""
        if keeping.mode == MEMORY:
            return None
        plain, sealed, _ = self._paths(kind, label)
        try:
            if keeping.mode == PLAIN:
                if plain.is_symlink():
                    return None
                data = plain.read_bytes()
            else:
                if sealed.is_symlink():
                    return None
                data = keeping.cipher.transform(sealed.read_bytes(), decode=True)
            value = json.loads(data.decode('utf-8'))
        except FileNotFoundError:
            return []
        except (OSError, ValueError, PermissionError, RuntimeError):
            return None
        if not isinstance(value, dict) or value.get('version') != VERSION:
            return []
        return _clean(value.get('libraries'))

    def replace(self, kind, label, category, entries, keeping):
        """Store ``entries`` as the location's ``category`` libraries; other kinds stay.

        Returns False when nothing may be kept (a connection without its key).
        """
        if keeping.mode == MEMORY:
            return False
        current = self.read(kind, label, keeping) or []
        kept = [entry for entry in current if entry['category'] != category]
        added = _clean(dict(entry, category=category) for entry in entries)
        libraries = kept + added
        if current == libraries:
            return True
        self._write(kind, label, libraries, keeping)
        return True

    def _write(self, kind, label, libraries, keeping):
        plain, sealed, counts = self._paths(kind, label)
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.folder.is_symlink():
            raise OSError('The library cache folder is a link.')
        data = json.dumps(dict(version=VERSION, kind=kind, label=label, libraries=libraries),
                          ensure_ascii=False).encode()
        if keeping.mode == SEALED:
            atomic_write_bytes(sealed, keeping.cipher.transform(data), file_mode=0o600)
            atomic_write_bytes(counts, json.dumps(dict(version=VERSION, kind=kind, label=label,
                                                       count=len(libraries)), ensure_ascii=False).encode(),
                               file_mode=0o600)
            plain.unlink(missing_ok=True)
        else:
            atomic_write_bytes(plain, data, file_mode=0o600)
            sealed.unlink(missing_ok=True)
            counts.unlink(missing_ok=True)

    def counts(self):
        """{(kind, label): (count, bytes)}, read without any key."""
        found = {}
        if not self.folder.is_dir() or self.folder.is_symlink():
            return found
        for path in self.folder.iterdir():
            if path.is_symlink() or not path.is_file():
                continue
            if path.name.endswith(COUNTS_SUFFIX):
                sealed = path.with_name(path.name[:-len(COUNTS_SUFFIX)] + '.zip')
                size = path.stat().st_size + (sealed.stat().st_size if sealed.is_file() and not sealed.is_symlink() else 0)
                value = _read_json(path)
                count = value.get('count') if type(value.get('count')) is int else 0
            elif path.suffix == '.json':
                size = path.stat().st_size
                value = _read_json(path)
                count = len(_clean(value.get('libraries')))
            else:
                continue
            kind, label = value.get('kind'), value.get('label')
            if kind not in location_data.KINDS or not isinstance(label, str):
                continue
            old_count, old_size = found.get((kind, label), (0, 0))
            found[(kind, label)] = (old_count + count, old_size + size)
        return found

    def delete(self, kind, label):
        for path in self._paths(kind, label):
            if path.is_symlink() or path.exists():
                path.unlink(missing_ok=True)

    def delete_all(self):
        if self.folder.is_symlink():
            self.folder.unlink()
            return
        if not self.folder.is_dir():
            return
        for path in self.folder.iterdir():
            if path.is_symlink() or path.is_file():
                path.unlink(missing_ok=True)


def _read_json(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def plain():
    """How On My Phone and rclone copies keep their entries."""
    return Keeping(PLAIN)


class KnownLibraries(Store):
    """The library cache in Cache & history: one entry per library, any kind."""

    key = 'libraries'
    title = 'Library cache'
    one, many = 'cached library', 'cached libraries'
    platforms = (MOBILE,)

    def counts(self, cache):
        return KnownLibraryIndex(cache.root).counts()

    def delete(self, cache, item):
        KnownLibraryIndex(cache.root).delete(item.kind, item.label)

    def delete_all(self, cache):
        KnownLibraryIndex(cache.root).delete_all()


register(KnownLibraries())
