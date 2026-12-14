"""Editor document lifecycle and independence from optional reading features."""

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

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from threading import Event
from time import monotonic, sleep
import unittest
from commonUtils.tests.qt_test_case import QtTestCase
from unittest.mock import Mock, patch
from commonUtils.ui import pyside as qt
from features.text_editor.desktop.window import EditorWindow
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.selection import ResourceChoice


class TextEditorContributionTests(unittest.TestCase):
    def test_editor_contributes_settings_and_browser_actions_without_a_navigation_tab(self):
        from features.text_editor.declaration import declare
        feature = declare()
        self.assertEqual(feature.pages, [])
        self.assertTrue(feature.settings)
        self.assertTrue(feature.browser.actions)


class TextEditorTests(QtTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def setUp(self):
        self.temp = self.temporary_directory()
        self.root = Path(self.temp.name)
        self.window = EditorWindow(
            history_path=self.root / "recent.json",
            preferences_path=self.root / "preferences.ini",
        )
        self.service = self.window.service
        self.addCleanup(self.cleanup)

    def cleanup(self):
        service = self.service
        for window in tuple(service.windows):
            self.window = window
            self.wait()
            for doc in window.documents:
                doc.editor.document().setModified(False)
            window.close()
            window.deleteLater()
        self.app.processEvents()

    def wait(self):
        self.wait_until(lambda: not self.window.task.busy and not self.window._queue,
                        message='Text Editor file operation did not finish')

    def open(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        self.window.open_path(path)
        self.window = self.window.service.window
        self.wait()
        return path, self.window.current

    def test_browser_rename_cannot_recreate_an_old_file_when_saving_an_open_draft(self):
        from desktop.browser.file_browser import BrowserView
        from services.documents.catalog import DocumentCatalog
        store = DocumentCatalog(self.root / 'rename-catalog')
        with patch('desktop.documents.catalog.catalog', return_value=store), \
                patch('feature_registry.application.registry.get_browser_extensions', return_value=[]):
            for folder in (False, True):
                with self.subTest(folder=folder):
                    root = self.root / ('folder-case' if folder else 'file-case')
                    parent = root / 'Drafts'
                    parent.mkdir(parents=True)
                    path, document = self.open(parent.relative_to(self.root) / 'note.txt', b'Original bytes')
                    document.editor.setPlainText('Unsaved draft')
                    document.editor.document().setModified(True)
                    original = parent if folder else path
                    collision = original.with_name('Taken')
                    destination = collision / 'note.txt' if folder else collision
                    if folder:
                        collision.mkdir()
                    destination.write_bytes(b'Existing destination')

                    view = BrowserView(root_path=root)
                    view.show()
                    browser = view.file_browser
                    self.wait_until(lambda: not browser.busy and browser.model.index(str(original)).isValid())
                    index = browser.model.index(str(original))
                    with patch.object(qt.QMessageBox, 'warning') as warning:
                        self.assertFalse(browser.model.setData(index, collision.name))
                    warning.assert_called_once()
                    self.assertEqual(path.read_bytes(), b'Original bytes')
                    self.assertEqual(destination.read_bytes(), b'Existing destination')
                    self.assertEqual(document.editor.toPlainText(), 'Unsaved draft')
                    self.assertTrue(document.modified)

                    with patch.object(qt.QMessageBox, 'warning') as warning:
                        self.assertTrue(browser.model.setData(index, 'Renamed'), warning.call_args)
                    self.assertFalse(warning.called, warning.call_args)
                    renamed = parent.with_name('Renamed') / 'note.txt' if folder else path.with_name('Renamed')
                    with patch.object(self.window, 'show_error') as report:
                        self.window.save_document(document)
                        self.wait()
                    self.assertTrue(report.called)
                    self.assertFalse(path.exists())
                    if folder:
                        self.assertFalse(parent.exists())
                    self.assertEqual(renamed.read_bytes(), b'Original bytes')
                    self.assertEqual(document.editor.toPlainText(), 'Unsaved draft')
                    self.assertTrue(document.modified)
                    self.wait_until(view.close, message='File Browser did not retire its workers')
                    view.deleteLater()
                    self.app.sendPostedEvents(view, qt.QEvent.Type.DeferredDelete)

    def test_open_save_round_trip_and_duplicate_documents(self):
        for name, data in [
            ("script.py", b"print(1)\r\n"),
            (".env", b"VAR=1\r"),
            ("bom", b"\xef\xbb\xbfcaf\xc3\xa9"),
        ]:
            path, doc = self.open(name, data)
            count = self.window.document_stack.count()
            self.window.open_path(path)
            self.wait()
            self.assertEqual(self.window.document_stack.count(), count)
            self.window.save_document()
            self.wait()
            self.assertEqual(path.read_bytes(), data)
            doc.editor.moveCursor(qt.QTextCursor.MoveOperation.End)
            doc.editor.insertPlainText(" more")
            self.window.save_document()
            self.wait()
            self.assertTrue(path.read_bytes().endswith(b" more"))

    def test_save_as_retargets_after_publication_and_restores_readonly_state(self):
        from features.text_editor.documents.desktop import file_operations
        for readonly in (False, True):
            with self.subTest(readonly=readonly):
                original = b'\xef\xbb\xbforiginal\r\n'
                source, document = self.open(f'source-{readonly}.txt', original)
                document.editor.moveCursor(qt.QTextCursor.MoveOperation.End)
                document.editor.insertPlainText('draft')
                document.editor.setReadOnly(readonly)
                expected = document.contents()
                provider = LocalFiles(self.root)
                target = provider.root / f'copy-{readonly}.txt'
                released, events = [], []
                choice = ResourceChoice(provider, target.name, lambda: released.append(True))
                entered, release = Event(), Event()
                writer = file_operations.write_text_file

                def write(*args, **kwargs):
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError('Save As fixture was not released')
                    return writer(*args, **kwargs)

                self.window.saved.connect(lambda path: events.append(('saved', path)))
                with patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource', return_value=choice), \
                        patch.object(file_operations, 'write_text_file', side_effect=write), \
                        patch.object(self.window, 'show_error') as error:
                    try:
                        self.assertTrue(self.window.save_document(save_as=True,
                            after=lambda: events.append(('after', document.path))))
                        self.assertTrue(entered.wait(2))
                        self.assertEqual(document.path, source.resolve())
                        self.assertTrue(document.editor.isReadOnly())
                        self.assertFalse(target.exists())
                        self.assertEqual(released, [True])
                        self.assertEqual(events, [])
                    finally:
                        release.set()
                        self.wait()
                    error.assert_not_called()
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(target.read_bytes(), expected)
                self.assertEqual(document.path, target)
                self.assertFalse(document.modified)
                self.assertEqual(document.editor.isReadOnly(), readonly)
                self.assertEqual(events, [('saved', target), ('after', target)])

    def test_save_as_cancellation_keeps_source_destination_and_draft(self):
        source, document = self.open('original.txt', b'original')
        document.editor.insertPlainText('draft ')
        target = self.root / 'existing.txt'
        target.write_bytes(b'keep destination')
        for selected in (False, True):
            with self.subTest(destination_selected=selected):
                released = []
                choice = ResourceChoice(LocalFiles(self.root), target.name, lambda: released.append(True))
                with patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource', return_value=choice if selected else None), \
                        patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Cancel), \
                        patch.object(self.window, '_run') as run:
                    self.assertFalse(self.window.save_document(save_as=True))
                run.assert_not_called()
                self.assertEqual(released, [True] if selected else [])
                self.assertEqual(source.read_bytes(), b'original')
                self.assertEqual(target.read_bytes(), b'keep destination')
                self.assertEqual(document.editor.toPlainText(), 'draft original')
                self.assertTrue(document.modified)
                self.assertFalse(document.editor.isReadOnly())

    def test_save_as_destination_changed_after_confirmation_keeps_the_draft(self):
        source, document = self.open('original.txt', b'original')
        document.editor.insertPlainText('draft ')
        target = self.root / 'existing.txt'
        target.write_bytes(b'confirmed destination')
        choice = ResourceChoice(LocalFiles(self.root), target.name)
        run = self.window._run
        after = Mock()

        def changed_before_work(*args, **kwargs):
            target.write_bytes(b'newer destination bytes')
            return run(*args, **kwargs)

        with patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource', return_value=choice), \
                patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes), \
                patch.object(self.window, '_run', side_effect=changed_before_work), \
                patch.object(self.window, 'show_error') as error:
            self.assertTrue(self.window.save_document(save_as=True, after=after))
            self.wait()
            self.assertIn('changed after confirmation', error.call_args.args[0])
        after.assert_not_called()
        self.assertEqual(document.path, source.resolve())
        self.assertEqual(source.read_bytes(), b'original')
        self.assertEqual(target.read_bytes(), b'newer destination bytes')
        self.assertEqual(document.editor.toPlainText(), 'draft original')
        self.assertTrue(document.modified)
        self.assertFalse(document.editor.isReadOnly())

    def test_private_save_as_defers_recovery_gate_and_retires_only_on_completion(self):
        source, document = self.open('original.txt', b'original')
        document.editor.insertPlainText('private ')
        provider = LocalFiles(self.root)
        provider.private = True
        released, events = [], []
        choice = ResourceChoice(provider, 'private.txt', lambda: released.append(True))
        scrub = Mock()
        with patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource', return_value=choice), \
                patch.object(self.service.session, 'privatize', return_value=scrub), \
                patch('ui_toolkit.qt.documents.opening.editors.publish_handoff', return_value=True) as publish, \
                patch('commonUtils.ui.document_host.close_document', side_effect=lambda owner: events.append('closed')):
            self.assertTrue(self.window.save_document(save_as=True, after=lambda: events.append('after')))
            self.assertEqual(publish.call_args.args, (choice, b'private original', self.window))
            self.assertIs(publish.call_args.kwargs['before'], scrub)
            scrub.assert_not_called()
            self.assertEqual(document.editor.toPlainText(), 'private original')
            self.assertTrue(document.modified)
            self.assertEqual(released, [])
            publish.call_args.kwargs['completed']()
        self.assertEqual(events, ['closed', 'after'])
        self.assertEqual(document.editor.toPlainText(), 'original')
        self.assertFalse(document.modified)
        self.assertEqual(source.read_bytes(), b'original')

    def test_private_save_as_preparation_errors_release_choice_and_preserve_draft(self):
        _, document = self.open('original.txt', b'original')
        document.editor.insertPlainText('private ')
        provider = LocalFiles(self.root)
        provider.private = True
        for phase in ('encode', 'recovery'):
            with self.subTest(phase=phase):
                release = Mock()
                choice = ResourceChoice(provider, 'private.txt', release)
                if phase == 'encode':
                    failure = patch.object(document, 'contents', side_effect=ValueError('encoding failed'))
                else:
                    failure = patch.object(self.service.session, 'privatize', side_effect=OSError('recovery failed'))
                with failure, patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource', return_value=choice), \
                        patch('ui_toolkit.qt.documents.opening.editors.publish_handoff') as publish, \
                        patch.object(self.window, 'show_error') as error:
                    self.assertFalse(self.window.save_document(save_as=True))
                release.assert_called_once()
                publish.assert_not_called()
                error.assert_called_once()
                self.assertEqual(document.editor.toPlainText(), 'private original')
                self.assertTrue(document.modified)

    def test_open_file_replaces_blank_and_new_keeps_existing_dirty_document(self):
        path, document = self.open('only.txt', b'Only file')
        self.assertEqual(self.window.documents, [document])
        self.assertEqual(document.path, path.resolve())
        self.assertEqual(self.window.findChildren(qt.QTabWidget), [])
        document.editor.insertPlainText('keep ')
        original = self.window
        new_window = original.new_document()
        self.assertIsNot(new_window, original)
        self.assertEqual(original.current.editor.toPlainText(), 'keep Only file')
        self.assertIsNone(new_window.current.path)
        self.assertEqual(len(original.service.windows), 2)
        self.window = new_window

    def test_repeated_open_during_loading_does_not_queue_a_second_buffer(self):
        path = self.root / 'loading.txt'; path.write_text('One buffer')
        self.window.open_path(path)
        self.assertIsNone(self.window.current)
        self.assertNotIn('Untitled', self.window.windowTitle())
        self.window.open_path(path)
        self.assertEqual(self.window._queue, [])
        self.wait()
        self.assertEqual(len(self.window.documents), 1)
        self.assertEqual(self.window.current.path, path.resolve())
        self.assertFalse(self.window.current.editor.isReadOnly())

    def test_save_all_and_close_all_apply_to_separate_editor_panes(self):
        first_path, first = self.open('first.txt', b'first')
        first_window = self.window
        second_path, second = self.open('second.txt', b'second')
        second_window = self.window
        first.editor.insertPlainText('new ')
        second.editor.insertPlainText('new ')
        service = self.window.service
        self.window.actions['save_all'].trigger()
        deadline = monotonic() + 5
        while any(window.task.busy for window in service.windows):
            self.assertLess(monotonic(), deadline)
            self.app.processEvents(); sleep(.005)
        self.assertEqual(first_path.read_text(), 'new first')
        self.assertEqual(second_path.read_text(), 'new second')
        first.editor.moveCursor(qt.QTextCursor.MoveOperation.Start)
        first.editor.insertPlainText('dirty ')
        with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Cancel):
            self.window.actions['close_all'].trigger()
            self.assertEqual(service.windows, [first_window, second_window])
        with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Save):
            self.window.actions['close_all'].trigger()
            while service.windows:
                self.assertLess(monotonic(), deadline)
                self.app.processEvents(); sleep(.005)
        self.assertEqual(first_path.read_text(), 'dirty new first')
        # Both windows have accepted close and will be deleted; cleanup has no buffers left.

    def test_save_all_waits_for_another_editor_already_saving(self):
        first_path, first = self.open('first.txt', b'first')
        first_window = self.window
        second_path, second = self.open('second.txt', b'second')
        first.editor.insertPlainText('new ')
        second.editor.insertPlainText('new ')
        first_window.save_document()
        self.window.save_all()
        deadline = monotonic() + 5
        while any(window.task.busy for window in self.service.windows):
            self.assertLess(monotonic(), deadline)
            self.app.processEvents(); sleep(.005)
        self.assertEqual(first_path.read_text(), 'new first')
        self.assertEqual(second_path.read_text(), 'new second')

    def test_status_counts_unicode_characters_consistently_with_go_to(self):
        editor = self.window.current.editor
        editor.setPlainText('😀 text')
        cursor = editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(2, qt.QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        self.window._active_changed()
        self.assertIn('Col 2', self.window.position.text())
        self.assertIn('1 selected', self.window.position.text())

    def test_readonly_save_buffer_blocks_programmatic_undo(self):
        editor = self.window.current.editor
        editor.setPlainText("original")
        editor.moveCursor(qt.QTextCursor.MoveOperation.End)
        editor.textCursor().insertText(" changed")
        editor.setReadOnly(True)
        self.window.edit("undo")
        self.window.edit("cut")
        self.window.edit("paste")
        self.assertEqual(editor.toPlainText(), "original changed")
        editor.setReadOnly(False)
        self.window.edit("undo")
        self.assertEqual(editor.toPlainText(), "original")

    def test_unsaved_close_cancel_discard_save(self):
        doc = self.window.current
        doc.editor.insertPlainText("untitled")
        with patch.object(
            qt.QMessageBox,
            "question",
            return_value=qt.QMessageBox.StandardButton.Cancel,
        ):
            self.assertFalse(self.window.close_tab(0))
            self.assertTrue(doc.modified)
        path = self.root / "saved.txt"
        with (
            patch.object(
                qt.QMessageBox,
                "question",
                return_value=qt.QMessageBox.StandardButton.Save,
            ),
            patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource',
                  return_value=__import__('commonUtils.runtime.resources.selection', fromlist=['ResourceChoice']).ResourceChoice(
                      __import__('commonUtils.runtime.resources.local', fromlist=['LocalFiles']).LocalFiles(path.parent), path.name)),
        ):
            self.window.close_tab(0)
            self.wait()
        self.assertEqual(path.read_text(), "untitled")
        self.assertEqual(self.window.document_stack.count(), 0)

    def test_conflict_readonly_missing_and_binary_keep_buffer(self):
        path, doc = self.open("file", b"original")
        doc.editor.insertPlainText("edit")
        path.write_bytes(b"external")
        with patch.object(self.window, "show_error") as error:
            self.window.save_document()
            self.wait()
            error.assert_called_once()
        self.assertEqual(path.read_bytes(), b"external")
        self.assertTrue(doc.modified)
        doc.snapshot = __import__(
            "commonUtils.persistence.text", fromlist=["read_text_file"]
        ).read_text_file(path)
        path.chmod(0o444)
        with patch.object(self.window, "show_error") as error:
            self.window.save_document()
            self.wait()
            self.assertIn("read-only", error.call_args.args[0])
        path.chmod(0o644)
        path.unlink()
        with patch.object(self.window, "show_error") as error:
            self.window.save_document()
            self.wait()
            self.assertIn("deleted", error.call_args.args[0])
        binary = self.root / "binary"
        binary.write_bytes(b"a\0b")
        count = self.window.document_stack.count()
        with patch.object(
            qt.QMessageBox, "warning", return_value=qt.QMessageBox.StandardButton.Cancel
        ):
            owner = self.window
            self.window.open_path(binary)
            failed_window = self.window.service.window
            self.window = failed_window; self.wait()
            self.window = owner
        self.assertEqual(self.window.document_stack.count(), count)
        self.window.open_path(binary, force=True)
        self.window = self.window.service.window
        self.wait()
        self.assertEqual(self.window.current.editor.toPlainText(), "a\0b")

    def test_feature_has_no_dependencies_and_preserves_markdown_activation(self):
        from feature_registry.application import registry
        from features import text_editor
        from features.text_editor.declaration import activate_text
        from commonUtils.ui.features import ActionContext
        from commonUtils.formats.markdown.file import MarkdownFile
        from commonUtils.filesystem.files import File

        self.assertEqual(registry.get_feature_dependencies(text_editor), ())
        path = self.root / "note.md"
        path.write_text("# note")
        self.assertFalse(
            activate_text(ActionContext(None, None, None, (MarkdownFile(path),)))
        )
        self.assertTrue(activate_text(ActionContext(None, None, None, (File(path),))))
        with (
            patch.object(registry, "load_features", return_value=[text_editor]),
            patch.object(registry.preferences, "disabled", set()),
            patch.object(registry.activation, "initialized", set()),
        ):
            registry.set_feature_enabled("text_editor", False)
            self.assertFalse(registry.is_feature_enabled("text_editor"))
            registry.set_feature_enabled("text_editor", True)
            self.assertTrue(registry.is_feature_enabled("text_editor"))

    def test_language_chooser_preserves_ids_selection_source_and_split_configuration(self):
        _, document = self.open('sample.py', b'print(1)\n')
        self.window.split_document(qt.Qt.Orientation.Horizontal)
        for label, identity in (('Plain Text', 'text'), ('JSON', 'json'), ('Automatic', None)):
            previous = document.language_selection.selected_id
            with patch.object(qt.QInputDialog, 'getItem', return_value=(label, True)) as chooser:
                self.window.choose_language()
            names, index = chooser.call_args.args[3:5]
            self.assertEqual(names[index], 'Automatic' if previous is None else
                             'Plain Text' if previous == 'text' else 'JSON')
            self.assertEqual(document.language_selection.selected_id, identity)
            self.assertEqual(document.language, identity or 'python')
            self.assertEqual(document.highlighter.language, identity or 'python')
            for editor in (document.views.primary, document.views.secondary):
                self.assertEqual(editor.folding.language, identity or 'python')
            self.assertEqual(document.editor.toPlainText(), 'print(1)\n')
            self.assertFalse(document.modified)
        with patch.object(qt.QInputDialog, 'getItem', return_value=('JSON', False)):
            self.window.choose_language()
        self.assertTrue(document.language_selection.automatic)
        self.assertEqual(self.window.language_button.text(), 'Automatic · Python')

    def test_automatic_language_tracks_shebang_and_save_as_but_manual_choice_survives(self):
        document = self.window.current
        document.editor.setPlainText('#!/usr/bin/env python\nprint(1)')
        self.assertEqual(document.language, 'python')
        target = self.root / 'renamed.json'
        choice = ResourceChoice(LocalFiles(self.root), target.name)
        with patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource', return_value=choice):
            self.window.save_document(save_as=True)
            self.wait()
        self.assertEqual(document.language, 'json')
        self.assertFalse(document.modified)
        with patch.object(qt.QInputDialog, 'getItem', return_value=('Plain Text', True)):
            self.window.choose_language()
        target = self.root / 'renamed.py'
        choice = ResourceChoice(LocalFiles(self.root), target.name)
        with patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource', return_value=choice):
            self.window.save_document(save_as=True)
            self.wait()
        self.assertEqual(document.language, 'text')
        self.assertEqual(document.language_selection.detected_id, 'python')

    def test_status_conversions_preferences_and_themes_preserve_source(self):
        path, doc = self.open("config.py", b"value = 1\r\n")
        self.assertEqual(doc.language, "python")
        self.assertEqual(self.window.endings_button.text(), "CRLF")
        palette = doc.editor.palette()
        palette.setColor(qt.QPalette.ColorRole.Base, qt.QColor("#111111"))
        doc.editor.setPalette(palette)
        self.app.processEvents()
        self.assertFalse(doc.modified)
        self.window.actions["wrap"].setChecked(True)
        self.window.toggle_option("wrap")
        doc.editor.set_font_size(16)
        self.window._save_preferences()
        from features.text_editor.config.settings import Preferences

        loaded = Preferences(self.root / "preferences.ini").load()
        self.assertEqual(loaded["font_size_int"], 16)
        self.assertTrue(loaded["word_wrap_bool"])
        with patch.object(qt.QInputDialog, "getItem", return_value=("LF", True)):
            self.window.choose_endings()
        self.window.save_document()
        self.wait()
        self.assertEqual(path.read_bytes(), b"value = 1\n")
        with patch.object(qt.QInputDialog, "getItem", return_value=("utf-8-sig", True)):
            self.window.choose_encoding()
        self.window.save_document()
        self.wait()
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        with patch.object(qt.QInputDialog, "getText", return_value=("1:3", True)):
            self.window.go_to()
        self.assertEqual(doc.editor.textCursor().positionInBlock(), 2)
        before = doc.editor.toPlainText()
        doc.editor.setReadOnly(True)
        self.window.edit("duplicate")
        self.assertEqual(doc.editor.toPlainText(), before)

    def test_files_have_independent_editor_panes_and_reopening_reuses_the_document(self):
        service = self.window.service
        first = self.root / 'first'; first.write_text('first')
        second = self.root / 'second'; second.write_text('second')
        first_window = service.open(first)
        second_window = service.open(second)
        self.assertIsNot(first_window, second_window)
        for window in (first_window, second_window):
            self.window = window; self.wait()
            self.assertEqual(len(window.documents), 1)
            self.assertEqual(window.findChildren(qt.QTabWidget), [])
        self.assertIs(service.open(first), first_window)
        self.assertEqual(len(service.windows), 2)
        self.assertEqual(first_window.current.editor.toPlainText(), 'first')
        self.assertEqual(second_window.current.editor.toPlainText(), 'second')
        second_window._external_change(str(second.resolve()))
        self.assertTrue(second_window.current.external_changed)
        self.assertFalse(first_window.current.external_changed)
        first_window.current.editor.insertPlainText('keep')
        with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Cancel):
            self.assertFalse(service.prepare_close())
            self.assertIn(first_window, service.windows)
            self.assertEqual(first_window.current.editor.toPlainText(), 'keepfirst')
        self.window = first_window

    def test_legacy_decoding_force_and_unicode_separator_save(self):
        path = self.root / "legacy"
        path.write_bytes(b"caf\xe9\r\n")
        with patch.object(qt.QInputDialog, "getItem", return_value=("cp1252", True)):
            self.window.open_path(path)
            self.wait()
        self.assertEqual(self.window.current.editor.toPlainText(), "café\n")
        self.window.save_document()
        self.wait()
        self.assertEqual(path.read_bytes(), b"caf\xe9\r\n")
        path, doc = self.open("paragraphs", "one\u2029two".encode())
        self.window.save_document()
        self.wait()
        self.assertEqual(path.read_bytes(), "one\u2029two".encode())
        metrics = qt.QFontMetrics(doc.editor.font())
        self.assertEqual(metrics.horizontalAdvance("iiii"), metrics.horizontalAdvance("WWWW"))

    def test_real_browser_activation_and_disable_reenable_reuse_buffers(self):
        from shiboken6 import isValid
        from features.text_editor import register
        from features.text_editor.documents.desktop.service import EditorService
        from commonUtils.filesystem.files import File
        from commonUtils.formats.markdown.file import MarkdownFile
        from desktop.browser.file_browser import FileBrowserWindow
        from feature_registry.application import registry

        service = self.window.service
        with patch.object(registry, "get_browser_extensions", return_value=[]):
            host = FileBrowserWindow(self.root)
        definition = register()
        with patch("features.text_editor.documents.desktop.service.editor_service", return_value=service):
            binding = definition.install_browser(host.file_browser, host=host)
        path = self.root / "script.py"
        path.write_text("print(1)")
        self.assertTrue(binding._activate(File(path), None))
        self.wait()
        doc = self.window.current
        doc.editor.insertPlainText("# keep\n")
        definition.set_enabled(False)
        self.assertFalse(binding._activate(File(path), None))
        self.assertTrue(doc.modified)
        definition.set_enabled(True)
        self.assertTrue(binding._activate(File(path), None))
        self.wait()
        self.assertIs(self.window.current, doc)
        markdown = self.root / "note.md"
        markdown.write_text("# note")
        self.assertFalse(binding._activate(MarkdownFile(markdown), None))
        # An idle notification can finish closing this WA_DeleteOnClose host
        # during an event-loop turn, before the next readiness check.
        self.wait_until(lambda: not isValid(host) or host.prepare_close(),
                        message='File browser did not finish shutdown')
        if isValid(host):
            host.close()
            host.deleteLater()
        self.app.processEvents()

    def test_bom_removal_and_optional_history_failure(self):
        path, doc = self.open("bom.txt", b"\xef\xbb\xbftext")
        with patch.object(qt.QInputDialog, "getItem", return_value=("utf-8", True)):
            self.window.choose_encoding()
        with patch.object(
            self.window.recent, "add", side_effect=OSError("history unavailable")
        ):
            self.window.save_document()
            self.wait()
        self.assertEqual(path.read_bytes(), b"text")
        self.assertFalse(doc.modified)

    def test_central_reload_preserves_language_and_updates_both_split_views(self):
        _, document = self.open('example.py', b'print(1)\n')
        document.language = 'javascript'
        self.window.split_document(qt.Qt.Orientation.Horizontal)
        options = dict(self.window.options, whitespace_bool=True, indent_width_int=2)
        with patch.object(self.window.preferences, 'load', return_value=options):
            self.window._reload_system_options()
        self.assertEqual(document.language, 'javascript')
        for editor in (document.views.primary, document.views.secondary):
            self.assertEqual(editor.indent_width, 2)
            self.assertTrue(editor.document().defaultTextOption().flags() & qt.QTextOption.Flag.ShowTabsAndSpaces)
        options = dict(options, whitespace_bool=False)
        with patch.object(self.window.preferences, 'load', return_value=options):
            self.window._reload_system_options()
        for editor in (document.views.primary, document.views.secondary):
            self.assertFalse(editor.document().defaultTextOption().flags() & qt.QTextOption.Flag.ShowTabsAndSpaces)
        self.assertFalse(document.modified)

    def test_production_indentation_control_opens_central_settings(self):
        self.window.preferences.custom = False
        try:
            with patch('desktop.settings.window.open_settings') as settings, \
                    patch.object(qt.QInputDialog, 'getInt') as legacy_dialog:
                self.window.choose_indentation()
                settings.assert_called_once_with(self.window, 'feature:text_editor')
                legacy_dialog.assert_not_called()
        finally:
            self.window.preferences.custom = True
