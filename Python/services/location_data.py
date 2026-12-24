"""Private data that Logistics keeps per location, in one orderly folder.

Layout, under ``Location Data`` in the app's private folder::

    Local/<library>/                 ordinary files on this device or computer
    LocalCrypt/<connection>/<library>/
    Other/<connection>/<library>/    remotes and other credential locations

``Local`` folders hold plain files and a ``location.json`` with the folder's
path, for the settings page. Protected folders are sealed with the same
credential key that encrypts their directory index and reader history, so a
note name, link or property never reaches disk in plain form. Their
``connection.json`` names only the connection, as the LocalCrypt folders do.
Without an available key (a locked or session-only source that has no saved
key) nothing is written.

Desktop roots follow each platform's application data folder; mobile passes
its own private folder. The Neural view cache is the first owner; others can add
files beside it.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass, field, replace
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import time

from commonUtils.persistence import atomic_write_bytes

FOLDER = 'Location Data'
LOCAL, LOCALCRYPT, OTHER = 'Local', 'LocalCrypt', 'Other'
KINDS = (LOCAL, LOCALCRYPT, OTHER)
KIND_TITLES = {LOCAL: 'On this device', LOCALCRYPT: 'LocalCrypt', OTHER: 'Other locations'}
_KEY = re.compile(r'[0-9a-f]{64}\Z')
# The credential cipher seals at most 128 KiB; leave room for its envelope.
PART_BYTES = 120 * 1024
MAX_PARTS = 256


def default_root():
    """This computer's Location Data folder (mobile passes its private root)."""
    configured = os.environ.get('COMMONUTILS_STORAGE_ROOT')
    if configured:
        return Path(configured) / FOLDER
    if sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support' / 'Logistics'
    elif sys.platform == 'win32':
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local') / 'Logistics'
    else:
        data = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share')
        base = (data if data.is_absolute() else Path.home() / '.local' / 'share') / 'logistics'
    return base / FOLDER


def mobile_root(private_root):
    global diagnostic_log
    root = Path(private_root) / FOLDER
    if diagnostic_log is None:
        diagnostic_log = root / 'not-kept.log'
    return root


def key_of(value):
    return sha256(json.dumps(value, default=str).encode()).hexdigest()


def _is_localcrypt(provider):
    from services.documents.credential_state import sources
    return any('.localcrypt.' in type(source).__module__ + '.' for source in sources(provider))


@dataclass
class Location:
    kind: str
    folder: Path
    label: str
    cipher: object = None
    connection: Path | None = None
    meta: dict = field(default_factory=dict)

    @property
    def protected(self):
        return self.kind != LOCAL

    def prepare(self):
        """Create the folder and its plain description."""
        _private_folder(self.folder)
        if self.kind == LOCAL:
            _write_json(self.folder / 'location.json', dict(kind=LOCAL, label=self.label, **self.meta))
        else:
            _write_json(self.connection / 'connection.json', dict(kind=self.kind, label=self.label))

    def write(self, name, data):
        """Save ``data`` (bytes) as ``name``; sealed in parts when protected."""
        self.prepare()
        if not self.protected:
            atomic_write_bytes(self.folder / name, data, file_mode=0o600)
            return
        parts = [data[start:start + PART_BYTES] for start in range(0, len(data), PART_BYTES)] or [b'']
        if len(parts) > MAX_PARTS:
            raise ValueError('Location data is too large to seal.')
        generation = os.urandom(8).hex()
        stem = PurePosixPath(name).stem
        for number, part in enumerate(parts):
            atomic_write_bytes(self.folder / f'{stem}-{generation}-{number}.zip',
                               self.cipher.transform(part), file_mode=0o600)
        header = json.dumps(dict(version=1, generation=generation, parts=len(parts),
                                 sha256=sha256(data).hexdigest())).encode()
        atomic_write_bytes(self.folder / f'{stem}.zip', self.cipher.transform(header), file_mode=0o600)
        for stale in self.folder.glob(f'{stem}-*-*.zip'):
            if not stale.name.startswith(f'{stem}-{generation}-'):
                stale.unlink(missing_ok=True)

    def read(self, name):
        """Return saved bytes, or None when absent; sealed data is verified."""
        if not self.protected:
            path = self.folder / name
            if path.is_symlink():
                return None
            try:
                return path.read_bytes()
            except FileNotFoundError:
                return None
        stem = PurePosixPath(name).stem
        try:
            header = json.loads(self.cipher.transform((self.folder / f'{stem}.zip').read_bytes(), decode=True))
        except FileNotFoundError:
            return None
        generation, count = header.get('generation'), header.get('parts')
        if (not isinstance(generation, str) or not re.fullmatch(r'[0-9a-f]{16}', generation)
                or not isinstance(count, int) or not 0 < count <= MAX_PARTS):
            raise ValueError('Location data header is invalid.')
        data = b''.join(self.cipher.transform((self.folder / f'{stem}-{generation}-{number}.zip').read_bytes(),
                                              decode=True) for number in range(count))
        if sha256(data).hexdigest() != header.get('sha256'):
            raise ValueError('Location data is incomplete.')
        return data


def _not_saved(provider, reason):
    """Say once per connection why its saved data is not kept."""
    from services.documents.credential_state import sources
    from services.documents.progress_identity import stable_remote_name
    try:
        name = stable_remote_name(provider) or type(provider).__name__
    except Exception:
        name = type(provider).__name__
    if (name, reason[:12]) in _unsaved_noted:
        return
    _unsaved_noted.add((name, reason[:12]))
    chain = ' > '.join(type(source).__name__ for source in sources(provider))
    note(f'{name}: not kept: {reason}. Sources: {chain}')


_unsaved_noted = set()
# Mobile sets this to a file in its Location Data folder: iOS sends the app's
# console to the system log, so these notes are also kept where support can read them.
diagnostic_log = None


def note(message):
    """A Saved data diagnostic: the app log, plus ``diagnostic_log`` (last 200 lines)."""
    from commonUtils.runtime.diagnostics import Severity, log, privacy
    from services import log_privacy
    log(Severity.INFO, 'Saved data', message)
    path = diagnostic_log
    if path is None or log_privacy.protected():
        # A protected process keeps no note file: even a scrubbed line would record when and how
        # session-only content was used. The app log above still gets the scrubbed note.
        return
    message = privacy.scrub(privacy.withhold(str(message)))
    try:
        path = Path(path)
        lines = path.read_text().splitlines()[-199:] if path.is_file() and not path.is_symlink() else []
        lines.append(time.strftime('%Y-%m-%d %H:%M:%S ') + message)
        atomic_write_bytes(path, ('\n'.join(lines) + '\n').encode(), file_mode=0o600)
    except (OSError, ValueError):
        pass


# Stands in for a protected connection's root folder, which has no document
# key of its own (``progress_source`` refuses an empty path there).
ROOT_FOLDER_KEY = '.logistics-connection-root'


def _folder_identity(provider, folder, *, app=None):
    """(identity, protected) for a library folder, the connection root included."""
    from services.documents.progress_identity import progress_source
    try:
        identity, protected, _ = progress_source(provider, folder or '.', app=app)
    except ValueError:
        if folder and folder not in ('.', '/'):
            raise
        identity, protected, _ = progress_source(provider, ROOT_FOLDER_KEY, app=app)
    return identity, protected


