"""Native notebook metadata and byte-preserving archive checks shared by tablet readers."""

import json
from pathlib import PurePosixPath
import re
import tarfile
import unicodedata
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.streams import iter_chunks

UUID = re.compile(r'[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}')
MAX_SIDECAR = 16 * 1024 * 1024


_INVALID = re.compile(r'[\\/:*?"<>|]')
_DEVICES = {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$',
            *(f'{prefix}{number}' for prefix in ('COM', 'LPT') for number in range(10))}


def safe_stem(title, directory):
    title = unicodedata.normalize('NFKC', title)
    stem = _INVALID.sub('_', title)
    stem = ''.join('_' if unicodedata.category(char).startswith('C') else char for char in stem)
    stem = stem.strip(' .') or ('Folder' if directory else 'Notebook')
    if stem.split('.', 1)[0].rstrip(' ').upper() in _DEVICES:
        stem = '_' + stem
    return stem.encode('utf-8')[:100].decode('utf-8', errors='ignore').rstrip(' .')


def _json_member(stream, size):
    if size > MAX_SIDECAR:
        raise ValueError('A tablet metadata entry is too large.')
    value = json.loads(stream.read())
    if not isinstance(value, dict):
        raise ValueError('Invalid tablet document metadata.')
    return value


def metadata_inventory(stream, cancelled, *, max_sidecar=MAX_SIDECAR):
    entries, observations = {}, []
    if stream.peek(1):
        with tarfile.open(fileobj=stream, mode='r|') as archive:
            for member in archive:
                check_cancelled(cancelled)
                name = PurePosixPath(member.name)
                if len(name.parts) != 1 or name.suffix != '.metadata' or not UUID.fullmatch(name.stem):
                    observations.append(('', 'unidentified_entry'))
                    continue
                identity = name.stem
                if not member.isfile():
                    observations.append((identity, 'unsupported_entry'))
                    continue
                if member.size > max_sidecar:
                    observations.append((identity, 'metadata_too_large'))
                    continue
                with archive.extractfile(member) as metadata:
                    try:
                        entries[identity] = _json_member(metadata, member.size)
                    except (ValueError, RecursionError):
                        observations.append((identity, 'unreadable_metadata'))
                        continue
                observations.append((identity, 'read'))
    return entries, observations


def write_notebook_members(stream, identity, archive, report, cancelled, *, byte_limit=None):
    with tarfile.open(fileobj=stream, mode='r|') as source:
        names = set()
        total = 0
        for member in source:
            check_cancelled(cancelled)
            name = member.name
            path = PurePosixPath(name)
            if (path.is_absolute() or path.as_posix() != name or '\\' in name or ':' in name
                    or '..' in path.parts or not path.parts
                    or not (path.parts[0] == identity or path.parts[0].startswith(identity + '.'))):
                raise ValueError('The tablet returned an invalid archive path.')
            if member.isdir():
                continue
            if not member.isfile() or name in names:
                raise ValueError('The tablet returned a duplicate or unsupported archive entry.')
            if byte_limit is not None and (member.size < 0 or member.size > byte_limit - total):
                raise ValueError('This notebook exceeds the mobile retrieval limit.')
            names.add(name)
            entry = ZipInfo(name)
            entry.compress_type = ZIP_DEFLATED
            entry.file_size = member.size
            with source.extractfile(member) as content, archive.open(entry, 'w') as output:
                for chunk in iter_chunks(content, cancelled=cancelled):
                    output.write(chunk)
                    total += len(chunk)
                    report(total, 0, f'Retrieving notebook… {total // (1024 * 1024)} MiB')


def verify_notebook_archive(target, identity, cancelled):
    target.seek(0)
    with ZipFile(target) as archive:
        for suffix in ('.metadata', '.content'):
            member = archive.getinfo(identity + suffix)
            with archive.open(member) as entry:
                metadata = _json_member(entry, member.file_size)
            if suffix == '.content':
                kind = metadata.get('fileType')
                if kind in ('pdf', 'epub'):
                    archive.getinfo(f'{identity}.{kind}')
        for member in archive.infolist():
            with archive.open(member) as entry:
                for _ in iter_chunks(entry, cancelled=cancelled):
                    pass  # Reading to EOF verifies each member's CRC.
