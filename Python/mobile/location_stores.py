"""Mobile stores for the location cache manager.

Folder listings (``Cache/device-filenames.sqlite3``) let ordinary folders on
the device open without listing them again. One database serves every
folder; each saved listing belongs to On My Phone or to the rclone copy it
lists, so each location counts and deletes only its own. It never holds
encrypted storage (``supports_device_name_cache``).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import sqlite3

from services import location_data
from services.location_cache.store import MOBILE, Store, register

from .device_name_cache import FILENAME_DATABASE


class FolderListings(Store):
    key = 'listings'
    title = 'Folder listings'
    one, many = 'saved folder listing', 'saved folder listings'
    platforms = (MOBILE,)

    @staticmethod
    def _database(cache):
        return cache.history_root / 'Cache' / FILENAME_DATABASE

    @staticmethod
    def _copies(cache):
        from services.documents.locations import collection_path
        from services.documents.mobile_locations import enabled
        try:
            if enabled(cache.history_root):
                base = collection_path(cache.history_root)
                return {str(base), str(base.resolve())}
        except (OSError, ValueError, RuntimeError):
            pass
        return set()

    @staticmethod
    def place(path, copies):
        """(kind, label) of a saved listing: the rclone copy it lists, or On My Phone."""
        folder = path[len('phone:'):] if path.startswith('phone:') else path
        for base in copies:
            try:
                relative = Path(folder).relative_to(base)
            except ValueError:
                continue
            if relative.parts:
                return location_data.LOCAL, relative.parts[0]
        return location_data.LOCAL, location_data.DEVICE_LABEL

    def _rows(self, cache):
        database = self._database(cache)
        if database.is_symlink() or not database.is_file():
            return []
        connection = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=2)
        try:
            return connection.execute('SELECT path, length(rows) FROM folders').fetchall()
        except sqlite3.OperationalError:
            return []  # Created but not yet written.
        finally:
            connection.close()

    def counts(self, cache):
        copies = self._copies(cache)
        found = {}
        for path, size in self._rows(cache):
            place = self.place(path, copies)
            count, total = found.get(place, (0, 0))
            found[place] = (count + 1, total + (size or 0))
        return found

    def _delete(self, cache, chosen):
        database = self._database(cache)
        if database.is_symlink() or not database.is_file():
            return
        copies = self._copies(cache)
        paths = [(path,) for path, _ in self._rows(cache) if chosen(self.place(path, copies))]
        if not paths:
            return
        connection = sqlite3.connect(database, timeout=5, isolation_level=None)
        try:
            connection.execute('BEGIN IMMEDIATE')
            connection.executemany('DELETE FROM folders WHERE path = ?', paths)
            connection.commit()
        except sqlite3.Error as error:
            connection.rollback()
            raise OSError(f'Folder listings are in use: {error}') from error
        finally:
            connection.close()

    def delete(self, cache, item):
        self._delete(cache, lambda place: place == (item.kind, item.label))

    def delete_all(self, cache):
        self._delete(cache, lambda place: True)


register(FolderListings())
