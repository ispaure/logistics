"""How per-location data is kept: plain, sealed with the connection's key, or in memory only.

This module is the one owner of that choice. Data for ordinary local files is
kept plain. Data for a protected connection (LocalCrypt, rclone cloud
browsing, network shares) is sealed with the connection's credential ZIP
password when one is available; without a key it stays in memory for this
session. A new cache asks ``keeping`` and never picks a cipher itself, so a
session-only connection's data can never reach the disk unsealed.
``logistics_build/dev/architecture.py`` refuses credential ciphers made anywhere else.

Sealed lists also get a plain count manifest beside them (``record_lists``):
which locations they hold and how many rows, never paths or titles, so Saved
data can count and delete them per location without the key.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
import json
from pathlib import Path

PLAIN, SEALED, MEMORY = 'plain', 'sealed', 'memory'
COUNTS_SUFFIX = '.counts.json'
FIELDS = ('recent', 'favourites', 'open')


@dataclass(frozen=True)
class Keeping:
    mode: str
    cipher: object = None

    @property
    def sealed(self):
        return self.mode == SEALED

    @property
    def persistent(self):
        return self.mode != MEMORY


def cipher_for(source, *, app=None, client=None):
    """The credential cipher for a protected source: mobile with an app or client.

    Only for stores that seal everything they hold and check the key on every
    use (encrypted reading state, LocalCrypt names, transfer records). Anything
    deciding whether to seal asks ``keeping_for`` or ``unlocked`` instead.
    """
    from services.documents.credential_state import DesktopCredentialCipher, MobileCredentialCipher
    if app is not None or client is not None:
        return MobileCredentialCipher(source, app, client=client)
    return DesktopCredentialCipher(source)


def keeping(protected, *, app=None, client=None):
    """How to keep data for documents whose protected source is ``protected`` (None: plain)."""
    if protected is None:
        return Keeping(PLAIN)
    cipher = cipher_for(protected, app=app, client=client)
    try:
        cipher.identity  # Fail closed before any write.
    except (PermissionError, OSError, ValueError, RuntimeError):
        return Keeping(MEMORY)
    return Keeping(SEALED, cipher)


# --- Session-only decisions ---------------------------------------------------------------------------------------
# Callers describe the document's source; this module decides whether it is
# session-only and how its data is kept, so no store repeats that choice.

def session_only(provider=None, *, source=None, app=None):
    """Whether data about this source must be sealed (or kept in memory).

    Desktop providers say so themselves (``session_only``). On mobile a remote
    source is session-only unless the matching saved connection allows plain
    history. Local files never are.
    """
    if source is not None and app is not None:
        if source.get('type') in ('local', 'session'):
            return False
        from mobile.documents.sources import saved_connection
        return not saved_connection(app, source.get('remote'), source.get('identity'))
    return bool(getattr(provider, 'session_only', False))


def keeping_for(provider=None, *, source=None, app=None, client=None, required=False):
    """How to keep data about one document: plain, sealed with its key, or in memory.

    ``required`` raises PermissionError instead of answering memory-only, for a
    write that must not happen at all without the key.
    """
    if not session_only(provider, source=source, app=app):
        return Keeping(PLAIN)
    if provider is None:
        provider = _mobile_source(source, app)
    keep = keeping(provider, app=app, client=client)
    if required and not keep.persistent:
        raise PermissionError('Unlock this connection to save its history.')
    return keep


def unlocked(app=None, *, contexts=()):
    """Sealed keepings for every unlocked session-only credential, one per key.

    Mobile reads the app's credential records; desktop passes its session's
    credential ``contexts`` (``features.rclone.credentials.application_session.paths()``).
    """
    found, seen = [], set()
    for protected in _session_sources(app, contexts):
        keep = keeping(protected, app=app)
        if not keep.sealed:
            continue
        identity = keep.cipher.identity
        if identity not in seen:
            seen.add(identity)
            found.append(keep)
    return found


def _mobile_source(source, app):
    from types import SimpleNamespace
    return SimpleNamespace(client=getattr(app, 'cloud_client', None),
                           remote=source.get('remote'), identity=source.get('identity'))


def _session_sources(app, contexts=()):
    from types import SimpleNamespace
    if app is None:
        for context in contexts:
            yield SimpleNamespace(context=context)
        return
    client = getattr(app, 'cloud_client', None)
    for record in getattr(client, 'package_records', ()):
        if record.get('saved') or not record.get('document_cache_id'):
            continue
        for field in ('identities', 'crypt_identities'):
            values = record.get(field, {})
            if values:
                remote, identity = next(iter(values.items()))
                yield SimpleNamespace(client=client, remote=remote, identity=identity)
                break


# --- Plain count manifests for sealed lists ------------------------------------------------------------------------

def counts_path(path):
    path = Path(path)
    return path.with_name(path.stem + COUNTS_SUFFIX)


def place_counts(rows, history_root=None, *, mobile=False):
    """{(kind, label): {field: count}} for decrypted list rows, by each row's source."""
    from services import location_data
    places = {}
    for field, items in rows.items():
        for item in items or ():
            source = item.get('source') if isinstance(item, dict) else None
            place = location_data.row_location(source, history_root, mobile) if isinstance(source, dict) else None
            if place is None:
                continue
            counts = places.setdefault(place, dict.fromkeys(FIELDS, 0))
            counts[field] = counts.get(field, 0) + 1
    return places


def record_lists(path, rows, history_root=None, *, mobile=False):
    """Write the plain manifest beside a sealed list file. Never raises."""
    from commonUtils.persistence import atomic_write_json
    try:
        places = place_counts(rows, history_root, mobile=mobile)
        target = counts_path(path)
        if target.is_symlink() or target.parent.is_symlink():
            return
        atomic_write_json(target, dict(version=1, places=[
            dict(kind=kind, label=label, **counts) for (kind, label), counts in sorted(places.items())]))
    except Exception:
        return


def read_counts(path):
    """{(kind, label): {field: count}} from a sealed list's manifest, or None without one."""
    target = counts_path(path)
    try:
        if target.is_symlink():
            return None
        value = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict) or value.get('version') != 1 or not isinstance(value.get('places'), list):
        return None
    places = {}
    for row in value['places']:
        if not isinstance(row, dict) or not isinstance(row.get('kind'), str) or not isinstance(row.get('label'), str):
            continue
        places[(row['kind'], row['label'])] = {field: row.get(field) if type(row.get(field)) is int else 0
                                              for field in FIELDS}
    return places


def delete_list(path):
    """Delete a sealed list and its manifest; no key is needed."""
    path = Path(path)
    path.unlink(missing_ok=True)
    counts_path(path).unlink(missing_ok=True)
