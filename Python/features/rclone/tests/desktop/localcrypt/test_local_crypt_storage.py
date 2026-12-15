"""Ciphertext mirror, streaming readers/editors, private UI and credential lifetime."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from tempfile import TemporaryDirectory
from unittest.mock import patch
from features.rclone.localcrypt import backend as local_crypt
from features.rclone.localcrypt import mapping as copy_mapping
from features.rclone.localcrypt import transport
from features.rclone.transfers import actions
from features.rclone.credentials import application_session as session
from features.reading.comics.metadata.comic_document import ComicDocument
from features.reading.comics.reader.pages import ComicPages
from tests.support.local_crypt_fixture import crypt_fixture


from features.rclone.tests.desktop.localcrypt.localcrypt_cases import LocalCryptCase


class LocalCryptStorageTests(LocalCryptCase):
    def test_directory_index_without_zip_key_is_memory_only(self):
        from features.rclone.localcrypt.directory_index import DirectoryIndex
        from services.documents.credential_state import DesktopCredentialCipher

        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            cache = f.root / 'directory-index'
            f.provider._directory_index = DirectoryIndex(f.provider, cache, DesktopCredentialCipher(f.provider))
            self.assertIn('note.md', {row['name'] for row in f.provider.indexed_list()})
            self.assertFalse(cache.exists())
            with patch.object(f.provider, 'list', side_effect=AssertionError('Expected a memory cache hit')):
                self.assertIn('note.md', {row['name'] for row in f.provider.indexed_list()})

    def test_directory_index_is_zip_bound_and_rechecks_names_after_mutation(self):
        from io import BytesIO
        import pyzipper
        from features.rclone.localcrypt.directory_index import DirectoryIndex
        from services.documents.credential_state import DesktopCredentialCipher

        with TemporaryDirectory() as directory, crypt_fixture(
                directory, self.binary, pull=False, state_password='index-test-password') as f:
            cache = f.root / 'directory-index'
            cipher = DesktopCredentialCipher(f.provider)
            index = f.provider._directory_index = DirectoryIndex(f.provider, cache, cipher)
            self.assertIn('note.md', {row['name'] for row in f.provider.indexed_list()})
            # One encrypted listings database per connection; no per-folder files.
            self.assertEqual(list(cache.rglob('*.zip')), [])
            database, = cache.glob('copies/*.sqlite3')
            self.assertNotIn(b'note.md', database.read_bytes())
            import sqlite3
            connection = sqlite3.connect(database)
            try:
                sealed, = connection.execute('SELECT sealed FROM batches').fetchone()
            finally:
                connection.close()
            with pyzipper.AESZipFile(BytesIO(sealed)) as archive:
                archive.setpassword(b'incorrect')
                with self.assertRaises(RuntimeError):
                    archive.read('state.json')
            index.close()
            index = f.provider._directory_index = DirectoryIndex(f.provider, cache, cipher)
            with patch.object(f.provider, 'list', side_effect=AssertionError('Expected a sealed cache hit')):
                self.assertIn('note.md', {row['name'] for row in f.provider.indexed_list()})
            f.provider.create_file('Added.txt', BytesIO(b'example'))
            index.close()
            index = f.provider._directory_index = DirectoryIndex(f.provider, cache, cipher)
            with patch.object(index, '_fingerprint', side_effect=AssertionError('Expected cache hints')):
                hints = index.cached_listing('', cancelled=lambda: False, locate=lambda path: f.provider.root)
                self.assertIn('note.md', {row['name'] for row in hints})
                self.assertNotIn('Added.txt', {row['name'] for row in hints})
            self.assertIn('Added.txt', {row['name'] for row in f.provider.indexed_list()})
            session.forget(f.context)
            self.assertFalse(index.rows)
            with self.assertRaises(ValueError):
                f.provider.indexed_list()

    def test_recursive_search_uses_one_listing_and_opens_nested_results(self):
        from commonUtils.search.providers import search_resources
        from io import BytesIO
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            f.provider.mkdir('nested')
            f.provider.mkdir('nested/deep')
            f.provider.create_file('nested/deep/Needle.txt', BytesIO(b'found'))
            with patch.object(f.provider, 'command', wraps=f.provider.command) as command:
                result = search_resources(f.provider, '', 'NEEDLE')
            self.assertTrue(result.complete)
            self.assertEqual([row['path'] for row in result.rows], ['nested/deep/Needle.txt'])
            self.assertEqual(command.call_count, 1)
            self.assertIn('--recursive', command.call_args.args)
            with f.provider.open(result.rows[0]['path']) as stream:
                self.assertEqual(stream.read(), b'found')
            scoped = search_resources(f.provider, 'nested', 'needle')
            self.assertEqual(scoped.rows[0]['name'], 'deep/Needle.txt')
            self.assertTrue(scoped.complete)

    def test_open_stream_cached_bytes_reject_revocation_and_replacement(self):
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            f.provider.list()
            with f.provider.open('note.md') as stream:
                self.assertEqual(stream.read(), f.original)
                stream.seek(0)
                session.forget(f.context)
                self.assertTrue(f.provider.closed)
                self.assertFalse(f.provider._cache._blocks)
                with self.assertRaisesRegex(ValueError, 'locked'):
                    stream.read(1)
                session.remember(f.context, {'Secret': {'type': 'crypt'}}, package_path=f.package)
                with self.assertRaisesRegex(ValueError, 'locked'):
                    stream.seek(0)

    def test_archive_reads_reuse_revision_checked_memory_and_nested_listing(self):
        from io import BytesIO
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            f.provider.list()
            with patch.object(transport, 'run_bytes', wraps=transport.run_bytes) as commands:
                for name in ('plain.cbz', 'encrypted.cbz'):
                    document = ComicDocument(f.item.data / name, source=f.provider)
                    self.assertEqual(ComicPages(document.path, document).read_page(0)[0], f.image)
                self.assertEqual(commands.call_count, 3)
                commands.reset_mock()
                document = ComicDocument(f.item.data / 'plain.cbz', source=f.provider)
                self.assertEqual(ComicPages(document.path, document).read_page(0)[0], f.image)
                self.assertEqual(commands.call_count, 0)
            with f.provider.open('note.md') as stream:
                self.assertEqual(stream.read(), f.original)
            changed = b'# Changed revision\n'
            f.provider.write_bytes('note.md', changed, expected=f.original)
            with f.provider.open('note.md') as stream:
                self.assertEqual(stream.read(), changed)
            f.provider.mkdir('nested')
            f.provider.create_file('nested/child.md', BytesIO(changed))
            f.provider.list()
            rows = f.provider.list('nested')
            self.assertEqual(rows[0]['path'], 'nested/child.md')
            self.assertEqual(f.provider.read_bytes('nested/child.md'), changed)
            session.forget(f.context)
            with self.assertRaisesRegex(ValueError, 'locked'):
                with f.provider.open('note.md'):
                    pass
            f.provider.close()
            self.assertFalse(f.provider._cache._blocks)
            self.assertFalse(f.provider._cache._sizes)

    def test_stale_failed_and_linked_saves_preserve_ciphertext_and_session_expiry_requires_zip(self):
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            target = f.provider.encrypted_path('note.md')
            prior = target.read_bytes()
            with self.assertRaisesRegex(ValueError, 'changed'):
                f.provider.write_bytes('note.md', b'# stale', expected=b'wrong original')
            self.assertEqual(target.read_bytes(), prior)
            with patch.object(f.provider, 'command', side_effect=OSError('Synthetic failure')):
                with self.assertRaises(OSError):
                    f.provider.write_bytes('note.md', b'# failed', expected=f.original)
            self.assertEqual(target.read_bytes(), prior)
            self.assertEqual(copy_mapping.push_target(f.item.data, f.context), 'Cloud:' + str(f.cloud))
            with self.assertRaises(ValueError):
                copy_mapping.push_target(f.item.data, f.root / 'Different.session')
            session.forget(f.context)
            with self.assertRaises(ValueError):
                f.provider.read_bytes('note.md')
            from commonUtils.archives.zip_access import ArchivePasswordError
            with self.assertRaises(ArchivePasswordError):
                copy_mapping.unlock(f.item, 'wrong package password')
            self.assertIsNone(session.credentials(f.context))
            self.assertEqual(copy_mapping.unlock(f.item, 'synthetic-package-password')['Secret']['type'], 'crypt')

    def test_linked_root_is_supported_but_inner_links_name_the_offending_path(self):
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            actual = f.root / 'relocated-ciphertext'
            f.item.data.rename(actual)
            f.item.data.symlink_to(actual, target_is_directory=True)
            copy_mapping.validate_ciphertext_tree(f.item)
            self.assertEqual(copy_mapping.for_path(f.item.data), f.item)
            provider = local_crypt.CryptResources(f.item, binary=self.binary)
            try:
                self.assertEqual(provider.read_bytes('note.md'), f.original)
                self.assertEqual(copy_mapping.push_target(f.item.data, f.context), 'Cloud:' + str(f.cloud))
                self.assertTrue(actions.push_to_cloud(local_crypt.LocalCryptFolder(f.item), f.context))
                self.assertTrue(actions.pull_encrypted_copy('Secret', f.context))
                self.assertTrue(f.item.data.is_symlink())
                linked = f.item.data / 'bad-link'
                linked.symlink_to(f.root / 'plain', target_is_directory=True)
                with self.assertRaises(ValueError) as error:
                    copy_mapping.validate_ciphertext_tree(f.item)
                self.assertIn(str(linked), str(error.exception))
                with self.assertRaises(ValueError):
                    provider.list()
                with self.assertRaises(ValueError):
                    copy_mapping.push_target(f.item.data, f.context)
                linked.unlink()
                linked = f.item.data / 'bad-hard-link'
                os.link(provider.encrypted_path('note.md'), linked)
                with self.assertRaises(ValueError) as error:
                    copy_mapping.validate_ciphertext_tree(f.item)
                self.assertIn('independent regular files:', str(error.exception))
                linked.unlink()
                f.item.record.unlink()
                with self.assertRaisesRegex(ValueError, 'no valid credential mapping'):
                    copy_mapping.push_target(f.item.data, f.context)
            finally:
                provider.close()

    def test_cancel_before_publication_preserves_original_and_cleans_staging(self):
        from threading import Event
        from commonUtils.runtime.operations import OperationCancelled
        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            before = {str(p): p.read_bytes() for p in f.item.data.rglob('*') if p.is_file()}
            cancelled = Event()
            with f.provider.operation(cancelled.is_set):
                with self.assertRaises(OperationCancelled):
                    f.provider.replace_stream('note.md', lambda stream: stream.write(b'# cancelled'),
                        expected_revision=f.provider.version('note.md'), verify=lambda path: cancelled.set())
            self.assertEqual(before, {str(p): p.read_bytes() for p in f.item.data.rglob('*') if p.is_file()})
            with self.assertRaises(OperationCancelled):
                with f.provider.operation(lambda: True):
                    f.provider.read_bytes('note.md')
            self.assertEqual(f.provider.read_bytes('note.md'), f.original)

    def test_notes_library_playlists_are_saved_encrypted_inside_the_connection(self):
        from features.notes_library.core.library import NotesLibrary
        from features.notes_library.playlists.store import PlaylistStore

        with TemporaryDirectory() as directory, crypt_fixture(directory, self.binary, pull=False) as f:
            library = NotesLibrary(f.provider)
            self.addCleanup(library.close)
            store = PlaylistStore(f.root / 'settings')
            catalog = store.for_library(library)
            self.assertFalse(catalog.session_only)
            record = catalog.add(catalog.create('Confidential reading').id, 'note.md')
            names = {row['name'] for row in f.provider.list('.noteslibrary/playlists')}
            self.assertEqual(names, {record.id + '.json'})
            stored = b''.join(p.read_bytes() for p in f.item.data.rglob('*') if p.is_file())
            self.assertNotIn(b'Confidential reading', stored)
            self.assertNotIn(record.id.encode(), stored, 'File names are encrypted too')
            self.assertFalse((f.root / 'settings').exists(), 'Nothing is kept in app storage')
            reopened = store.for_library(NotesLibrary(f.provider))
            self.assertEqual([(row.name, row.entries) for row in reopened.list()],
                             [('Confidential reading', record.entries)])
