"""What a location cache store is, and the stores every platform has.

A store owns one kind of saved data (Neural view layouts, reading positions, a file
index…). The manager asks each store what it keeps per location, deletes
through it, and lets it sort older data and migrate at launch. Features plug
their own store in with ``register``; the Cache & history pages list whatever is
registered, so a new cache appears there without page changes.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services import location_data

DESKTOP, MOBILE = 'desktop', 'mobile'


class Store:
    """One kind of saved data. Override what applies; the defaults keep nothing."""

    key = ''
    title = ''          # A switch or checkbox label: 'Neural view cache'
    one = many = ''     # Counted in a summary: '1 cached neural view', '3 cached neural views'
    kept_by_default = False   # Your own choices (bookmarks) stay unless chosen.
    platforms = (DESKTOP, MOBILE)
    built_in = False    # Counted by ``location_data.summary`` itself.

    def applies(self, cache):
        return (MOBILE if cache.mobile else DESKTOP) in self.platforms

    def counts(self, cache):
        """{(kind, label): (count, bytes)} for every location this store keeps data for."""
        return {}

    def delete(self, cache, item):
        """Delete this store's data for one location (a ``location_data.Saved``)."""

    def delete_all(self, cache):
        """Delete this store's data for every location."""
        for item in cache.summary():
            if item.count(self.key):
                self.delete(cache, item)

    def claim(self, cache, owners):
        """Sort older data to unlocked connections; ``owners`` as for ``location_data.claim_history``."""
        return 0

    def migrate(self, cache):
        """Launch work: move data written by earlier versions. Returns how many moved."""
        return 0

    def describe(self, count):
        return f'{count:,} {self.one if count == 1 else self.many}' if count else ''


class _BuiltIn(Store):
    """Data that ``location_data.summary`` counts in one pass over Location Data."""

    built_in = True

    def __init__(self, key, title, one, many, kept_by_default=False):
        self.key, self.title, self.one, self.many = key, title, one, many
        self.kept_by_default = kept_by_default

    def delete(self, cache, item):
        chosen = {key: key == self.key for key in location_data._BUILT_IN}
        location_data.delete_saved(cache.root, cache.history_root, item, mobile=cache.mobile, **chosen)


class _NeuralViewStore(_BuiltIn):
    def describe(self, count):
        return ('cached neural view' if count == 1 else f'{count} cached neural views') if count else ''

    def delete_all(self, cache):
        location_data.delete_all_graphs(cache.root)


class _HistoryStore(_BuiltIn):
    def claim(self, cache, owners):
        # Positions and bookmarks share their files' manifest; claim once.
        if self.key != 'positions':
            return 0
        return location_data.claim_history(cache.root, cache.history_root, owners)


class _NameIndex(_BuiltIn):
    def claim(self, cache, owners):
        return location_data.claim_index(cache.root, cache.history_root, owners)

    def migrate(self, cache):
        # Per-folder and slot files from earlier versions: listings now live
        # only in each connection's encrypted database.
        if cache.history_root is None:
            return 0
        return location_data.retire_legacy_index_files(cache.history_root, cache.root)


BUILT_IN = (
    _NeuralViewStore('graphs', 'Neural view cache', 'cached neural view', 'cached neural views'),
    _HistoryStore('positions', 'Reading positions', 'reading position', 'reading positions'),
    _HistoryStore('bookmarks', 'Bookmarks', 'bookmark', 'bookmarks', kept_by_default=True),
    _BuiltIn('recent', 'Recent files', 'recent file', 'recent files'),
    _BuiltIn('favourites', 'Favourites', 'favourite', 'favourites', kept_by_default=True),
    # LocalCrypt's folder listings: its sealed name index, counted in folders (a
    # whole connection can sit in one or two index files). Plain listings
    # (mobile ``listings``) never cover encrypted storage.
    _NameIndex('indexes', 'Folder listing cache (encrypted)', 'cached encrypted folder listing',
               'cached encrypted folder listings'),
)

_registered = list(BUILT_IN)


def register(store):
    """Plug a store in (once per key; a later one replaces an earlier one)."""
    _registered[:] = [current for current in _registered if current.key != store.key]
    _registered.append(store)
    return store


def stores():
    return tuple(_registered)
