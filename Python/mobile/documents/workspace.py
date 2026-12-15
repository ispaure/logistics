"""Pure Python open-resource identities, view state and bounded restoration.

Document bytes remain owned by DocumentStore/library/provider controllers. Private
resources never enter the ordinary workspace manifest, including their names.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass, field
import json
from pathlib import Path
from uuid import uuid4
from services.identifiers import uuid
from commonUtils.persistence import atomic_write_json
from commonUtils.runtime.streams import read_up_to

MAX_SESSIONS = 32
MAX_MANIFEST = 64 * 1024
KINDS = {'text', 'markdown', 'epub', 'comic', 'pdf', 'notebook'}
PROVIDERS = {'managed-text', 'library', 'notebook'}
VIEW_NUMBERS = {'cursor', 'selection_length', 'scroll_x', 'scroll_y', 'position'}



def note_reference(value):
    """A Notes Library document to reopen at launch: a local file in a local library.

    Notes Library sessions are not restorable by identity, so the workspace keeps
    the same reference Recent uses to reopen the note. Protected and remote
    libraries never enter the manifest.
    """
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {'source', 'opener', 'title', 'kind'}:
        raise ValueError('Invalid reopening reference.')
    source, opener, title, kind = (value[key] for key in ('source', 'opener', 'title', 'kind'))
    if (not isinstance(source, dict) or set(source) != {'type', 'path'} or source['type'] != 'local'
            or not isinstance(source['path'], str) or not source['path']
            or not isinstance(opener, dict) or set(opener) != {'kind', 'root'} or opener['kind'] != 'notes'
            or not isinstance(opener['root'], str) or not opener['root']
            or not isinstance(title, str) or len(title) > 255 or kind not in KINDS):
        raise ValueError('Invalid reopening reference.')
    return dict(source=dict(source), opener=dict(opener), title=title, kind=kind)


def view_state(value):
    if not isinstance(value, dict) or len(value) > 8:
        raise ValueError('Invalid workspace view state.')
    for key, item in value.items():
        if key in VIEW_NUMBERS:
            if type(item) is not int or not 0 <= item <= 2**31 - 1:
                raise ValueError('Invalid workspace position.')
        elif key == 'markdown_mode':
            if item not in ('edit', 'preview'):
                raise ValueError('Invalid Markdown mode.')
        elif key == 'markdown_editor':
            if item not in ('formatted', 'source'):
                raise ValueError('Invalid Markdown editor mode.')
        elif key == 'markdown_split':
            if type(item) is not bool:
                raise ValueError('Invalid Markdown split preference.')
        else:
            raise ValueError('Unsupported workspace view field.')
    return dict(value)


@dataclass
class Session:
    id: str
    provider: str
    resource: str
    kind: str
    title: str = ''
    transient: bool = False
    view: dict = field(default_factory=dict)
    generation: int = 0
    dirty: bool = False
    protected: bool | None = None
    shared_read: bool = False

    @property
    def private_access(self):
        return self.transient if self.protected is None else self.protected

    @property
    def identity(self):
        return self.provider, self.resource


class Workspace:
    def __init__(self, root):
        root = Path(root)
        if not root.is_absolute():
            raise ValueError('Workspace storage must be app-private and absolute.')
        self.path = root / 'workspace.json'
        from services.documents.history_controls import _workspaces
        _workspaces.add(self)
        self.sessions = {}
        self.active = None
        # The Notes Library note open in the active Notes Library session.
        self.note_reference = None
        self.error = ''
        self.restore()

    def restore(self):
        if not self.path.exists():
            return
        try:
            if self.path.is_symlink():
                raise ValueError('Invalid workspace file.')
            with self.path.open('rb') as stream:
                content = read_up_to(stream, MAX_MANIFEST + 1)
            if len(content) > MAX_MANIFEST:
                raise ValueError('Invalid workspace file.')
            data = json.loads(content.decode('utf-8'))
            if not isinstance(data, dict) or data.get('schema') != 1:
                raise ValueError('Unsupported workspace schema.')
            entries = data.get('sessions')
            if not isinstance(entries, list) or len(entries) > MAX_SESSIONS:
                raise ValueError('Invalid workspace session list.')
            sessions, identities = {}, set()
            for entry in entries:
                if not isinstance(entry, dict):
                    raise ValueError('Invalid workspace session.')
                key, provider, resource, kind = (entry.get(field) for field in ('id', 'provider', 'resource', 'kind'))
                if (not uuid(key) or not uuid(resource) or provider not in PROVIDERS
                        or kind not in KINDS or key in sessions or (provider, resource) in identities):
                    raise ValueError('Invalid or duplicate workspace identity.')
                sessions[key] = Session(key, provider, resource, kind, view=view_state(entry.get('view', {})))
                identities.add((provider, resource))
            active = data.get('active')
            if active is not None and (not isinstance(active, str) or active not in sessions):
                raise ValueError('Invalid active workspace session.')
            try:
                reference = note_reference(data.get('note'))
            except ValueError:
                reference = None  # Only the note is forgotten; documents still restore.
            self.sessions, self.active, self.note_reference = sessions, active, reference
        except (OSError, ValueError, TypeError):
            self.error = 'Open-document state could not be restored; the original file was preserved.'

    def open(self, provider, resource, kind, title='', *, transient=False, protected=None, shared_read=False):
        if (not isinstance(provider, str) or not isinstance(resource, str)
                or kind not in KINDS or (not transient and (provider not in PROVIDERS or not uuid(resource)))):
            raise ValueError('Unsupported workspace resource.')
        existing = next((session for session in self.sessions.values() if session.identity == (provider, resource)), None)
        owners = self.live_owners()
        private_access = transient if protected is None else protected
        if shared_read and private_access:
            raise ValueError('Protected documents require an exclusive window.')
        if existing is not None:
            if (existing.transient != transient or existing.private_access != private_access
                    or existing.shared_read != shared_read):
                raise ValueError('Resource privacy cannot change while it is open.')
            if owners is not None:
                owners.claim(self.window_id, (provider, resource), private=private_access)
            self.active = existing.id
            return existing
        if len(self.sessions) >= MAX_SESSIONS:
            raise ValueError('Close an open document before opening another (limit: 32).')
        if owners is not None:
            owners.claim(self.window_id, (provider, resource), private=private_access)
        session = Session(uuid4().hex, provider, resource, kind, title, transient,
                          protected=protected, shared_read=shared_read)
        self.sessions[session.id] = session
        self.active = session.id
        return session

    def live_owners(self):
        owners = getattr(self, 'window_owners', None)
        if owners is not None and getattr(owners.hosts.get(self.window_id), 'workspace', None) is not self:
            raise ValueError('This window has closed.')
        return owners

    def hold(self, identity, *, private=False):
        owners = self.live_owners()
        return owners.hold(self.window_id, identity, private=private) if owners else lambda: None

    def activate(self, key):
        if key not in self.sessions:
            raise ValueError('This document is no longer open.')
        session = self.sessions[key]
        owners = self.live_owners()
        if owners is not None:
            owners.claim(self.window_id, session.identity, private=session.private_access)
        self.active = key
        return self.sessions[key]

    def token(self, key):
        return key, self.sessions[key].generation

    def accepts(self, token):
        key, generation = token
        return key in self.sessions and self.sessions[key].generation == generation

    def invalidate(self, key):
        self.sessions[key].generation += 1

    def close(self, key, *, guard):
        session = self.sessions[key]
        if not guard(session):
            return False
        self.invalidate(key)
        del self.sessions[key]
        release = getattr(session, 'release_source', None)
        if release is not None:
            release()
        owners = getattr(self, 'window_owners', None)
        if owners is not None and getattr(owners.hosts.get(self.window_id), 'workspace', None) is self:
            owners.release(self.window_id, session.identity)
        if self.active == key:
            self.active = next(reversed(self.sessions), None)
        return True

    def forget_private(self, provider=None, *, guard):
        sensitive = [session for session in self.sessions.values()
                     if session.transient and (provider is None or session.provider == provider)]
        # Check all dirty owners before closing any of them.
        if any(not guard(session) for session in sensitive):
            return False
        for session in sensitive:
            self.close(session.id, guard=lambda value: True)
        return True

    def _storage_revision(self):
        info = self.path.stat()
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                info.st_ctime_ns, info.st_mode, info.st_nlink)

    def save(self):
        if self.error:
            raise ValueError(self.error)
        if self.path.is_symlink():
            raise ValueError('Workspace storage cannot be a symbolic link.')
        entries = [dict(id=session.id, provider=session.provider, resource=session.resource,
                        kind=session.kind, view=view_state({key:value for key,value in session.view.items()
                            if not getattr(session, '_discard_positions', False) or key not in VIEW_NUMBERS}))
                   for session in self.sessions.values()
                   if not session.transient and session.provider in PROVIDERS and uuid(session.resource)]
        ordinary = {entry['id'] for entry in entries}
        active = self.active if self.active in ordinary else (entries[-1]['id'] if entries else None)
        current = self.sessions.get(self.active)
        note = None
        if current is not None and current.provider == 'notes-library' and self.note_reference is not None:
            # Reopen the note, not whichever ordinary document was saved last.
            active, note = None, note_reference(self.note_reference)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        state = dict(schema=1, active=active, sessions=entries)
        if note is not None:
            state['note'] = note
        serialized = json.dumps(state, ensure_ascii=False, allow_nan=False)
        if serialized == getattr(self, '_saved_state', None):
            try:
                if self._storage_revision() == self._saved_revision:
                    # Metadata may remain cached after a rapid same-size edit.
                    with self.path.open('rb') as stream:
                        if read_up_to(stream, MAX_MANIFEST + 1) == serialized.encode('utf-8'):
                            return
            except FileNotFoundError:
                pass
        atomic_write_json(self.path, state,
                          max_bytes=MAX_MANIFEST, durable_directory=True)
        self._saved_state, self._saved_revision = serialized, self._storage_revision()
