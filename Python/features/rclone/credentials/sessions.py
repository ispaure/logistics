"""Isolated in-memory ownership for desktop rclone credential generations."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from copy import deepcopy
import os
from pathlib import Path, PurePath
import threading
import weakref
from uuid import uuid4


class CredentialSessions:
    """Own credential sets, child revocation and remembered package associations."""

    def __init__(self):
        self._lock = threading.RLock()
        self._sets = {}
        self._private = set()
        self._known_packages = {}
        self._parents = {}
        self._revocations = {}
        self._state_secrets = {}
        self._state_authorities = {}

    def on_forget(self, config_path, callback):
        """Observe one credential generation without keeping its owner alive."""
        path, token = Path(config_path), uuid4().hex
        reference = weakref.WeakMethod(callback)
        with self._lock:
            active = path in self._sets
            if active:
                self._revocations.setdefault(path, {})[token] = reference
        if not active:
            callback()

        def unsubscribe(*_):
            with self._lock:
                self._revocations.get(path, {}).pop(token, None)

        return unsubscribe

    def _forget_locked(self, path):
        callbacks = []
        for child, parent in tuple(self._parents.items()):
            if parent == path:
                callbacks.extend(self._forget_locked(child)[1])
        self._parents.pop(path, None)
        self._private.discard(path)
        state = self._state_secrets.pop(path, None)
        self._state_authorities.pop(path, None)
        if state is not None:
            state[1][:] = b"\0" * len(state[1])
        removed = self._sets.pop(path, None) is not None
        callbacks.extend(self._revocations.pop(path, {}).values())
        return removed, callbacks

    def remember(
        self,
        config_path,
        values,
        *,
        package_path=None,
        private=False,
        parent=None,
        state_password=None,
        state_identity=None,
        state_authorities=None,
    ):
        """Own a credential snapshot, then notify the retired generation's observers."""
        with self._lock:
            config_path = Path(config_path)
            if parent is not None:
                ancestor = Path(parent)
                if ancestor not in self._sets:
                    raise ValueError("The credential session is locked.")
                while ancestor is not None:
                    if ancestor == config_path:
                        raise ValueError(
                            "Credential sessions cannot depend on themselves or their descendants."
                        )
                    ancestor = self._parents.get(ancestor)
            # Failed snapshots must leave the current generation and children active.
            values = deepcopy(values)
            _, callbacks = self._forget_locked(config_path)
            if parent is not None:
                self._parents[config_path] = Path(parent)
            self._sets[Path(config_path)] = (
                uuid4().hex,
                values,
                Path(package_path) if package_path else None,
            )
            if state_password and state_identity:
                self._state_secrets[config_path] = (
                    state_identity,
                    bytearray(state_password.encode()),
                )
                if state_authorities:
                    self._state_authorities[config_path] = dict(state_authorities)
            if package_path:
                self._known_packages[Path(config_path)] = Path(package_path)
            if private:
                self._private.add(Path(config_path))
        if private or config_path.suffix == '.session':
            # Session-only remotes: their names, ``name:path`` and the package's name never reach a log.
            from services.log_privacy import mark_protected, register_paths, register_remotes
            mark_protected()
            register_remotes(*values)
            register_paths(Path(package_path).name if package_path else None)
        # Observers see the complete replacement and run outside the registry lock.
        _notify(callbacks)

    def state_authority(self, config_path, remote=None):
        """Stable owning source across derived LocalCrypt views and ZIP repacking."""
        import hashlib
        import json

        with self._lock:
            path = Path(config_path)
            while path in self._sets:
                if path in self._state_secrets:
                    authority = self._state_authorities.get(path, {}).get(remote)
                    if authority is not None:
                        return authority
                    return hashlib.sha256(
                        json.dumps(self._sets[path][1], sort_keys=True).encode()
                    ).hexdigest()
                path = self._parents.get(path)
            return None

    def state_authorities(self, config_path):
        with self._lock:
            path = Path(config_path)
            return set(self._state_authorities.get(path, {}).values())

    def state_credentials(self, config_path):
        """Return a short-lived copy; children inherit only an active parent's key."""
        with self._lock:
            path = Path(config_path)
            while path in self._sets:
                if path in self._state_secrets:
                    identity, secret = self._state_secrets[path]
                    return identity, bytearray(secret)
                path = self._parents.get(path)
            return None

    def names(self, config_path):
        with self._lock:
            entry = self._sets.get(Path(config_path))
            return sorted(entry[1]) if entry else None

    def paths(self):
        with self._lock:
            return [path for path in self._sets if path not in self._private]

    def forget(self, config_path):
        with self._lock:
            removed, callbacks = self._forget_locked(Path(config_path))
        _notify(callbacks)
        return removed

    def forget_package_path(self, config_path):
        """Explicit Forget removes metadata; ordinary Lock keeps the ZIP shortcut."""
        with self._lock:
            self._known_packages.pop(Path(config_path), None)

    def revocation_check(self, config_path):
        """Capture a generation; forgetting/reloading it permanently cancels its work."""
        path = Path(config_path)
        with self._lock:
            entry = self._sets.get(path)
            identity = entry[0] if entry else None

        def revoked():
            with self._lock:
                current = self._sets.get(path)
                return identity is None or current is None or current[0] != identity

        return revoked

    def depends_on(self, context, parent):
        """Whether locking parent would retire this context, including itself."""
        context, parent = Path(context), Path(parent)
        with self._lock:
            while context is not None:
                if context == parent:
                    return True
                context = self._parents.get(context)
        return False

    def launch(self, config_path, source, destination, *, whole=False):
        """Return process-private env and alias paths. Human names remain in UI.

        A process's arguments are visible to every user of the computer (``ps``, the Windows
        process-creation audit), its environment only to its owner. So each location's folders
        move into a per-process ``alias`` remote defined in the environment, and the arguments
        keep only the alias and the last path component: ``P:leaf`` is ``remote:folder/leaf`` to
        every rclone command. With ``whole``, the alias covers the whole location (a folder
        listed, copied or synced as a folder), and the arguments name no path at all.
        """
        with self._lock:
            item = self._sets.get(Path(config_path))
            if item is None:
                return None
            identity, values, _package = item
            aliases = {
                name: f"logistics_{identity}_{index}"
                for index, name in enumerate(values)
            }
            # No inherited rclone setting reaches a session run: RCLONE_LOG_FILE, RCLONE_LOG_LEVEL,
            # RCLONE_DUMP or RCLONE_STATS_* would make rclone itself log its session-only paths.
            environment = {
                key: value
                for key, value in os.environ.items()
                if not key.upper().startswith("RCLONE_")
            }
            for name, options in values.items():
                for key, value in options.items():
                    if key == "remote":
                        remote, colon, suffix = value.partition(":")
                        if colon and remote in aliases:
                            value = aliases[remote] + ":" + suffix
                    environment[
                        f"RCLONE_CONFIG_{aliases[name].upper()}_{key.upper()}"
                    ] = value

            placed = []

            def translate(value):
                text = str(value)
                name, colon, suffix = text.partition(":")
                if colon and name in aliases:
                    base = aliases[name] + ":"
                    if whole:
                        folder, leaf = suffix.rstrip("/"), ""
                    else:
                        folder, _, leaf = suffix.rstrip("/").rpartition("/")
                        if not folder:
                            return base + suffix  # A name at the remote's root.
                elif text and os.path.isabs(text):
                    local = PurePath(text)
                    base = ""
                    folder, leaf = (str(local), "") if whole else (str(local.parent), local.name)
                else:
                    return value
                key = f"logistics_{identity}_path{len(placed)}"
                placed.append(key)
                environment[f"RCLONE_CONFIG_{key.upper()}_TYPE"] = "alias"
                environment[f"RCLONE_CONFIG_{key.upper()}_REMOTE"] = base + folder
                return key + ":" + leaf

            return environment, translate(source), translate(destination)

    def credentials(self, config_path):
        with self._lock:
            item = self._sets.get(Path(config_path))
            return deepcopy(item[1]) if item else None

    def package_path(self, config_path):
        with self._lock:
            item = self._sets.get(Path(config_path))
            return item[2] if item else self._known_packages.get(Path(config_path))


def _notify(callbacks):
    failure = None
    for reference in callbacks:
        callback = reference()
        if callback is not None:
            try:
                callback()
            except Exception as error:
                if failure is None:
                    failure = error
    if failure is not None:
        raise failure
