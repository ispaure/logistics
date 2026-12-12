"""LocalCrypt folder listings: the encrypted counterpart of the plain folder listings.

Each connection keeps one SQLite file of listings (``copies/<key>.sqlite3``),
sealed in batches with its credential ZIP key, on desktop and mobile alike.
Earlier versions also wrote one sealed ZIP per folder (``records/``) and older
slot files; launch migration deletes those (``location_data.retire_legacy_index_files``),
and folders are listed again when next browsed.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from collections import OrderedDict
from contextlib import contextmanager
from hashlib import sha256
import json
import os
import stat
from threading import RLock, local

from commonUtils.runtime.operations import check_cancelled
from services.documents.credential_state import LIMIT, credential_authority


def _directory_revision(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_mtime_ns, info.st_ctime_ns


class DirectoryIndex:
    def __init__(self, provider, folder, cipher, *, memory=None, scope=None):
        self.provider, self.folder, self.cipher = provider, folder, cipher
        self.memory, self.scope = memory, scope
        self.rows, self.lock = OrderedDict(), RLock()
        self._batch_work = local()
        self.closed = False
        self._tracker = None

    def _track(self, path):
        """List a written index file under its connection, for Settings to delete."""
        if self.folder is None:
            return
        try:
            if self._tracker is None:
                from services.location_data import index_tracker
                self._tracker = index_tracker(self.provider, self.folder) or (lambda path: None)
            self._tracker(path)
        except Exception:
            pass

    def close(self):
        with self.lock:
            self.closed = True
            self.rows.clear()

    def credentials_changed(self):
        self.close()

    def _check(self, cancelled):
        check_cancelled(cancelled)
        self.provider._note_check()
        if self.closed:
            raise ValueError('Encrypted directory index closed.')

    @contextmanager
    def cache_operation(self, cancelled):
        """Use one listings session for a traversal and its nested listings."""
        if self.folder is None or hasattr(self._batch_work, 'current'):
            yield
            return
        work = self._batch_work.current = {'cancelled': cancelled}
        try:
            yield
            if (store := work.get('store')) is not None:
                store.flush()
        finally:
            if (store := work.get('store')) is not None:
                store.close()
            del self._batch_work.current

    def _batch_store(self):
        work = getattr(self._batch_work, 'current', None)
        if work is None:
            return None
        if 'store' not in work:
            work['store'] = None
            try:
                self._check(work['cancelled'])
                root = self.provider.root.stat(follow_symlinks=False)
                identity = [credential_authority(self.provider), self.provider.storage_namespace,
                            self.cipher.identity, root.st_dev, root.st_ino]
                key = sha256(json.dumps(identity).encode()).hexdigest()
                copies = self.folder / 'copies'
                if any(path.is_symlink() for path in (copies, self.folder, self.folder.parent)):
                    return None
                from .cache_batches import EncryptedNameBatches
                work['store'] = EncryptedNameBatches(copies / f'{key}.sqlite3', self.cipher,
                                                    lambda: self._check(work['cancelled']))
                self._track(copies / f'{key}.sqlite3')
            except (OSError, ValueError, RuntimeError):
                pass
        return work['store']

    @contextmanager
    def _listings(self, cancelled):
        """This connection's encrypted listings: the current session's, or one for this call."""
        with self.cache_operation(cancelled):
            yield self._batch_store()

    def _fingerprint(self, folder, cancelled, inventory=None):
        self.provider._note_guard(folder)
        before = folder.stat(follow_symlinks=False)
        entries = []
        windows = os.name == 'nt'
        with os.scandir(folder) as children:
            for child in children:
                check_cancelled(cancelled)
                path = folder / child.name if windows else None
                if child.is_symlink() or (windows and hasattr(path, 'is_junction') and path.is_junction()):
                    raise ValueError('Linked encrypted storage is not supported.')
                # Windows DirEntry.stat omits the hard-link count and file ID.
                info = (path.stat(follow_symlinks=False) if windows else child.stat(follow_symlinks=False))
                directory = stat.S_ISDIR(info.st_mode)
                if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                    raise ValueError('Choose an independent regular file or folder.')
                if inventory is not None:
                    inventory.append((child.name, info, directory))
                entries.append((child.name, info.st_mode, info.st_ino, info.st_size,
                                info.st_mtime_ns, info.st_ctime_ns))
                if len(entries) > 10000:
                    raise ValueError('Folder listing exceeds 10,000 entries.')
        self._check(cancelled)
        self.provider._note_guard(folder)
        after = folder.stat(follow_symlinks=False)
        parent_revision = _directory_revision(after)
        if _directory_revision(before) != parent_revision:
            return None
        inode = before.st_dev, before.st_ino
        revision = sha256(json.dumps([inode, sorted(entries)], ensure_ascii=True).encode()).hexdigest()
        return inode, revision, parent_revision

    def _scope(self, inode):
        """A folder's opaque key in the listings; None when nothing may be saved."""
        if self.folder is None:
            return None
        self.cipher.identity
        authority = credential_authority(self.provider)
        # The full opaque key prevents unrelated folders from replacing each other.
        return sha256(json.dumps([authority, self.provider.storage_namespace, inode]).encode()).hexdigest()

    def _validated_record(self, record, scope, path, revision):
        binding = record.get('binding') if isinstance(record, dict) else None
        if (not isinstance(binding, list) or len(binding) != 4 or binding[:3] != [1, scope, path]
                or (revision is not None and binding[3] != revision)):
            return None
        rows = record['rows']
        if isinstance(rows, list) and all(
                isinstance(row, dict) and type(row.get('directory')) is bool
                and self.provider.relative(row['path']) == row['path']
                and row['path'] == '/'.join(filter(None, (path, row['name'])))
                and row['path'].rpartition('/')[0] == path for row in rows):
            stamp = record.get('folder_revision')
            if not isinstance(stamp, list) or len(stamp) != 5 or any(type(value) is not int for value in stamp):
                stamp = ()
            return binding[3], rows, tuple(stamp)
        return None

    def _read_record(self, scope, path, cancelled, revision=None):
        """(revision, rows, folder stamp) saved for a folder, or None."""
        if scope is None:
            return None
        with self._listings(cancelled) as store:
            if store is None:
                return None
            try:
                return self._validated_record(store.read(scope), scope, path, revision)
            except (ValueError, KeyError, TypeError):
                return None

    def _store_record(self, path, revision, rows, folder_revision, cancelled, *, scope):
        if scope is None:
            return
        record = dict(binding=[1, scope, path, revision], rows=rows, folder_revision=folder_revision)
        if len(json.dumps(record).encode()) > LIMIT:
            return
        # A disposable cache: a listing that cannot be saved is listed again later.
        with self._listings(cancelled) as store:
            if store is not None:
                store.add(scope, record, root=not path)

    def cached_listing(self, path, *, cancelled, locate, on_current=None):
        """Read search hints and optionally confirm a current filename snapshot."""
        with self.provider.operation(cancelled):
            self._check(cancelled)
            with self.lock:
                saved = self._cached_rows(path)
            folder = None
            if saved is not None:
                _, data, stamp = saved
                rows = json.loads(data)
            else:
                if self.folder is None:
                    return ()
                try:
                    folder = locate(path)
                    info = folder.stat(follow_symlinks=False)
                    record = self._read_record(self._scope((info.st_dev, info.st_ino)), path, cancelled)
                except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                    record = None
                self._check(cancelled)
                if record is None:
                    return ()
                revision, rows, stamp = record
                self._remember(path, revision, rows, cancelled, stamp)
            current = False
            if on_current is not None and stamp:
                try:
                    if folder is None:
                        folder = locate(path)
                    current = _directory_revision(folder.stat(follow_symlinks=False)) == stamp
                except (OSError, ValueError):
                    pass
            self._check(cancelled)
            if current:
                on_current()
            return rows

    def listing(self, path, *, cancelled, from_inventory=None, locate=None, cache_status=lambda phase: None,
                names_only=False):
        provider = self.provider
        with provider.operation(cancelled):
            self._check(cancelled)
            folder = (locate or provider._locate)(path)
            cache_status('checking')
            if names_only:
                with self.lock:
                    cached = self._cached_rows(path)
                if cached is not None and cached[2]:
                    try:
                        stamp = _directory_revision(folder.stat(follow_symlinks=False))
                    except FileNotFoundError:
                        stamp = ()
                    if cached[2] == stamp:
                        self._check(cancelled)
                        cache_status('cached')
                        return json.loads(cached[1])
            inventory = [] if from_inventory is not None else None
            try:
                signature = (self._fingerprint(folder, cancelled, inventory)
                             if inventory is not None else self._fingerprint(folder, cancelled))
            except FileNotFoundError:
                signature = None
            if signature is None:
                cache_status('refreshing')
                return provider.list(path, cancelled=cancelled)
            inode, revision, parent_revision = signature
            with self.lock:
                cached = self._cached_rows(path)
            if cached is not None and cached[0] == revision:
                self._check(cancelled)
                rows = json.loads(cached[1])
                if not cached[2]:
                    self._remember(path, revision, rows, cancelled, parent_revision)
                    try:
                        self._store_record(path, revision, rows, parent_revision, cancelled,
                                           scope=self._scope(inode))
                    except (OSError, ValueError, RuntimeError):
                        pass
                cache_status('cached')
                return rows
            scope = None
            try:
                scope = self._scope(inode)
                record = self._read_record(scope, path, cancelled, revision)
                if record is not None:
                    _, rows, stamp = record
                    self._remember(path, revision, rows, cancelled, parent_revision)
                    if not stamp:
                        self._store_record(path, revision, rows, parent_revision, cancelled, scope=scope)
                    cache_status('cached')
                    return rows
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                pass  # A disposable cache can always be rebuilt from the provider.
            cache_status('refreshing')
            if from_inventory is None:
                rows = provider.list(path, cancelled=cancelled)
                try:
                    unchanged = self._fingerprint(folder, cancelled) == signature
                except FileNotFoundError:
                    unchanged = False
            else:
                rows, unchanged = from_inventory(folder, path, inventory, cancelled)
                # The loader rechecks each decoded entry against the same
                # metadata used for the fingerprint. Check the parent too so
                # additions, moves and removals prevent a saved publication.
                try:
                    unchanged = unchanged and _directory_revision(
                        folder.stat(follow_symlinks=False)) == parent_revision
                except FileNotFoundError:
                    unchanged = False
            # Keep only search metadata. Live opens still validate the resource.
            rows = [{key: row[key] for key in ('name', 'path', 'directory', 'size', 'modified') if key in row}
                    for row in rows]
            self._check(cancelled)
            if unchanged:
                self._remember(path, revision, rows, cancelled, parent_revision)
                self._store_record(path, revision, rows, parent_revision, cancelled, scope=scope)
            self._check(cancelled)
            return rows

    def _cached_rows(self, path):
        if self.memory is not None:
            generation, *key = self.scope
            shared = self.memory.get(generation, (*key, path))
            if shared is not None:
                return shared
        if path in self.rows:
            self.rows.move_to_end(path)
            return self.rows[path]
        return None

    def _remember(self, path, revision, rows, cancelled, folder_revision):
        data = json.dumps(rows).encode()
        value = (revision, data, folder_revision)
        with self.lock:
            self._check(cancelled)
            if self.memory is not None:
                generation, *key = self.scope
                self.memory.put(generation, (*key, path), value)
            if len(data) <= LIMIT:
                self.rows.pop(path, None)
                self.rows[path] = value
                while len(self.rows) > 64:
                    self.rows.popitem(last=False)
