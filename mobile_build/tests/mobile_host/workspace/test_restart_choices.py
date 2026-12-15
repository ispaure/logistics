"""Settings → App: what reopens at launch, for every kind of editable document."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from mobile.app.application import LogisticsMobile
from mobile.documents.workspace import Workspace


def widgets(root):
    yield root
    for child in root.children:
        yield from widgets(child)
    if getattr(root, 'content', None) is not None:
        yield from widgets(root.content)


def note_row(library, name):
    return dict(source=dict(type='local', path=str(library / name)),
                opener=dict(kind='notes', root=str(library)), title=name,
                kind='markdown' if name.endswith('.md') else 'text')


class WorkspaceNoteTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_the_open_note_is_saved_while_its_library_is_active(self):
        workspace = Workspace(self.root)
        text = workspace.open('managed-text', uuid4().hex, 'markdown')
        library = workspace.open('notes-library', uuid4().hex, 'markdown', 'Notes', transient=True)
        for name in ('Plan.md', 'Board.canvas', 'Board.bettercanvas', 'Tasks.base'):
            with self.subTest(name=name):
                workspace.note_reference = note_row(self.root / 'Library', name)
                workspace.active = library.id
                workspace.save()
                saved = json.loads(workspace.path.read_text())
                self.assertIsNone(saved['active'], 'the note reopens, not the last ordinary document')
                self.assertEqual(saved['note'], workspace.note_reference)
                restored = Workspace(self.root)
                self.assertEqual(restored.note_reference, workspace.note_reference)
                self.assertEqual(set(restored.sessions), {text.id})
        workspace.active = text.id
        workspace.save()
        saved = json.loads(workspace.path.read_text())
        self.assertEqual(saved['active'], text.id)
        self.assertNotIn('note', saved)

    def test_an_unexpected_note_reference_is_forgotten_and_documents_still_restore(self):
        workspace = Workspace(self.root)
        text = workspace.open('managed-text', uuid4().hex, 'text')
        workspace.save()
        saved = json.loads(workspace.path.read_text())
        saved['note'] = dict(note_row(self.root, 'Plan.md'), source=dict(type='crypt', path='x'))
        workspace.path.write_text(json.dumps(saved))
        restored = Workspace(self.root)
        self.assertEqual(restored.error, '')
        self.assertIsNone(restored.note_reference)
        self.assertEqual(set(restored.sessions), {text.id})


class RestartChoiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        LogisticsMobile.storage_root = Path(self.directory.name)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')

    def tearDown(self):
        self.app.main_window.close()
        close_loop(self.app.loop)
        LogisticsMobile.storage_root = None
        self.directory.cleanup()

    def restart(self):
        restored = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(restored.main_window.close)
        return restored

    def test_app_page_names_each_choice_and_offers_no_new_window(self):
        from mobile.settings.app import RESTART_CHOICES
        app = self.app
        app.show_settings()
        page = app.settings_navigation.sections['App']
        texts = [getattr(widget, 'text', '') for widget in widgets(page)]
        self.assertNotIn('New window', texts)
        labels = [item.value for item in page.restart_choice.items]
        self.assertEqual(labels, [label for label, _ in RESTART_CHOICES.values()])
        self.assertEqual(len(set(labels)), 3)
        descriptions = [description for _, description in RESTART_CHOICES.values()]
        self.assertEqual(len(set(descriptions)), 3)
        self.assertEqual(page.restart_note.text.replace('\n', ' '), RESTART_CHOICES['resume'][1])
        page.restart_choice.value = RESTART_CHOICES['home'][0]
        self.assertEqual(app.preferences.values['document_restart'], 'home')
        self.assertEqual(page.restart_note.text.replace('\n', ' '), RESTART_CHOICES['home'][1])

    def test_resume_reopens_the_last_note_through_the_recent_path(self):
        app = self.app
        library = Path(self.directory.name) / 'Library'
        for name in ('Plan.md', 'Board.bettercanvas'):
            with self.subTest(name=name):
                row = note_row(library, name)
                session = app.workspace.open('notes-library', uuid4().hex, 'markdown', 'Library', transient=True)
                app.workspace.note_reference = row
                app.workspace.save()
                with patch('mobile.hubs.favourites.reopen', new_callable=AsyncMock) as reopen:
                    restored = self.restart()
                    restored.loop.run_until_complete(restored.startup_document_task)
                reopen.assert_awaited_once_with(restored, row, error_title='Reopen last document')
                self.assertIsNone(restored.workspace.note_reference)
                app.workspace.close(session.id, guard=lambda value: True)

    def test_opening_a_local_note_records_it_for_launch(self):
        from types import SimpleNamespace
        from commonUtils.runtime.resources.local import LocalFiles
        from mobile.app.composition.notes import remember_note
        app = self.app
        library = Path(self.directory.name) / 'Library'
        library.mkdir()
        (library / 'Board.bettercanvas').write_bytes(b'PK')
        owner = SimpleNamespace(valid=lambda: True, path='Board.bettercanvas', provider=LocalFiles(library),
                                root='', recent_notes=[])
        remember_note(app, owner)
        reference = app.workspace.note_reference
        self.assertEqual(reference['source'], dict(type='local', path=str(library / 'Board.bettercanvas')))
        self.assertEqual(reference['opener'], dict(kind='notes', root=str(library)))
        self.assertEqual(reference['title'], 'Board.bettercanvas')

    def test_other_choices_forget_the_note(self):
        app = self.app
        library = Path(self.directory.name) / 'Library'
        for mode in ('home', 'keep_open'):
            with self.subTest(mode=mode):
                app.preferences.save(document_restart=mode)
                session = app.workspace.open('notes-library', uuid4().hex, 'markdown', 'Library', transient=True)
                app.workspace.note_reference = note_row(library, 'Plan.md')
                app.workspace.save()
                with patch('mobile.hubs.favourites.reopen', new_callable=AsyncMock) as reopen:
                    restored = self.restart()
                reopen.assert_not_called()
                self.assertIsNone(restored.workspace.note_reference)
                self.assertEqual(restored.native_host.state.destination, 'home')
                app.workspace.close(session.id, guard=lambda value: True)

    def test_resume_dispatches_each_restorable_document_kind_to_its_opener(self):
        app = self.app
        cases = (('library', 'epub', 'resume_library_session'), ('library', 'comic', 'resume_library_session'),
                 ('library', 'pdf', 'resume_library_session'))
        for provider, kind, opener in cases:
            with self.subTest(kind=kind):
                for session in list(app.workspace.sessions.values()):
                    app.workspace.close(session.id, guard=lambda value: True)
                app.workspace.open(provider, uuid4().hex, kind)
                app.workspace.save()
                with patch.object(LogisticsMobile, opener, new_callable=AsyncMock) as reopen:
                    restored = self.restart()
                    restored.loop.run_until_complete(restored.startup_document_task)
                reopen.assert_awaited_once()
        for session in list(app.workspace.sessions.values()):
            app.workspace.close(session.id, guard=lambda value: True)
        app.workspace.open('notebook', uuid4().hex, 'notebook')
        app.workspace.save()
        with patch('features.notebooks.documents.mobile.workspace.open_notebook', new_callable=AsyncMock) as reopen:
            restored = self.restart()
            restored.loop.run_until_complete(restored.startup_document_task)
        reopen.assert_awaited_once()
        for kind in ('text', 'markdown'):
            with self.subTest(kind=kind):
                for session in list(app.workspace.sessions.values()):
                    app.workspace.close(session.id, guard=lambda value: True)
                document = app.store.create('Draft.md' if kind == 'markdown' else 'Draft.txt')
                app.workspace.open('managed-text', document.id, kind)
                app.workspace.save()
                restored = self.restart()
                self.assertEqual(restored.current.id, document.id)


if __name__ == '__main__':
    unittest.main()
