"""Process-local document admission for independent system scenes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from pathlib import Path


class DocumentAlreadyOpen(ValueError):
    def __init__(self, window_id):
        super().__init__('This document is already open in another Logistics window.')
        self.window_id = window_id


def provider_identity(app, provider, path):
    from hashlib import sha256
    from services.documents.progress_identity import document_identity
    identity = document_identity(provider, path, app=app)
    return 'provider-session', sha256(repr(identity).encode()).hexdigest()


async def local_open_available(app, path):
    manager = getattr(app, 'scene_manager', None)
    if manager is not None and len(manager.owners.hosts) > 1:
        from services.mobile_prompts import message
        try:
            manager.owners.check(app.window_id, provider_identity(app, None, path))
        except DocumentAlreadyOpen as error:
            await message(app.main_window, 'Could not open document', str(error))
            return False
    return True


def hold_document(app, provider, path, *, private=False, subtree=False, identity=None):
    """Match provider aliases and protect ordinary paths during folder moves."""
    from services.documents.progress_identity import ordinary_local_provider
    owners = app.workspace.live_owners()
    if owners is None:
        return lambda: None
    local = None if private else ordinary_local_provider(provider)
    location = local.transfer_location(path) if local is not None else None
    return owners.hold(app.window_id, identity or provider_identity(app, provider, path), private=private,
                       location=location, subtree=subtree)


@dataclass(frozen=True)
class DocumentHold:
    window: str
    host: object
    identity: tuple
    private: bool
    location: Path | None
    subtree: bool


class WindowOwners:
    def __init__(self):
        self.hosts = {}
        self.writers = {}
        self._holds = {}

    def attach(self, key, host):
        if key in self.hosts or len(self.hosts) >= 4:
            raise ValueError('Close a window before opening another (limit: 4).')
        self.hosts[key] = host

    def check(self, key, identity, *, private=False):
        if private and len(self.hosts) > 1:
            raise ValueError('Close other windows before opening protected content.')
        owner = self.writers.get(identity)
        if owner is not None and owner != key:
            raise DocumentAlreadyOpen(owner)
        for hold in self._holds.values():
            if hold.identity == identity and hold.host is not self.hosts[key]:
                raise DocumentAlreadyOpen(hold.window)

    def claim(self, key, identity, *, private=False):
        self.check(key, identity, private=private)
        self.writers[identity] = key

    def hold(self, key, identity, *, private=False, location=None, subtree=False):
        """Cover pending I/O and teardown even if a session releases its claim."""
        self.check(key, identity, private=private)
        host = self.hosts[key]
        if location is not None:
            for hold in self._holds.values():
                if hold.host is host or hold.location is None:
                    continue
                if ((subtree and hold.location.is_relative_to(location))
                        or (hold.subtree and location.is_relative_to(hold.location))):
                    raise ValueError('Wait for the other window to finish with this folder.')
        token = object()
        self._holds[token] = DocumentHold(key, host, identity, private, location, subtree)
        return lambda: self._holds.pop(token, None)

    def release(self, key, identity):
        if self.writers.get(identity) == key:
            del self.writers[identity]

    def detach(self, key):
        self.hosts.pop(key, None)
        self.writers = {identity: owner for identity, owner in self.writers.items() if owner != key}

    def can_add(self):
        return len(self.hosts) < 4 and not any(hold.private for hold in self._holds.values()) and all(
            not any(session.private_access for session in host.workspace.sessions.values())
            and not (getattr(host, '_protection', None) and host._protection.process.protected())
            and not getattr(host, 'private_comic_batch', None)
            and not getattr(host, 'cloud_busy', False)
            for host in self.hosts.values())
