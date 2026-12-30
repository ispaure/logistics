"""Explicit old-password migration; preserve unrecognized or inaccessible files."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile, BadZipFile

from commonUtils.persistence import atomic_write_bytes
from .limits import MOBILE_OPEN_LIMIT, MOBILE_RECENT_LIMIT
from .credential_state import (
    LIMIT,
    DesktopCredentialCipher,
    MobileCredentialCipher,
    _io_lock,
    checkpoint_write_lock,
)
from services.location_cache.sealing import keeping


@dataclass(frozen=True)
class _CredentialCandidate:
    cipher: DesktopCredentialCipher | MobileCredentialCipher
    authorities: set[str]
    revoked: Callable[[], bool]


def _member(data):
    if len(data) > LIMIT + 2048:
        raise ValueError("Reader state exceeds limits.")
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) != 1 or entries[0].filename not in (
            "state.json",
            "entries.json",
        ):
            raise ValueError("Not a reader-state archive.")
        member = entries[0]
        if member.file_size > LIMIT or not member.flag_bits & 1:
            raise ValueError("Invalid encrypted reader state.")
        extra, strength = member.extra, None
        while len(extra) >= 4:
            tag, size = (
                int.from_bytes(extra[:2], "little"),
                int.from_bytes(extra[2:4], "little"),
            )
            if size > len(extra) - 4:
                raise ValueError("Invalid encrypted reader state.")
            value, extra = extra[4 : 4 + size], extra[4 + size :]
            if tag == 0x9901 and len(value) == 7:
                strength = value[4]
        if strength != 3:
            raise ValueError("Reader state must use AES-256 ZIP encryption.")
        return member.filename


def _desktop_open(data, password, member):
    import pyzipper

    try:
        with pyzipper.AESZipFile(BytesIO(data)) as archive:
            archive.setpassword(password.encode())
            raw = archive.read(member)
            if len(raw) > LIMIT:
                raise ValueError("Reader state exceeds limits.")
            return raw
    except pyzipper.BadZipFile as error:
        raise ValueError("Unreadable reader state was preserved.") from error


def _desktop_candidates(context=None):
    from features.rclone import desktop_session

    session = desktop_session()
    candidates = []
    for context in (context,) if context is not None else session.paths():
        # A loaded session can lack an unlocked ZIP password: the manager answers memory-only.
        keep = keeping(SimpleNamespace(context=context))
        if not keep.sealed:
            continue
        cipher = keep.cipher
        try:
            settings = session.credentials(context)
            authority = sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
            candidates.append(
                _CredentialCandidate(
                    cipher, {authority} | session.registry.state_authorities(context),
                    session.revocation_check(context)
                )
            )
        except (OSError, ValueError):
            continue
    return candidates


def _mobile_candidates(app):
    client = getattr(app, "cloud_client", None)
    generation = getattr(client, "generation", None)

    def revoked():
        return client is not app.cloud_client or generation != client.generation

    candidates = []
    for record in getattr(client, "package_records", ()):
        if record.get("saved") or not record.get("document_cache_id"):
            continue
        identities = dict(
            record.get("identities", {}), **record.get("crypt_identities", {})
        )
        if not identities:
            continue
        remote, identity = next(iter(identities.items()))
        keep = keeping(SimpleNamespace(client=client, remote=remote, identity=identity), app=app)
        if not keep.sealed:
            continue  # Locked: its sealed history cannot be read now.
        cipher = keep.cipher
        candidates.append(
            _CredentialCandidate(cipher, set(identities.values()), revoked)
        )
    return candidates


def _source_paths(root, *, include_document_lists):
    """Take a fixed inventory before migration can publish new archives."""
    files = [
        *(root / "ReaderKeys" / "positions").glob("*.zip"),
        *(root / "ReaderKeys" / "bookmarks").glob("*.zip"),
        *(root / "ReaderPositions").glob("*.zip"),
        *(root / "ReaderBookmarks").glob("*.zip"),
    ]
    if include_document_lists:
        files.extend((root / "CredentialDocumentLists").glob("*/*.zip"))
    for name in ("DocumentCatalog", "DocumentRecent"):
        files.extend((root / name).glob("*.zip"))
    return files


def _candidates(app, context, identity):
    candidates = _desktop_candidates(context) if app is None else _mobile_candidates(app)
    return [candidate for candidate in candidates if identity is None or candidate.cipher.identity == identity]


def previous_password_needed(root, *, app=None, context=None, identity=None):
    """Probe only an unlocked package's known saved-data files."""
    from .credential_state import position_generation

    root = Path(root)
    for candidate in _candidates(app, context, identity):
        key = candidate.cipher.identity
        paths = [root / name / (key + '.zip') for name in ('DocumentCatalog', 'DocumentRecent')]
        paths.extend((root / 'CredentialDocumentLists' / key).glob('*.zip'))
        for section, generation in (('positions', position_generation(root)), ('bookmarks', '')):
            for authority in candidate.authorities:
                digest = sha256(json.dumps([authority, generation]).encode()).hexdigest()
                paths.append(root / 'ReaderKeys' / section / (digest + '.zip'))
        for path in paths:
            if not path.is_file() or path.is_symlink() or path.parent.is_symlink() or candidate.revoked():
                continue
            try:
                with path.open('rb') as stream:
                    data = stream.read(LIMIT + 2049)
                _member(data)
            except (OSError, ValueError, BadZipFile):
                continue
            try:
                candidate.cipher.transform(data, True)
            except (OSError, ValueError, RuntimeError):
                return not candidate.revoked()
    return False


