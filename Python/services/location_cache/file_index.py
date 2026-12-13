"""The desktop file index as a location store: folders in plain words, dead ones pruned.

The index (search and folder sizes) remembers every folder it scanned as a
root. Folders that no longer exist (temporary folders, removed test
fixtures) are pruned at launch, and only exactly those roots: the index's own
``clear`` also drops roots above or below a folder, which would cost the
saved index of a whole disk or home folder. A folder on a drive that is not
connected now is kept for when the drive returns.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path, PurePath
import sqlite3

from services import location_data

from .store import DESKTOP, Store, register

THIS_COMPUTER = 'This computer'
# Folders that hold other drives: a missing folder directly inside one is a
# drive that is not connected, not a deleted folder.
_MOUNT_FOLDERS = ('/Volumes', '/media', '/mnt', '/run/media')


def indexed_folders(database=None):
    """Every saved index root, read without taking the writer lock."""
    from commonUtils.filesystem.index import directory_index_path
    path = Path(database) if database is not None else directory_index_path()
    if not path.is_file():
        return []
    try:
        connection = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=2)
        try:
            rows = connection.execute('SELECT DISTINCT root FROM roots ORDER BY root').fetchall()
        finally:
            connection.close()
    except sqlite3.Error:
        return []
    return [row[0] for row in rows]


def _missing(path):
    """True only when the folder is gone; unreadable folders count as present."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        return False
    return False


def unavailable(path):
    """A missing folder on a drive or share that is not connected right now."""
    path = Path(path)
    if not _missing(path):
        return False
    if path.anchor and _missing(path.anchor):
        return True  # A Windows drive letter or network share that is absent.
    for candidate in (path, *path.parents):
        if os.path.islink(candidate) and _missing(candidate):
            return True  # A link to a drive or folder that is away.
    if path.as_posix().startswith('/run/user/') and '/gvfs/' in path.as_posix() + '/':
        return True  # A desktop network mount, gone while disconnected.
    ancestor = path.parent
    while ancestor != ancestor.parent and _missing(ancestor):
        ancestor = ancestor.parent
    text = ancestor.as_posix()
    if text in _MOUNT_FOLDERS or ancestor.parent.as_posix() in _MOUNT_FOLDERS[1:]:
        return True
    try:
        # An empty folder where a deeper folder was is usually a mount point
        # whose drive is away; a real deletion leaves its siblings behind.
        return not any(os.scandir(ancestor))
    except OSError:
        return True


def dead(path):
    """Gone for good: missing, and not on a drive that is merely disconnected."""
    return _missing(path) and not unavailable(path)


def synced_root():
    """The folder holding this computer's synced rclone shares, if configured."""
    try:
        import config
        return Path(config.LogisticsConfig().path_remote_local)
    except Exception:
        return None


def place_of(path, shares=None):
    """(kind, label) of the location a local folder belongs to."""
    shares = synced_root() if shares is None else shares
    try:
        relative = PurePath(path).relative_to(shares) if shares is not None else None
    except ValueError:
        relative = None
    if relative is not None and relative.parts:
        return location_data.LOCAL, relative.parts[0]
    return location_data.LOCAL, location_data.DEVICE_LABEL


def protected(path):
    """The whole-disk and home indexes take hours to rebuild: only "Delete entire file index" removes them."""
    path = PurePath(path)
    return str(path) == path.anchor or path == PurePath(Path.home())


def name_of(path, shares=None):
    """A folder in plain words: Entire disk, Home folder, or its path from there."""
    path = PurePath(path)
    if str(path) == path.anchor:
        return 'Entire disk' if path.anchor in ('/', '\\') else f'Disk {path.drive or path.anchor}'
    shares = synced_root() if shares is None else shares
    if shares is not None:
        try:
            relative = path.relative_to(shares)
        except ValueError:
            relative = None
        if relative is not None and relative.parts:
            inner = relative.parts[1:]
            return '/'.join(inner) if inner else 'Whole share'
    home = Path.home()
    if path == home:
        return 'Home folder'
    try:
        return path.relative_to(home).as_posix()
    except ValueError:
        return str(path)


def _forget(roots, database=None):
    if not roots:
        return 0
    from services.directory_index import cache_for
    with cache_for(database) as cache:
        return cache.forget(roots)


class FileIndex(Store):
    """The desktop file index (search and folder sizes), counted in indexed folders."""

    key = 'file_index'
    title = 'File index'
    one, many = 'indexed folder', 'indexed folders'
    platforms = (DESKTOP,)

    def folders(self, cache, place=None):
        """Indexed folders still worth listing, optionally for one location."""
        shares = synced_root()
        found = [root for root in indexed_folders(cache.options.get('database')) if not dead(root)]
        if place is not None:
            found = [root for root in found if place_of(root, shares) == place]
        return found

    def counts(self, cache):
        shares = synced_root()
        counts = {}
        for root in self.folders(cache):
            place = place_of(root, shares)
            count, _ = counts.get(place, (0, 0))
            counts[place] = (count + 1, 0)
        return counts

    def delete(self, cache, item):
        _forget([root for root in self.folders(cache, (item.kind, item.label)) if not protected(root)],
                cache.options.get('database'))

    def delete_folders(self, cache, roots):
        """Forget exactly these folders; folders above and below keep their index.

        The whole-disk and home indexes are never forgotten here (see ``protected``).
        """
        return _forget([root for root in roots if not protected(root)], cache.options.get('database'))

    def delete_all(self, cache):
        from services.directory_index import cache_for
        with cache_for(cache.options.get('database')) as index:
            index.clear_all()

    def migrate(self, cache):
        database = cache.options.get('database')
        gone = [root for root in indexed_folders(database) if dead(root)]
        removed = 0
        # Small batches: indexing waits only briefly for the writer, and a quit
        # part-way keeps what was already pruned.
        for start in range(0, len(gone), 50):
            removed += _forget(gone[start:start + 50], database)
        return removed


register(FileIndex())
