"""Check editor baselines, Git fallback and project change-review state."""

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
import subprocess
import shutil
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from commonUtils.persistence.text import read_text_file
from ui_toolkit.qt.code_editors.change_markers import compare
from features.ide.projects.registrations import Project
from features.ide.desktop.workspace import ProjectWorkspace


class BaselineTests(unittest.TestCase):
    def test_editor_git_reads_honor_configured_executable(self):
        executable = shutil.which('git')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run([executable, '-C', directory, 'init'], check=True, capture_output=True)
            path = root / 'file.txt'
            path.write_text('original\n')
            subprocess.run([executable, '-C', directory, 'add', 'file.txt'], check=True, capture_output=True)
            path.write_text('edited\n')
            # Model a GUI launch where only the configured absolute Git path
            # is usable; the plain "git" command cannot be resolved.
            with patch('commonUtils.configuration.settings.get_setting', return_value=executable), \
                    patch('features.git.repository.runner.shutil.which', side_effect=lambda name: executable if name == executable else None):
                snapshot = read_text_file(path)
                changes, label = compare(snapshot, snapshot.text)
            self.assertIn('Git index', label)
            self.assertTrue(changes, label)
            self.assertEqual(changes[0].kind, 'modify')

    def test_unregistered_repo_index_refresh_and_missing_git_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True)
            git('init')
            path = root / 'file.txt'
            path.write_text('original\n')
            git('add', 'file.txt')
            path.write_text('edited\n')
            snapshot = read_text_file(path)
            from itertools import cycle
            from commonUtils.integrations.wrappers.cmdShellWrapper import capture
            enter = capture.ProcessSupervisor.__enter__
            def completed_before_poll(supervisor):
                result = enter(supervisor)
                supervisor.child.wait(timeout=10)
                return result
            # Each Git read has finished, but its supervisor resumes beyond the
            # three-second budget. This must still use Git, not silently fall
            # back to the unchanged saved-file snapshot and produce no diff.
            clock = cycle((0, 4))
            with patch.object(capture.ProcessSupervisor, '__enter__', completed_before_poll), \
                    patch.object(capture, 'monotonic', side_effect=lambda: next(clock)):
                changes, label = compare(snapshot, snapshot.text)
            self.assertIn('Git index', label)
            self.assertTrue(changes, label)
            self.assertEqual(changes[0].kind, 'modify')
            git('add', 'file.txt')
            self.assertFalse(compare(snapshot, snapshot.text)[0])
            with patch('features.git.changes.editor_baseline.index_baseline', side_effect=OSError('missing')):
                self.assertIn('Last saved', compare(snapshot, 'unsaved\n')[1])
            new = root / 'new.txt'
            new.write_text('new\n')
            changes, label = compare(read_text_file(new), 'new\n')
            self.assertIn('Git index', label)
            self.assertTrue(changes, label)
            self.assertEqual(changes[0].kind, 'add')

    def test_real_git_timeout_falls_back_to_saved_text_with_and_without_edits(self):
        from commonUtils.integrations.wrappers.cmdShellWrapper.capture import CommandTimeout
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'file.txt'
            path.write_text('saved\n')
            snapshot = read_text_file(path)
            # Exercise GitRunner's timeout translation, then the editor's
            # intentional fallback. An unchanged saved buffer has no markers.
            with patch('features.git.repository.runner.run_captured', side_effect=CommandTimeout('synthetic deadline')):
                changed, changed_label = compare(snapshot, 'unsaved\n')
                unchanged, unchanged_label = compare(snapshot, snapshot.text)
            self.assertIn('Last saved', changed_label)
            self.assertTrue(changed, changed_label)
            self.assertEqual(changed[0].kind, 'modify')
            self.assertIn('Last saved', unchanged_label)
            self.assertEqual(unchanged, ())

    def test_worktree_discovery_and_index_are_local_to_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'main'
            root.mkdir()
            def git(path, *args):
                return subprocess.run(['git', '-C', str(path), *args], check=True, capture_output=True)
            git(root, 'init')
            (root / 'a.txt').write_text('base\n')
            git(root, 'add', 'a.txt')
            git(root, '-c', 'user.name=Test', '-c', 'user.email=test@example.test', 'commit', '-m', 'initial')
            worktree = Path(directory) / 'worktree'
            git(root, 'worktree', 'add', '-b', 'test-worktree', str(worktree))
            path = worktree / 'a.txt'
            path.write_text('worktree\n')
            snapshot = read_text_file(path)
            self.assertTrue(compare(snapshot, snapshot.text)[0])
            git(worktree, 'add', 'a.txt')
            self.assertFalse(compare(snapshot, snapshot.text)[0])
            self.assertEqual(git(root, 'show', ':a.txt').stdout, b'base\n')


