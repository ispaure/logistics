"""The Documents page's side of the library cache: which location a library is in.

``services.location_cache.known_libraries`` keeps the cache. This module maps
what the Documents page finds to the locations Saved data lists (On My Phone,
each rclone copy, each LocalCrypt connection) and asks the sealing owner how
each location keeps its entries, so a session-only connection's libraries are
read and written only while it is unlocked.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath

from services import location_data
from services.folders.labels import encrypted_copy_label
from services.location_cache.known_libraries import KnownLibraryIndex, plain
from services.location_cache.sealing import Keeping, MEMORY

ENCRYPTED_SUFFIX = encrypted_copy_label('')
_COPY_SOURCES = ('Local files', 'Local')


def index(app):
    return KnownLibraryIndex(location_data.mobile_root(app.private_root))


def place(app, source, folder, *, remote=None):
    """(kind, label) of a library: its LocalCrypt connection, rclone copy, or On My Phone."""
    if remote is None and source.endswith(ENCRYPTED_SUFFIX):
        remote = source[:-len(ENCRYPTED_SUFFIX)].split(' · ', 1)[0]
    if remote:
        return location_data.LOCALCRYPT, remote
    if source in _COPY_SOURCES:
        from services.documents.phone_storage_paths import enabled
        parts = PurePosixPath(folder or '').parts
        if parts and (source == 'Local' or enabled(app.private_root)):
            return location_data.LOCAL, parts[0]
    return location_data.LOCAL, location_data.DEVICE_LABEL


def _connection_fingerprint(app, remote):
    records = getattr(getattr(app, 'cloud_client', None), 'package_records', ())
    for record in records:
        for field in ('crypt_identities', 'identities'):
            value = (record.get(field) or {}).get(remote)
            if value:
                return value
    return None


def keeping(app, kind, label):
    """How one location keeps its entries: plain, sealed while unlocked, or not at all."""
    if kind == location_data.LOCAL:
        return plain()
    fingerprint = _connection_fingerprint(app, label)
    if fingerprint is None:
        return Keeping(MEMORY)
    from services.location_cache.sealing import keeping_for
    try:
        return keeping_for(source=dict(type='crypt', remote=label, identity=fingerprint), app=app)
    except (OSError, ValueError, RuntimeError):
        return Keeping(MEMORY)


def visible(app, kind, label):
    """Whether a location's cached libraries may show now (rclone on, not hidden)."""
    if kind == location_data.LOCAL and label == location_data.DEVICE_LABEL:
        return True
    if kind == location_data.LOCALCRYPT:
        return app.feature_enabled('rclone') and app.location_visible(workspace=label)
    return app.location_visible(storage=label, workspace=label)


def snapshot(app):
    """The locations to read, with how each keeps its data; taken on the UI thread."""
    return [(kind, label, keeping(app, kind, label)) for kind, label in index(app).counts()
            if visible(app, kind, label)]


def read(app, category, places):
    """Cached entries of ``category`` in ``places`` (from ``snapshot``); may ask the bridge."""
    cache, entries = index(app), []
    for kind, label, keep in places:
        for entry in cache.read(kind, label, keep) or ():
            if entry['category'] == category and app.folder_path_visible(entry['folder']):
                entries.append(entry)
    return sorted(entries, key=lambda entry: (entry['name'].casefold(), entry['source'], entry['folder']))


def record(app, category, entries, places, *, complete):
    """Store what discovery found; ``complete`` drops cached libraries it did not find.

    ``entries`` are dicts with ``source``, ``folder``, ``name`` and optionally
    ``remote``. A discovery that could not check every location adds and
    updates entries but forgets none.
    """
    cache = index(app)
    grouped = {}
    for entry in entries:
        key = place(app, entry['source'], entry['folder'], remote=entry.get('remote'))
        grouped.setdefault(key, []).append(dict(source=entry['source'], folder=entry['folder'], name=entry['name']))
    keepings = {(kind, label): keep for kind, label, keep in places}
    for key in set(grouped) | set(keepings):
        keep = keepings.get(key) or keeping(app, *key)
        found = grouped.get(key, [])
        if not complete:
            old = [entry for entry in cache.read(*key, keep) or () if entry['category'] == category]
            known = {(entry['source'], entry['folder']) for entry in found}
            found = found + [entry for entry in old if (entry['source'], entry['folder']) not in known]
        try:
            cache.replace(*key, category, found, keep)
        except (OSError, ValueError, PermissionError, RuntimeError) as error:
            location_data.note(f'Library cache for {key[1]}: not kept: {type(error).__name__}: {error}')
