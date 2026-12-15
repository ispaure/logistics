"""Notes Library keeps working with Obsidian compatibility off, hidden or removed."""

from importlib import import_module
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from features.notes_library.core import documents, extensions
from features.notes_library.core.discovery import marked_library_root, standalone_root
from features.notes_library.core.library import NotesLibrary
from features.notes_library.core.preparation import prepare_document
from features.notes_library.subfeatures.obsidian_compat.plugins.kanban.board import NEW_KANBAN
from services import sub_features

TEST_STAGE = TestStage.REGRESSION

SUB = 'notes_library.obsidian_compat'
NOTES = Path(import_module('features.notes_library').__file__).parent


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(sub_features.reset_states)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / 'Board.md').write_bytes(NEW_KANBAN)
        (self.root / 'Table.base').write_text('views:\n  - type: table\n    name: Table\n')
        (self.root / '.obsidian').mkdir()
        (self.root / '.obsidian' / 'app.json').write_text('{"attachmentFolderPath": "Files"}')
        self.library = NotesLibrary(LocalFiles(self.root))
        self.addCleanup(self.library.close)

    def switch(self, enabled):
        sub_features.set_enabled(SUB, enabled)

    def kind(self, path):
        result = prepare_document(self.library, path)
        try:
            return result.kind
        finally:
            result.close()

    def test_on_adds_bases_boards_and_vault_settings(self):
        self.switch(True)
        self.assertEqual(documents.document_kind('Table.base'), 'base')
        self.assertEqual(self.kind('Board.md'), 'kanban')
        self.assertEqual(self.kind('Table.base'), 'base')
        self.assertIn('kanban', documents.document_labels())
        self.assertEqual(documents.document_suffix('kanban'), 'md')
        self.assertEqual(documents.new_document_data('kanban'), NEW_KANBAN)
        self.assertIn('.base', documents.standalone_suffixes())
        self.assertEqual(extensions.library_markers(), ('.obsidian',))
        self.assertEqual(extensions.attachment_folder_setting(self.library), 'Files')
        rows = [{'path': '.obsidian', 'directory': True}]
        self.assertEqual(marked_library_root(self.library.provider, self.root, rows), '')

    def test_off_opens_boards_as_notes_and_drops_the_other_types(self):
        self.switch(False)
        self.assertEqual(self.kind('Board.md'), 'markdown', 'a board opens as the Markdown note it is stored in')
        self.assertIsNone(documents.document_kind('Table.base'))
        self.assertEqual(set(documents.document_labels()), set(documents.DOCUMENT_LABELS))
        self.assertEqual(documents.new_document_data('kanban'), b'')
        self.assertEqual(documents.standalone_suffixes(), documents.CANVAS)
        self.assertEqual(extensions.library_markers(), ())
        self.assertEqual(extensions.library_markers(include_off=True), ('.obsidian',),
                         'storage moves still keep such a folder whole')
        self.assertIsNone(extensions.attachment_folder_setting(self.library))
        self.assertEqual(extensions.excluded_patterns(self.library, lambda: False), [])
        (self.root / '.obsidian' / 'types.json').write_text('{"types": {"due": "date"}}')
        types = extensions.property_types(self.library)
        self.assertFalse(types.persistent)
        self.assertIsNone(types.get('due'))
        rows = [{'path': '.obsidian', 'directory': True}]
        self.assertIsNone(marked_library_root(self.library.provider, self.root, rows))
        self.assertEqual(standalone_root(self.library.provider, 'Board.md'), '')
        with self.assertRaises(ValueError):
            self.library.create('Plan', extension='kanban')
        self.switch(True)
        self.assertEqual(self.kind('Board.md'), 'kanban', 'turning it back on needs no restart')

    def test_without_the_folder_nothing_is_added(self):
        with patch.object(sub_features, 'discover', return_value=[]), \
                patch.object(extensions.document_types, '_entries', []), \
                patch.object(extensions.library_settings, '_entries', []), \
                patch.object(extensions.note_views, '_entries', []):
            self.assertEqual(self.kind('Board.md'), 'markdown')
            self.assertEqual(extensions.library_markers(include_off=True), ())
            self.assertIsNone(extensions.note_views.first())
        with TemporaryDirectory() as temporary:
            copy = Path(temporary) / 'notes_library' / 'subfeatures'
            shutil.copytree(NOTES / 'subfeatures', copy, ignore=shutil.ignore_patterns('__pycache__', 'tests'))
            self.assertEqual(sub_features.names(copy.parent), ['obsidian_compat'])
            (copy / 'obsidian_compat').rename(copy / '_obsidian_compat')
            self.assertEqual(sub_features.names(copy.parent), [])

    def test_registry_contributions_follow_the_switch(self):
        from feature_registry.registry import FeatureRegistry

        class Settings:
            def __init__(self, disabled):
                self.disabled = disabled

            def overrides(self):
                return {}

            def safe_values(self, scope):
                import json
                return {('FeatureDefaults', 'disabled_list-str'): json.dumps(self.disabled)}

            def save(self, changes, scope='personal'):
                pass

        def runtime(disabled):
            modules = [import_module('features.notes_library'), import_module('features.notes_library.subfeatures.obsidian_compat')]
            registry = FeatureRegistry(feature_loader=lambda: modules, settings_provider=lambda: Settings(disabled))
            registry.preferences.disabled.update(disabled)
            return registry

        on, off = runtime([]), runtime([SUB])
        self.assertEqual([part.name for part in on.get_feature_states()[0].sub_features], [SUB])
        launchers = lambda registry: {entry.contribution.editor_id for entry in registry.get_document_launchers()}
        folders = lambda registry: {entry.contribution.name for entry in registry.get_folder_features()}
        self.assertEqual(launchers(on), {'canvas', 'bettercanvas', 'base'})
        self.assertEqual(launchers(off), {'canvas', 'bettercanvas'})
        self.assertTrue(off.is_feature_enabled('notes_library'))
        self.assertIn('Notes Library', folders(off))
        self.assertGreater(len(folders(on)), len(folders(off)))

    def test_notes_library_never_imports_this_sub_feature(self):
        for path in NOTES.rglob('*.py'):
            relative = path.relative_to(NOTES)
            if relative.parts[0] in ('subfeatures', 'tests') or '__pycache__' in relative.parts:
                continue
            with self.subTest(path=str(relative)):
                text = path.read_text(encoding='utf-8')
                self.assertNotIn('obsidian', text.lower())
                self.assertNotIn('subfeatures', text)


if __name__ == '__main__':
    unittest.main()