def _read_record(path, previous_password, app):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Linked reader state was preserved.")
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 2049)
    try:
        member = _member(data)
    except BadZipFile as error:
        raise ValueError("Invalid encrypted history was preserved.") from error
    if app is None:
        raw = _desktop_open(data, previous_password, member)
    else:
        with path.open("rb") as stream:
            result = app.cloud_client.request(
                "file_archive",
                fd=stream.fileno(),
                password=previous_password,
                member=member,
            )
        raw = base64.b64decode(result["data"], validate=True)
        if len(raw) > LIMIT:
            raise ValueError("Reader state exceeds limits.")
    record = json.loads(raw)
    if not isinstance(record, dict):
        raise ValueError("Invalid reader state was preserved.")
    return data, record


def _history_matches(record, authorities):
    if record.get("version") != 1 or set(record) != {
        "version", "credential", "open", "recent"
    }:
        return False
    if not all(isinstance(record[field], list) for field in ("open", "recent")):
        raise ValueError("Invalid document history was preserved.")
    entries = [*record["open"], *record["recent"]]
    return bool(entries) and all(
        isinstance(item, dict)
        and isinstance(item.get("source"), dict)
        and item["source"].get("identity") in authorities
        for item in entries
    )


def _choose_credential(path, record, candidates):
    catalog = path.parent.name in ('DocumentCatalog', 'DocumentRecent')
    if catalog or path.parent.parent.name == 'CredentialDocumentLists':
        owner = path.stem if catalog else path.parent.name
        if record.get('credential') != owner:
            raise ValueError('Saved list belongs to another credential.')
        for candidate in candidates:
            if candidate.cipher.identity == owner:
                return candidate
        if catalog:
            raise ValueError('Matching catalogue credential is not unlocked.')
    for candidate in candidates:
        authorities = candidate.authorities
        if record.get("authority") in authorities or _history_matches(record, authorities):
            return candidate
    raise ValueError("Matching credential source is not unlocked.")


def _merge_history(current, previous, limit):
    # Stable sorting gives the published copy precedence at equal timestamps.
    newest = {}
    for item in sorted(
        [*current, *previous], key=lambda value: value.get("opened", 0), reverse=True
    ):
        newest.setdefault(item["resource"], item)
    return list(newest.values())[:limit]


def _prepare_target(path, record, cipher):
    if path.parent.parent.name != 'CredentialDocumentLists':
        return path, record

    identity = cipher.identity
    record = {**record, "credential": identity}
    target = path.parent.parent / identity / path.name
    if target == path or not target.exists():
        return target, record

    if target.is_symlink():
        raise ValueError("Linked history target was preserved.")
    with target.open("rb") as stream:
        current = json.loads(cipher.transform(stream.read(LIMIT + 2049), True))
    if current.get("credential") != identity:
        raise ValueError("History target belongs to different credentials.")
    for field, limit in (("open", MOBILE_OPEN_LIMIT), ("recent", MOBILE_RECENT_LIMIT)):
        record[field] = _merge_history(current[field], record[field], limit)
    return target, record


def _commit_record(source, original, target, record, candidate):
    cipher = candidate.cipher
    encrypted = cipher.transform(json.dumps(record).encode())
    if json.loads(cipher.transform(encrypted, True)) != record:
        raise ValueError("Migrated state verification failed.")
    def validate():
        if candidate.revoked():
            raise PermissionError("Credentials changed during migration.")
        if source.read_bytes() != original:
            raise ValueError("Reader state changed during migration.")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if target.is_symlink() or target.parent.is_symlink():
        raise ValueError("Linked target was preserved.")
    atomic_write_bytes(target, encrypted, validate=validate)
    lists = target.parent.parent
    if lists.name == "CredentialDocumentLists" and isinstance(record, dict):
        # Saved data counts these lists per location from their plain manifest.
        from services.location_cache.sealing import record_lists
        record_lists(target, dict(recent=record.get("recent") or [], open=record.get("open") or []),
                     lists.parent, mobile=True)
    if target != source:
        # If unlink fails, the next attempt merges into the published target.
        source.unlink()
        if lists.name == "CredentialDocumentLists":
            from services.location_cache.sealing import counts_path
            counts_path(source).unlink(missing_ok=True)


def migrate(root, previous_password, *, app=None, context=None, identity=None):
    """Re-encrypt only state matching currently unlocked credential sources."""
    if not previous_password:
        raise ValueError("Enter the previous credential ZIP password.")
    root = Path(root)
    candidates = _candidates(app, context, identity)
    if not candidates:
        raise ValueError("Unlock the updated password-protected credential ZIP first.")
    files = _source_paths(root, include_document_lists=app is not None)
    from features.rclone.remote.mobile.document_lists import _cache_io_lock
    from .catalog import _lock as _catalog_lock

    migrated, preserved = 0, 0
    with _io_lock, checkpoint_write_lock(root), _cache_io_lock, _catalog_lock:
        for path in files:
            try:
                original, record = _read_record(path, previous_password, app)
                candidate = _choose_credential(path, record, candidates)
                target, record = _prepare_target(path, record, candidate.cipher)
                _commit_record(path, original, target, record, candidate)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                preserved += 1
            else:
                migrated += 1
    return dict(migrated=migrated, preserved=preserved)
