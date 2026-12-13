"""The location cache manager: one owner for everything Logistics keeps per location.

``LocationCache`` answers for every registered store: what each location
keeps (counted without any password), deleting it, sorting older data to the
connections unlocked now, and the launch migration. Data stays in the app's
private folders, never inside a synced folder, so a push never carries it.
How a store keeps protected locations' data (sealed with the connection's
key, or memory only without one) is decided by ``sealing.keeping``, the one
owner of that choice; no store picks a cipher itself.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import replace
from pathlib import Path
import shutil

from services import location_data

from .store import stores


LEGACY_PLAYLISTS = 'NotesPlaylists'


def retire_app_playlists(history_root):
    """Delete playlists earlier versions kept in app storage; returns whether any were.

    Playlists now live in each library's .noteslibrary/playlists folder. None
    were in use, so the old records are removed rather than moved.
    """
    folder = Path(history_root) / LEGACY_PLAYLISTS
    try:
        if folder.is_symlink():
            folder.unlink()
            return True
        if not folder.is_dir():
            return False
        shutil.rmtree(folder)
    except OSError as error:
        location_data.note(f'Playlists from earlier versions: not removed: {error}')
        return False
    return True


class LocationCache:
    def __init__(self, root, history_root, *, mobile, app=None, **options):
        self.root = Path(root)
        self.history_root = Path(history_root) if history_root is not None else None
        self.mobile, self.app = mobile, app
        self.options = options  # For stores, e.g. a test's file index database.
        self._summary = None

    @classmethod
    def for_mobile(cls, app):
        return cls(location_data.mobile_root(app.private_root), app.private_root, mobile=True, app=app)

    @classmethod
    def for_desktop(cls, root=None, history_root=None):
        if history_root is None:
            from commonUtils.filesystem.storage import cache_directory
            history_root = cache_directory(create=False)
        return cls(root if root is not None else location_data.default_root(), history_root, mobile=False)

    def stores(self):
        return tuple(store for store in stores() if store.applies(self))

    def store(self, key):
        return next((store for store in self.stores() if store.key == key), None)

    # --- Reading ---------------------------------------------------------------------------------------------------

    def summary(self, *, fresh=False):
        """Every location with saved data, as ``location_data.Saved`` items."""
        if self._summary is not None and not fresh:
            return self._summary
        try:
            found = location_data.summary(self.root, self.history_root, mobile=self.mobile)
        except (OSError, ValueError):
            found = []
        items = {(item.kind, item.label): item for item in found}
        for store in self.stores():
            if store.built_in:
                continue
            try:
                counts = store.counts(self)
            except Exception as error:
                location_data.note(f'{store.title}: could not be counted: {type(error).__name__}: {error}')
                continue
            for place, (count, size) in counts.items():
                if not count:
                    continue
                item = items.get(place) or location_data.Saved(place[0], place[1], None, 0, 0, 0, 0, 0, 0)
                items[place] = replace(item, extra=item.extra + ((store.key, count, size),))
        order = {kind: index for index, kind in enumerate(location_data.KINDS)}
        self._summary = sorted(
            (item for item in items.values() if not item.empty),
            key=lambda item: (order[item.kind], item.label != location_data.DEVICE_LABEL, item.label.casefold()))
        return self._summary

    def choices(self, items=None):
        """(key, title, kept_by_default) for the stores that keep something in ``items``."""
        items = self.summary() if items is None else items
        return [(store.key, store.title, store.kept_by_default) for store in self.stores()
                if any(item.count(store.key) for item in items)]

    def describe(self, item):
        """Plain words for what a location keeps."""
        return ', '.join(text for text in (store.describe(item.count(store.key)) for store in self.stores()) if text)

    def unsorted(self):
        return location_data.unsorted(self.root, self.history_root)

    # --- Deleting --------------------------------------------------------------------------------------------------

    def delete(self, item, keys):
        """Delete the chosen kinds of saved data for one location; no password needed."""
        self._summary = None
        for store in self.stores():
            if store.key in keys and item.count(store.key):
                store.delete(self, item)

    def delete_all(self, keys):
        self._summary = None
        for store in self.stores():
            if store.key in keys:
                store.delete_all(self)
        self._summary = None

    def delete_unsorted(self):
        self._summary = None
        return location_data.delete_unsorted(self.root, self.history_root)

    # --- Keys and launch -------------------------------------------------------------------------------------------

    def claim(self, owners):
        """Sort older sealed data to the connections whose key opens it; returns how many moved."""
        if not owners:
            return 0
        moved = 0
        for store in self.stores():
            try:
                moved += store.claim(self, owners)
            except (OSError, ValueError, RuntimeError) as error:
                location_data.note(f'{store.title}: sorting older data failed: {type(error).__name__}: {error}')
        if moved:
            self._summary = None
            location_data.note(f'sorted {moved} older file(s) with ' + ', '.join(label for _, label, _ in owners))
        return moved

    def migrate(self, *, cache_directory=None, copies_root=None):
        """Launch migration for every store (a background thread or startup job)."""
        result = location_data.run_migration(cache_directory=cache_directory, root=self.root,
                                             history_root=self.history_root)
        if self.history_root is not None and retire_app_playlists(self.history_root):
            result['playlists'] = 1
        if copies_root is not None:
            try:
                result['copies'] = location_data.sort_copy_history(self.root, self.history_root, copies_root)
            except (OSError, ValueError, RuntimeError):
                pass  # Unsorted history stays under This device until reopened.
        if self.history_root is not None:
            from services.documents.synced_shares import synced_root
            try:
                moved = location_data.sort_synced_history(self.root, self.history_root, synced_root())
            except (OSError, ValueError, RuntimeError):
                moved = 0  # Each document still finds its old key when it opens.
            if moved:
                result['synced'] = moved
        for store in self.stores():
            try:
                moved = store.migrate(self)
            except (OSError, ValueError, RuntimeError) as error:
                location_data.note(f'{store.title}: migration failed: {type(error).__name__}: {error}')
                continue
            if moved:
                result[store.key] = moved
        return result
