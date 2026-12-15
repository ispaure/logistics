"""The library cache: plain and sealed locations, category updates and Saved data counts."""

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
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from services import location_data as data
from services.location_cache import LocationCache
from services.location_cache import store as stores
from services.location_cache.known_libraries import KnownLibraries, KnownLibraryIndex, plain
from services.location_cache.sealing import Keeping, MEMORY, SEALED


class Reversing:
    """A stand-in key: sealed bytes are reversed, so plain text never shows."""

    def transform(self, value, decode=False):
        return value[::-1]


class Refusing:
    def transform(self, value, decode=False):
        raise PermissionError('locked')


def entry(folder, name=None, source='Local files'):
    return dict(source=source, folder=folder, name=name or folder.rsplit('/', 1)[-1])


class KnownLibraryIndexTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(TemporaryDirectory())
        self.index = KnownLibraryIndex(self.root)

    def test_plain_location_keeps_each_category_separately(self):
        self.index.replace(data.LOCAL, data.DEVICE_LABEL, 'notes', [entry('Notes/Work')], plain())
        self.index.replace(data.LOCAL, data.DEVICE_LABEL, 'books', [entry('Calibre')], plain())
        self.index.replace(data.LOCAL, data.DEVICE_LABEL, 'notes', [entry('Notes/Home')], plain())
        kept = self.index.read(data.LOCAL, data.DEVICE_LABEL, plain())
        self.assertEqual([(item['category'], item['folder']) for item in kept],
                         [('books', 'Calibre'), ('notes', 'Notes/Home')])
        self.assertEqual(self.index.counts(), {(data.LOCAL, data.DEVICE_LABEL): (2, unittest.mock.ANY)})

    def test_sealed_location_is_unreadable_without_its_key_and_counted_without_it(self):
        sealed = Keeping(SEALED, Reversing())
        self.index.replace(data.LOCALCRYPT, 'Vault', 'notes', [entry('Private notes', source='Vault - Encrypted Copy')],
                           sealed)
        files = sorted(path.name for path in (self.index.folder).iterdir())
        self.assertEqual(len(files), 2)
        for path in self.index.folder.iterdir():
            self.assertNotIn(b'Private notes', path.read_bytes())
        self.assertIsNone(self.index.read(data.LOCALCRYPT, 'Vault', Keeping(MEMORY)))
        self.assertIsNone(self.index.read(data.LOCALCRYPT, 'Vault', Keeping(SEALED, Refusing())))
        self.assertEqual(self.index.read(data.LOCALCRYPT, 'Vault', sealed)[0]['folder'], 'Private notes')
        self.assertEqual(self.index.counts()[(data.LOCALCRYPT, 'Vault')][0], 1)
        # Without a key nothing is written, and the sealed copy stays.
        self.assertFalse(self.index.replace(data.LOCALCRYPT, 'Vault', 'notes', [], Keeping(MEMORY)))
        self.assertEqual(self.index.counts()[(data.LOCALCRYPT, 'Vault')][0], 1)

    def test_a_location_that_becomes_plain_drops_its_sealed_copy(self):
        self.index.replace(data.LOCALCRYPT, 'Vault', 'notes', [entry('A')], Keeping(SEALED, Reversing()))
        self.index.replace(data.LOCALCRYPT, 'Vault', 'notes', [entry('A')], plain())
        self.assertEqual([path.suffix for path in self.index.folder.iterdir()], ['.json'])

    def test_unknown_categories_and_malformed_files_are_ignored(self):
        self.index.replace(data.LOCAL, 'Copy', 'notes', [entry('A'), dict(folder=3)], plain())
        path = next(self.index.folder.iterdir())
        value = json.loads(path.read_text())
        value['libraries'].append(dict(category='other', source='x', folder='y', name='z'))
        path.write_text(json.dumps(value))
        self.assertEqual(len(self.index.read(data.LOCAL, 'Copy', plain())), 1)
        path.write_text('not json')
        self.assertIsNone(self.index.read(data.LOCAL, 'Copy', plain()))


class KnownLibrariesStoreTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(stores, '_registered', list(stores.BUILT_IN) + [KnownLibraries()]))
        self.root = self.enterContext(TemporaryDirectory())
        self.cache = LocationCache(self.root, None, mobile=True)
        index = KnownLibraryIndex(self.root)
        index.replace(data.LOCAL, data.DEVICE_LABEL, 'notes', [entry('Notes')], plain())
        index.replace(data.LOCAL, 'Copy', 'comics', [entry('Copy/Comics', source='Local')], plain())
        index.replace(data.LOCALCRYPT, 'Vault', 'notes', [entry('A'), entry('B')], Keeping(SEALED, Reversing()))

    def test_one_switch_per_location_and_for_all(self):
        items = {(item.kind, item.label): item for item in self.cache.summary()}
        self.assertEqual(items[(data.LOCALCRYPT, 'Vault')].count('libraries'), 2)
        self.assertIn(('libraries', 'Library cache', False), self.cache.choices())
        self.assertEqual(self.cache.describe(items[(data.LOCAL, 'Copy')]), '1 cached library')
        self.cache.delete(items[(data.LOCALCRYPT, 'Vault')], {'libraries'})
        self.assertNotIn((data.LOCALCRYPT, 'Vault'),
                         {(item.kind, item.label) for item in self.cache.summary(fresh=True)})
        self.cache.delete_all({'libraries'})
        self.assertEqual(self.cache.summary(fresh=True), [])

    def test_desktop_does_not_list_the_library_cache(self):
        desktop = LocationCache(self.root, None, mobile=False)
        self.assertNotIn('libraries', [store.key for store in desktop.stores()])


if __name__ == '__main__':
    unittest.main()
