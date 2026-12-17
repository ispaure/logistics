"""Folder inventories avoid document metadata while retaining provider policy."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from commonUtils.runtime.operations import OperationCancelled
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from features.notes_library.files import operations as file_operations
from features.notes_library.core.library import NotesLibrary

TEST_STAGE = TestStage.REGRESSION


class LibraryFolderTests(unittest.TestCase):
    def test_library_picker_can_list_the_provider_root_and_filter_files(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Pictures').mkdir()
            (root / 'Picture.png').touch()
            (root / 'Note.md').touch()
            library = NotesLibrary(LocalFiles(root), '')
            self.addCleanup(library.close)
            picker = file_operations.LibraryFolderProvider(library, files=lambda path: path.endswith('.png'))
            self.assertEqual(picker.relative(''), '')
            self.assertEqual([row['path'] for row in picker.list('')], ['Pictures', 'Picture.png'])

    def test_rename_updates_links_in_kanban_markdown_base_and_boards(self):
        from features.notes_library.better_canvas.package import BoardArchive

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Topic').mkdir()
            (root / 'Topic/Topic.md').write_text('# Landing\n\n[Ref](../Outside.md)')
            (root / 'Topic/picture.png').write_bytes(b'picture')
            (root / 'Outside.md').write_text('# Outside')
            note = root / 'Tasks.md'
            note.write_bytes(b'\xef\xbb\xbf---\r\nkanban-plugin: board\r\n'
                b'related: "[[Topic/Topic#Heading|Page]]" # comment\r\n---\r\n\r\n## To do\r\n'
                b'- [ ] [[Topic/Topic#^block|Task]] [Doc][ref] ![[Topic/picture.png|200]]\r\n'
                b'  `[Example](Topic/Topic.md)`\r\n\r\n[ref]: <Topic/Topic.md#Heading> "Title"\r\n'
                b'\r\n```markdown\r\n[[Topic/Topic]]\r\n```\r\n')
            base = root / 'List.base'
            base.write_text('filters:\n  and:\n    - \'file.inFolder("Topic")\' # filter\n'
                '    - \'file.hasLink("Topic/Topic.md")\'\nformulas:\n  note: link("Topic/Topic.md")\n')
            geometry = dict(x=0, y=0, width=200, height=160)
            board = dict(nodes=[dict(geometry, id='file', type='file', file='Topic/Topic.md', subpath='#Heading'),
                dict(geometry, id='group', type='group', background='Topic/picture.png'),
                dict(geometry, id='text', type='text', text='Open [[Topic/Topic]]')], edges=[])
            canvas = root / 'Sketch.canvas'
            canvas.write_text(json.dumps(board))
            packed = root / 'Sketch.bettercanvas'
            archive = BoardArchive.new().with_board(canvas.read_bytes(), {'notes/example.md': b'[[Topic/Topic]]'})
            packed.write_bytes(archive.to_bytes())

            library = NotesLibrary(LocalFiles(root))
            self.addCleanup(library.close)
            change = library.move_with_change('Topic', 'Renamed Room')
            self.assertEqual(change.reference_errors, ())
            self.assertEqual(set(change.rewritten), {'Tasks.md', 'List.base', 'Sketch.canvas', 'Sketch.bettercanvas'})
            updated = note.read_bytes()
            self.assertIn(b'[[./Renamed Room/Renamed Room#^block|Task]]', updated)
            self.assertIn(b'![[./Renamed Room/picture.png|200]]', updated)
            self.assertIn(b'[ref]: <./Renamed%20Room/Renamed%20Room.md#Heading> "Title"', updated)
            self.assertIn(b'[[./Renamed Room/Renamed Room#Heading|Page]]" # comment\r\n', updated)
            self.assertIn(b'`[Example](Topic/Topic.md)`', updated)
            self.assertIn(b'```markdown\r\n[[Topic/Topic]]\r\n```', updated)
            self.assertTrue(updated.startswith(b'\xef\xbb\xbf---\r\n'))
            self.assertIn('[Ref](../Outside.md)', (root / 'Renamed Room/Renamed Room.md').read_text())
            from ruamel.yaml import YAML
            spec = YAML(typ='safe').load(base.read_text())
            self.assertEqual(spec['filters']['and'], ['file.inFolder("Renamed Room")',
                                                      'file.hasLink("Renamed Room/Renamed Room.md")'])
            self.assertEqual(spec['formulas']['note'], 'link("Renamed Room/Renamed Room.md")')
            for result in (json.loads(canvas.read_text()), json.loads(BoardArchive.from_bytes(packed.read_bytes()).board)):
                self.assertEqual(result['nodes'][0]['file'], 'Renamed Room/Renamed Room.md')
                self.assertEqual(result['nodes'][0]['subpath'], '#Heading')
                self.assertEqual(result['nodes'][1]['background'], 'Renamed Room/picture.png')
                self.assertEqual(result['nodes'][2]['text'], 'Open [[./Renamed Room/Renamed Room]]')
            self.assertEqual(BoardArchive.from_bytes(packed.read_bytes()).members['notes/example.md'],
                             b'[[./Renamed Room/Renamed Room]]')

    def test_move_rebases_outgoing_links_and_preserves_ambiguous_wikilinks(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for folder in ('Source', 'Destination', 'Other'):
                (root / folder).mkdir()
            (root / 'Source/Plan.md').write_text('[Sibling](./Details.md)\n\n[[Twin]]\n\n[[#Self]]')
            (root / 'Source/Details.md').write_text('# Source')
            (root / 'Destination/Details.md').write_text('# Destination')
            (root / 'Destination/Twin.md').touch()
            (root / 'Other/Twin.md').touch()
            outside = root / 'Outside.md'
            outside.write_text('[[Plan]] [Plan](Source/Plan.md) [[Unknown]]')
            library = NotesLibrary(LocalFiles(root))
            self.addCleanup(library.close)

            change = library.move_with_change('Source/Plan.md', 'Destination/Plan.md')

            self.assertEqual(change.reference_errors, ())
            self.assertEqual((root / 'Destination/Plan.md').read_text(),
                             '[Sibling](../Source/Details.md)\n\n[[Twin]]\n\n[[#Self]]')
            self.assertEqual(outside.read_text(), '[[Plan]] [Plan](./Destination/Plan.md) [[Unknown]]')

    def test_reference_repair_preserves_a_file_edited_during_the_move(self):
        from services.documents.storage import DocumentResource

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Target.md').write_text('# Target')
            (root / 'Caller.md').write_text('[[Target]]')
            library = NotesLibrary(LocalFiles(root))
            self.addCleanup(library.close)
            save = DocumentResource.save

            def external_edit(resource, data, **options):
                (root / resource.path).write_text('Edited outside Logistics.')
                return save(resource, data, **options)

            with patch.object(DocumentResource, 'save', external_edit):
                change = library.move_with_change('Target.md', 'New Target.md')

            self.assertEqual(change.rewritten, ())
            self.assertTrue(change.reference_errors)
            self.assertEqual((root / 'New Target.md').read_text(), '# Target')
            self.assertEqual((root / 'Caller.md').read_text(), 'Edited outside Logistics.')

    def test_landing_note_rename_conflicts_preserve_original_paths(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Topic').mkdir()
            (root / 'Topic/Topic.md').write_text('# Landing')
            (root / 'Topic/Archive.md').write_text('# Existing note')
            (root / 'Occupied').mkdir()
            library = NotesLibrary(LocalFiles(root))
            self.addCleanup(library.close)
            for destination in ('Archive', 'Occupied'):
                with self.subTest(destination=destination), self.assertRaises(FileExistsError):
                    library.move('Topic', destination)
                self.assertEqual(library.folder_page('Topic'), 'Topic/Topic.md')
                self.assertEqual((root / 'Topic/Topic.md').read_text(), '# Landing')
                self.assertEqual((root / 'Topic/Archive.md').read_text(), '# Existing note')
                self.assertFalse((root / 'Topic/Occupied.md').exists())

    def test_local_folder_snapshot_uses_names_without_entry_or_body_reads(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Folder').mkdir()
            (root / 'Folder/Folder.md').write_text('# Landing')
            (root / 'Z.md').write_text('# Z')
            (root / 'a.md').write_text('# A')
            (root / '.hidden.md').write_text('Hidden')
            provider = LocalFiles(root)
            library = NotesLibrary(provider)
            with patch.object(provider, 'open', side_effect=AssertionError('No document bodies')):
                with patch.object(provider, 'entry', side_effect=AssertionError('No per-entry metadata')):
                    rows = library.folders('')
                self.assertEqual([row['name'] for row in rows], ['Folder', 'a.md', 'Z.md'])
                self.assertEqual(library.folder_pages(rows), {'Folder': 'Folder/Folder.md'})
                self.assertEqual(rows[1]['size'], len(b'# A'))
                with self.assertRaises(OperationCancelled):
                    library.folders('', cancelled=lambda: True)
            library.close()

    def test_provider_without_names_api_keeps_its_listing(self):
        rows = [dict(name='Note.md', path='Note.md', directory=False, size=8)]
        from commonUtils.runtime.resources.paths import resource_path
        provider = SimpleNamespace(list=Mock(return_value=rows), private=False, relative=resource_path)
        library = NotesLibrary(provider)
        self.assertEqual(library.folders(''), rows)
        provider.list.assert_called_once()
        library.close()

    def test_adapted_local_listing_retains_namespace_and_filtering(self):
        class AdaptedFiles(LocalFiles):
            def list(self, path='', *, cancelled=lambda: False):
                return [dict(name='Visible.md', path='virtual/Visible.md', directory=False, size=4)]
        with TemporaryDirectory() as directory:
            library = NotesLibrary(AdaptedFiles(directory), 'virtual')
            self.assertEqual([row['path'] for row in library.folders('virtual')], ['virtual/Visible.md'])
            library.close()


class LibrarySearchTests(unittest.TestCase):
    def test_filtered_saved_prefix_still_publishes_visible_hits_before_refresh(self):
        from commonUtils.search.indexed import IndexedLocalSearch
        with TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / 'library'
            root.mkdir()
            for number in range(60):
                (root / f'Note-{number:03}.md').write_text('# Note')
            library = NotesLibrary(LocalFiles(root), index_database=base / 'index.sqlite3')
            self.addCleanup(library.close)
            file_operations.search(library, 'Note', include_text=False)
            updates = []
            prepare = IndexedLocalSearch.prepare

            def refresh(searcher, *args, **kwargs):
                self.assertTrue(updates, 'Visible cached hits waited for refresh')
                self.assertEqual(len(updates[-1].rows), 10)
                self.assertTrue(updates[-1].cached)
                return prepare(searcher, *args, **kwargs)

            with patch('commonUtils.search.indexed.monotonic', return_value=0), \
                    patch.object(IndexedLocalSearch, 'prepare', refresh):
                result = file_operations.search(library, 'Note', include_text=False,
                    visible=lambda path, **kwargs: path >= 'Note-050.md', progress=updates.append)
            self.assertEqual([row['path'] for row in result.rows], [row['path'] for row in updates[-1].rows])

    def test_warm_search_publishes_cached_names_without_duplicate_validation(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / 'library'
            root.mkdir()
            for number in range(125):
                (root / f'Note-{number:03}.md').write_text('# Synthetic note')
            provider = LocalFiles(root)
            library = NotesLibrary(provider, index_database=base / 'index.sqlite3')
            self.addCleanup(library.close)
            expected = file_operations.search(library, 'Note', include_text=False).rows
            with patch.object(provider, 'entry', wraps=provider.entry) as entry, \
                    patch('commonUtils.search.indexed.monotonic', return_value=0):
                updates = []
                result = file_operations.search(library, 'Note', include_text=False, progress=updates.append)
                self.assertEqual(result.rows, expected)
                self.assertEqual([len(update.rows) for update in updates], [50, 125])
                self.assertFalse(updates[0].complete)
                self.assertTrue(all(update.cached for update in updates))
                self.assertEqual(entry.call_count, 125)
                entry.reset_mock()
                result = file_operations.search(library, 'Note', include_text=False)
                self.assertEqual(result.rows, expected)
                self.assertEqual(entry.call_count, 125)

    def test_mobile_search_collapses_only_the_matching_folders_own_landing_note(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Topic').mkdir()
            (root / 'Topic/Topic.md').write_text('Unique body')
            (root / 'Topic.md').write_text('Other note')
            library = NotesLibrary(LocalFiles(root))
            self.addCleanup(library.close)
            snapshots = []
            result = file_operations.search(library, 'Topic', include_text=False,
                collapse_folder_notes=True, progress=snapshots.append)
            self.assertEqual({row['path']: row.get('page') for row in result.rows},
                             {'Topic': 'Topic/Topic.md', 'Topic.md': None})
            self.assertTrue(snapshots)
            self.assertTrue(all('Topic/Topic.md' not in {row['path'] for row in snapshot.rows}
                                for snapshot in snapshots))
            body = file_operations.search(library, 'Unique body', include_text=True,
                                        collapse_folder_notes=True)
            self.assertEqual([row['path'] for row in body.rows], ['Topic/Topic.md'])

    def test_rooted_search_ranks_names_before_bodies_and_name_scope_never_reads_text(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for folder in ('Vault/A', 'Vault/B', 'Vault/.hidden'):
                (root / folder).mkdir(parents=True)
            for path, body in (
                ('Outside.md', 'needle'), ('Vault/.hidden/needle.md', 'hidden'),
                ('Vault/A/needle10.md', ''), ('Vault/A/needle2.md', ''),
                ('Vault/B/needle2.md', ''), ('Vault/Body.md', 'needle')):
                (root / path).write_text(body)
            library = NotesLibrary(LocalFiles(root), 'Vault')
            self.addCleanup(library.close)
            result = file_operations.search(library, 'needle', include_text=True)
            self.assertTrue(result.complete, result.errors)
            self.assertEqual([row['path'] for row in file_operations.ranked_search_rows(result.rows)], [
                'Vault/A/needle2.md', 'Vault/B/needle2.md', 'Vault/A/needle10.md', 'Vault/Body.md'])
            with patch.object(library, 'read_text', side_effect=AssertionError('Filename-only search read a body')):
                names = file_operations.search(library, 'needle', include_text=False)
            self.assertEqual({row['path'] for row in names.rows}, {
                'Vault/A/needle2.md', 'Vault/B/needle2.md', 'Vault/A/needle10.md'})

    def test_host_visibility_excludes_folders_before_traversal_and_body_reads(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Vault/Excluded').mkdir(parents=True)
            (root / 'Vault/Excluded/Hidden.md').write_text('needle')
            (root / 'Vault/Visible.md').write_text('needle')
            library = NotesLibrary(LocalFiles(root), 'Vault')
            self.addCleanup(library.close)
            def visible(path, *, directory):
                return path != 'Vault/Excluded'
            with patch.object(library, 'folders', wraps=library.folders) as folders, \
                    patch.object(library, 'read_text', wraps=library.read_text) as read:
                result = file_operations.search(library, 'needle', include_text=True, visible=visible)
            self.assertEqual([row['path'] for row in result.rows], ['Vault/Visible.md'])
            self.assertEqual([call.args[0] for call in folders.call_args_list], ['Vault'])
            self.assertEqual([call.args[0] for call in read.call_args_list], ['Vault/Visible.md'])

    def test_listing_failures_keep_partial_matches_but_cancellation_propagates(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Vault/Broken').mkdir(parents=True)
            (root / 'Vault/needle.md').write_text('')
            library = NotesLibrary(LocalFiles(root), 'Vault')
            self.addCleanup(library.close)
            original = library.folders
            stopped = False
            cancel_on_failure = False
            def listing(folder, *, cancelled):
                nonlocal stopped
                if folder == 'Vault/Broken':
                    stopped = cancel_on_failure
                    raise ValueError('Folder cannot be listed')
                return original(folder, cancelled=cancelled)
            with (patch.object(file_operations, 'directory_index', return_value=None),
                  patch.object(library, 'folders', side_effect=listing)):
                result = file_operations.search(library, 'needle', include_text=False, cancelled=lambda: stopped)
                self.assertEqual([row['path'] for row in result.rows], ['Vault/needle.md'])
                self.assertFalse(result.complete)
                self.assertEqual(result.errors, [('Vault/Broken', 'Folder cannot be listed')])
                cancel_on_failure = True
                with self.assertRaises(OperationCancelled):
                    file_operations.search(library, 'needle', include_text=False, cancelled=lambda: stopped)


if __name__ == '__main__':
    unittest.main()