def locate(provider, library_root, *, root, app=None):
    """Return where a library's data lives, or None when it must not be saved."""
    from services.documents.storage import display_path
    identity, protected = _folder_identity(provider, library_root, app=app)
    if not identity:
        return None
    root = Path(root)
    if identity[0] == 'local' and protected is None:
        try:
            label = display_path(provider, library_root or '.')
        except Exception:
            label = str(library_root or '')
        segment = copy_segment_of(identity)
        return Location(LOCAL, root / LOCAL / key_of(identity), label,
                        meta=dict(copy=segment) if segment is not None else {})
    if identity[0] != 'protected' or isinstance(identity[1], tuple):
        _not_saved(provider, f'no lasting authority ({identity[0]})')
        return None  # Unknown or session-bound authority: nothing durable.
    from services.location_cache.sealing import keeping
    kept = keeping(protected, app=app)
    if not kept.sealed:
        _not_saved(protected, 'no key: kept for this session only')
        return None  # Protected data without its key is never written plainly.
    cipher = kept.cipher
    kind = LOCALCRYPT if _is_localcrypt(protected) else OTHER
    remote = identity[3] or 'Connection'
    connection = root / kind / key_of([kind, identity[1], remote])
    return Location(kind, connection / key_of(identity), remote, cipher=cipher, connection=connection)


# --- Listing and deleting, for the settings page -------------------------------------------------------------------

@dataclass(frozen=True)
class Entry:
    kind: str
    label: str
    folder: Path
    size: int
    libraries: int


def _size(folder):
    total = 0
    for path in folder.rglob('*'):
        try:
            if path.is_file() and not path.is_symlink():
                total += path.stat().st_size
        except OSError:
            pass
    return total


def _read_label(path, fallback):
    try:
        value = json.loads(path.read_text(encoding='utf-8')).get('label')
    except (OSError, ValueError, AttributeError):
        return fallback
    return value if isinstance(value, str) and value else fallback


def entries(root):
    """Saved locations, grouped by kind, with their size on disk."""
    root = Path(root)
    found = []
    for kind in KINDS:
        base = root / kind
        if not base.is_dir() or base.is_symlink():
            continue
        for folder in sorted(base.iterdir()):
            if folder.is_symlink() or not folder.is_dir() or not _KEY.match(folder.name):
                continue
            if kind == LOCAL:
                label = _read_label(folder / 'location.json', 'Local folder')
                libraries = 1
            else:
                label = _read_label(folder / 'connection.json', 'Connection')
                libraries = sum(1 for child in folder.iterdir() if child.is_dir() and _KEY.match(child.name))
            found.append(Entry(kind, label, folder, _size(folder), libraries))
    return sorted(found, key=lambda entry: (KINDS.index(entry.kind), entry.label.casefold()))


def _inside(root, folder):
    root, folder = Path(root).resolve(), Path(folder)
    if folder.is_symlink():
        return False
    try:
        return folder.resolve().is_relative_to(root) and folder.resolve() != root
    except OSError:
        return False


def delete(root, folder):
    """Delete one saved location (never a path outside Location Data)."""
    if not _inside(root, folder):
        raise ValueError('That saved data is not in the Location Data folder.')
    shutil.rmtree(folder, ignore_errors=False)


def delete_all(root):
    """Delete every saved location; other app data is untouched."""
    root = Path(root)
    for kind in KINDS:
        base = root / kind
        if base.is_symlink():
            base.unlink()
        elif base.is_dir():
            shutil.rmtree(base)


def _private_folder(folder):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)


def _write_json(path, value):
    data = json.dumps(value, ensure_ascii=False).encode()
    try:
        if path.read_bytes() == data:
            return
    except OSError:
        pass
    atomic_write_bytes(path, data, file_mode=0o600)


# --- Migration ----------------------------------------------------------------------------------------------------

def migrate_legacy_graphs(cache_directory, root):
    """Move graph caches from the old shared cache folder into Location Data.

    Old files were only ever written for ordinary local libraries, and their
    names already use the same location key, so each file moves as it is.
    Safe to run at every launch: it stops quietly when there is nothing left,
    keeps the newer copy when both exist, and never follows links.
    """
    legacy = Path(cache_directory) / 'NotesGraph'
    moved = 0
    if not legacy.is_dir() or legacy.is_symlink():
        return moved
    for path in legacy.iterdir():
        name = path.name
        if not name.endswith('.json.z') or not _KEY.match(name[:-len('.json.z')]) or path.is_symlink():
            continue
        target = Path(root) / LOCAL / name[:-len('.json.z')]
        destination = target / 'graph.z'
        try:
            if destination.exists() and destination.stat().st_mtime >= path.stat().st_mtime:
                path.unlink()
                continue
            _private_folder(target)
            label = _legacy_label(path)
            if label and not (target / 'location.json').exists():
                _write_json(target / 'location.json', dict(kind=LOCAL, label=label))
            try:
                os.replace(path, destination)
            except OSError:
                atomic_write_bytes(destination, path.read_bytes(), file_mode=0o600)
                path.unlink()
            moved += 1
        except OSError:
            continue  # Try again next launch; the original stays in place.
    try:
        legacy.rmdir()
    except OSError:
        pass
    return moved


def _legacy_label(path):
    import zlib
    try:
        value = json.loads(zlib.decompress(path.read_bytes())).get('root')
    except (OSError, ValueError, zlib.error, AttributeError):
        return None
    return value if isinstance(value, str) and value else None


def migrate(*, cache_directory=None, root=None):
    """Launch migration for desktop and mobile; returns what moved."""
    started = time.monotonic()
    try:
        if cache_directory is None:
            from commonUtils.filesystem.storage import cache_directory as shared
            cache_directory = shared(create=False)
        moved = migrate_legacy_graphs(cache_directory, root or default_root())
    except (OSError, ValueError, RuntimeError):
        return dict(graphs=0, seconds=time.monotonic() - started)
    return dict(graphs=moved, seconds=time.monotonic() - started)


# --- Reading history per location -------------------------------------------------------------------------------
#
# Positions and bookmarks stay in their owners' folders (``ReaderPositions`` and
# ``ReaderBookmarks``), where generations, fences and legacy reads protect them.
# Each location's folder keeps a plain ``history.json`` listing which of those
# files belong to it. Their names are already hashes, so the list reveals no
# document, and a location can be cleared without its credential password.
# Files no list claims yet (saved before this version) are "older" history.

HISTORY = 'history.json'
DEVICE = key_of(['device'])
DEVICE_LABEL = 'This device'
SESSION_LISTS = key_of(['session-lists'])
_HISTORY_FILE = re.compile(r'Reader(Positions|Bookmarks)/([0-9a-f]{64}\.zip|Local/[0-9a-f]{64}/[0-9a-f]{64}\.json)\Z')
INDEX = 'index.json'
# A LocalCrypt connection's sealed name index (desktop under Cache, mobile under
# the private root's Cache folder).
_INDEX_FILE = re.compile(r'(Cache/)?LocalCryptNames/(records/[0-9a-f]{2}/(root-)?[0-9a-f]{64}\.zip'
                         r'|copies/[0-9a-f]{64}\.sqlite3)\Z')
_registered = set()
_history_lock = __import__('threading').RLock()


def history_location(identity, protected, root):
    """(kind, folder, label) for a document's reading history; needs no key."""
    root = Path(root)
    if not identity:
        return None
    if identity[0] == 'local':
        segment = copy_segment_of(identity)
        if segment is not None:
            # Each rclone copy on a phone or tablet is a location of its own.
            return copy_location(root, segment)
        # Everything else on this device, subfolders included, is one location.
        return LOCAL, root / LOCAL / DEVICE, DEVICE_LABEL
    if identity[0] != 'protected' or protected is None:
        return None
    kind = LOCALCRYPT if _is_localcrypt(protected) else OTHER
    remote = identity[3] or 'Connection'
    authority = identity[1]
    if isinstance(authority, tuple):
        # Session-only: its files are already sealed under the session's ZIP
        # password; group them by connection name for this session's sake.
        authority = 'session'
    return kind, root / kind / key_of([kind, authority, remote]), remote


