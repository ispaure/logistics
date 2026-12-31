"""iOS device hints and bookmarks for folders explicitly selected in Files."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = 'Marc-André Voyer'
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


import base64
import ctypes
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
from threading import RLock

from commonUtils.persistence import atomic_write_json
from services.documents.collection_drive import _unlinked

_LOCK = RLock()
_MAX_GRANTS = 32


def apple_host(app):
    return type(getattr(app, '_impl', None)).__module__.startswith('toga_iOS.')


@dataclass(frozen=True)
class Drive:
    name: str
    uuid: str = ''


@lru_cache(maxsize=1)
def _discovery_session():
    from rubicon.objc import ObjCClass
    ctypes.CDLL('/System/Library/Frameworks/AVFoundation.framework/AVFoundation')
    try:
        return ObjCClass('AVExternalStorageDeviceDiscoverySession').sharedSession
    except NameError:
        return None


def connected_drives():
    """The capture API exposes drive metadata on supported devices, never a filesystem grant."""
    try:
        session = _discovery_session()
        if session is None:
            return ()
        return tuple(Drive(str(device.displayName or 'External drive'),
                           str(device.uuid.UUIDString).casefold() if device.uuid else '')
                     for device in session.externalStorageDevices)
    except (OSError, NameError, AttributeError, RuntimeError, ValueError, TypeError):
        # Older iPhones and file providers may offer only the Files route.
        return ()


def volume_uuid(url):
    try:
        key = 'NSURLVolumeUUIDStringKey'
        values = url.resourceValuesForKeys_error_([key], None)
        return str(values.objectForKey(key) or '').casefold()
    except (AttributeError, TypeError, ValueError, RuntimeError):
        return ''


def bookmark(url):
    data = url.bookmarkDataWithOptions_includingResourceValuesForKeys_relativeToURL_error_(0, None, None, None)
    if data is None:
        raise OSError('Files did not provide lasting access to this folder.')
    return str(data.base64EncodedStringWithOptions(0))


def resolve(item):
    """Resolve without UI or mounting a volume. Never substitute another disk by its name."""
    from rubicon.objc import ObjCClass
    data = ObjCClass('NSData').alloc().initWithBase64EncodedString(item['bookmark'], options=0)
    stale = ctypes.c_bool()
    # NSURLBookmarkResolutionWithoutUI | NSURLBookmarkResolutionWithoutMounting
    url = ObjCClass('NSURL').URLByResolvingBookmarkData_options_relativeToURL_bookmarkDataIsStale_error_(
        data, 0x300, None, ctypes.byref(stale), None)
    if url is None:
        raise OSError('Reconnect the drive or choose its folder in Files again.')
    return url, stale.value


@dataclass(frozen=True)
class SavedFolder:
    """An available Files grant. A picker holds no persistent scope until selection."""
    key: str


class Access:
    """Keep the opaque Files bookmarks in app-private storage, outside the shared collection."""

    def __init__(self, root):
        self.path = _unlinked(Path(root) / 'external-access.json')

    def items(self):
        with _LOCK:
            try:
                if self.path.stat().st_size > 2 * 1024 * 1024:
                    raise ValueError('Saved external access is too large.')
                items = json.loads(self.path.read_text(encoding='utf-8'))
            except FileNotFoundError:
                return []
            if not isinstance(items, list) or len(items) > _MAX_GRANTS:
                raise ValueError('Invalid external storage list.')
            for item in items:
                if (not isinstance(item, dict) or set(item) != {'id', 'name', 'volume', 'bookmark'}
                        or not all(isinstance(value, str) for value in item.values())
                        or len(item['id']) != 64 or not item['name'] or not 0 < len(item['bookmark']) <= 60000):
                    raise ValueError('Invalid saved folder access.')
                base64.b64decode(item['bookmark'], validate=True)
            return items

    def remember(self, provider, *, replace=None):
        url = provider._scope
        volume = volume_uuid(url)
        key = hashlib.sha256((volume + '\0' + str(provider.root)).encode()).hexdigest()
        encoded = bookmark(url)
        if not 0 < len(encoded) <= 60000:
            raise OSError('This location cannot be remembered.')
        row = dict(id=key, name=provider.root.name or 'External drive', volume=volume, bookmark=encoded)
        with _LOCK:
            items = [v for v in self.items() if v['id'] not in (key, replace)]
            if len(items) >= _MAX_GRANTS:
                raise ValueError('Forget a folder in Settings → Connections → External Storage first.')
            atomic_write_json(self.path, [*items, row])
        provider.access_id = key
        return key

    def forget(self, key):
        with _LOCK:
            items = self.items()
            atomic_write_json(self.path, [item for item in items if item['id'] != key])


def inspect_folders(items, *, writable=False):
    """Check saved grants away from the event loop. Do not retain access for an idle list."""
    from rubicon.objc.runtime import autoreleasepool
    found = []
    with autoreleasepool():
        for item in items:
            try:
                url, _ = resolve(item)
                if not url.startAccessingSecurityScopedResource():
                    continue
                try:
                    if item['volume'] and volume_uuid(url) != item['volume']:
                        continue
                    root = Path(str(url.path))
                    if root.is_dir() and (not writable or os.access(root, os.W_OK)):
                        found.append((item['id'], root.name or item['name'], item['volume']))
                finally:
                    url.stopAccessingSecurityScopedResource()
            except (OSError, RuntimeError, TypeError, ValueError, AttributeError):
                continue
    return tuple(found)
