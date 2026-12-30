"""Bounded ordinary folder pins; encrypted locations are never persisted here."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
import re
from uuid import uuid4
from commonUtils.persistence import atomic_write_bytes
from commonUtils.runtime.resources.paths import resource_path

LIMIT = 32
MAX_BYTES = 16384


class Locations:
    filename = 'locations.json'

    def __init__(self, root):
        if not Path(root).is_absolute():
            raise ValueError('Pinned locations require app-private absolute storage.')
        self.path = Path(root) / self.filename
        self.error, self.original, self.items = '', None, []
        try:
            self.original = self.read()
            if self.original is not None:
                value = json.loads(self.original)
                if not isinstance(value, dict) or value.get('schema') != 1 or set(value) != {'schema', 'items'}:
                    raise ValueError('Invalid location schema.')
                if not isinstance(value['items'], list) or len(value['items']) > LIMIT:
                    raise ValueError('Too many pinned locations.')
                keys, identities = set(), set()
                for item in value['items']:
                    self.validate(item)
                    identity = item['kind'], item['connection'], item['path']
                    if item['id'] in keys or identity in identities:
                        raise ValueError('Duplicate location identity.')
                    keys.add(item['id'])
                    identities.add(identity)
                self.items = value['items']
                from services.documents.phone_storage_paths import enabled, split_alias, storage_reference
                from services.documents.migrations.mobile_layout import legacy_copy_path
                if enabled(root):
                    normalized = {}
                    for item in self.items:
                        if item['kind'] == 'local' and split_alias(item['path']) is None:
                            try:
                                path = storage_reference(root, legacy_copy_path(root, item['path']))
                            except (OSError, ValueError):
                                path = item['path']
                            item = dict(item, path=path)
                        normalized.setdefault((item['kind'], item['connection'], item['path']), item)
                    items = list(normalized.values())
                    if items != self.items:
                        self.publish(items)
        except (OSError, ValueError, TypeError):
            self.error = 'Pinned locations could not be read; the original file was preserved.'

    def read(self):
        if self.path.is_symlink():
            raise ValueError('Pinned locations cannot be linked.')
        if not self.path.exists():
            return None
        with self.path.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError('Pinned locations exceed the size limit.')
        return data

    @staticmethod
    def validate(item):
        from services.documents.phone_storage_paths import split_alias
        if (not isinstance(item, dict) or set(item) != {'id', 'kind', 'connection', 'path'}
                or not isinstance(item['id'], str) or re.fullmatch('[0-9a-f]{32}', item['id']) is None
                or item['kind'] not in ('local', 'remote') or not isinstance(item['path'], str)
                or len(item['path']) > 2048):
            raise ValueError('Invalid pinned location.')
        path = item['path']
        if not (item['kind'] == 'local' and split_alias(path) is not None) and resource_path(path) != path:
            raise ValueError('Invalid pinned location.')
        if item['kind'] == 'local':
            if item['connection'] != '':
                raise ValueError('Invalid local identity.')
        elif not isinstance(item['connection'], str) or re.fullmatch('[0-9a-f]{64}', item['connection']) is None:
            raise ValueError('Invalid remote identity.')

    def publish(self, items):
        if self.error:
            raise ValueError(self.error)
        data = (json.dumps({'schema': 1, 'items': items}, ensure_ascii=False) + '\n').encode()
        if len(data) > MAX_BYTES:
            raise ValueError('Pinned locations exceed the size limit.')
        def check():
            if self.read() != self.original:
                raise OSError('Pinned locations changed; reload before saving.')
        atomic_write_bytes(self.path, data, validate=check)
        self.original, self.items = data, items

    def pin(self, kind, path, connection=''):
        item = dict(id=uuid4().hex, kind=kind, path=path, connection=connection)
        self.validate(item)
        existing = next((value for value in self.items if (value['kind'], value['path'], value['connection']) == (kind, path, connection)), None)
        if existing:
            return existing
        if len(self.items) >= LIMIT:
            raise ValueError('Remove a pinned folder before adding another (limit: 32).')
        self.publish([*self.items, item])
        return item

    def remove(self, key):
        self.publish([value for value in self.items if value['id'] != key])
