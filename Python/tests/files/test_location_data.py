"""Per-location private data: layout, sealing, migration and deletion."""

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
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
import zlib

from services import location_data as data


class FakeCipher:
    """Reversible stand-in that records what it seals."""
    def __init__(self):
        self.sealed = []
        self.locked = False

    def transform(self, value, decode=False):
        if self.locked:
            raise PermissionError('Locked')
        if decode:
            if not value.startswith(b'SEALED:'):
                raise ValueError('Not sealed')
            return bytes(byte ^ 0x5A for byte in value[7:])
        if len(value) > data.PART_BYTES + 1024:
            raise ValueError('Too large to seal')
        self.sealed.append(len(value))
        return b'SEALED:' + bytes(byte ^ 0x5A for byte in value)


class LocationDataTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.base / data.FOLDER

    def protected(self, kind=data.LOCALCRYPT, library='a' * 64, connection='b' * 64, cipher=None):
        folder = self.root / kind / connection
        return data.Location(kind, folder / library, 'Vault', cipher=cipher or FakeCipher(), connection=folder)

    def test_rclone_copies_are_locations_of_their_own(self):
        from services.documents.phone_storage_paths import COPIES_ALIAS
        kind, folder, label = data.history_location(('local', COPIES_ALIAS, 'Calibre/Books/a.epub'), None, self.root)
        self.assertEqual((kind, label), (data.LOCAL, 'Calibre'))
        self.assertNotEqual(folder.name, data.DEVICE)
        self.assertEqual(data.history_location(('local', 'Files://', 'Notes/a.md'), None, self.root)[2],
                         data.DEVICE_LABEL)
        history = self.base / 'history'
        position = history / 'ReaderPositions' / 'Local' / ('a' * 64) / ('b' * 64 + '.json')
        position.parent.mkdir(parents=True)
        position.write_text('{}')
        data.remember_history((kind, folder, label), history, position)
        self.assertEqual(data.merge_device_folders(self.root), 0, 'Copies are never folded into the device')
        self.assertEqual(data.history_counts(self.root, history, folder), (1, 0))
        self.assertTrue(data.is_copy(folder))

    def test_launch_sorts_device_history_saved_for_copies_once(self):
        from hashlib import sha256
        from services.documents.phone_storage_paths import COPIES_ALIAS
        from services.documents.progress_store import encode
        history, copies = self.base / 'history', self.base / 'Rclone Copies'
        (copies / 'Calibre' / 'Murakami').mkdir(parents=True)
        (copies / 'Calibre' / 'Murakami' / 'Sputnik.epub').write_bytes(b'epub')
        names = []
        # Local identities are normcased, as progress_identity builds them.
        for document in (['local', COPIES_ALIAS, os.path.normcase('Calibre/Murakami/Sputnik.epub')],
                         ['local', 'Files://', 'a.md']):
            path = (history / 'ReaderPositions' / 'Local' / sha256(encode(document)).hexdigest()
                    / ('c' * 64 + '.json'))
            path.parent.mkdir(parents=True)
            path.write_text('{}')
            names.append(path.relative_to(history).as_posix())
        device = self.root / data.LOCAL / data.DEVICE
        device.mkdir(parents=True)
        (device / data.HISTORY).write_text(json.dumps(dict(version=1, files=names)))
        self.assertEqual(data.sort_copy_history(self.root, history, copies), 1)
        copy = data.copy_location(self.root, 'Calibre')[1]
        self.assertEqual(data.history_counts(self.root, history, copy), (1, 0))
        self.assertEqual(data.history_counts(self.root, history, device), (1, 0))
        self.assertEqual(data.sort_copy_history(self.root, history, copies), 0, 'Runs once')

    def test_desktop_roots_follow_each_platform(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('COMMONUTILS_STORAGE_ROOT', None)
            with patch.object(sys, 'platform', 'darwin'):
                self.assertEqual(data.default_root(),
                                 Path.home() / 'Library/Application Support/Logistics/Location Data')
            with patch.object(sys, 'platform', 'win32'), patch.dict(os.environ, {'LOCALAPPDATA': str(self.base)}):
                self.assertEqual(data.default_root(), self.base / 'Logistics' / 'Location Data')
            with patch.object(sys, 'platform', 'linux'), patch.dict(os.environ, {'XDG_DATA_HOME': str(self.base)}):
                self.assertEqual(data.default_root(), self.base / 'logistics' / 'Location Data')
        with patch.dict(os.environ, {'COMMONUTILS_STORAGE_ROOT': str(self.base)}):
            self.assertEqual(data.default_root(), self.base / 'Location Data')
        self.assertEqual(data.mobile_root(self.base), self.base / 'Location Data')

    def test_local_data_is_plain_and_described(self):
        location = data.Location(data.LOCAL, self.root / data.LOCAL / ('c' * 64), '/Users/me/Notes')
        location.write('graph.z', b'payload')
        self.assertEqual(location.read('graph.z'), b'payload')
        self.assertEqual(json.loads((location.folder / 'location.json').read_text())['label'], '/Users/me/Notes')
        if sys.platform != 'win32':
            self.assertEqual((location.folder / 'graph.z').stat().st_mode & 0o777, 0o600)
        self.assertIsNone(data.Location(data.LOCAL, self.root / 'missing', '').read('graph.z'))

    def test_protected_data_is_sealed_in_parts_with_no_plain_names(self):
        cipher = FakeCipher()
        location = self.protected(cipher=cipher)
        payload = os.urandom(data.PART_BYTES * 2 + 77)
        location.write('graph.z', payload)
        self.assertEqual(location.read('graph.z'), payload)
        self.assertEqual(len(cipher.sealed), 4, 'Three parts and a header')
        self.assertTrue(all(size <= data.PART_BYTES for size in cipher.sealed))
        names = sorted(path.name for path in location.folder.iterdir())
        self.assertEqual(len(names), 4)
        self.assertTrue(all(name.endswith('.zip') for name in names))
        description = json.loads((location.connection / 'connection.json').read_text())
        self.assertEqual(description, dict(kind=data.LOCALCRYPT, label='Vault'))
        self.assertFalse((location.folder / 'location.json').exists(), 'No library path in plain form')
        # A rewrite removes the previous generation's parts.
        location.write('graph.z', b'small')
        self.assertEqual(location.read('graph.z'), b'small')
        self.assertEqual(len(list(location.folder.iterdir())), 2)

    def test_tampered_or_locked_sealed_data_is_refused(self):
        cipher = FakeCipher()
        location = self.protected(cipher=cipher)
        location.write('graph.z', b'x' * (data.PART_BYTES + 5))
        part = next(path for path in location.folder.glob('graph-*-1.zip'))
        part.write_bytes(cipher.transform(b'other'))
        with self.assertRaises(ValueError):
            location.read('graph.z')
        part.unlink()
        with self.assertRaises(FileNotFoundError):
            location.read('graph.z')
        cipher.locked = True
        with self.assertRaises(PermissionError):
            location.read('graph.z')

    def test_lists_and_deletes_locations(self):
        local = data.Location(data.LOCAL, self.root / data.LOCAL / ('c' * 64), '/Users/me/Notes')
        local.write('graph.z', b'1234')
        crypt = self.protected()
        crypt.write('graph.z', b'secret')
        self.protected(library='d' * 64).write('graph.z', b'secret')
        other = self.protected(kind=data.OTHER, connection='e' * 64)
        other.write('graph.z', b'x')
        (self.root / data.LOCAL / 'not-a-key').mkdir()
        found = data.entries(self.root)
        self.assertEqual([(entry.kind, entry.label, entry.libraries) for entry in found],
                         [(data.LOCAL, '/Users/me/Notes', 1), (data.LOCALCRYPT, 'Vault', 2), (data.OTHER, 'Vault', 1)])
        self.assertGreater(found[1].size, 0)
        data.delete(self.root, found[1].folder)
        self.assertEqual([entry.kind for entry in data.entries(self.root)], [data.LOCAL, data.OTHER])
        with self.assertRaises(ValueError):
            data.delete(self.root, self.base)
        with self.assertRaises(ValueError):
            data.delete(self.root, self.root)
        outside = self.base / 'outside'
        outside.mkdir()
        (outside / 'keep').write_text('keep')
        if sys.platform != 'win32':
            link = self.root / data.LOCAL / ('f' * 64)
            link.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                data.delete(self.root, link)
        data.delete_all(self.root)
        self.assertEqual(data.entries(self.root), [])
        self.assertTrue((outside / 'keep').exists())

    def test_launch_migration_moves_old_neural_view_caches_once(self):
        cache = self.base / 'Cache'
        legacy = cache / 'NotesGraph'
        legacy.mkdir(parents=True)
        key, newer, stale = 'a' * 64, 'b' * 64, 'c' * 64
        (legacy / f'{key}.json.z').write_bytes(zlib.compress(json.dumps(dict(root='Notes')).encode()))
        (legacy / f'{newer}.json.z').write_bytes(b'old copy')
        (legacy / 'notes.txt').write_text('unrelated')
        target = self.root / data.LOCAL / newer
        target.mkdir(parents=True)
        (target / 'graph.z').write_bytes(b'current copy')
        past = time.time() - 3600
        os.utime(legacy / f'{newer}.json.z', (past, past))
        if sys.platform != 'win32':
            (legacy / f'{stale}.json.z').symlink_to(self.base / 'elsewhere')
        result = data.migrate(cache_directory=cache, root=self.root)
        self.assertEqual(result['graphs'], 1)
        moved = self.root / data.LOCAL / key
        self.assertTrue((moved / 'graph.z').is_file())
        self.assertEqual(json.loads((moved / 'location.json').read_text())['label'], 'Notes')
        self.assertEqual((target / 'graph.z').read_bytes(), b'current copy', 'The newer copy wins')
        self.assertFalse((legacy / f'{newer}.json.z').exists())
        self.assertTrue((legacy / 'notes.txt').exists(), 'Unknown files stay')
        self.assertEqual(data.migrate(cache_directory=cache, root=self.root)['graphs'], 0, 'Idempotent')
        (legacy / 'notes.txt').unlink()
        if sys.platform != 'win32':
            (legacy / f'{stale}.json.z').unlink()
        data.migrate(cache_directory=cache, root=self.root)
        self.assertFalse(legacy.exists(), 'An empty old folder is removed')
        self.assertEqual(data.migrate(cache_directory=self.base / 'absent', root=self.root)['graphs'], 0)


class NeuralViewCacheLocationTests(unittest.TestCase):
    def test_protected_library_saves_sealed_and_reloads(self):
        from features.notes_library.neural_view.cache import NeuralViewCache
        base = Path(self.enterContext(TemporaryDirectory()))
        cipher = FakeCipher()
        exported = [('Notes/A.md', ('rev', 1), {'links': ('Notes/B.md',)})]

        class Index:
            seeded = None

            def export(self):
                return exported

            def seed(self, rows):
                Index.seeded = rows

        library = type('Library', (), dict(provider=None, root='Notes', connection_index=Index()))()
        folder = base / data.FOLDER / data.OTHER / ('b' * 64)
        location = data.Location(data.OTHER, folder / ('a' * 64), 'remote', cipher=cipher, connection=folder)
        with patch('services.location_data.locate', return_value=location):
            cache = NeuralViewCache(library, root=base / data.FOLDER)
            cache.save(positions={'Notes/A.md': [1, 2]}, rows=[{'id': 'Notes/A.md', 'kind': 'note'}], ignores=['x'])
            self.assertTrue(cipher.sealed)
            raw = b''.join(path.read_bytes() for path in location.folder.iterdir())
            self.assertNotIn(b'Notes/A.md', raw)
            reloaded = NeuralViewCache(library, root=base / data.FOLDER)
            self.assertEqual(reloaded.load(), {'Notes/A.md': [1, 2]})
        self.assertEqual(reloaded.rows, [{'id': 'Notes/A.md', 'kind': 'note'}])
        self.assertEqual(reloaded.ignores, ['x'])
        self.assertEqual(Index.seeded, [('Notes/A.md', ('rev', 1), {'links': ('Notes/B.md',)})])
        cipher.locked = True
        with patch('services.location_data.locate', return_value=location):
            self.assertEqual(NeuralViewCache(library, root=base / data.FOLDER).load(), {}, 'Locked: start fresh')


if __name__ == '__main__':
    unittest.main()


class ReadingHistoryLocationTests(unittest.TestCase):
    """Reading history is sorted by location and cleared without a password."""

    def test_untracked_index_parts_are_unsorted_until_claimed_and_deletable(self):
        with TemporaryDirectory() as folder:
            history, root = Path(folder), Path(folder) / 'Location Data'
            record = history / 'LocalCryptNames' / 'records' / 'ab' / ('a' * 64 + '.zip')
            record.parent.mkdir(parents=True)
            record.write_bytes(b'sealed')
            copy = history / 'LocalCryptNames' / 'copies' / ('b' * 64 + '.sqlite3')
            copy.parent.mkdir(parents=True)
            copy.write_bytes(b'db')
            copy.with_name(copy.name + '-wal').write_bytes(b'wal')
            self.assertEqual(sorted(data.unsorted(root, history)[1]), sorted([
                'LocalCryptNames/copies/' + 'b' * 64 + '.sqlite3', 'LocalCryptNames/records/ab/' + 'a' * 64 + '.zip']))
            place = (data.LOCALCRYPT, root / data.LOCALCRYPT / data.key_of(['x']), 'Vault')
            data.remember_history(place, history, record, data.INDEX)
            self.assertEqual(data.unsorted(root, history)[1], ['LocalCryptNames/copies/' + 'b' * 64 + '.sqlite3'])
            data.delete_unsorted(root, history)
            self.assertTrue(record.exists(), 'Claimed parts belong to their connection')
            self.assertFalse(copy.exists())
            self.assertFalse(copy.with_name(copy.name + '-wal').exists())

    def test_unlocked_connections_claim_the_older_history_their_key_opens(self):
        with TemporaryDirectory() as folder:
            history, root = Path(folder), Path(folder) / 'Location Data'
            positions = history / 'ReaderPositions'
            positions.mkdir()
            ours, theirs = positions / ('a' * 64 + '.zip'), positions / ('b' * 64 + '.zip')
            ours.write_bytes(b'vault:' + json.dumps(dict(authority='vault-key')).encode())
            theirs.write_bytes(b'other:' + json.dumps(dict(authority='other-key')).encode())
            calls = []

            def opener(prefix):
                def open_sealed(sealed):
                    calls.append(prefix)
                    if not sealed.startswith(prefix):
                        raise ValueError('Wrong key')
                    return sealed[len(prefix):]
                return open_sealed
            owners = [(data.LOCALCRYPT, 'Vault', opener(b'vault:'))]
            self.assertEqual(data.claim_history(root, history, owners), 1)
            place = root / data.LOCALCRYPT / data.key_of([data.LOCALCRYPT, 'vault-key', 'Vault'])
            self.assertEqual(data.history_counts(root, history, place), (1, 0))
            self.assertEqual(data.unsorted(root, history)[0], ['ReaderPositions/' + 'b' * 64 + '.zip'],
                             'A file no unlocked key opens stays unsorted')
            calls.clear()
            self.assertEqual(data.claim_history(root, history, owners), 0)
            self.assertEqual(calls, [], 'Each file is tried once per connection')

    def test_device_subfolders_belong_to_this_device_and_copies_to_each_copy(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for identity in (('local', 'Files://', 'work/a/b.pdf'), ('local', 'absolute', '/x/y/z.pdf'),
                             ('local', 'app:received', 'inbox/doc.pdf')):
                self.assertEqual(data.history_location(identity, None, root),
                                 (data.LOCAL, root / data.LOCAL / data.DEVICE, data.DEVICE_LABEL), identity)
            for identity, label in ((('local', 'RcloneCopies://', 'work/a/b.pdf'), 'work'),
                                    (('local', 'RcloneCopies://', 'loose.pdf'), 'loose.pdf')):
                self.assertEqual(data.history_location(identity, None, root), data.copy_location(root, label))

    def test_per_folder_device_locations_merge_into_this_device(self):
        with TemporaryDirectory() as folder:
            history, root = Path(folder), Path(folder) / 'Location Data'
            name = 'ReaderPositions/Local/' + 'a' * 64 + '/' + 'b' * 64 + '.json'
            (history / name).parent.mkdir(parents=True)
            (history / name).write_text('{}')
            work = root / data.LOCAL / data.key_of(['folder', 'RcloneCopies://', 'work'])
            data.remember_history((data.LOCAL, work, 'work'), history, history / name)
            # One alpha build saved ordinary folders as their own locations.
            (work / 'location.json').write_text(json.dumps(dict(kind=data.LOCAL, label='work', role='location')))
            self.assertEqual(data.merge_device_folders(root), 1)
            self.assertFalse(work.exists())
            self.assertEqual(data.history_counts(root, history, root / data.LOCAL / data.DEVICE), (1, 0))

    def setUp(self):
        from types import SimpleNamespace
        from features.rclone.credentials import application_session as session
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.history = self.base / 'Cache'
        self.history.mkdir()
        self.root = self.base / 'Location Data'
        self.book = self.base / 'Files' / 'book.epub'
        self.book.parent.mkdir()
        self.book.write_bytes(b'synthetic book')
        self.context = self.base / 'reader.session'
        self.addCleanup(session.forget, self.context)
        self.session, self.namespace = session, SimpleNamespace
        data.forget_history()
        self.enterContext(patch.object(data, 'history_root_for',
                                       lambda history_root, app=None: self.root
                                       if Path(history_root).resolve() == self.history else None))

    def open(self, provider=None, path=None):
        from services.documents.progress import open_progress
        return open_progress(provider, path or self.book, self.history, kind='epub')

    def unlock(self):
        self.session.remember(self.context, {'Drive': {'type': 'memory'}},
                              state_password='zip-password', state_identity='a' * 64)
        return self.namespace(private=True, context=self.context, remote='Drive')

    def item(self, kind):
        return next(item for item in data.summary(self.root, self.history, mobile=False) if item.kind == kind)

    def test_local_and_encrypted_positions_are_listed_and_cleared_per_location(self):
        from services.documents.progress import ProgressMode
        local = self.open()
        self.assertIs(local.mode, ProgressMode.LOCAL)
        local.save({'page': 3, 'bookmarks': [1]})
        private = self.open(self.unlock(), 'private-title.epub')
        self.assertIs(private.mode, ProgressMode.ENCRYPTED)
        private.save({'page': 9})
        device, drive = self.item(data.LOCAL), self.item(data.OTHER)
        self.assertEqual((device.label, device.positions), (data.DEVICE_LABEL, 1))
        self.assertEqual((drive.label, drive.positions), ('Drive', 1))
        manifest = (drive.folder / data.HISTORY).read_text()
        self.assertNotIn('private-title', manifest)
        # Lock the session: clearing needs no password.
        self.session.forget(self.context)
        data.delete_saved(self.root, self.history, drive, mobile=False, graphs=True, positions=True,
                          bookmarks=True, recent=True, favourites=True)
        self.assertEqual(list((self.history / 'ReaderPositions').glob('*.zip')), [])
        private.save({'page': 10})
        self.assertEqual(list((self.history / 'ReaderPositions').glob('*.zip')), [],
                         'An open reader of the cleared location does not save its old state again')
        local.save({'page': 4})
        self.assertEqual(self.open().load().get('page'), 4, 'Other locations keep saving')
        local.save({'page': 3})
        self.assertEqual(self.item(data.LOCAL).positions, 1, 'Other locations keep their history')
        self.assertNotIn(data.OTHER, [item.kind for item in data.summary(self.root, self.history, mobile=False)])
        reopened = self.open()
        self.assertEqual(reopened.load().get('page'), 3)

    def test_unsorted_history_is_older_until_its_document_is_opened(self):
        self.open().save({'page': 5})
        manifest = self.item(data.LOCAL).folder / data.HISTORY
        manifest.unlink()
        data.forget_history()
        self.assertEqual(len(data.older_history(self.root, self.history)), 1)
        self.assertEqual(self.open().load().get('page'), 5)
        self.assertEqual(data.older_history(self.root, self.history), [], 'Reading it sorts it')
        manifest.unlink()
        data.forget_history()
        self.assertEqual(data.delete_older_history(self.root, self.history), 1)
        self.assertEqual(self.open().load(), {})

    def test_recent_and_favourite_rows_are_removed_per_location(self):
        from services.documents.catalog import DocumentCatalog
        favourites, recent = DocumentCatalog(self.history), DocumentCatalog(self.history, recent=True)
        favourites.remember(dict(type='local', path=str(self.book)), 'Book', {}, favourite=True)
        favourites.remember(dict(type='remote', config='c', remote='Drive', path='a.md'), 'A', {}, favourite=True)
        recent.remember(dict(type='crypt', package='p', root='r', remote='Vault', path='b.md'), 'B', {})
        recent.remember(dict(type='remote', config='c', remote='Drive', path='a.md'), 'A', {})
        labels = {(item.kind, item.label): item for item in data.summary(self.root, self.history, mobile=False)}
        self.assertEqual(set(labels), {(data.LOCAL, data.DEVICE_LABEL), (data.LOCALCRYPT, 'Vault'),
                                       (data.OTHER, 'Drive')})
        drive = labels[(data.OTHER, 'Drive')]
        self.assertEqual((drive.recent, drive.favourites), (1, 1))
        data.delete_saved(self.root, self.history, drive, mobile=False, graphs=False, positions=False,
                          bookmarks=False, recent=True, favourites=False)
        self.assertEqual([row['title'] for row in recent.read()['recent']], ['B'])
        self.assertEqual(len(favourites.read()['favourites']), 2, 'Favourites stay unless chosen')

    def test_mobile_recent_documents_and_session_lists(self):
        (self.history / 'recent-documents.json').write_text(json.dumps([
            dict(provider='file-reference', resource='x', kind='text',
                 source=dict(type='remote', remote='Drive', identity='i', key='a.md')),
            dict(provider='library', resource='y', kind='text')]))
        from services.location_cache.sealing import counts_path, record_lists
        # Session-only lists: one sealed file per credential, with a plain count
        # manifest that names locations and counts only.
        sealed = self.history / 'CredentialDocumentLists' / ('1' * 64)
        sealed.mkdir(parents=True)
        counted = sealed / ('0' * 64 + '.zip')
        counted.write_bytes(b'sealed')
        rows = dict(recent=[dict(source=dict(type='remote', remote='Session Drive', identity='s', key='b.md')),
                            dict(source=dict(type='crypt', remote='Vault', identity='v', path='c.md'))],
                    open=[dict(source=dict(type='remote', remote='Session Drive', identity='s', key='b.md'))])
        record_lists(counted, rows, self.history, mobile=True)
        manifest = counts_path(counted).read_text()
        self.assertNotIn('b.md', manifest, 'The manifest never names a document')
        older = self.history / 'CredentialDocumentLists' / ('2' * 64)
        older.mkdir()
        (older / ('0' * 64 + '.zip')).write_bytes(b'from an earlier version')
        labels = {(item.kind, item.label): item for item in data.summary(self.root, self.history, mobile=True)}
        self.assertEqual(labels[(data.OTHER, 'Drive')].recent, 1)
        self.assertEqual(labels[(data.LOCAL, data.DEVICE_LABEL)].recent, 1)
        self.assertEqual(labels[(data.OTHER, 'Session Drive')].recent, 1)
        self.assertEqual(labels[(data.LOCALCRYPT, 'Vault')].recent, 1)
        self.assertEqual(data.older_lists(self.history), [f'CredentialDocumentLists/{"2" * 64}/{"0" * 64}.zip'])
        self.assertIn('1 encrypted recent and favourites list',
                      data.describe_unsorted(data.unsorted(self.root, self.history)[0], []))
        data.delete_lists(self.history, data.OTHER, 'Drive', mobile=True)
        items = json.loads((self.history / 'recent-documents.json').read_text())
        self.assertEqual([item['resource'] for item in items], ['y'])
        self.assertTrue(counted.exists(), 'Another location keeps its sealed list')
        data.delete_lists(self.history, data.OTHER, 'Session Drive', mobile=True)
        self.assertFalse(counted.exists())
        self.assertFalse(sealed.exists(), 'The sealed list and its manifest are gone')
        data.delete_unsorted(self.root, self.history)
        self.assertEqual(data.session_list_files(self.history, mobile=True), [])

    def test_sealed_favourites_stay_when_only_recents_are_deleted(self):
        from services.location_cache.sealing import record_lists
        source = dict(type='crypt', remote='Vault', identity='v', path='c.md')
        lists = {}
        for folder, field in (('DocumentRecent', 'recent'), ('DocumentCatalog', 'favourites')):
            path = self.history / folder / ('3' * 64 + '.zip')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'sealed')
            record_lists(path, {field: [dict(source=source)]}, self.history)
            lists[field] = path
        data.delete_lists(self.history, data.LOCALCRYPT, 'Vault', mobile=False, recent=True, favourites=False)
        self.assertFalse(lists['recent'].exists())
        self.assertTrue(lists['favourites'].exists(), 'Favourites stay unless chosen')
        data.delete_lists(self.history, data.LOCALCRYPT, 'Vault', mobile=False, recent=False, favourites=True)
        self.assertFalse(lists['favourites'].exists())

    def test_tidy_drops_missing_files_and_empty_folders(self):
        self.open().save({'page': 1})
        folder = self.item(data.LOCAL).folder
        from services.documents.history_controls import clear_saved_positions
        clear_saved_positions(self.history)
        self.assertEqual(data.tidy(self.root, self.history), 1)
        self.assertFalse(folder.exists())
        self.open().save({'page': 2})
        self.assertEqual(self.item(data.LOCAL).positions, 1, 'Recorded again after clearing')

    def test_neural_view_only_delete_keeps_history_lists(self):
        self.open().save({'page': 1})
        library = data.Location(data.LOCAL, self.root / data.LOCAL / ('b' * 64), 'Notes')
        library.write('graph.z', b'graph')
        data.delete_all_graphs(self.root)
        self.assertFalse(library.folder.exists())
        self.assertEqual(self.item(data.LOCAL).positions, 1)


class LocalCryptIndexLocationTests(unittest.TestCase):
    """A LocalCrypt connection's sealed name index is listed and deleted with it."""

    def test_index_files_are_tracked_per_connection_and_deleted_without_a_key(self):
        with TemporaryDirectory() as directory:
            private = Path(directory).resolve()
            root = data.mobile_root(private)
            index = private / 'Cache' / 'LocalCryptNames'
            record = index / 'records' / 'ab' / ('ab' + 'c' * 62 + '.zip')
            copies = index / 'copies' / ('d' * 64 + '.sqlite3')
            for path in (record, copies.with_name(copies.name + '-wal')):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'sealed')
            import sqlite3
            with sqlite3.connect(copies) as connection:
                # One row per folder, under a hashed scope.
                connection.execute('CREATE TABLE folders (scope TEXT PRIMARY KEY, batch INTEGER NOT NULL)')
                connection.executemany('INSERT INTO folders VALUES (?, 1)', [('e' * 64,), ('f' * 64,), ('0' * 64,)])
            connection.close()
            data.forget_history()
            identity = ('protected', 'authority', ('crypt', 'ns'), 'Vault', '.')
            with patch('services.documents.progress_identity.progress_source',
                       return_value=(identity, object(), '.')), \
                    patch.object(data, '_is_localcrypt', return_value=True):
                track = data.index_tracker(object(), index)
            self.assertIsNotNone(track)
            track(record)
            track(copies)
            track(index / 'unexpected.txt')
            item, = data.summary(root, private, mobile=True)
            # Counted in folders: one record plus three rows of the copies database.
            self.assertEqual((item.kind, item.label, item.indexes), (data.LOCALCRYPT, 'Vault', 4))
            self.assertGreater(item.index_bytes, 0)
            self.assertNotIn('Vault', (item.folder / data.INDEX).read_text())
            data.delete_saved(root, private, item, mobile=True)
            self.assertFalse(record.exists() or copies.exists() or copies.with_name(copies.name + '-wal').exists())
            self.assertEqual(data.entries(root), [], 'The emptied connection folder is removed')

    def test_a_connection_root_folder_has_a_location(self):
        # A library or name index at a protected connection's root has no
        # document key; it still needs its connection's location.
        from types import SimpleNamespace
        source = SimpleNamespace(client=SimpleNamespace(), remote='Vault', identity='authority-1',
                                 relative=lambda path: str(path).strip('./'), private=True)
        with TemporaryDirectory() as directory:
            identity, protected = data._folder_identity(source, '')
            self.assertEqual((identity[0], identity[1], identity[3]), ('protected', 'authority-1', 'Vault'))
            self.assertEqual(data._folder_identity(source, 'Notes')[0][1], 'authority-1')
            with patch.object(data, '_is_localcrypt', return_value=True):
                self.assertIsNotNone(data.index_tracker(source, Path(directory) / 'Cache' / 'LocalCryptNames'))

    def test_ordinary_folders_are_not_tracked_as_crypt_indexes(self):
        with TemporaryDirectory() as directory:
            with patch('services.documents.progress_identity.progress_source',
                       return_value=(('local', 'absolute', '/x'), None, '.')):
                self.assertIsNone(data.index_tracker(object(), Path(directory) / 'Cache' / 'LocalCryptNames'))