COPY_ROLE = 'copy'


def copy_segment_of(identity):
    """The rclone copy folder a mobile document identity lives in, or None."""
    from services.documents.phone_storage_paths import COPIES_ALIAS
    from services.documents.synced_shares import SYNCED
    # A desktop synced share is a location of its own, like a mobile copy.
    if (isinstance(identity, (tuple, list)) and len(identity) > 2 and identity[0] == 'local'
            and identity[1] in (COPIES_ALIAS, SYNCED) and isinstance(identity[2], str)):
        segment = identity[2].split('/', 1)[0]
        return segment or None
    return None


def copy_location(root, segment):
    """(kind, folder, label) of one rclone copy kept on this device."""
    return LOCAL, Path(root) / LOCAL / key_of([LOCAL, COPY_ROLE, segment]), segment


def is_copy(folder):
    return folder is not None and _read_meta(Path(folder) / 'location.json').get('role') == COPY_ROLE


def history_root_for(history_root, app=None):
    """The Location Data root that tracks ``history_root``, or None for others."""
    try:
        if app is not None and getattr(app, 'private_root', None) is not None:
            if Path(history_root).resolve() == Path(app.private_root).resolve():
                return mobile_root(app.private_root)
            return None
        from commonUtils.filesystem.storage import cache_directory
        if Path(history_root).resolve() == Path(cache_directory(create=False)).resolve():
            return default_root()
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def _manifest(folder, name=None):
    name = name or HISTORY
    pattern = _INDEX_FILE if name == INDEX else _HISTORY_FILE
    try:
        value = json.loads((folder / name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    files = value.get('files') if isinstance(value, dict) else None
    return [item for item in files if isinstance(item, str) and pattern.match(item)] if isinstance(files, list) else []


def remember_history(location, history_root, path, manifest=HISTORY):
    """Record that ``path`` (under ``history_root``) belongs to ``location``.

    Never raises: attribution must not stop a reader or index from saving.
    """
    try:
        kind, folder, label = location
        name = Path(path).resolve().relative_to(Path(history_root).resolve()).as_posix()
        pattern = _INDEX_FILE if manifest == INDEX else _HISTORY_FILE
        if not pattern.match(name) or (str(folder), name) in _registered:
            return
        with _history_lock:
            files = _manifest(folder, manifest)
            if name not in files:
                if folder.parent.is_symlink() or folder.is_symlink():
                    return
                # A file belongs to one location: drop an earlier attribution.
                for other in entries(Path(folder).parent.parent):
                    if other.folder != folder:
                        listed = _manifest(other.folder, manifest)
                        if name in listed:
                            _write_json(other.folder / manifest,
                                        dict(version=1, files=[item for item in listed if item != name]))
                _private_folder(folder)
                if kind == LOCAL:
                    role = 'location' if Path(folder).name == DEVICE else COPY_ROLE
                    _write_json(folder / 'location.json', dict(kind=LOCAL, label=label, role=role))
                else:
                    _write_json(folder / 'connection.json', dict(kind=kind, label=label))
                files.append(name)
                _write_json(folder / manifest, dict(version=1, files=files))
            _registered.add((str(folder), name))
    except Exception:
        return


def forget_history():
    """Forget which files were recorded; call after history files are cleared."""
    with _history_lock:
        _registered.clear()


def history_tracker(identity, protected, history_root, app=None):
    """A callable that attributes saved files to the document's location."""
    root = history_root_for(history_root, app)
    location = history_location(identity, protected, root) if root is not None else None
    if location is None:
        return None
    return lambda path: remember_history(location, history_root, path)


def _history_files(history_root):
    history_root = Path(history_root)
    found = []
    for section in ('ReaderPositions', 'ReaderBookmarks'):
        base = history_root / section
        if base.is_symlink() or not base.is_dir():
            continue
        found += [path for path in base.glob('*.zip')]
        local = base / 'Local'
        if local.is_dir() and not local.is_symlink():
            found += [path for path in local.glob('*/*.json')]
    names = []
    for path in found:
        name = path.relative_to(history_root).as_posix()
        if _HISTORY_FILE.match(name) and not path.is_symlink() and path.is_file():
            names.append(name)
    return names


def history_counts(root, history_root, folder, present=None):
    """(positions, bookmarks) saved for a location; ``present`` saves a rescan per location."""
    if present is None:
        present = set(_history_files(history_root)) if history_root is not None else set()
    files = [name for name in _manifest(Path(folder)) if name in present]
    return (sum(name.startswith('ReaderPositions/') for name in files),
            sum(name.startswith('ReaderBookmarks/') for name in files))


_claim_tried = set()


def claim_history(root, history_root, owners, *, limit=4000, cancelled=lambda: False):
    """Give older encrypted history to the unlocked connections that can open it.

    ``owners`` are ``(kind, label, open)`` for connections whose key is
    available now, where ``open(data)`` decrypts a sealed reader file or raises.
    A file that opens with a connection's key belongs to it, so it joins that
    connection's location (the one ``history_location`` gives its documents).
    Each (file, connection) pair is tried once per run; returns how many moved.
    """
    from services.documents.credential_state import LIMIT
    if history_root is None or not owners:
        return 0
    history_root = Path(history_root)
    moved = tried = 0
    for name in older_history(root, history_root):
        if '/Local/' in name:
            continue
        path = history_root / name
        try:
            if path.is_symlink():
                continue
            with path.open('rb') as stream:
                sealed = stream.read(LIMIT + 2049)
        except OSError:
            continue
        if len(sealed) > LIMIT + 2048:
            continue
        for kind, label, open_sealed in owners:
            if cancelled() or tried >= limit:
                return moved
            attempt = (str(history_root), name, kind, label)
            if attempt in _claim_tried:
                continue
            _claim_tried.add(attempt)
            tried += 1
            try:
                record = json.loads(open_sealed(sealed))
            except Exception:
                continue
            authority = record.get('authority') if isinstance(record, dict) else None
            if not isinstance(authority, str) or not authority:
                continue
            remember_history((kind, Path(root) / kind / key_of([kind, authority, label]), label), history_root, path)
            moved += 1
            break
    return moved


def older_history(root, history_root):
    """History files no location claims: saved before locations were tracked."""
    claimed = set()
    for entry in entries(root):
        claimed.update(_manifest(entry.folder))
    return [name for name in _history_files(history_root) if name not in claimed]


def _delete_history_files(history_root, names, matches):
    """Delete reader files without any key.

    Open readers whose document ``matches`` are fenced first, so they cannot
    save the deleted state again; the shared position generation is left
    alone, so other locations keep their history.
    """
    from services.documents.credential_state import _io_lock, checkpoint_write_lock
    from services.documents.progress import fence_where
    history_root = Path(history_root)
    names = [name for name in names if _HISTORY_FILE.match(name)]
    if not names:
        return 0
    removed = 0
    sections = tuple(section for section, prefix in (('positions', 'ReaderPositions/'), ('bookmarks', 'ReaderBookmarks/'))
                     if any(name.startswith(prefix) for name in names))
    with _io_lock, checkpoint_write_lock(history_root):
        fence_where(history_root, matches, sections)
        for name in names:
            path = history_root / name
            if any(part.is_symlink() for part in (path, path.parent, path.parent.parent)):
                continue
            try:
                path.unlink()
                removed += 1
            except FileNotFoundError:
                pass
            if path.parent.name not in ('ReaderPositions', 'ReaderBookmarks'):
                try:
                    path.parent.rmdir()
                except OSError:
                    pass
    return removed


def _identity_in(folder, root):
    """Whether an open reader's identity belongs to a location folder."""
    folder = Path(folder)

    def matches(identity):
        try:
            if identity[0] == 'local':
                return folder == Path(root) / LOCAL / DEVICE
            if identity[0] != 'protected':
                return False
            authority = 'session' if isinstance(identity[1], tuple) else identity[1]
            remote = identity[3] or 'Connection'
            return any(folder == Path(root) / kind / key_of([kind, authority, remote]) for kind in (LOCALCRYPT, OTHER))
        except (IndexError, TypeError):
            return False
    return matches


def delete_history(root, history_root, folder, *, positions=True, bookmarks=True):
    """Delete a location's positions and/or bookmarks; keeps its other data."""
    folder = Path(folder)
    if not _inside(root, folder):
        raise ValueError('That saved data is not in the Location Data folder.')
    with _history_lock:
        files = _manifest(folder)
        chosen = [name for name in files if (positions and name.startswith('ReaderPositions/'))
                  or (bookmarks and name.startswith('ReaderBookmarks/'))]
        _delete_history_files(history_root, chosen, _identity_in(folder, root))
        kept = [name for name in files if name not in chosen]
        _write_json(folder / HISTORY, dict(version=1, files=kept))
        _registered.difference_update({(str(folder), name) for name in chosen})


def merge_device_folders(root):
    """Fold per-folder device locations (one alpha build) into This device."""
    merged = 0
    with _history_lock:
        device = Path(root) / LOCAL / DEVICE
        for entry in entries(root):
            if (entry.kind != LOCAL or entry.folder == device
                    or _read_meta(entry.folder / 'location.json').get('role') != 'location'):
                continue
            if device.parent.is_symlink() or device.is_symlink():
                return merged
            _private_folder(device)
            _write_json(device / 'location.json', dict(kind=LOCAL, label=DEVICE_LABEL, role='location'))
            for manifest in (HISTORY, INDEX):
                files = _manifest(device, manifest)
                moved = [name for name in _manifest(entry.folder, manifest) if name not in files]
                if moved:
                    _write_json(device / manifest, dict(version=1, files=files + moved))
                    merged += len(moved)
            delete(root, entry.folder)
        _registered.clear()
    return merged


def sort_older_history(root, history_root):
    """Give older plain reading history to This device; returns how many moved.

    Files under ``Local`` were saved for ordinary files, which belong to This
    device. Opening one from an app folder later moves it to that folder.
    Encrypted files name no location without their password; they are sorted
    when their documents are next opened.
    """
    if history_root is None:
        return 0
    with _history_lock:
        local = [name for name in older_history(root, history_root) if '/Local/' in name]
        if not local:
            return 0
        folder = Path(root) / LOCAL / DEVICE
        if folder.parent.is_symlink() or folder.is_symlink():
            return 0
        _private_folder(folder)
        _write_json(folder / 'location.json', dict(kind=LOCAL, label=DEVICE_LABEL, role='location'))
        files = _manifest(folder)
        files += [name for name in local if name not in files]
        _write_json(folder / HISTORY, dict(version=1, files=files))
        return len(local)


COPIES_SORTED = 'copies-sorted.json'


def sort_copy_history(root, history_root, copies_root, *, limit=200000):
    """Once: move This device history saved for rclone copies to each copy.

    Plain history files are named from the document's identity, so walking the
    copies is enough to recognise them. Returns how many moved.
    """
    from services.documents.phone_storage_paths import COPIES_ALIAS
    from services.documents.progress_store import encode
    root, history_root, copies_root = Path(root), Path(history_root), Path(copies_root)
    device = root / LOCAL / DEVICE
    marker = root / COPIES_SORTED
    if marker.exists() or root.is_symlink() or copies_root.is_symlink() or not copies_root.is_dir():
        return 0
    with _history_lock:
        files = _manifest(device)
        wanted = {}
        for name in files:
            parts = name.split('/')
            if len(parts) == 4 and parts[1] == 'Local':
                wanted.setdefault(parts[2], []).append(name)
        moved = 0
        if wanted:
            seen = 0
            for current, folders, names in os.walk(copies_root):
                folders[:] = [folder for folder in folders if not os.path.islink(os.path.join(current, folder))]
                for file_name in names:
                    seen += 1
                    if seen > limit:
                        break
                    relative = Path(current, file_name).relative_to(copies_root).as_posix()
                    identity = ['local', COPIES_ALIAS, os.path.normcase(relative)]
                    digest = sha256(encode(identity)).hexdigest()
                    names_for = wanted.pop(digest, None)
                    if names_for:
                        location = copy_location(root, relative.split('/', 1)[0])
                        for history in names_for:
                            _registered.discard((str(location[1]), history))
                            remember_history(location, history_root, history_root / history)
                        moved += len(names_for)
                if seen > limit or not wanted:
                    break
        if root.is_dir():
            _write_json(marker, dict(version=1, moved=moved))
        return moved


SYNCED_SORTED = '.synced-shares-sorted.json'


def sort_synced_history(root, history_root, synced_root, *, limit=200000):
    """Once: move desktop history and graphs saved under a synced share's full path to the share.

    Files were keyed by their full path before shares were named, so walking
    the synced folder recognises them. Each reading position or bookmark is
    saved again under its share identity (``synced_shares``) and attributed to
    the share; a Neural view's folder is renamed. A file saved under both
    keys keeps its newer share copy. Returns how many moved.
    """
    from services.documents.progress_store import encode
    from services.documents.synced_shares import absolute_identity, identity_for
    root, history_root = Path(root), Path(history_root)
    marker = root / SYNCED_SORTED
    if (synced_root is None or marker.exists() or root.is_symlink()
            or not Path(synced_root).is_dir() or Path(synced_root).is_symlink()):
        return 0
    synced_root = Path(synced_root)
    moved = 0
    with _history_lock:
        wanted = {}
        for section in ('ReaderPositions', 'ReaderBookmarks'):
            base = history_root / section / 'Local'
            if base.is_dir() and not base.is_symlink():
                for folder in base.iterdir():
                    if folder.is_dir() and not folder.is_symlink():
                        wanted.setdefault(folder.name, []).append((section, folder))
        graphs = {}
        local = root / LOCAL
        if local.is_dir() and not local.is_symlink():
            graphs = {folder.name: folder for folder in local.iterdir()
                      if folder.is_dir() and not folder.is_symlink() and folder.name != DEVICE}
        seen = 0
        if wanted or graphs:
            for current, folders, names in os.walk(synced_root):
                folders[:] = [name for name in folders
                              if not name.startswith('.') and not os.path.islink(os.path.join(current, name))]
                for name in (*folders, *names):
                    seen += 1
                    if seen > limit:
                        break
                    full = Path(current, name)
                    new = identity_for(full, synced_root)
                    if new is None:
                        continue
                    old = absolute_identity(full)
                    for section, folder in wanted.pop(sha256(encode(list(old))).hexdigest(), ()):
                        moved += _rekey_history(history_root, section, folder, new, root)
                    graph = graphs.pop(key_of(list(old)), None)
                    if graph is not None:
                        target = graph.parent / key_of(list(new))
                        if not target.exists():
                            graph.rename(target)
                            moved += 1
                if seen > limit or not (wanted or graphs):
                    break
        if root.is_dir():
            _write_json(marker, dict(version=1, moved=moved))
    return moved


def _rekey_history(history_root, section, folder, identity, root):
    """Save one document's checkpoints under ``identity`` and remove the old ones."""
    from services.documents.progress_store import (LocalCheckpoints, encode, local_checkpoint_files,
                                                   read_local_checkpoint)
    from commonUtils.persistence import atomic_write_bytes
    location = history_location(identity, None, root)
    moved = 0
    for path in list(local_checkpoint_files(folder)):
        try:
            record = read_local_checkpoint(path)
            kind = record['kind']
            store = LocalCheckpoints(history_root, identity, kind, bookmarks=section == 'ReaderBookmarks')
            target = store.location()
            if not target.exists():
                store.root.mkdir(mode=0o700, parents=True, exist_ok=True)
                atomic_write_bytes(target, encode(dict(record, identity=store.identity)), file_mode=0o600,
                                   overwrite=False)
            if location is not None:
                remember_history(location, history_root, target)
            path.unlink()
            moved += 1
        except (OSError, ValueError, KeyError, TypeError):
            continue  # Kept where it was; the reader still finds it when it opens.
    try:
        folder.rmdir()
    except OSError:
        pass
    return moved


def _index_files(history_root):
    history_root = Path(history_root)
    found = []
    for base in (history_root / 'LocalCryptNames', history_root / 'Cache' / 'LocalCryptNames'):
        if base.is_symlink() or not base.is_dir():
            continue
        found += list(base.glob('records/*/*.zip')) + list(base.glob('copies/*.sqlite3'))
    names = []
    for path in found:
        try:
            name = path.relative_to(history_root).as_posix()
        except ValueError:
            continue
        if _INDEX_FILE.match(name) and not path.is_symlink() and path.is_file():
            names.append(name)
    return names


def older_index(root, history_root):
    """LocalCrypt index files no connection claims yet (written by an earlier version)."""
    if history_root is None:
        return []
    claimed = set()
    for entry in entries(root):
        claimed.update(_manifest(entry.folder, INDEX))
    return [name for name in _index_files(history_root) if name not in claimed]


def unsorted(root, history_root):
    """(history files, index files) from earlier versions not yet sorted by location."""
    if history_root is None:
        return [], []
    return older_history(root, history_root) + older_lists(history_root), older_index(root, history_root)


def _is_list(name):
    return name.split('/', 1)[0] in SEALED_LIST_FOLDERS


def describe_unsorted(history, index):
    parts = []
    lists = [name for name in history if _is_list(name)]
    history = [name for name in history if not _is_list(name)]
    if history:
        parts.append(f'{len(history)} reading history file' + ('' if len(history) == 1 else 's'))
    if lists:
        parts.append(f'{len(lists)} encrypted recent and favourites list' + ('' if len(lists) == 1 else 's'))
    if index:
        parts.append(f'{len(index)} encrypted folder listing file' + ('' if len(index) == 1 else 's'))
    return ', '.join(parts)


def delete_unsorted(root, history_root):
    """Delete unsorted data: encrypted reading history and file name index parts."""
    history_root = Path(history_root)
    with _history_lock:
        removed = delete_older_history(root, history_root)
        for name in older_lists(history_root):
            _delete_sealed_list(history_root / name)
        for name in older_index(root, history_root):
            path = history_root / name
            for candidate in (path, path.with_name(path.name + '-wal'), path.with_name(path.name + '-shm')):
                if candidate.is_symlink() or any(part.is_symlink() for part in candidate.parents
                                                 if part.is_relative_to(history_root)):
                    continue
                try:
                    candidate.unlink()
                except FileNotFoundError:
                    pass
        return removed


def delete_older_history(root, history_root):
    with _history_lock:
        # Older files name no document, so every open reader is fenced.
        return _delete_history_files(history_root, older_history(root, history_root), lambda identity: True)


# --- Recent files and favourites per location ---------------------------------------------------------------------

def _row_kind(source):
    kind = source.get('type') if isinstance(source, dict) else None
    if kind == 'local':
        return LOCAL
    if kind == 'crypt':
        return LOCALCRYPT
    if kind in ('remote', 'download'):
        return OTHER
    return None


def row_location(source, history_root=None, mobile=False, *, segments=None):
    """(kind, label) a plain Recent/Favourites row belongs to, or None."""
    kind = _row_kind(source)
    if kind is None:
        return None
    if kind != LOCAL:
        return kind, source.get('remote') or 'Connection'
    segment = None
    if mobile and history_root is not None:
        segment = (segments or _CopySegments(history_root))(source.get('path'))
    elif not mobile and isinstance(source.get('path'), str):
        # A file in a desktop synced share belongs to the share, however it was opened.
        from services.documents.synced_shares import share_of, share_path
        relative = share_path(Path(source['path']))
        segment = share_of(relative) if relative else None
    return LOCAL, segment or DEVICE_LABEL


class _CopySegments:
    """The rclone copy a mobile Recent/Favourites path lives in, or None.

    Finds the copies folder once, so counting many rows does not resolve it
    again for each.
    """

    def __init__(self, history_root):
        from services.documents.phone_storage_paths import enabled
        self.base = None
        if enabled(history_root):
            try:
                from services.documents.collection_drive import collection_path
                self.base = collection_path(history_root).resolve()
            except (OSError, ValueError, RuntimeError):
                self.base = None

    def __call__(self, path):
        from services.documents.phone_storage_paths import COPIES_ALIAS
        if not isinstance(path, str) or not path:
            return None
        if path.startswith(COPIES_ALIAS):
            return path[len(COPIES_ALIAS):].split('/', 1)[0] or None
        if self.base is None:
            return None
        try:
            relative = Path(path).resolve().relative_to(self.base)
        except (OSError, ValueError, RuntimeError):
            return None
        return relative.parts[0] if relative.parts else None


def _row_copy_segment(history_root, path):
    return _CopySegments(history_root)(path)


def row_matches(source, kind, label, history_root=None, mobile=False):
    """Whether a plain Recent/Favourites row belongs to a location."""
    return row_location(source, history_root, mobile) == (kind, label)


def _catalog_files(history_root, *, mobile):
    from services.documents.catalog import DocumentCatalog
    catalogs = [DocumentCatalog(history_root)]
    if not mobile:
        catalogs.append(DocumentCatalog(history_root, recent=True))
    return catalogs


def _recent_files(history_root):
    root = Path(history_root)
    return [root / 'recent-documents.json', *root.glob('Scenes/*/recent-documents.json'),
            *root.glob('Workspaces/*/recent-documents.json'), *root.glob('Windows/*/recent-documents.json')]


def _mobile_recent_kind(item):
    source = item.get('source') if isinstance(item, dict) else None
    if isinstance(source, dict):
        return source
    return dict(type='local')  # Documents kept inside the app live on this device.


def all_list_counts(history_root, *, mobile):
    """{(kind, label): (recent, favourites)} for every location, reading each list once."""
    from collections import Counter
    recent, favourites = Counter(), Counter()
    if history_root is None:
        return {}
    segments = _CopySegments(history_root) if mobile else None
    for catalog in _catalog_files(history_root, mobile=mobile):
        try:
            value = catalog.read(normalize=False)
        except (OSError, ValueError):
            continue
        for field, counter in (('recent', recent), ('favourites', favourites)):
            for row in value[field]:
                place = row_location(row['source'], history_root, mobile, segments=segments)
                if place is not None:
                    counter[place] += 1
    if mobile:
        seen = set()
        for path in _recent_files(history_root):
            try:
                items = json.loads(path.read_text()) if not path.is_symlink() else []
            except (OSError, ValueError):
                continue
            for item in items if isinstance(items, list) else ():
                key = json.dumps(item, sort_keys=True, default=str)
                if key in seen:
                    continue
                seen.add(key)
                place = row_location(_mobile_recent_kind(item), history_root, mobile, segments=segments)
                if place is not None:
                    recent[place] += 1
    return {place: (recent[place], favourites[place]) for place in set(recent) | set(favourites)}


def list_counts(history_root, kind, label, *, mobile):
    """(recent, favourites) rows for a location in the plain lists."""
    recent = favourites = 0
    if history_root is None:
        return 0, 0
    for catalog in _catalog_files(history_root, mobile=mobile):
        try:
            value = catalog.read(normalize=False)
        except (OSError, ValueError):
            continue
        recent += sum(row_matches(row['source'], kind, label, history_root, mobile) for row in value['recent'])
        favourites += sum(row_matches(row['source'], kind, label, history_root, mobile) for row in value['favourites'])
    if mobile:
        seen = set()
        for path in _recent_files(history_root):
            try:
                items = json.loads(path.read_text()) if not path.is_symlink() else []
            except (OSError, ValueError):
                continue
            for item in items if isinstance(items, list) else ():
                key = json.dumps(item, sort_keys=True, default=str)
                if key not in seen and row_matches(_mobile_recent_kind(item), kind, label, history_root, mobile):
                    seen.add(key)
                    recent += 1
    return recent, favourites


def delete_lists(history_root, kind, label, *, mobile, recent=True, favourites=True):
    """Remove a location's rows from the plain Recent and Favourites lists."""
    from commonUtils.persistence import atomic_write_json
    from services.documents import catalog as catalogs
    fields = [field for field, chosen in (('recent', recent), ('favourites', favourites)) if chosen]
    if fields:
        delete_sealed_lists(history_root, kind, label, mobile=mobile, recent=recent, favourites=favourites)
    for catalog in _catalog_files(history_root, mobile=mobile):
        with catalogs._lock:
            try:
                value = catalog.read(normalize=False)
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                continue
            changed = False
            for field in fields:
                kept = [row for row in value[field] if not row_matches(row['source'], kind, label, history_root, mobile)]
                changed |= len(kept) != len(value[field])
                value[field] = kept
            if changed:
                catalog.save(value)
    if mobile and recent:
        for path in _recent_files(history_root):
            if path.is_symlink() or path.parent.is_symlink():
                continue
            try:
                items = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if not isinstance(items, list):
                continue
            kept = [item for item in items if not row_matches(_mobile_recent_kind(item), kind, label, history_root, mobile)]
            if len(kept) != len(items):
                atomic_write_json(path, kept)


SEALED_LIST_FOLDERS = ('DocumentCatalog', 'DocumentRecent', 'CredentialDocumentLists')


def session_list_files(history_root, *, mobile=None):
    """Sealed Recent/Favourites/open lists of session-only credentials (no key needed to delete)."""
    if history_root is None:
        return []
    root = Path(history_root)
    names = (SEALED_LIST_FOLDERS if mobile is None else
             ('DocumentCatalog', 'CredentialDocumentLists') if mobile else ('DocumentCatalog', 'DocumentRecent'))
    found = []
    for name in names:
        folder = root / name
        if folder.is_symlink() or not folder.is_dir():
            continue
        pattern = '*/*.zip' if name == 'CredentialDocumentLists' else '*.zip'
        found += [path for path in folder.glob(pattern) if path.is_file() and not path.is_symlink()]
    return found


def sealed_list_counts(history_root, *, mobile=None):
    """{(kind, label): (recent, favourites)} from the plain manifests beside sealed lists."""
    from services.location_cache.sealing import read_counts
    totals = {}
    for path in session_list_files(history_root, mobile=mobile):
        for place, counts in (read_counts(path) or {}).items():
            recent, favourites = totals.get(place, (0, 0))
            # Reopen-on-launch rows are recents too; most are also in the recent list.
            totals[place] = (recent + max(counts['recent'], counts['open']), favourites + counts['favourites'])
    return totals


def older_lists(history_root):
    """Sealed lists from earlier versions, not counted by location until their connection unlocks."""
    from services.location_cache.sealing import read_counts
    return [path.relative_to(history_root).as_posix() for path in session_list_files(history_root)
            if read_counts(path) is None]


def delete_sealed_lists(history_root, kind, label, *, mobile=None, recent=True, favourites=True):
    """Delete the sealed lists holding a location's rows (their other rows go with them).

    A sealed list cannot be edited without its key, so one is deleted only when
    every kind of row it holds was chosen: deleting recents never takes a
    sealed list that also holds favourites, and the reverse.
    """
    from services.location_cache.sealing import read_counts
    removed = 0
    for path in session_list_files(history_root, mobile=mobile):
        places = read_counts(path) or {}
        if (kind, label) not in places:
            continue
        holds_recent = any(counts['recent'] or counts['open'] for counts in places.values())
        holds_favourites = any(counts['favourites'] for counts in places.values())
        if (holds_recent and not recent) or (holds_favourites and not favourites):
            continue
        _delete_sealed_list(path)
        removed += 1
    return removed


# Mobile sets this to ``document_lists.forget_cache``: it removes one credential's
# sealed lists and the copy each open window holds, so none is written back.
forget_credential_lists = None


def _delete_sealed_list(path):
    from services.location_cache.sealing import delete_list
    if path.parent.parent.name == 'CredentialDocumentLists' and forget_credential_lists is not None:
        forget_credential_lists(path.parent.parent, path.parent.name)
        return
    delete_list(path)
    if path.parent.parent.name == 'CredentialDocumentLists':
        try:
            path.parent.rmdir()
        except OSError:
            pass


# --- One summary for the settings pages -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Saved:
    kind: str
    label: str
    folder: Path | None
    graphs: int
    graph_bytes: int
    positions: int
    bookmarks: int
    recent: int
    favourites: int
    indexes: int = 0
    graph_folders: tuple = ()
    # (store key, count, bytes) from stores plugged into the location cache manager.
    extra: tuple = ()
    index_bytes: int = 0

    @property
    def empty(self):
        return not (self.graphs or self.positions or self.bookmarks or self.recent or self.favourites
                    or self.indexes or self.index_bytes or any(count for _, count, _ in self.extra))

    def count(self, key):
        """How many of one kind of saved data this location keeps."""
        for name, count, _ in self.extra:
            if name == key:
                return count
        return getattr(self, key, 0) if key in _BUILT_IN else 0

    @property
    def size(self):
        return self.graph_bytes + self.index_bytes + sum(size for _, _, size in self.extra)


_BUILT_IN = ('graphs', 'positions', 'bookmarks', 'recent', 'favourites', 'indexes')


def _read_meta(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _is_location(folder):
    """Whether a Local folder is a location (device or app folder), not one library."""
    return folder.name == DEVICE or _read_meta(folder / 'location.json').get('role') in ('location', COPY_ROLE)


def _graph_stats(entry):
    if entry.kind == LOCAL:
        if _is_location(entry.folder):
            return 0, 0
        graph = entry.folder / 'graph.z'
        return (1, graph.stat().st_size) if graph.is_file() and not graph.is_symlink() else (0, 0)
    graphs = [child for child in entry.folder.iterdir() if child.is_dir() and _KEY.match(child.name)]
    return len(graphs), sum(_size(child) for child in graphs)


def summary(root, history_root, *, mobile):
    """Every location with saved data, merging graphs, history and lists.

    Local libraries' graphs are listed by folder; reading history and lists for
    ordinary files are listed once, as This device. Rows that match no saved
    folder (for example a remote only in Recent) are listed by connection name.
    """
    found = []
    labels = set()
    grouped = {}
    # Read the history folders and lists once, not once per location.
    present = set(_history_files(history_root)) if history_root is not None else set()
    lists = all_list_counts(history_root, mobile=mobile)
    # Session-only connections' sealed lists count toward their own location.
    for place, (recent, favourites) in sealed_list_counts(history_root, mobile=mobile).items():
        old_recent, old_favourites = lists.get(place, (0, 0))
        lists[place] = (old_recent + recent, old_favourites + favourites)

    def list_counts(history_root, kind, label, *, mobile):
        return lists.get((kind, label), (0, 0))
    for entry in entries(root):
        graphs, size = _graph_stats(entry)
        if entry.kind == LOCAL and not _is_location(entry.folder):
            if not graphs:
                continue
            if mobile:
                # Mobile lists locations: a Neural view joins its rclone copy,
                # or This device.
                segment = _read_meta(entry.folder / 'location.json').get('copy')
                place = ((copy_location(root, segment)[1].name, segment) if isinstance(segment, str) and segment
                         else (DEVICE, DEVICE_LABEL))
                grouped.setdefault(place, []).append((entry.folder, size))
            else:
                found.append(Saved(LOCAL, entry.label, entry.folder, graphs, size, 0, 0, 0, 0,
                                   graph_folders=(entry.folder,)))
            continue
        positions, bookmarks = history_counts(root, history_root, entry.folder, present)
        recent, favourites = list_counts(history_root, entry.kind, entry.label, mobile=mobile)
        labels.add((entry.kind, entry.label))
        indexes, index_bytes = index_stats(history_root, entry.folder) if history_root is not None else (0, 0)
        found.append(Saved(entry.kind, entry.label, entry.folder, graphs, size, positions, bookmarks, recent, favourites,
                           indexes, index_bytes=index_bytes))
    # Neural views join the location they live in (mobile lists locations).
    for (name, label), libraries in grouped.items():
        size = sum(size for _, size in libraries)
        folders = tuple(folder for folder, _ in libraries)
        match = next((index for index, item in enumerate(found)
                      if item.kind == LOCAL and item.folder is not None and item.folder.name == name), None)
        if match is None:
            labels.add((LOCAL, label))
            recent, favourites = list_counts(history_root, LOCAL, label, mobile=mobile)
            found.append(Saved(LOCAL, label, Path(root) / LOCAL / name, len(folders), size, 0, 0, recent, favourites,
                               graph_folders=folders))
        else:
            item = found[match]
            found[match] = replace(item, graphs=item.graphs + len(folders), graph_bytes=item.graph_bytes + size,
                                   graph_folders=item.graph_folders + folders)
    # Lists name locations that have no folder yet (opened before this version).
    extra = set(lists)
    for kind, label in sorted(extra - labels):
        recent, favourites = list_counts(history_root, kind, label, mobile=mobile)
        if recent or favourites:
            found.append(Saved(kind, label, None, 0, 0, 0, 0, recent, favourites))
    found = [item for item in found if not item.empty]
    return sorted(found, key=lambda item: (KINDS.index(item.kind), item.folder is None or item.folder.name != DEVICE,
                                           item.label.casefold()))


def delete_saved(root, history_root, item, *, mobile, graphs=True, positions=True, bookmarks=True,
                 recent=True, favourites=True, indexes=True):
    """Delete the chosen kinds of saved data for one location; no password needed."""
    if item.folder is not None:
        if indexes and history_root is not None:
            delete_index_files(root, history_root, item.folder)
        if (positions or bookmarks) and history_root is not None:
            delete_history(root, history_root, item.folder, positions=positions, bookmarks=bookmarks)
        if graphs:
            if item.kind == LOCAL:
                for folder in item.graph_folders:
                    if Path(folder).exists():
                        delete(root, folder)
            elif item.folder.is_dir():
                for child in list(item.folder.iterdir()):
                    if child.is_dir() and not child.is_symlink() and _KEY.match(child.name):
                        shutil.rmtree(child)
    if (recent or favourites) and history_root is not None:
        delete_lists(history_root, item.kind, item.label, mobile=mobile, recent=recent, favourites=favourites)
    if item.folder is not None:
        _remove_if_empty(root, item.folder)


def delete_all_graphs(root):
    """Delete every saved graph; reading history lists stay."""
    for entry in entries(root):
        if entry.kind == LOCAL:
            if not _is_location(entry.folder):
                delete(root, entry.folder)
            continue
        for child in list(entry.folder.iterdir()):
            if child.is_dir() and not child.is_symlink() and _KEY.match(child.name):
                shutil.rmtree(child)
        _remove_if_empty(root, entry.folder)


def _remove_if_empty(root, folder):
    if folder.is_dir() and not folder.is_symlink():
        left = [child for child in folder.iterdir() if child.name not in ('location.json', 'connection.json', HISTORY, INDEX)]
        if not left and not _manifest(folder) and not _manifest(folder, INDEX):
            delete(root, folder)


def describe(item):
    """Plain words for what a location keeps, for the settings pages."""
    parts = []
    if item.graphs:
        parts.append('cached neural view' if item.graphs == 1 else f'{item.graphs} cached neural views')
    for count, one, many in ((item.positions, 'reading position', 'reading positions'),
                             (item.bookmarks, 'bookmark', 'bookmarks'),
                             (item.recent, 'recent file', 'recent files'),
                             (item.favourites, 'favourite', 'favourites'),
                             (item.indexes, 'cached encrypted folder listing', 'cached encrypted folder listings')):
        if count:
            parts.append(f'{count} {one if count == 1 else many}')
    return ', '.join(parts)


def tidy(root, history_root):
    """Drop history entries whose files are gone and remove empty location folders."""
    if history_root is None:
        return 0
    present = set(_history_files(history_root))
    removed = 0
    with _history_lock:
        for entry in entries(root):
            files = _manifest(entry.folder)
            kept = [name for name in files if name in present]
            if len(kept) != len(files):
                _write_json(entry.folder / HISTORY, dict(version=1, files=kept))
                removed += len(files) - len(kept)
                _registered.difference_update({(str(entry.folder), name) for name in files if name not in kept})
            indexes = _manifest(entry.folder, INDEX)
            alive = [name for name in indexes if (Path(history_root) / name).exists()]
            if len(alive) != len(indexes):
                _write_json(entry.folder / INDEX, dict(version=1, files=alive))
                removed += len(indexes) - len(alive)
                _registered.difference_update({(str(entry.folder), name) for name in indexes if name not in alive})
            left = [child for child in entry.folder.iterdir()
                    if child.name not in ('location.json', 'connection.json', HISTORY, INDEX)]
            if not left and not kept and not alive:
                delete(root, entry.folder)
    return removed


def run_migration(*, cache_directory=None, root=None, history_root=None):
    """Launch migration for desktop (background thread) and mobile (startup job)."""
    result = migrate(cache_directory=cache_directory, root=root)
    try:
        if history_root is None and root is None:
            from commonUtils.filesystem.storage import cache_directory as shared
            history_root = shared(create=False)
        result['tidied'] = tidy(root or default_root(), history_root)
        result['merged'] = merge_device_folders(root or default_root())
        result['sorted'] = sort_older_history(root or default_root(), history_root)
    except (OSError, ValueError, RuntimeError):
        result.setdefault('tidied', 0)
        result.setdefault('sorted', 0)
    return result



# --- LocalCrypt name index per connection ------------------------------------------------------------------------

def index_tracker(provider, index_folder):
    """Attribute a LocalCrypt connection's sealed index files to its location.

    The desktop index lives in the shared cache folder; the mobile one in the
    private root's ``Cache``. Returns None when the location is unknown.
    """
    try:
        index_folder = Path(index_folder)
        identity, protected = _folder_identity(provider, '')
        desktop = False
        try:
            from commonUtils.filesystem.storage import cache_directory
            desktop = index_folder.parent.resolve() == Path(cache_directory(create=False)).resolve()
        except (OSError, RuntimeError, ValueError):
            desktop = False
        if desktop:
            root, history_root = default_root(), index_folder.parent
        elif index_folder.parent.name == 'Cache':
            history_root = index_folder.parent.parent
            root = mobile_root(history_root)
        else:
            return None
        location = history_location(identity, protected, root)
        if location is None or location[0] == LOCAL:
            _not_saved(provider, f'name index has no location ({identity[:2] if identity else identity})')
            return None
    except Exception as error:
        try:
            _not_saved(provider, f'name index tracking failed ({type(error).__name__})')
        except Exception:
            pass
        return None

    def track(path):
        remember_history(location, history_root, path, INDEX)
        if (str(location[1]), Path(path).resolve().relative_to(Path(history_root).resolve()).as_posix()) not in _registered:
            _not_saved(provider, f'name index part not recorded ({Path(path).name})')
    return track


def index_count(folder):
    return len(_manifest(Path(folder), INDEX))


def index_stats(history_root, folder):
    """(folders, bytes) a connection's name index covers, read without its key.

    Each record ZIP is one folder; a copies database lists one row per folder
    under a hashed scope, so counting rows reveals no name.
    """
    import sqlite3
    folders = size = 0
    history_root = Path(history_root)
    for name in _manifest(Path(folder), INDEX):
        path = history_root / name
        try:
            if path.is_symlink() or not path.is_file():
                continue
            size += sum(candidate.stat().st_size for candidate in
                        (path, path.with_name(path.name + '-wal')) if candidate.is_file())
            if path.suffix == '.zip':
                folders += 1
                continue
            connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)
            try:
                folders += connection.execute('SELECT count(*) FROM folders').fetchone()[0]
            finally:
                connection.close()
        except (OSError, sqlite3.Error):
            continue
    return folders, size


_LEGACY_SLOT = re.compile(r'(root-[0-9a-f]|[0-9a-f]{3}|[0-9a-f]{2})\.zip\Z')


def retire_legacy_index_files(history_root, root):
    """Delete LocalCrypt listing files no version reads any more; returns how many.

    Earlier versions kept a sealed ZIP per folder (``records/``) and, before
    that, shared slot files beside them. Listings now live only in each
    connection's encrypted database (``copies/``); folders are listed again
    when next browsed. Needs no key, and never follows links.
    """
    history_root = Path(history_root)
    removed = []
    with _history_lock:
        for base in (history_root / 'LocalCryptNames', history_root / 'Cache' / 'LocalCryptNames'):
            if base.is_symlink() or not base.is_dir():
                continue
            records = base / 'records'
            candidates = [path for path in base.iterdir() if _LEGACY_SLOT.match(path.name)]
            if records.is_dir() and not records.is_symlink():
                for bucket in records.iterdir():
                    if bucket.is_dir() and not bucket.is_symlink():
                        candidates += [path for path in bucket.iterdir() if path.suffix == '.zip']
            for path in candidates:
                try:
                    if path.is_file() and not path.is_symlink():
                        path.unlink()
                        removed.append(path)
                except OSError:
                    continue  # Tried again at the next launch.
            if records.is_dir() and not records.is_symlink():
                for bucket in records.iterdir():
                    try:
                        bucket.rmdir()
                    except OSError:
                        pass
                try:
                    records.rmdir()
                except OSError:
                    pass
        if removed:
            gone = set()
            for path in removed:
                try:
                    gone.add(path.relative_to(history_root).as_posix())
                except ValueError:
                    pass
            for entry in entries(root):
                files = _manifest(entry.folder, INDEX)
                kept = [name for name in files if name not in gone]
                if len(kept) != len(files):
                    _write_json(entry.folder / INDEX, dict(version=1, files=kept))
            _registered.difference_update({item for item in _registered if item[1] in gone})
    return len(removed)


def _index_sample(path):
    """One sealed piece of an index file, to test which key opens it."""
    import sqlite3
    from services.documents.credential_state import LIMIT
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if path.suffix == '.zip':
            with path.open('rb') as stream:
                data = stream.read(LIMIT + 2049)
            return data if len(data) <= LIMIT + 2048 else None
        connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)
        try:
            row = connection.execute('SELECT sealed FROM batches LIMIT 1').fetchone()
        finally:
            connection.close()
        return bytes(row[0]) if row and len(row[0]) <= LIMIT + 2048 else None
    except (OSError, ValueError, sqlite3.Error):
        return None


def claim_index(root, history_root, owners, *, limit=4000, cancelled=lambda: False):
    """Give older name index parts to the unlocked LocalCrypt connection whose key opens them.

    ``owners`` are as for ``claim_history``. A part joins the connection's
    existing location; one without a location yet waits until the connection
    keeps other data. Returns how many moved.
    """
    if history_root is None or not owners:
        return 0
    history_root = Path(history_root)
    folders = {(entry.kind, entry.label): entry.folder for entry in entries(root) if entry.kind == LOCALCRYPT}
    owners = [(kind, label, open_sealed, folders[(kind, label)])
              for kind, label, open_sealed in owners if (kind, label) in folders]
    moved = tried = 0
    for name in older_index(root, history_root) if owners else ():
        path = history_root / name
        sealed = _index_sample(path)
        if sealed is None:
            continue
        for kind, label, open_sealed, folder in owners:
            if cancelled() or tried >= limit:
                return moved
            attempt = (str(history_root), name, kind, label)
            if attempt in _claim_tried:
                continue
            _claim_tried.add(attempt)
            tried += 1
            try:
                open_sealed(sealed)
            except Exception:
                continue
            remember_history((kind, folder, label), history_root, path, INDEX)
            moved += 1
            break
    return moved


def delete_index_files(root, history_root, folder):
    """Delete a connection's sealed name index; it is rebuilt when next browsed."""
    folder = Path(folder)
    if not _inside(root, folder):
        raise ValueError('That saved data is not in the Location Data folder.')
    history_root = Path(history_root)
    with _history_lock:
        files = _manifest(folder, INDEX)
        for name in files:
            path = history_root / name
            for candidate in (path, path.with_name(path.name + '-wal'), path.with_name(path.name + '-shm')):
                if candidate.is_symlink() or any(part.is_symlink() for part in candidate.parents
                                                 if part.is_relative_to(history_root)):
                    continue
                try:
                    candidate.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    continue  # In use; it is retried on the next delete.
        kept = [name for name in files if (history_root / name).exists()]
        _write_json(folder / INDEX, dict(version=1, files=kept))
        _registered.difference_update({(str(folder), name) for name in files if name not in kept})
