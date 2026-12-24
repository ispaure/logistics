"""Process-wide native credential publication and per-package privacy state.

Every mobile scene shares one instance. This feature policy is independent of
ctypes transport and widgets, so publication and identity resolution can be tested
without loading the native library.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import weakref
from collections import OrderedDict
from threading import RLock, local
from contextlib import contextmanager


class DirectoryNameMemory:
    """Bounded filename snapshots shared by views in one credential generation."""
    def __init__(self):
        self.generation = 0
        self.rows = OrderedDict()
        self.size = 0
        self.lock = RLock()

    def reset(self, generation):
        with self.lock:
            self.generation = generation
            self.rows.clear()
            self.size = 0

    def get(self, generation, key):
        with self.lock:
            if generation != self.generation or key not in self.rows:
                return None
            self.rows.move_to_end(key)
            return self.rows[key]

    def put(self, generation, key, value):
        limit = 8 * 1024 * 1024
        size = len(value[1])
        with self.lock:
            if generation != self.generation or size > limit:
                return
            previous = self.rows.pop(key, None)
            if previous is not None:
                self.size -= len(previous[1])
            self.rows[key] = value
            self.size += size
            while self.size > limit or len(self.rows) > 4096:
                # A cached tree starts at its root. Keep that entry when
                # scanning a share too large to fit its entire tree in RAM.
                oldest = next((row for row in self.rows if row[-1]), next(iter(self.rows)))
                self.size -= len(self.rows.pop(oldest)[1])


def _register_session_remotes(records):
    """Session-only packages' remote names and aliases never reach a log (``remote:path`` included)."""
    from services.log_privacy import mark_protected, register_paths, register_remotes
    for item in records:
        if not item.get('saved', False):
            mark_protected()
            aliases = item.get('aliases', {})
            register_remotes(*item.get('remotes', ()), *aliases.keys(), *aliases.values())
            register_paths(item.get('package_name'))


class NativeCredentialState:
    def __init__(self):
        self.generation = 0
        self.directory_names = DirectoryNameMemory()
        self.observers = weakref.WeakSet()
        self.document_observers = weakref.WeakSet()
        self.session_privacy = None
        self.package_records = ()
        self.package_privacy = {}
        self.epoch = -1
        self.lock = RLock()
        self._publication_local = local()
        # Application composition subscribes its scope; credentials own no process policy.
        self.protection_observers = weakref.WeakSet()

    @contextmanager
    def publication(self, *, blocking=True):
        """Defer callbacks until the outermost credential/storage transaction ends."""
        from features.rclone.credentials.loading import CredentialBusyError
        if not self.lock.acquire(blocking=blocking):
            raise CredentialBusyError()
        previous = getattr(self._publication_local, 'observers', None)
        observers = [] if previous is None else previous
        self._publication_local.observers = observers
        try:
            yield observers
        finally:
            self.lock.release()
            if previous is None:
                del self._publication_local.observers
                self.notify(observers)

    def privacy_gates(self):
        with self.lock:
            return tuple(dict.fromkeys(gate for gate in
                (*self.package_privacy.values(), self.session_privacy) if gate is not None))

    def package_remotes(self, label, fallback=()):
        return next((list(item['remotes']) for item in self.package_records
                     if item['package_name'] == label), list(fallback))

    def resolve_remote(self, name, identity, *, cipher=False):
        field = 'crypt_identities' if cipher else 'identities'
        candidates = []
        cipher_matches = set()
        for item in self.package_records:
            aliases = item.get('aliases', {})
            hashes = item.get(field, {})
            for original, alias in aliases.items():
                if cipher and identity and hashes.get(alias) == identity:
                    cipher_matches.add(alias)
                if (identity is None or hashes.get(alias) == identity) and (name in (original, alias) or name.startswith(original + ' @ ')):
                    if alias == name:
                        return alias
                    candidates.append(alias)
        # Name-only history references share one remote across packages.
        if candidates and identity is None:
            return candidates[0]
        if len(set(candidates)) == 1:
            return candidates[0]
        # Local ciphertext keeps its cipher identity when its remote is renamed.
        # Only a unique exact match can reopen the old local record.
        if not candidates and len(cipher_matches) == 1:
            return cipher_matches.pop()
        return name  # Native identity checks refuse unavailable/ambiguous accounts.

    def publish(self, action, values, info):
        self.notify(self.commit(action, values, info))

    def commit(self, action, values, info):
        """Commit under the native publication lock; return observers for after unlock."""
        records = tuple(info.get('packages', ())) if isinstance(info, dict) else ()
        label = values.get('package_name') or ('Session network shares' if values.get('session_only') else 'Network shares')
        gate = None
        if action in {'import', 'add_smb'} and values.get('session_only'):
            from services.session_auth import ResumePassword
            gate = ResumePassword(values.get('password', ''), credential_name=label)
        with self.lock:
            epoch = info.get('epoch') if isinstance(info, dict) else None
            if epoch is not None and epoch <= self.epoch:
                return ()
            if epoch is not None:
                self.epoch = epoch
            if action == 'clear':
                self.package_privacy = {}
                self.package_records = ()
            else:
                self.package_records = records
                _register_session_remotes(records)
                if action in {'import', 'add_smb'}:
                    if gate is not None:
                        self.package_privacy[label] = gate
                    else:
                        self.package_privacy.pop(label, None)
                if records or action in {'forget_package', 'remove_smb'}:
                    labels = {item['package_name'] for item in records if not item['saved']}
                    self.package_privacy = {name: gate for name, gate in self.package_privacy.items() if name in labels}
            self.session_privacy = next(iter(self.package_privacy.values()), None)
            self.generation += 1
            self.directory_names.reset(self.generation)
            return (*tuple(self.protection_observers), *tuple(self.observers), *tuple(self.document_observers))

    def notify(self, observers):
        """Queue within a transaction, otherwise fan out after its outer lock exits."""
        pending = getattr(self._publication_local, 'observers', None)
        if pending is not None:
            pending.extend(observers)
            return
        failure = None
        for observer in observers:
            try:
                observer.credentials_changed()
            except Exception as error:
                if failure is None:
                    failure = error
        if failure is not None:
            raise failure
