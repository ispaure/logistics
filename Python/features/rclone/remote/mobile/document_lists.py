"""Credential-password encrypted open/recent references; plaintext lives only in RAM."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
import asyncio
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import weakref
from threading import RLock
from time import time_ns

from commonUtils.persistence import atomic_write_bytes
from services.documents.limits import MOBILE_OPEN_LIMIT

LIMIT = 128 * 1024
_managers = weakref.WeakSet()
_cache_io_lock = RLock()


def cache_path(root, key):
    if not isinstance(key, str) or len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
        raise ValueError('Invalid credential document cache identity.')
    root = Path(root)
    path = root / key
    if root.is_symlink() or path.is_symlink():
        raise ValueError('Credential document caches cannot be linked.')
    return path


def _cache_file(path):
    """A scene's sealed list, or the plain count manifest Saved data reads beside it."""
    from services.location_cache.sealing import COUNTS_SUFFIX
    name = path.name
    stem = name[:-len(COUNTS_SUFFIX)] if name.endswith(COUNTS_SUFFIX) else (path.stem if path.suffix == '.zip' else '')
    return (not path.is_symlink() and path.is_file() and len(stem) == 64
            and all(c in '0123456789abcdef' for c in stem))


def forget_cache(root, key=None):
    """Serialize removal against writes, including every window's copy."""
    with _cache_io_lock:
        _forget_cache(root, key)


def _forget_cache(root, key=None):
    root = Path(root)
    if root.is_symlink():
        raise ValueError('Credential document caches cannot be linked.')
    directories = [cache_path(root, key)] if key else ([cache_path(root, p.name) for p in root.iterdir()] if root.exists() else [])
    for directory in directories:
        if not directory.exists():
            continue
        for path in directory.iterdir():
            if not _cache_file(path):
                raise ValueError('Unexpected credential document cache file.')
            path.unlink()
        directory.rmdir()
    for manager in tuple(_managers):
        if manager.root == root:
            manager.retire_writes(key)
            if manager.app.loop.is_running():
                manager.app.loop.call_soon_threadsafe(manager.forget_memory, key)
            else:
                manager.forget_memory(key)


def clear_recent_cache(root):
    """Erase locked packages and every scene; preserve loaded open references."""
    root = Path(root)
    with _cache_io_lock:
        managers = [manager for manager in tuple(_managers) if manager.root == root]
        for manager in managers:
            manager.retire_writes()
        if root.is_symlink():
            raise ValueError('Credential document caches cannot be linked.')
        for directory in root.iterdir() if root.exists() else ():
            directory = cache_path(root, directory.name)
            for path in directory.iterdir():
                if not _cache_file(path):
                    raise ValueError('Unexpected credential history file was preserved.')
                path.unlink()
            directory.rmdir()
        for manager in managers:
            for state in manager.states.values():
                state['recent'] = []
            manager.failed.clear()
            manager.publish_recent()
            for key in manager.states.keys() & manager.records().keys():
                manager.write(key)
            manager.queue_views()


