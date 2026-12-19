"""Desktop rclone shares synced to a local folder, named by share wherever a file is opened.

A share's files are kept in ``<synced folder>/<share>/...`` (``path_remote_local``).
Whether a document is opened through the share or through the file browser,
it resolves to the same identity, ``('local', SYNCED, '<share>/<path in share>')``,
so its reading position, bookmarks and Neural view belong to the share and
survive the synced folder moving. Files directly in the synced folder, and
dot folders such as ``.local-connections``, are not in a share and keep their
ordinary path; a share folder itself is in its share (a library can be one).
Mobile keeps its own copies alias (``RcloneCopies://``).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path
import sys
from threading import Lock
from time import monotonic

SYNCED = 'synced'
_REFRESH_SECONDS = 5.0
_lock = Lock()
_cached = (None, -_REFRESH_SECONDS - 1)  # (resolved root or None, when it was read)


def _mobile():
    return sys.platform in ('ios', 'android') or hasattr(sys, 'getandroidapilevel')


def synced_root():
    """The resolved synced-shares folder on desktop, or None (mobile, unset or unreadable)."""
    global _cached
    if _mobile():
        return None
    with _lock:
        root, read_at = _cached
        if monotonic() - read_at < _REFRESH_SECONDS:
            return root
    try:
        import config
        root = Path(config.LogisticsConfig(create_resources=False).path_remote_local).resolve()
    except Exception:
        root = None
    with _lock:
        _cached = (root, monotonic())
    return root


def share_path(full, root=None):
    """``'<share>/<path in share>'`` for a resolved path inside a synced share, else None."""
    root = synced_root() if root is None else root
    if root is None:
        return None
    try:
        relative = Path(full).relative_to(root)
    except ValueError:
        return None
    # A share is a folder: a file lying directly in the synced folder is in none.
    if (not relative.parts or relative.parts[0].startswith('.')
            or (len(relative.parts) == 1 and not (Path(root) / relative.parts[0]).is_dir())):
        return None
    return relative.as_posix()


def share_of(relative):
    """The share a ``share_path`` names."""
    return relative.split('/', 1)[0] or None


def identity_for(full, root=None):
    """The share identity of a resolved local path, or None outside a share.

    Case is folded where the file system ignores it (Windows), but the path keeps
    ``/`` separators everywhere, so its first segment is always the share.
    """
    relative = share_path(full, root)
    if relative is None:
        return None
    folded = os.path.normcase(relative)
    if os.sep != '/':
        folded = folded.replace(os.sep, '/')
    return 'local', SYNCED, folded


def absolute_identity(full):
    """The identity the same file had before shares were named (its full path)."""
    return ('local', 'absolute', os.path.normcase(str(full)))
