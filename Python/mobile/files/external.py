"""Session-owned removable volumes and folders selected in Files."""

from dataclasses import dataclass
import os
from pathlib import Path
import stat

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.provider import ResourceCapabilities
from services.documents.collection_drive import MobileLocalFiles, local_folder_snapshot

_UNAVAILABLE = 'External storage is unavailable. Reconnect it and open the location again.'


@dataclass(frozen=True)
class Volume:
    name: str
    path: Path
    read_only: bool = False
    # Android also stores its managed collection in legacy app-only card directories.
    android: bool = True
    uuid: str = ''
    filesystem: str = ''


def _identity(root):
    info = root.stat(follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode):
        raise OSError(_UNAVAILABLE)
    return info.st_dev, info.st_ino


class ExternalFiles(MobileLocalFiles):
    """A retained picker or browser must not follow a mount point to a different disk."""

    external_storage = True
    session_only = True

    def __init__(self, volume, label, *, scope=None):
        self.volume = volume
        self.label = self.storage_label = label
        self.read_only = volume.read_only
        self._scope = scope
        self.disconnected = False
        if self.read_only:
            self.capabilities = ResourceCapabilities()
        self.identity = _identity(volume.path)
        super().__init__(volume.path)

    def disconnect(self):
        self.disconnected = True
        scope, self._scope = self._scope, None
        if scope is not None:
            scope.stopAccessingSecurityScopedResource()

    def require_connected(self):
        # Mount availability belongs to I/O. A provider-wide credential check
        # would also invalidate the open editor and prevent saving its draft elsewhere.
        try:
            if not self.disconnected and _identity(self.root) == self.identity:
                return
        except OSError:
            pass
        raise OSError(_UNAVAILABLE)

    def _visible(self, name):
        return not self.volume.android or name.casefold() not in ('android', 'logistics')

    def _guard(self, path):
        self.require_connected()
        parts = path.relative_to(self.root).parts
        if parts and not self._visible(parts[0]):
            raise ValueError('Use the managed location to open this folder.')
        return super()._guard(path)

    def list(self, path='', *, cancelled=lambda: False):
        return local_folder_snapshot(self, path, cancelled=cancelled, root_name_visible=self._visible)

    def list_names(self, path='', *, cancelled=lambda: False):
        return local_folder_snapshot(self, path, cancelled=cancelled, names_only=True, root_name_visible=self._visible)

    def entry(self, path):
        # Looking up a missing file on a read-only disk must never invoke SD recovery.
        return LocalFiles.entry(self, path) if self.read_only else super().entry(path)

    def _writable(self):
        self.require_connected()
        if self.read_only:
            raise PermissionError('This external location is read-only.')

    def mkdir(self, path):
        self._writable()
        return super().mkdir(path)

    def create_file(self, path, stream, *, cancelled=lambda: False):
        self._writable()
        return super().create_file(path, stream, cancelled=cancelled)

    def rename(self, source, destination):
        self._writable()
        super().rename(source, destination)
        # A cross-drive move must not remove the source if the mount disappeared at publication.
        self.require_connected()

    def replace_created(self, staged, path, expected_revision):
        self._writable()
        return super().replace_created(staged, path, expected_revision)

    def remove_empty(self, path, revision):
        self._writable()
        return super().remove_empty(path, revision)

    def local_move_path(self, path):
        # Crossing a drive boundary requires the normal verified transfer.
        return None


class ExternalLocations:
    """Retain one grant per folder. A label is for display, never a saved grant."""

    def __init__(self):
        self.roots = {}

    def _attach(self, volume, scope=None):
        for label, provider in list(self.roots.items()):
            if provider.root != volume.path:
                continue
            try:
                provider.require_connected()
                if provider.volume == volume:
                    return provider
            except OSError:
                pass
            self.disconnect(label)
        base = 'External · ' + (volume.name.strip() or 'Storage')
        if volume.read_only:
            base += ' (read-only)'
        label, number = base, 2
        while label in self.roots:
            label = f'{base} ({number})'
            number += 1
        provider = ExternalFiles(volume, label, scope=scope)
        self.roots[label] = provider
        return provider

    def attach_url(self, url, *, excluded=(), expected_volume=''):
        if not url.startAccessingSecurityScopedResource():
            raise PermissionError('Files did not grant access. Choose the folder again.')
        adopted = False
        try:
            if expected_volume:
                from .apple_drives import volume_uuid
                if volume_uuid(url) != expected_volume:
                    raise OSError('The drive changed. Choose the correct folder in Files.')
            path = Path(str(url.path))
            if not path.is_absolute():
                raise ValueError('Files did not provide a folder path. Choose a different location.')
            root = path.resolve(strict=True)
            for internal in excluded:
                if internal is None:
                    continue
                internal = Path(internal).resolve()
                if root.is_relative_to(internal) or internal.is_relative_to(root):
                    raise ValueError('Open this folder from its existing location in Workspaces.')
            try:
                key = 'NSURLVolumeLocalizedFormatDescriptionKey'
                info = url.resourceValuesForKeys_error_([key], None)
                kind = str(info.objectForKey(key) or '')
            except Exception:
                # A Files provider may decline optional volume attributes.
                kind = ''
            volume = Volume(root.name, root, not os.access(root, os.W_OK), android=False, filesystem=kind)
            previous = tuple(self.roots.values())
            provider = self._attach(volume, scope=url)
            adopted = provider not in previous
            return provider
        finally:
            if not adopted:
                url.stopAccessingSecurityScopedResource()

    def refresh(self, volumes):
        mounted = {volume.path: volume for volume in volumes}
        for label, provider in list(self.roots.items()):
            if provider.volume != mounted.get(provider.root):
                self.disconnect(label)
        for volume in mounted.values():
            try:
                self._attach(volume)
            except (OSError, ValueError):
                # Android can retract a volume between enumeration and stat.
                continue

    def disconnect(self, label):
        self.roots.pop(label).disconnect()

    def close(self):
        for label in list(self.roots):
            self.disconnect(label)


def locations(app):
    if not hasattr(app, '_external_locations'):
        app._external_locations = ExternalLocations()
    return app._external_locations


def refresh_android(app, *, required=False):
    """Only ask Android for volumes on an explicit browser or picker entry."""
    if not type(getattr(app, '_impl', None)).__module__.startswith('toga_android.'):
        return
    from ..settings.storage import removable_volumes
    try:
        volumes = removable_volumes(app)
    except Exception as error:
        # Platform errors must not disable the ordinary phone picker or reuse stale grants.
        locations(app).refresh([])
        if required:
            raise OSError('Android could not list drives. Check storage access and reconnect the drive.') from error
    else:
        locations(app).refresh(volumes)


def external_roots(app):
    inventory = getattr(app, '_external_locations', None)
    return dict(inventory.roots) if inventory is not None else {}
