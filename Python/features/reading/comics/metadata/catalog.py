"""Incremental, disposable library metadata suggestions; never changes archives."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from collections import defaultdict
import os
from pathlib import Path
import stat
import zipfile

from commonUtils.archives.zip_access import validate_members
from commonUtils.filesystem.local_access import check_local_path
from commonUtils.formats.jsonType import JSONFile
from services.documents.storage import open_local_document_stream

from .catalog_values import LIST_FIELDS, VALUE_FIELDS, CATALOG_FIELDS, normalize_value, split_values
from .comicinfo import ComicInfoXML
from .comic_document import read_comic_info

DATA_DIRECTORY = 'LogisticsComicsData'
# ZIP general-purpose flags for encryption, strong encryption and masked headers.
_ZIP_PROTECTION_FLAGS = (1 << 0) | (1 << 6) | (1 << 13)
_WINZIP_AES_METHOD = 99


def _revision(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _can_reuse_revision(revision):
    device, inode, _, _, changed = revision
    # Windows stat ctime is creation time. Missing identities and whole-second
    # change times also cannot establish a reusable revision.
    return os.name == 'posix' and device > 0 and inode > 0 and changed > 0 and changed % 1_000_000_000 != 0


class LibraryCatalog:
    VERSION = 4

    def __init__(self, root):
        self.root = Path(root).absolute()
        self.path = self.root / DATA_DIRECTORY / 'metadata.json'

    @staticmethod
    def _field_values(fields):
        result = {}
        for field in CATALOG_FIELDS:
            value = fields.get(field, '')
            if field in VALUE_FIELDS:
                value = normalize_value(value)
            items = split_values(value) if field in LIST_FIELDS else ([value] if value else [])
            if items:
                result[field] = items
        return result

    def _read(self):
        try:
            if self.path.parent.is_symlink() or self.path.is_symlink():
                return {}, True
            check_local_path(self.path)
            data = JSONFile(self.path).read_json()
            version = data.get('version')
            # Versions 1–3 did not bind a verified plaintext inspection to a
            # complete revision. Rebuild them from the source archives.
            if type(version) is not int or version != self.VERSION or not isinstance(data.get('files'), dict):
                return {}, True
            previous = {}
            for name, entry in data['files'].items():
                try:
                    revision, references = entry
                    if not isinstance(references, dict):
                        continue
                    if revision is not None:
                        if (not isinstance(revision, list) or len(revision) != 5
                                or any(type(value) is not int for value in revision)):
                            continue
                        revision = tuple(revision)
                    fields = {}
                    for field, indices in references.items():
                        if field not in CATALOG_FIELDS:
                            continue
                        pool = data['suggestions'][field]
                        if not isinstance(indices, list) or not isinstance(pool, list):
                            raise ValueError('Invalid suggestion references')
                        if any(type(index) is not int or index < 0 or index >= len(pool) for index in indices):
                            raise ValueError('Invalid suggestion index')
                        items = [pool[index] for index in indices]
                        if any(not isinstance(value, str) or not value for value in items):
                            raise ValueError('Invalid suggestion value')
                        items = list(dict.fromkeys(filter(None, map(normalize_value, items))))
                        if items:
                            fields[field] = items
                    previous[name] = {'revision': revision, 'fields': fields}
                except (KeyError, IndexError, TypeError, ValueError, AttributeError):
                    continue  # Invalid records are rebuilt independently.
            return previous, len(previous) != len(data['files'])
        except (OSError, ValueError, AttributeError):
            return {}, True

    def _encode(self, files):
        values = defaultdict(set)
        for entry in files.values():
            for field, items in entry['fields'].items():
                values[field].update(items)
        suggestions = {field: sorted(items, key=lambda text: (text.casefold(), text))
                       for field, items in values.items()}
        indices = {field: {value: index for index, value in enumerate(items)}
                   for field, items in suggestions.items()}
        # A non-null revision belongs to an archive inspected as plaintext.
        encoded = {name: [entry['revision'],
                          {field: [indices[field][value] for value in items]
                           for field, items in entry['fields'].items()}]
                   for name, entry in files.items()}
        return {'version': self.VERSION, 'suggestions': suggestions, 'files': encoded}

    def _read_fields(self, path, revision):
        with open_local_document_stream(path) as (stream, info):
            opened = _revision(info)
            # Windows stat and fstat can give ctime different meanings.
            same = opened == revision if os.name == 'posix' else opened[:4] == revision[:4]
            if not same:
                raise RuntimeError('Archive changed while opening')
            with zipfile.ZipFile(stream) as archive:
                if any(member.flag_bits & _ZIP_PROTECTION_FLAGS or member.compress_type == _WINZIP_AES_METHOD
                       for member in archive.infolist()):
                    return None
                validate_members(archive)
                _, exists, data = read_comic_info(archive)
            fields = {}
            if exists:
                info = ComicInfoXML.from_bytes(data)
                for field in CATALOG_FIELDS:
                    try:
                        fields[field] = info.get_field(field)
                    except ValueError:
                        continue  # Complex extension values remain in their original XML.
            if _revision(os.fstat(stream.fileno())) != opened:
                raise RuntimeError('Archive changed during indexing')
        return self._field_values(fields)

    def refresh(self, cancelled=lambda: False):
        previous, needs_write = self._read()
        candidates = {}
        errors = []
        def walk_error(error):
            raise error
        for directory, folders, names in os.walk(self.root, followlinks=False, onerror=walk_error):
            if cancelled():
                return None
            folders[:] = sorted(name for name in folders if name != DATA_DIRECTORY
                                and not name.startswith('.logistics-comic-')
                                and not (Path(directory) / name).is_symlink())
            for name in sorted(names):
                if cancelled():
                    return None
                path = Path(directory) / name
                if path.suffix.lower() != '.cbz':
                    continue
                key = path.relative_to(self.root).as_posix()
                try:
                    info = path.lstat()
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    revision = _revision(info)
                    verified = revision if _can_reuse_revision(revision) else None
                    old = previous.get(key)
                    if verified is not None and old and old['revision'] == verified:
                        candidates[key] = (revision, old, False)
                        continue
                    fields = self._read_fields(path, revision)
                    if fields is not None:
                        candidates[key] = (revision, {'revision': verified, 'fields': fields}, True)
                except Exception as error:
                    errors.append(f'{path}: {error}')

        # A pathname may have been replaced while this scan was reading another
        # archive. Recheck all candidates before publishing their suggestions.
        current = {}
        parsed = 0
        for key, (revision, entry, was_parsed) in candidates.items():
            if cancelled():
                return None
            path = self.root / key
            try:
                check_local_path(path)
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or _revision(info) != revision:
                    raise RuntimeError('Archive changed during indexing')
                current[key] = entry
                parsed += was_parsed
            except (OSError, RuntimeError) as error:
                errors.append(f'{path}: {error}')
        if cancelled():
            return None
        payload = self._encode(current)
        suggestions = payload['suggestions']
        try:
            if current != previous or needs_write:
                if self.path.parent.is_symlink():
                    raise OSError('Cache directory is a symbolic link')
                JSONFile(self.path).write_json(payload, compact=True, sort_keys=True)
        except OSError as error:
            errors.append(f'Suggestions available for this session; cache could not be saved: {error}')
        return {'suggestions': suggestions, 'count': len(current), 'parsed': parsed, 'errors': errors}
