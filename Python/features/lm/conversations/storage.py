"""Feature-owned private data, atomic publication and optimistic revisions."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from copy import deepcopy
from collections import Counter
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path

from commonUtils.persistence import atomic_write_bytes, atomic_write_json
from commonUtils.filesystem.names import filename_error
from commonUtils.filesystem.snapshots import file_revision
from commonUtils.runtime.streams import read_up_to
from .screenshots import image_url
from .records import base_url, identity, now, validate_conversation

MAX_FILE_BYTES = 32 * 1024 * 1024


class ConflictError(ValueError):
    pass


def folder_name(value):
    """Portable relative folder names; never allow escape from conversation storage."""
    if not isinstance(value, str):
        raise ValueError('Invalid conversation folder.')
    if value == '':
        return ''
    for part in value.split('/'):
        if filename_error(part):
            raise ValueError('Use relative folder names separated by /, without .., reserved names or special path characters.')
    return value


class Store:
    def __init__(self, root=None, *, lock_factory=None):
        if lock_factory is None:
            from .qt_lock_files import lock_file
            lock_factory = lock_file
        self.lock_factory = lock_factory
        if root is None:
            from services.personal_preferences import preferences_path
            root = preferences_path().parent / 'LM'
        self.root = Path(root)
        self.folder = self.root / 'conversations'
        self._sidebar_records = {}

    def _read(self, path):
        with path.open('rb') as stream:
            content = read_up_to(stream, MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise ValueError('LM data exceeds the 32 MiB file limit; original preserved.')
        return json.loads(content.decode('utf-8'))

    def lease(self, key):
        """Nonblocking OS-backed Qt lock with automatic dead-process recovery."""
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.folder_path(create=True)
        lock = self.lock_factory(str(self.folder / (identity(key) + '.lock')))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise ConflictError('This conversation is open in another Logistics window. Close it there, then reopen here.')
        return lock

    def folder_path(self, name='', *, create=False):
        name = folder_name(name)
        if create:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.folder
        for part in ['', *(name.split('/') if name else [])]:
            if part:
                path /= part
            if path.is_symlink() or (path.exists() and not path.is_dir()):
                raise ValueError('Conversation folders must be real directories, not links or files.')
            if create:
                path.mkdir(exist_ok=True, mode=0o700)
        return path

    def folders(self):
        root = self.folder_path()
        result = []
        if root.exists():
            for parent, directories, _ in os.walk(root, followlinks=False):
                directories[:] = [name for name in directories
                                  if not (Path(parent) / name).is_symlink()]
                for name in list(directories):
                    relative = (Path(parent) / name).relative_to(root).as_posix()
                    try:
                        folder_name(relative)
                    except ValueError:
                        directories.remove(name)
                        continue
                    result.append(relative)
        return sorted(result, key=str.casefold)

    def create_folder(self, name):
        return self.folder_path(name, create=True)

    def _paths(self, folders=None):
        for name in ['', *(self.folders() if folders is None else folders)]:
            for path in self.folder_path(name).glob('*.json'):
                if not path.is_symlink() and path.is_file():
                    yield path

    def path(self, key):
        identity(key)
        matches = [path for path in self._paths() if path.stem == key]
        if len(matches) > 1:
            raise ConflictError('Duplicate conversation IDs found in different folders; originals preserved. Remove the duplicate copy before reopening.')
        return matches[0] if matches else self.folder_path() / (key + '.json')

    def _load_path(self, path):
        data = validate_conversation(self._read(path))
        if data['id'] != path.stem:
            raise ValueError('Conversation file identity mismatch; original preserved.')
        # Actual placement wins, including legacy files moved manually on disk.
        parent = path.parent.relative_to(self.folder)
        data['folder'] = folder_name(parent.as_posix() if parent.parts else '')
        return data

    def load(self, key):
        return self._load_path(self.path(key))

    def remember_selection(self, key):
        atomic_write_json(self.root / 'selected-conversation.json', identity(key))

    def selected_key(self):
        path = self.root / 'selected-conversation.json'
        return identity(self._read(path)) if path.exists() else None

    def recent_configurations(self):
        """Read legacy selections one at a time without retaining conversation history."""
        candidates = []
        for path in self._paths():
            try:
                candidates.append((path.stat().st_mtime_ns, path))
            except FileNotFoundError:
                continue
        for _, path in sorted(candidates, reverse=True):
            try:
                record = self._load_path(path)
            except (ValueError, OSError):
                continue
            yield {key: record[key] for key in ('settings', 'model', 'profile_id')}

    def list(self, query='', *, folders=None, summaries=False):
        records, warnings = [], []
        recent = {}
        if not self.folder.exists():
            if summaries:
                self._sidebar_records.clear()
            return records, warnings
        paths = list(self._paths(folders))
        duplicates = {key for key, count in Counter(p.stem for p in paths).items() if count > 1}
        query = query.casefold()
        for path in paths:
            try:
                if path.stem in duplicates:
                    raise ConflictError('Duplicate conversation ID; original preserved.')
                if summaries:
                    revision = file_revision(path, follow_symlinks=False)
                    cached = self._sidebar_records.get(path)
                    if cached is not None and cached[0] == revision:
                        recent[path] = cached
                        if not query or query in cached[1]['title'].casefold():
                            records.append(cached[1].copy())
                            continue
                data = self._load_path(path)
                record = data
                if summaries:
                    record = {key: data[key] for key in ('id', 'title', 'folder', 'updated')}
                    record.update(mode=data.get('mode', 'chat'), pinned=data.get('pinned', False))
                    recent[path] = revision, record
                if query:
                    haystack = data['title'] + '\n' + '\n'.join(message['content'] for message in data['messages'])
                    if query not in haystack.casefold():
                        continue
                records.append(record.copy() if summaries else record)
            except (OSError, ValueError, UnicodeError) as error:
                warnings.append(f'{path.relative_to(self.folder)}: {error}')
                recent.pop(path, None)
        if summaries:
            self._sidebar_records = recent
        return sorted(records, key=lambda d: (d.get('pinned', False), d['updated']), reverse=True), warnings

    @contextmanager
    def _publication(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.folder_path(create=True)
        lock = self.lock_factory(str(self.root / 'publication.lock'))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise ConflictError('LM storage is busy in another instance. Retry saving.')
        try:
            yield
        finally:
            lock.unlock()

    def save(self, data):
        validate_conversation(data)
        name = folder_name(data.get('folder', ''))
        with self._publication():
            path = self.path(data['id'])
            current = self._load_path(path) if path.exists() else None
            if (current is None and data['revision'] != 0) or (current and current['revision'] != data['revision']):
                raise ConflictError('Conversation changed on disk. Export your current copy before reopening.')
            if current and current['folder'] != name:
                raise ConflictError('Conversation folder changed. Reopen it or use Move to change its folder.')
            if current is None:
                path = self.folder_path(name, create=True) / (data['id'] + '.json')
            saved = deepcopy(data)
            saved['folder'] = name
            saved['revision'] += 1
            saved['updated'] = now()
            atomic_write_json(path, saved, max_bytes=MAX_FILE_BYTES)
            data.update(revision=saved['revision'], updated=saved['updated'], folder=name)

    def move(self, data, name, *, lease=None):
        """Move a versioned record; retire or roll back only verified unchanged paths."""
        from hashlib import sha256
        from commonUtils.filesystem.snapshots import file_revision, verified_file_snapshot
        name = folder_name(name)
        owned_lease = self.lease(data['id']) if lease is None else None
        if lease is not None and not lease.isLocked():
            raise ConflictError('Acquire the conversation edit lease before moving it.')
        try:
            with self._publication():
                source = self.path(data['id'])
                source_revision = file_revision(source, follow_symlinks=False)
                if source.is_symlink():
                    raise ConflictError('Conversation path became a link; reopen before moving.')
                current = self._load_path(source)
                if file_revision(source, follow_symlinks=False) != source_revision:
                    raise ConflictError('Conversation changed while loading; reopen before moving.')
                if current['revision'] != data['revision'] or current['folder'] != data.get('folder', ''):
                    raise ConflictError('Conversation changed on disk; reopen before moving.')
                if name == current['folder']:
                    return
                destination = self.folder_path(name, create=True) / source.name
                saved = deepcopy(current)
                saved.update(folder=name, revision=current['revision'] + 1, updated=now())
                content = json.dumps(saved, ensure_ascii=False, allow_nan=False).encode('utf-8')
                if len(content) > MAX_FILE_BYTES:
                    raise ValueError('Conversation exceeds the file size limit.')
                # Publish without replacing a racing destination; keep source until publication succeeds.
                atomic_write_bytes(destination, content, overwrite=False)
                expected_digest = sha256(content).digest()
                conflict = (f'Move copy changed or cannot be verified. Inspect {source} and '
                            f'{destination} before retrying; automatic cleanup was stopped.')
                def verify_copy():
                    if destination.is_symlink():
                        raise ConflictError(conflict)
                    try:
                        revision, digest = verified_file_snapshot(destination, max_bytes=len(content))
                        current_revision = file_revision(destination, follow_symlinks=False)
                    except (OSError, ValueError) as error:
                        raise ConflictError(conflict) from error
                    if digest != expected_digest or current_revision != revision:
                        raise ConflictError(conflict)
                    return revision
                def verify_source():
                    message = (f'Move source changed or became unavailable. Inspect {source} and '
                               f'{destination} before retrying; automatic cleanup was stopped.')
                    try:
                        revision = file_revision(source, follow_symlinks=False)
                    except OSError as error:
                        raise ConflictError(message) from error
                    if revision != source_revision:
                        raise ConflictError(message)
                published_revision = verify_copy()
                verify_source()
                try:
                    if file_revision(destination, follow_symlinks=False) != published_revision:
                        raise ConflictError(conflict)
                    source.unlink()
                except (OSError, ValueError):
                    verify_source()
                    if verify_copy() != published_revision:
                        raise ConflictError(conflict)
                    destination.unlink()
                    raise
                data.update(folder=name, revision=saved['revision'], updated=saved['updated'])
        finally:
            if owned_lease is not None:
                owned_lease.unlock()

    def move_folder(self, name, parent, *, active=None, lease=None):
        """Move a whole subtree atomically, retaining IDs and refusing active peers."""
        from commonUtils.filesystem.rename import rename_path
        name, parent = folder_name(name), folder_name(parent)
        if not name or parent == name or parent.startswith(name + '/'):
            raise ValueError('A folder cannot be moved into itself or a descendant.')
        destination = '/'.join(part for part in (parent, name.rsplit('/', 1)[-1]) if part)
        if destination == name:
            return name
        with self._publication(), ExitStack() as locks:
            source = self.folder_path(name)
            target = self.folder_path(parent) / source.name
            if not source.is_dir() or not target.parent.is_dir():
                raise ValueError('The source or destination folder no longer exists.')
            if target.exists() or target.is_symlink():
                raise ValueError('A folder with that name already exists at the destination.')
            for path in self._paths():
                if source in path.parents:
                    if active is not None and path.stem == active['id'] and lease is not None and lease.isLocked():
                        continue
                    lock = self.lease(path.stem)
                    locks.callback(lock.unlock)
            rename_path(source, target)
            if active is not None and (active.get('folder') == name or active.get('folder', '').startswith(name + '/')):
                active['folder'] = destination + active['folder'][len(name):]
        return destination

    def delete(self, data):
        with self._publication():
            current = self.load(data['id'])
            if current['revision'] != data['revision']:
                raise ConflictError('Conversation changed on disk; reopen before deleting.')
            self.path(data['id']).unlink()

    def profiles(self):
        path = self.root / 'profiles.json'
        if not path.exists():
            return [dict(id='local', name='LM Studio (localhost default)', base_url='http://localhost:1234/v1')]
        data = self._read(path)
        return self.validate_profiles(data)

    @staticmethod
    def validate_profiles(data):
        if not isinstance(data, list) or len(data) > 100:
            raise ValueError('Invalid server profiles; original file preserved.')
        result, seen = [], set()
        for entry in data:
            if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ('id', 'name', 'base_url')):
                raise ValueError('Invalid server profile.')
            if not entry['id'] or len(entry['id']) > 100 or entry['id'] in seen or not entry['name'].strip():
                raise ValueError('Server profiles need unique IDs and names.')
            seen.add(entry['id'])
            result.append(dict(id=entry['id'], name=entry['name'].strip(), base_url=base_url(entry['base_url'])))
        return result

    def save_profiles(self, profiles, expected):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = self.lock_factory(str(self.root / 'profiles.lock'))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise ConflictError('Server profiles are busy; retry.')
        try:
            if self.profiles() != expected:
                raise ConflictError('Server profiles changed in another instance; reopen the editor.')
            atomic_write_json(self.root / 'profiles.json', self.validate_profiles(profiles), max_bytes=128 * 1024)
        finally:
            lock.unlock()


def export_markdown(data):
    sections = [f'# {data["title"]}']
    for entry in data['messages']:
        status = '' if entry['status'] == 'complete' else f' ({entry["status"]})'
        sections.append(f'## {entry["role"].title()}{status}\n\n{entry["content"]}')
        for image in entry.get('images', []):
            sections.append(f'![Screenshot]({image_url(image)})')
    return '\n\n'.join(sections) + '\n'