class CredentialDocumentLists:
    def __init__(self, app, *, references, max_recent, reopen):
        self.app = app
        self.references, self.max_recent, self.reopen = references, max_recent, reopen
        self.root = app.private_root / 'CredentialDocumentLists'
        self.scene = sha256(getattr(app, 'window_id', 'primary').encode()).hexdigest()
        self.states = {}
        self._credential_generation = None
        self.failed = set()
        self.refreshing = False
        self.views_pending = False
        self._queued_writes = {}
        self._write_timers = {}
        self._write_tasks = set()
        _managers.add(self)
        from .cloud_bridge import CloudClient
        CloudClient.credential_state.document_observers.add(self)

    def credentials_changed(self):
        if self.app.active_host and not self.app.loop.is_closed():
            self.app.loop.call_soon_threadsafe(self.refresh)
            # Saved packages have no encrypted-list state, but their publication
            # still changes the connection badges in both document hubs.
            self.app.loop.call_soon_threadsafe(self.queue_views)

    def queue_views(self):
        if not self.views_pending and self.app.active_host and not self.app.loop.is_closed():
            self.views_pending = True
            self.app.loop.call_soon_threadsafe(self.refresh_views)

    def refresh_views(self):
        self.views_pending = False
        if self.app.active_host and hasattr(self.app, 'routes'):
            for destination in ('home', 'documents'):
                if destination == 'documents' and not hasattr(self.app, 'documents_sections'):
                    continue
                self.app.refresh_hub(destination)

    def records(self):
        client = getattr(self.app, 'cloud_client', None)
        return {record['document_cache_id']: record for record in getattr(client, 'package_records', ())
                if not record.get('saved') and record.get('document_cache_id')}

    def path(self, key):
        directory = cache_path(self.root, key)
        path = directory / (self.scene + '.zip')
        if path.is_symlink():
            raise ValueError('Credential document caches cannot be linked.')
        return path

    def validate(self, state, credential=None):
        if not isinstance(state, dict) or set(state) != {'version', 'credential', 'open', 'recent'} or state['version'] != 1:
            raise ValueError('Invalid encrypted document lists.')
        key = state['credential']
        if not isinstance(key, str) or len(key) != 64 or any(c not in '0123456789abcdef' for c in key) or (credential is not None and key != credential):
            raise ValueError('Encrypted document lists belong to a different credential.')
        for field, limit in (('open', MOBILE_OPEN_LIMIT), ('recent', self.max_recent)):
            if not isinstance(state[field], list) or len(state[field]) > limit:
                raise ValueError('Encrypted document list exceeds limits.')
            for item in state[field]:
                self.references.validate_reference(item)
                if field == 'open' and item['kind'] == 'video':
                    raise ValueError('Videos belong in recent history, not restored open documents.')
                if item['source']['type'] == 'local':
                    raise ValueError('Credential cache contains an unrelated local file.')
        return state

    def notice(self):
        label = getattr(self.app, 'recovery_notice', None)
        if label is not None:
            label.text = 'Could not restore or save encrypted document lists. The existing cache was preserved.'

    def refresh(self):
        if self.refreshing or not self.app.active_host:
            return
        self.refreshing = True
        try:
            client = self.app.cloud_client
            generation = (client, getattr(client, 'generation', None))
            if self._credential_generation is not None and self._credential_generation != generation:
                self.forget_memory()
            self._credential_generation = generation
            records = self.records()
            for key in set(self.states) - records.keys():
                self.forget_memory(key)
            for key in records.keys() - self.states.keys() - self.failed:
                try:
                    path = self.path(key)
                    state = dict(version=1, credential=key, open=[], recent=[])
                    if path.exists():
                        if path.stat().st_size > LIMIT + 1024:
                            raise ValueError('Encrypted document list exceeds limits.')
                        value = self.app.cloud_client.request('document_lists_open', id=key,
                            data=base64.b64encode(path.read_bytes()).decode())
                        raw = base64.b64decode(value, validate=True)
                        if len(raw) > LIMIT:
                            raise ValueError('Encrypted document list exceeds limits.')
                        state = self.validate(json.loads(raw), key)
                        if any(not self.belongs(item['source'], records[key]) for field in ('open', 'recent') for item in state[field]):
                            raise ValueError('Encrypted document lists belong to a different connection.')
                        from services.location_cache.sealing import read_counts
                        if read_counts(path) is None:
                            # Lists from earlier versions join their location once unlocked.
                            self.record_counts(path, state)
                    self.states[key] = state
                    self.queue_views()
                    self.migrate_plaintext(key, records[key])
                except (OSError, ValueError, TypeError, KeyError):
                    self.failed.add(key)
                    self.notice()
            for key, state in self.states.items():
                if key in records and key not in self.failed:
                    self.restore_open(key, [item for item in state['open'] if self.belongs(item['source'], records[key])])
            self.publish_recent()
        finally:
            self.refreshing = False

    def belongs(self, source, record):
        if source is None or source.get('type') == 'local':
            return False
        identity = source['identity']
        return (identity in record.get('identities', {}).values()
                or identity in record.get('crypt_identities', {}).values())

    def migrate_plaintext(self, key, record):
        history = self.app.recent_documents
        matches = [item for item in history.items if item.get('source') and self.belongs(item['source'], record)]
        if not matches:
            return
        state = self.states[key]
        state['recent'] = [*state['recent'], *(item for item in matches if item not in state['recent'])][:self.max_recent]
        # Publish ciphertext before removing old references from the ordinary file.
        self.write(key)
        for item in matches:
            history.forget(item['provider'], item['resource'])

    def restore_open(self, key, items):
        workspace = self.app.workspace
        selected = workspace.active
        for item in items:
            if any(getattr(session, 'cache_source', None) == item['source'] and (
                    session.provider == 'credential-reference' or self.app.private_sessions.available(session.id))
                    for session in workspace.sessions.values()):
                continue
            if len(workspace.sessions) >= MOBILE_OPEN_LIMIT:
                break
            resource = sha256((self.scene + ':' + item['resource']).encode()).hexdigest()
            session = workspace.open('credential-reference', resource, item['kind'], item['title'], transient=True)
            session.cache_id, session.cache_source = key, item['source']
        workspace.active = selected

    def publish_recent(self):
        records = self.records()
        self.app.recent_documents.private_items = sorted((item for key, state in self.states.items()
            for item in state['recent'] if key in records and self.belongs(item['source'], records[key])),
            key=lambda item: item.get('opened', 0), reverse=True)[:self.max_recent]

    def write(self, key):
        with _cache_io_lock:
            self.retire_writes(key)
            if key not in self.records():
                raise ValueError('Credential document cache is locked.')
            self._write(key)

    def retire_writes(self, key=None):
        keys = set(self._queued_writes) | set(self._write_timers) if key is None else {key}
        for value in keys:
            self._queued_writes.pop(value, None)
            timer = self._write_timers.pop(value, None)
            if timer is not None:
                timer.cancel()

    def queue_write(self, key):
        if not self.app.loop.is_running():
            return self.write(key)
        client = self.app.cloud_client
        token = object(), client, getattr(client, 'generation', None)
        self._queued_writes[key] = token
        timer = self._write_timers.pop(key, None)
        if timer is not None:
            timer.cancel()
        def start():
            self._write_timers.pop(key, None)
            if self._queued_writes.get(key) is not token or key not in self.states:
                return
            state = deepcopy(self.states[key])
            async def publish():
                try:
                    await asyncio.to_thread(self._publish_snapshot, key, state, token)
                except (OSError, ValueError):
                    if self.app.active_host:
                        self.notice()
            task = self.app.loop.create_task(publish())
            self._write_tasks.add(task)
            task.add_done_callback(self._write_tasks.discard)
        self._write_timers[key] = self.app.loop.call_later(.05, start)

    def _write_valid(self, key, token):
        return (self._queued_writes.get(key) is token and self.app.active_host
                and token[1] is self.app.cloud_client
                and token[2] == getattr(token[1], 'generation', None)
                and key in self.records())

    def _publish_snapshot(self, key, state, token):
        with _cache_io_lock:
            if self._write_valid(key, token):
                self._write(key, state=state, valid=lambda: self._write_valid(key, token))
                if self._queued_writes.get(key) is token:
                    self._queued_writes.pop(key, None)

    def flush_writes(self):
        with _cache_io_lock:
            for key, token in tuple(self._queued_writes.items()):
                if self._write_valid(key, token):
                    self.write(key)
                else:
                    self.retire_writes(key)

    def _write(self, key, *, state=None, valid=lambda: True):
        state = self.states[key] if state is None else state
        self.validate(state, key)
        raw = json.dumps(state, ensure_ascii=False).encode()
        if len(raw) > LIMIT:
            raise ValueError('Encrypted document list exceeds limits.')
        value = self.app.cloud_client.request('document_lists_seal', id=key, data=base64.b64encode(raw).decode())
        encrypted = base64.b64decode(value, validate=True)
        if len(encrypted) > LIMIT + 1024:
            raise ValueError('Encrypted document list exceeds limits.')
        if not valid():
            return
        path = self.path(key)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write_bytes(path, encrypted)
        self.record_counts(path, state)

    def record_counts(self, path, state):
        """Saved data counts these lists per location from a plain manifest (no titles or paths)."""
        from services.location_cache.sealing import record_lists
        record_lists(path, dict(recent=state['recent'], open=state['open']), self.app.private_root, mobile=True)

    def remember(self, session, source=None, *, opened=True):
        self.refresh()
        source = source or getattr(session, 'cache_source', None)
        key = next((key for key, record in self.records().items() if self.belongs(source, record)), None)
        if key is None or key not in self.states or key in self.failed:
            return
        session.cache_id, session.cache_source = key, source
        if session.id in self.app.workspace.sessions:
            for pending in list(self.app.workspace.sessions.values()):
                if pending.provider == 'credential-reference' and getattr(pending, 'cache_source', None) == source:
                    self.app.workspace.close(pending.id, guard=lambda session: True)
        item = dict(provider='file-reference', resource=self.references.reference_id(source),
                    kind=session.kind, title=session.title, source=source, opened=time_ns())
        opener = getattr(session, 'history_opener', None)
        if opener is not None:
            item['opener'] = dict(opener)
        self.references.validate_reference(item)
        state = self.states[key]
        fields = (('recent', self.max_recent), ('open', MOBILE_OPEN_LIMIT)) if opened else (('recent', self.max_recent),)
        for field, limit in fields:
            state[field] = [item, *(old for old in state[field] if old['resource'] != item['resource'])][:limit]
        try:
            self.queue_write(key)
        except (OSError, ValueError):
            self.notice()
        self.publish_recent()
        self.queue_views()

    def clear_recent(self):
        """Delete every credential cache, including unloaded/locked packages.

        Legacy files combine recent and reopen references. Both are erased;
        active document instances and their separately stored positions remain.
        """
        clear_recent_cache(self.root)

    def closed(self, session):
        key = getattr(session, 'cache_id', None)
        if key not in self.states:
            return
        resource = self.references.reference_id(session.cache_source)
        self.states[key]['open'] = [item for item in self.states[key]['open'] if item['resource'] != resource]
        try:
            self.queue_write(key)
        except (OSError, ValueError):
            self.notice()

    def relocated(self, session):
        """Forget the old reopen identity before the host remembers a moved file."""
        key = getattr(session, 'cache_id', None)
        if key not in self.states:
            return
        resource = self.references.reference_id(session.cache_source)
        for field in ('open', 'recent'):
            self.states[key][field] = [item for item in self.states[key][field]
                                      if item['resource'] != resource]
        try:
            self.queue_write(key)
        except (OSError, ValueError):
            self.notice()
        self.publish_recent()

    def relocate(self, source, destination=None, *, names=None):
        """Follow logical renames in unlocked encrypted history and reopen lists."""
        from services.documents.catalog import relocated_source, relocated_title, relocated_opener
        for key, state in self.states.items():
            changed = False
            for field in ('open', 'recent'):
                rows = []
                for item in state[field]:
                    before = item['source']
                    after = relocated_source(before, source, destination)
                    if before is not after:
                        changed = True
                        if after is None:
                            continue
                        item = dict(item, source=after, resource=self.references.reference_id(after),
                                    title=relocated_title(item['title'], before, after, names=names))
                        if 'opener' in item:
                            item['opener'] = relocated_opener(item['opener'], source, destination)
                    rows.append(item)
                state[field] = self.references.normalize_items(rows)
            if changed:
                self.queue_write(key)
        workspace = self.app.workspace
        for session in list(workspace.sessions.values()):
            if session.provider != 'credential-reference' or getattr(session, 'cache_id', None) not in self.states:
                continue
            before = session.cache_source
            after = relocated_source(before, source, destination)
            if before is after:
                continue
            if after is None:
                workspace.close(session.id, guard=lambda session: True)
                continue
            resource = sha256((self.scene + ':' + self.references.reference_id(after)).encode()).hexdigest()
            existing = next((item for item in workspace.sessions.values() if item is not session
                             and item.identity == ('credential-reference', resource)), None)
            if existing is not None:
                selected = workspace.active == session.id
                workspace.close(session.id, guard=lambda session: True)
                if selected:
                    workspace.active = existing.id
                continue
            old_identity = session.identity
            owners = getattr(workspace, 'window_owners', None)
            if owners is not None and old_identity != ('credential-reference', resource):
                owners.claim(workspace.window_id, ('credential-reference', resource), private=True)
                owners.release(workspace.window_id, old_identity)
            session.cache_source, session.resource = after, resource
            session.title = relocated_title(session.title, before, after, names=names)
            workspace.invalidate(session.id)
        self.publish_recent()
        self.queue_views()

    def forget_memory(self, key=None):
        with _cache_io_lock:
            self._forget_memory(key)

    def _forget_memory(self, key=None):
        self.retire_writes(key)
        keys = (set(self.states) | self.failed) if key is None else {key}
        for value in keys:
            self.states.pop(value, None)
            self.failed.discard(value)
        for session in list(self.app.workspace.sessions.values()):
            if session.provider == 'credential-reference' and getattr(session, 'cache_id', None) in keys:
                self.app.workspace.close(session.id, guard=lambda session: True)
        self.publish_recent()
        self.queue_views()

    async def open(self, session):
        try:
            opened = await self.reopen(session.cache_source)
        except (OSError, ValueError, KeyError) as error:
            from services.mobile_prompts import message as prompt_message
            await prompt_message(self.app.main_window, 'Could not reopen file', str(error))
            return False
        if opened and session.id in self.app.workspace.sessions:
            self.app.workspace.close(session.id, guard=lambda session: True)
            self.app.save_workspace()
        return opened
