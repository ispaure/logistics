"""Playlists live in their library's .noteslibrary folder and restore their checkpoints."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from time import time_ns
from unittest.mock import Mock, patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.provider import ResourceCapabilities
from commonUtils.testing.stages import TestStage

from features.notes_library.core.library import NotesLibrary
from features.notes_library.core.discovery import marked_library_root
from features.notes_library.playlists.queue import PlaylistQueue
from features.notes_library.playlists.store import PlaylistStore

TEST_STAGE = TestStage.REGRESSION


class PlaylistTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.notes = self.base / 'notes'
        self.notes.mkdir()
        self.store = PlaylistStore(self.base / 'settings')
        self.library = self.open(self.notes)
        self.catalog = self.store.for_library(self.library)

    def open(self, folder, provider=None):
        library = NotesLibrary(provider or LocalFiles(folder))
        self.addCleanup(library.close)
        return library

    def saved(self, folder=None):
        return sorted((folder or self.notes).glob('.noteslibrary/playlists/*.json'))

    def test_folder_note_action_resolves_only_its_same_named_markdown(self):
        (self.notes / 'Topic').mkdir()
        (self.notes / 'Topic/Topic.md').write_text('# Topic')
        (self.notes / 'Topic/Other.md').write_text('# Other')
        (self.notes / 'Empty.md').mkdir()
        (self.notes / 'Plain').mkdir()
        (self.notes / 'Plain/Other.md').write_text('# Other')
        with patch.object(self.library.provider, 'list', side_effect=AssertionError('Listed descendants')):
            self.assertEqual(self.library.playlist_note('Topic'), 'Topic/Topic.md')
            self.assertEqual(self.library.playlist_note('Topic/Other.md'), 'Topic/Other.md')
            self.assertIsNone(self.library.playlist_note('Empty.md'))
            self.assertIsNone(self.library.playlist_note('Plain'))
        record = self.catalog.create('Folder landing')
        record = self.catalog.add(record.id, self.library.playlist_note('Topic'))
        self.assertEqual([entry.path for entry in record.entries], ['Topic/Topic.md'])

    def test_restore_two_positions_and_fence_deleted_playlist(self):
        first = self.catalog.create('First')
        second = self.catalog.create('Second')
        a, b = self.catalog.add(first.id, 'a.md').entries[0], self.catalog.add(second.id, 'b.md').entries[0]
        other = self.catalog.add(first.id, 'b.md').entries[1]
        self.catalog.checkpoint(first.id, a, 35, 'a' * 64, time_ns())
        self.catalog.checkpoint(second.id, b, 24, 'b' * 64, time_ns())
        self.catalog.move(first.id, a.id, 1)

        reopened = PlaylistStore(self.store.root).for_library(self.open(self.notes))
        self.assertEqual([(r.name, r.active_id, r.position) for r in reopened.list()],
                         [('First', a.id, 35), ('Second', b.id, 24)])
        self.assertEqual(reopened.get(first.id).entries, (other, a))
        self.catalog.remove(first.id, a.id)
        self.assertEqual(reopened.get(first.id).active_id, other.id)
        self.assertEqual(reopened.get(first.id).position, 0)
        record = reopened.get(second.id)
        reopened.delete(second.id)
        self.assertFalse(self.catalog.still_saved(record))
        self.catalog.checkpoint(second.id, b, 45, 'b' * 64, time_ns())
        self.assertIsNone(reopened.get(second.id), 'A checkpoint never recreates a deleted playlist')

    def test_saved_as_one_file_each_in_the_library_settings_folder(self):
        (self.notes / '.noteslibrary').write_bytes(b'')  # The marker file of earlier libraries.
        (self.notes / 'Folder').mkdir()
        record = self.catalog.add(self.catalog.create('Morning').id, 'Folder/a.md')
        self.assertTrue((self.notes / '.noteslibrary').is_dir(), 'The empty marker became the settings folder')
        path, = self.saved()
        self.assertEqual(path.name, record.id + '.json')
        saved = json.loads(path.read_text())
        self.assertEqual((saved['name'], saved['entries'][0]['path']), ('Morning', 'Folder/a.md'))
        # Still recognised as a library, and its settings folder is not a note.
        rows = [self.library.provider.entry('.noteslibrary')]
        self.assertEqual(marked_library_root(self.library.provider, '', rows), '')
        self.assertNotIn('.noteslibrary', [row['name'] for row in self.library.folders('')])

    def test_a_library_inside_a_folder_saves_paths_from_its_own_root(self):
        (self.base / 'outer').mkdir()
        shutil.move(self.notes, self.base / 'outer' / 'notes')
        provider = LocalFiles(self.base / 'outer')
        library = NotesLibrary(provider, root='notes')
        self.addCleanup(library.close)
        catalog = self.store.for_library(library)
        record = catalog.add(catalog.create('Nested').id, 'notes/a.md')
        self.assertEqual(record.entries[0].path, 'notes/a.md')
        path, = self.saved(self.base / 'outer' / 'notes')
        self.assertEqual(json.loads(path.read_text())['entries'][0]['path'], 'a.md')

    def test_playlists_follow_the_library_when_it_moves(self):
        record = self.catalog.add(self.catalog.create('Travel').id, 'a.md')
        moved = self.base / 'elsewhere'
        shutil.move(self.notes, moved)
        catalog = self.store.for_library(self.open(moved))
        self.assertEqual([(row.name, [entry.path for entry in row.entries]) for row in catalog.list()],
                         [('Travel', ['a.md'])])
        self.assertEqual(catalog.get(record.id).entries, record.entries)

    def test_a_library_with_an_app_settings_folder_gains_its_own_and_leaves_that_folder_untouched(self):
        app_settings = self.notes / '.obsidian'
        app_settings.mkdir()
        (app_settings / 'app.json').write_text('{"theme": "dark"}')
        before = sorted((path.relative_to(app_settings).as_posix(), path.read_bytes())
                        for path in app_settings.rglob('*') if path.is_file())
        self.catalog.create('Vault list')
        self.assertEqual(len(self.saved()), 1)
        after = sorted((path.relative_to(app_settings).as_posix(), path.read_bytes())
                       for path in app_settings.rglob('*') if path.is_file())
        self.assertEqual(after, before)

    def test_a_marker_file_with_content_is_kept_and_nothing_is_saved(self):
        (self.notes / '.noteslibrary').write_text('keep me')
        with self.assertRaises(ValueError):
            self.catalog.create('Blocked')
        self.assertEqual((self.notes / '.noteslibrary').read_text(), 'keep me')

    def test_a_provider_without_sizes_never_loses_a_marker_with_content(self):
        provider = LocalFiles(self.notes)
        entry = provider.entry
        provider.entry = lambda path: {key: value for key, value in entry(path).items() if key != 'size'}
        catalog = self.store.for_library(self.open(self.notes, provider))
        (self.notes / '.noteslibrary').write_text('keep me')
        with self.assertRaises(ValueError):
            catalog.create('Blocked')
        self.assertEqual((self.notes / '.noteslibrary').read_text(), 'keep me')
        (self.notes / '.noteslibrary').write_bytes(b'')
        catalog.create('Saved')
        self.assertEqual(len(self.saved()), 1)

    def test_a_playlist_changed_elsewhere_is_not_deleted(self):
        record = self.catalog.create('Shared')
        path = self.saved()[0]
        self.catalog.list()
        # Another device edits it after this one read it.
        stale = self.catalog._read(record.id)[1]
        path.write_text(path.read_text().replace('Shared', 'Renamed'))
        os.utime(path, ns=(10**18, 10**18))
        with patch.object(self.catalog, '_read', return_value=(record, stale)):
            with self.assertRaises(ValueError):
                self.catalog.delete(record.id)
        self.assertTrue(path.exists())

    def test_a_read_only_library_keeps_playlists_for_this_session(self):
        provider = LocalFiles(self.notes)
        provider.capabilities = ResourceCapabilities()
        revoked = Mock(return_value=False)
        with patch('features.notes_library.playlists.store._credential_revocation', return_value=revoked):
            catalog = self.store.for_library(self.open(self.notes, provider))
            self.assertTrue(catalog.session_only)
            record = catalog.add(catalog.create('This session').id, 'a.md')
            self.assertTrue(record.session_only)
            self.assertEqual([row.id for row in catalog.list()], [record.id])
            self.assertFalse((self.notes / '.noteslibrary').exists())
            revoked.return_value = True
            with self.assertRaises(PermissionError):
                catalog.list()
            revoked.return_value = False
            self.assertEqual(catalog.list(), (), 'Session playlists end with their access')

    def test_damaged_files_are_skipped_and_kept(self):
        good = self.catalog.create('Good')
        broken = self.notes / '.noteslibrary' / 'playlists' / ('f' * 32 + '.json')
        broken.write_text('{not json')
        self.assertEqual([row.id for row in self.catalog.list()], [good.id])
        self.assertTrue(broken.exists())
        tampered = self.saved()[-1] if self.saved()[-1] != broken else self.saved()[0]
        data = json.loads(tampered.read_text())
        data['entries'] = [dict(id='a' * 32, path='../outside.md')]
        tampered.write_text(json.dumps(data))
        self.assertEqual(self.catalog.list(), (), 'Paths outside the library are refused')

    def test_launch_migration_removes_app_storage_playlists(self):
        from services.location_cache.manager import retire_app_playlists
        legacy = self.base / 'settings' / 'NotesPlaylists'
        legacy.mkdir(parents=True)
        (legacy / 'local.json').write_text('{}')
        self.assertTrue(retire_app_playlists(self.base / 'settings'))
        self.assertFalse(legacy.exists())
        self.assertFalse(retire_app_playlists(self.base / 'settings'))

    def test_sequence_carries_both_directions_and_skips_empty_markdown(self):
        record = self.catalog.create('Walk')
        fixtures = {'a.md': ' '.join('a' + str(i) for i in range(65)),
                    'empty.md': '![Private alt](unavailable.jpg)',
                    'b.md': ' '.join('b' + str(i) for i in range(5)),
                    'c.md': ' '.join('c' + str(i) for i in range(50))}
        for path, source in fixtures.items():
            (self.notes / path).write_text(source)
            record = self.catalog.add(record.id, path)
        queue = PlaylistQueue(self.catalog)
        queue.select(record)
        passages = {entry: queue.load(entry, lambda: False) for entry in record.entries}

        def jump(entry, target):
            scan = queue.scan(entry, target)
            current = next(scan)
            while True:
                try:
                    current = scan.send(passages[current])
                except StopIteration as done:
                    return done.value

        a, empty, b, c = record.entries
        self.assertEqual(passages[empty].words, ())
        self.assertEqual(jump(a, 100), (passages[c], passages[c].words[30]))
        self.assertEqual(jump(c, -40), (passages[a], passages[a].words[30]))
        self.assertEqual(jump(a, -100), (passages[a], passages[a].words[0]))
        self.assertEqual(jump(c, 100), (passages[c], passages[c].words[-1]))