class ProjectStoreTests(unittest.TestCase):
    def test_autosave_mode_roundtrips_project_store(self):
        from features.ide.projects.registrations import ProjectStore
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / 'workspace.json'
        store = ProjectStore(path)
        project = Project('Test', directory, autosave='off')
        store.projects[project.id] = project
        store.save()
        self.assertEqual(ProjectStore(path).projects[project.id].autosave, 'off')
        legacy = {'id': 'old', 'name': 'Old', 'root_path': directory}
        self.assertEqual(Project.from_dict(legacy).autosave, 'after_delay')
        with self.assertRaises(ValueError):
            Project.from_dict(dict(legacy, autosave='invalid'))


class AutoSaveTests(QtTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def until(self, predicate):
        def diagnostic():
            autosave = getattr(getattr(getattr(self, 'doc', None), 'buffer', None), 'autosave', None)
            return (f'Autosave busy={getattr(autosave, "busy", None)}, error={getattr(autosave, "error", None)}, '
                f'timer={autosave.timer.isActive() if autosave else None}, '
                f'workspace worker={bool(getattr(getattr(self, "view", None), "worker", None))}')
        self.wait_until(predicate, timeout=8, message=diagnostic)

    def setUp(self):
        self.directory = self.temporary_directory()
        # Non-repository fixtures can live under an ignored checkout scratch path.
        parent = str(Path(self.directory.name).resolve().parent)
        self.enterContext(patch.dict(os.environ, GIT_CEILING_DIRECTORIES=parent))
        self.path = Path(self.directory.name) / 'file.py'
        self.path.write_bytes(b'original\r\n')
        self.view = ProjectWorkspace(Project('Test', self.directory.name))
        self.view.open_path(self.path)
        self.until(lambda: not self.view.worker and not self.view.queue)
        self.doc = self.view.current
        self.addCleanup(self.cleanup_view)
        self.assertEqual(self.doc.buffer.autosave.timer.interval(), 1000)
        self.doc.buffer.autosave.timer.setInterval(20)

    def cleanup_view(self):
        self.until(lambda: not self.view.worker and not self.view.queue)
        self.view.closing = True
        # Leave the owner alive for the managed fixture to capture marker
        # futures and stop browser workers before deleting the folder. Native
        # Windows handles can outlive deleteLater while an executor task ends.

    def test_marker_worker_start_failure_falls_back_and_can_retry(self):
        from ui_toolkit.qt.code_editors import change_markers
        markers = self.doc.buffer.markers
        self.until(lambda: markers.future is None)
        markers.timer.stop()
        markers.refresh_timer.stop()
        for error in (OSError('synthetic start failure'), RuntimeError()):
            with self.subTest(error=type(error).__name__):
                with patch.object(change_markers._executor, 'submit', side_effect=error):
                    markers.refresh()
                self.assertEqual(markers.baseline, ('', 'Change markers unavailable'))
                self.assertEqual(self.doc.line_changes, ())
                self.assertIsNone(markers.future)
                self.assertEqual(markers.pending, [])
                markers.refresh()
                self.until(lambda: markers.future is None)
                self.assertIn('Last saved file', markers.baseline[1])
        self.assertEqual(self.path.read_bytes(), b'original\r\n')

    def test_hidden_buffers_stop_polling_and_resume_on_show(self):
        markers = self.doc.buffer.markers
        self.view.show()
        self.until(markers.refresh_timer.isActive)
        self.view.split_right()
        self.until(lambda: not self.view.worker and not self.view.queue)
        self.doc.hide()
        self.assertTrue(markers.refresh_timer.isActive())
        self.view.hide()
        self.assertFalse(markers.refresh_timer.isActive())
        self.assertFalse(markers.timer.isActive())
        self.view.show()
        self.until(markers.refresh_timer.isActive)

    def test_large_document_skips_ui_text_copy(self):
        markers = self.doc.buffer.markers
        self.doc.setPlainText('a' * 250001)
        with patch.object(markers.document, 'toPlainText', side_effect=AssertionError('full copy')):
            markers.refresh()
        self.assertIn('large documents', markers.baseline[1])

    def test_saved_git_changes_keep_markers_until_staged(self):
        self.view.show()
        self.doc.buffer.markers.refresh_timer.setInterval(100)
        root = str(self.path.parent)
        def git(*args):
            subprocess.run(['git', '-C', root, *args], check=True, capture_output=True)
        git('init')
        git('add', self.path.name)
        self.doc.insertPlainText('changed ')
        self.until(lambda: not self.doc.document().isModified())
        self.until(lambda: bool(self.doc.line_changes))
        self.assertIn('Git index', self.doc.gutter.toolTip())
        git('add', self.path.name)
        self.until(lambda: not self.doc.line_changes)

    def test_debounce_shared_buffer_undo_and_external_conflict(self):
        self.view.split_right()
        self.until(lambda: not self.view.worker and not self.view.queue)
        self.assertIs(self.doc.buffer.autosave, self.view.current.buffer.autosave)
        self.doc.insertPlainText('first ')
        self.assertEqual(self.path.read_bytes(), b'original\r\n')
        self.until(lambda: not self.doc.document().isModified())
        self.assertEqual(self.path.read_bytes(), b'first original\r\n')
        self.assertTrue(self.doc.document().isUndoAvailable())
        self.path.write_bytes(b'external\r\n')
        self.doc.insertPlainText('second ')
        self.until(lambda: bool(self.doc.buffer.autosave.error))
        self.assertEqual(self.path.read_bytes(), b'external\r\n')
        self.assertTrue(self.doc.document().isModified())
        self.assertFalse(self.view.autosave_notice.isHidden())

    def test_edit_during_save_stays_dirty_and_close_save_reload_are_guarded(self):
        from features.ide.documents.desktop.autosave import write_snapshot
        started, release = Event(), Event()
        next_started, next_release = Event(), Event()
        requests = []
        self.addCleanup(release.set)
        self.addCleanup(next_release.set)
        def delayed(snapshot, text):
            requests.append(text)
            ready, gate = (started, release) if len(requests) == 1 else (next_started, next_release)
            ready.set()
            if not gate.wait(5):
                raise RuntimeError('Test worker timed out')
            return write_snapshot(snapshot, text)
        with patch('features.ide.documents.desktop.autosave.write_snapshot', side_effect=delayed):
            self.doc.insertPlainText('first ')
            self.doc.buffer.autosave.save()
            self.until(started.is_set)
            self.doc.insertPlainText('second ')
            self.assertFalse(self.view.close_document(self.doc))
            self.assertFalse(self.view.save_document(self.doc))
            self.view.reload_current()
            release.set()
            # The follow-up save starts automatically. Hold it before writing
            # so the first completion's dirty state cannot vanish between polls.
            self.until(next_started.is_set)
            self.assertTrue(self.doc.document().isModified())
            self.assertEqual(self.path.read_bytes(), b'first original\r\n')
            next_release.set()
            self.until(lambda: not self.doc.buffer.autosave.busy and not self.doc.document().isModified())
        self.assertEqual(requests, ['first original\n', 'first second original\n'])
        self.assertEqual(self.path.read_bytes(), b'first second original\r\n')

    def test_format_only_revision_during_save_does_not_leave_text_dirty(self):
        from features.ide.documents.desktop.autosave import write_snapshot
        started, release = Event(), Event()
        def delayed(snapshot, text):
            started.set()
            if not release.wait(5):
                raise RuntimeError('Test worker timed out')
            return write_snapshot(snapshot, text)
        self.addCleanup(release.set)
        with patch('features.ide.documents.desktop.autosave.write_snapshot', side_effect=delayed):
            self.doc.insertPlainText('edit ')
            self.doc.buffer.autosave.save()
            self.until(started.is_set)
            revision = self.doc.document().revision()
            cursor = qt.QTextCursor(self.doc.document())
            cursor.select(qt.QTextCursor.SelectionType.Document)
            style = qt.QTextCharFormat()
            style.setForeground(qt.QColor('blue'))
            cursor.mergeCharFormat(style)
            self.assertGreater(self.doc.document().revision(), revision)
            self.assertEqual(self.doc.toPlainText(), 'edit original\n')
            release.set()
            self.until(lambda: not self.doc.buffer.autosave.busy)
        self.assertFalse(self.doc.document().isModified())
        self.assertEqual(self.path.read_bytes(), b'edit original\r\n')

    def test_format_only_notifications_do_not_restart_text_debounce(self):
        self.doc.buffer.autosave.timer.setInterval(150)
        self.doc.insertPlainText('edit ')
        color = False
        def saved():
            nonlocal color
            # Windows denies reads while the save worker holds its write handle.
            # Keep sending formatting events during the write, then inspect the
            # published bytes after its completion callback releases that handle.
            if not self.doc.buffer.autosave.busy and self.path.read_bytes() == b'edit original\r\n':
                return True
            cursor = qt.QTextCursor(self.doc.document())
            cursor.select(qt.QTextCursor.SelectionType.Document)
            style = qt.QTextCharFormat()
            style.setForeground(qt.QColor('blue' if color else 'red'))
            cursor.mergeCharFormat(style)
            color = not color
            return False
        self.until(saved)
        self.assertEqual(self.path.read_bytes(), b'edit original\r\n',
                         'Formatting notifications postponed the source-text autosave indefinitely')

    def test_off_and_focus_mode(self):
        self.view.set_autosave('off')
        self.doc.insertPlainText('edit ')
        self.doc.buffer.autosave.save()
        self.assertFalse(self.doc.buffer.autosave.busy)
        self.view.set_autosave('focus_change')
        self.doc.buffer.autosave.focus_changed(self.doc, self.view.browser)
        self.until(lambda: not self.doc.buffer.autosave.busy and not self.doc.document().isModified())
        self.assertFalse(self.doc.document().isModified())
        self.assertEqual(self.path.read_bytes(), b'edit original\r\n')

    def test_modal_close_does_not_focus_autosave_and_stale_markers_are_rejected(self):
        from concurrent.futures import Future
        self.view.set_autosave('focus_change')
        self.doc.insertPlainText('edit ')
        def cancel(*args):
            self.doc.buffer.autosave.focus_changed(self.doc, self.view.browser)
            self.assertFalse(self.doc.buffer.autosave.busy)
            return qt.QMessageBox.StandardButton.Cancel
        with patch.object(qt.QMessageBox, 'question', side_effect=cancel):
            self.assertFalse(self.view.confirm_document(self.doc))
        markers = self.doc.buffer.markers
        markers.timer.stop()
        markers.refresh_timer.stop()
        markers.request = (self.doc.snapshot, self.doc.document().revision())
        markers.future = Future()
        self.doc.insertPlainText('newer ')
        markers.future.set_result((('stale',), 'stale', ''))
        markers.finished()
        self.assertEqual(self.doc.line_changes, ())
