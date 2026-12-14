"""Recovery identity, malformed-command rollback and canvas lifetime contracts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import quote

from features.notebooks.ink.bridge import Bridge, RetiredCanvas
from features.notebooks.ink.commands import Editor
from features.notebooks.documents.notebook import Notebook
from features.notebooks.ink.protocol import document_state, stroke_script, ink_patch_script, update_script
from features.notebooks.documents.recovery import Repository
from features.notebooks.documents.storage import NotebookDocument


class NotebookProtocolTests(unittest.TestCase):
    def test_malformed_actions_leave_ink_history_and_checkpoint_unchanged(self):
        with TemporaryDirectory() as directory:
            repo = Repository(directory)
            book = Notebook.new()
            key = repo.create(book)
            editor = Editor(book, lambda value: repo.save(key, value))
            manifest = Path(directory, key, 'state.json')
            previous = manifest.read_bytes()
            for action in ({'op': 'page', 'index': True}, {'op': 'rename', 'name': []},
                           {'op': 'layer-visible', 'layer': 'a', 'visible': 'false'},
                           {'op': 'erase', 'ids': [1]}, {'op': 'unknown'},
                           {'op': 'transform', 'ids': [], 'dx': float('nan'), 'dy': 0}):
                with self.subTest(action=action), self.assertRaises(ValueError):
                    editor.apply(action)
                self.assertEqual(manifest.read_bytes(), previous)
                self.assertEqual(editor.undo, [])
                self.assertEqual(book.page(0).strokes, [])

    def test_independent_recovery_identities_keep_independent_revisions(self):
        with TemporaryDirectory() as directory:
            repo = Repository(directory)
            book = Notebook.new()
            first = repo.create(book)
            stale = repo.open(first)
            second = repo.create(book)
            editor = Editor(book, lambda value: repo.save(first, value))
            editor.apply({'op': 'rename', 'name': 'Edited'})
            repo.save(second, book)
            self.assertEqual(repo.open(first).name, 'Edited')
            self.assertEqual(repo.open(second).name, 'Edited')
            with self.assertRaisesRegex(ValueError, 'another window'):
                repo.save(first, stale)
            self.assertNotIn('_recovery_revision', vars(book))

    def test_source_reload_adopts_observed_revision_without_bypassing_conflicts(self):
        with TemporaryDirectory() as directory:
            repo = Repository(directory)
            key = repo.create(Notebook.new())
            observed = repo.open(key)
            replacement = Notebook.new('Reloaded source')
            repo.adopt(key, replacement, observed)
            repo.save(key, replacement)
            another = Notebook.new('Stale reload')
            repo.adopt(key, another, observed)
            with self.assertRaisesRegex(ValueError, 'another window'):
                repo.save(key, another)

    def test_invalid_action_can_be_acknowledged_before_the_next_command(self):
        bridge = Bridge()
        editor = Editor(Notebook.new())
        def command(sequence, action):
            return bridge.command(bridge.url + '?command=' + quote(json.dumps(
                {'sequence': sequence, 'action': action})))
        action = command(1, {'op': 'page', 'index': 'bad'})
        with self.assertRaises(ValueError) as error:
            editor.apply(action)
        self.assertIn(str(error.exception), update_script(editor.state(), str(error.exception)))
        editor.apply(command(2, {'op': 'rename', 'name': 'Still editable'}))
        self.assertEqual(editor.notebook.name, 'Still editable')
        bridge.retire()
        self.assertIsNone(command(3, {'op': 'delete-page'}))

    def test_ink_undo_redo_reuses_recovery_archive(self):
        with TemporaryDirectory() as directory:
            repo = Repository(directory)
            book = Notebook.new()
            for _ in range(20):
                book.add_page()
            key = repo.create(book)
            editor = Editor(book, lambda value: repo.save(key, value))
            editor.apply({'op': 'stroke', 'points': [[20, 30, .5]]})
            with patch.object(book, 'to_bytes', side_effect=AssertionError('Archive rewrite')):
                editor.apply({'op': 'undo'})
                self.assertEqual(repo.open(key).page(0).strokes, [])
                editor.apply({'op': 'redo'})
                self.assertEqual(len(repo.open(key).page(0).strokes), 1)

    def test_stroke_response_and_full_response_share_unsaved_draft_status(self):
        document = NotebookDocument(Notebook.new())
        editor = Editor(document.book, document.checkpoint)
        self.assertEqual(document_state(editor, document)['save_status'], 'Not saved yet')
        editor.apply({'op': 'stroke', 'points': [[20, 30, .5]]})
        self.assertEqual(document_state(editor, document)['save_status'], 'Unsaved changes')
        self.assertIn('Unsaved changes', stroke_script(editor, document))
        self.assertNotIn('strokes', stroke_script(editor, document))

    def test_erase_patch_retains_order_and_omits_unchanged_points(self):
        editor = Editor(Notebook.new())
        for y in (30, 90):
            editor.apply({'op': 'stroke', 'points': [[20, y, .5], [200, y, .5]]})
        previous = list(editor.notebook.page(0).strokes)
        editor.apply({'op': 'erase', 'points': [[100, 20, .5], [100, 40, .5]], 'radius': 8})
        script = ink_patch_script(editor, None, previous)
        patch = json.loads(script[len('window.notebookInkUpdate('):-1])
        self.assertNotIn(previous[1].id, [s['id'] for s in patch['strokes']])
        restored = {s.id: s.payload() for s in previous}
        restored.update({s['id']: s for s in patch['strokes']})
        self.assertEqual([restored[key] for key in patch['order']], editor.state()['strokes'])
        previous = list(editor.notebook.page(0).strokes)
        editor.apply({'op': 'erase', 'points': [[500, 500, .5]], 'radius': 8})
        script = ink_patch_script(editor, None, previous)
        self.assertEqual(json.loads(script[len('window.notebookInkUpdate('):-1])['strokes'], [])

    def test_retired_canvas_stops_an_awaited_continuation(self):
        async def run():
            bridge = Bridge()
            async def operation():
                await asyncio.sleep(0)
                bridge.retire()
                return 'completed'
            with self.assertRaises(RetiredCanvas):
                await bridge.wait(operation())
        asyncio.run(run())
