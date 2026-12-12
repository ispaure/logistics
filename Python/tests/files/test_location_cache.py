"""The location cache manager: pluggable stores, counting, deleting and sorting older data."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from services import location_cache
from services import location_data as data
from services.location_cache import LocationCache, Store
from services.location_cache import store as stores


class Plain:
    def transform(self, value, decode=False):
        return value


class Thumbnails(Store):
    """A feature's own cache, plugged in as later features will."""

    key, title, one, many = 'thumbnails', 'Thumbnails', 'thumbnail', 'thumbnails'

    def __init__(self):
        self.kept = {(data.LOCAL, 'Photos'): (3, 4096), (data.LOCALCRYPT, 'Vault'): (2, 10)}
        self.deleted = []

    def counts(self, cache):
        return dict(self.kept)

    def delete(self, cache, item):
        self.deleted.append(item.label)
        self.kept.pop((item.kind, item.label), None)


class Broken(Store):
    key, title = 'broken', 'Broken'

    def counts(self, cache):
        raise OSError('unreadable')


class LocationCacheTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(stores, '_registered', list(stores.BUILT_IN)))
        self.enterContext(patch.object(data, 'diagnostic_log', None))
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.root, self.history = self.base / data.FOLDER, self.base / 'private'
        self.history.mkdir()
        crypt = self.root / data.LOCALCRYPT / ('b' * 64)
        data.Location(data.LOCALCRYPT, crypt / ('c' * 64), 'Vault', cipher=Plain(), connection=crypt).write('graph.z', b'x')
        self.cache = LocationCache(self.root, self.history, mobile=True)

    def test_plugged_stores_join_every_location_summary(self):
        thumbnails = location_cache.register(Thumbnails())
        location_cache.register(Broken())
        items = {item.label: item for item in self.cache.summary()}
        self.assertEqual(set(items), {'Photos', 'Vault'}, 'A store can add a location; a broken one is skipped')
        self.assertEqual((items['Vault'].count('graphs'), items['Vault'].count('thumbnails')), (1, 2))
        self.assertEqual(items['Photos'].size, 4096)
        self.assertEqual(self.cache.describe(items['Vault']), 'graph, 2 thumbnails')
        self.assertEqual([key for key, _, _ in self.cache.choices([items['Photos']])], ['thumbnails'])
        self.cache.delete(items['Vault'], {'thumbnails'})
        self.assertEqual(thumbnails.deleted, ['Vault'])
        self.assertEqual(len(data.entries(self.root)), 1, 'Only the chosen store deleted')
        self.cache.delete(items['Vault'], {'graphs'})
        self.assertEqual(data.entries(self.root), [])
        self.assertEqual([item.label for item in self.cache.summary(fresh=True)], ['Photos'])

    def test_registering_a_key_again_replaces_the_store(self):
        location_cache.register(Thumbnails())
        replacement = location_cache.register(Thumbnails())
        self.assertEqual([store for store in location_cache.stores() if store.key == 'thumbnails'], [replacement])

    def test_desktop_only_stores_stay_off_mobile(self):
        store = Thumbnails()
        store.platforms = (location_cache.DESKTOP,)
        location_cache.register(store)
        self.assertIsNone(self.cache.store('thumbnails'))
        self.assertIsNotNone(LocationCache(self.root, self.history, mobile=False).store('thumbnails'))

    def test_unlocked_connections_claim_older_name_index_parts(self):
        index = self.history / 'Cache' / 'LocalCryptNames'
        record = index / 'records' / 'ab' / ('a' * 64 + '.zip')
        record.parent.mkdir(parents=True)
        record.write_bytes(b'vault:record')
        copies = index / 'copies' / ('d' * 64 + '.sqlite3')
        copies.parent.mkdir(parents=True)
        with sqlite3.connect(copies) as connection:
            connection.execute('CREATE TABLE batches (id INTEGER PRIMARY KEY, sealed BLOB)')
            connection.execute('INSERT INTO batches (sealed) VALUES (?)', (b'vault:batch',))
            connection.execute('CREATE TABLE folders (scope TEXT PRIMARY KEY, batch INTEGER NOT NULL)')
            connection.executemany('INSERT INTO folders VALUES (?, 1)', [('1' * 64,), ('2' * 64,)])
        connection.close()
        stranger = index / 'records' / 'cd' / ('e' * 64 + '.zip')
        stranger.parent.mkdir(parents=True)
        stranger.write_bytes(b'other:record')

        def opener(prefix):
            def open_sealed(sealed):
                if not sealed.startswith(prefix):
                    raise ValueError('wrong key')
                return sealed
            return open_sealed
        owners = [(data.LOCALCRYPT, 'Elsewhere', opener(b'none:')), (data.LOCALCRYPT, 'Vault', opener(b'vault:'))]
        self.assertEqual(self.cache.claim(owners), 2)
        item, = self.cache.summary()
        self.assertEqual(item.count('indexes'), 3, 'A record is one folder; the database lists two')
        self.assertEqual(self.cache.describe(item), 'graph, 3 folders in the file name index')
        self.assertEqual(self.cache.unsorted()[1], ['Cache/LocalCryptNames/records/cd/' + 'e' * 64 + '.zip'])
        self.assertNotIn('Vault', json.dumps(json.loads((item.folder / data.INDEX).read_text())))
        self.cache.delete(item, {'indexes'})
        self.assertFalse(record.exists() or copies.exists())
        self.assertTrue(stranger.exists())

    def test_migration_runs_every_store(self):
        class Counting(Store):
            key = 'counting'

            def migrate(self, cache):
                return 5
        location_cache.register(Counting())
        result = self.cache.migrate(cache_directory=self.base / 'Cache')
        self.assertEqual(result['counting'], 5)
        self.assertIn('graphs', result)


if __name__ == '__main__':
    unittest.main()
