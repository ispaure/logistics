"""Embedded documents retain state, detach safely and protect dirty buffers on close."""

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
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import unittest
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from desktop.documents.workspace import DocumentsPage, document_is_open, register_document_host, show_document
from shiboken6 import isValid


class DocumentWorkspaceTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.host = qt.QMainWindow()
        self.page = DocumentsPage(lambda: None, self.host)
        self.host.setCentralWidget(self.page)
        self.host.resize(1200, 800); self.host.show()
        register_document_host(self.page)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for window in tuple(self.page.records):
            if not isValid(window):
                continue
            if hasattr(window, 'documents'):
                for document in window.documents:
                    document.editor.document().setModified(False)
            window.close()
        self.host.close(); self.host.deleteLater()
        self.app.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def settle(self):
        for _ in range(5): self.app.processEvents()

    def test_full_workspace_rejects_new_tab_and_reactivates_an_existing_detached_document(self):
        from dataclasses import replace

        first, extra, detached = qt.QWidget(), qt.QWidget(), qt.QWidget()
        self.addCleanup(extra.deleteLater)
        self.page.workspace.policy = replace(self.page.workspace.policy, max_tabs=1)
        self.assertTrue(self.page.present(first))
        self.assertFalse(self.page.present(extra))
        self.assertNotIn(extra, self.page.records)
        self.assertTrue(self.page.present(detached, detached=True, allow_new_tabs=False))
        dock = self.page.records[detached].dock
        self.assertTrue(self.page.present(detached))
        self.assertIs(self.page.records[detached].dock, dock)
        self.assertTrue(dock.is_detached)

    def test_detached_chooser_owns_its_close_shortcut(self):
        from PySide6.QtTest import QTest

        chooser = self.page.workspace.request_new_view()
        dock = self.page.records[chooser].dock
        detached = self.page.workspace.detach_dock(dock)
        document = qt.QMainWindow()
        editor = qt.QLineEdit('Document')
        document.setCentralWidget(editor)
        close = document.addAction('Close Document', document.close)
        close.setShortcut(qt.QKeySequence(qt.QKeySequence.StandardKey.Close))
        close.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        with self.page.creation_scope(detached.workspace):
            self.assertTrue(self.page.present(document))

        if self.app.platformName() == 'cocoa':
            from tests.support.cocoa_menus import CocoaMenus
            CocoaMenus().foreground()
        detached.raise_()
        detached.activateWindow()
        self.app.setActiveWindow(detached)
        editor.setFocus()
        self.wait_until(lambda: self.app.focusWidget() is editor)
        new_key = qt.QKeySequence(qt.QKeySequence.StandardKey.AddTab)[0]
        QTest.keyClick(editor, new_key.key(), new_key.keyboardModifiers())
        field = chooser.centralWidget()
        self.wait_until(lambda: self.app.focusWidget() is field)
        self.assertIs(detached.workspace.active_view.document, chooser)
        self.assertEqual(self.page.workspace.docks, [])

        key = close.shortcut()[0]
        QTest.keyClick(field, key.key(), key.keyboardModifiers())
        self.wait_until(lambda: self.page.records[chooser].closed)
        self.assertIs(detached.workspace.active_view.document, document)
        editor.setFocus()
        self.wait_until(lambda: self.app.focusWidget() is editor)
        container_key = qt.QKeySequence('Ctrl+Shift+W')[0]
        QTest.keyClick(editor, container_key.key(), container_key.keyboardModifiers())
        self.wait_until(lambda: not isValid(detached) or not detached.isVisible())
        self.assertTrue(self.page.records[document].closed)

    def test_reopening_before_deferred_close_keeps_the_same_dock(self):
        window = qt.QMainWindow()
        window.setCentralWidget(qt.QLabel('Reopen'))
        show_document(window)
        self.settle()
        record = self.page.records[window]
        dock = record.dock

        self.assertTrue(window.close())
        self.assertTrue(record.closed)
        show_document(window)
        self.settle()

        self.assertIs(record.dock, dock)
        self.assertTrue(document_is_open(window))

    def test_mac_menus_follow_active_document_and_restore_host_actions(self):
        from commonUtils.ui.workspaces.workspace_menus import sync_native_menus
        original = self.host.menuBar().addMenu('Host').menuAction()
        with patch('commonUtils.ui.workspaces.workspace_menus.sys.platform', 'darwin'):
            first = qt.QMainWindow(); first.menuBar().addMenu('File')
            second = qt.QMainWindow(); second.menuBar().addMenu('View')
            show_document(first); show_document(second)
            sync_native_menus(self.host, first)
            self.assertEqual([action.text() for action in self.host.menuBar().actions()], ['File'])
            self.assertFalse(first.menuBar().isVisible())
            sync_native_menus(self.host, second)
            self.assertEqual([action.text() for action in self.host.menuBar().actions()], ['View'])
            sync_native_menus(self.host)
            self.assertEqual(self.host.menuBar().actions(), [original])

    def test_default_detached_document_is_single_and_closes_locally(self):
        first = qt.QMainWindow(); first.setCentralWidget(qt.QLabel('Guide'))
        first.menuBar().addMenu('File')
        show_document(first, detached=True, allow_new_tabs=False)
        self.settle()
        dock = self.page.records[first]['dock']
        container = dock.window()
        workspace = dock.workspace
        self.assertTrue(workspace.is_detached)
        self.assertFalse(workspace.allow_new_tabs)
        self.assertFalse(workspace.new_action.isEnabled())
        self.assertEqual(dock.tab_header.height(), 0)
        second = qt.QMainWindow(); second.setCentralWidget(qt.QLabel('Another'))
        show_document(second)
        self.assertFalse(workspace.adopt(self.page.records[second]['dock']))
        self.assertIsNone(workspace.add_view(qt.QMainWindow()))
        container.close(); self.settle()
        self.assertFalse(document_is_open(first))
        self.assertEqual(self.page.attached_count, 1)

    def test_detached_window_close_closes_local_documents_and_respects_veto(self):
        from commonUtils.ui.markdown import open_markdown
        for initially_detached in (False, True):
            with self.subTest(initially_detached=initially_detached):
                attached = qt.QMainWindow(); show_document(attached)
                first = open_markdown(None, allow_edit=True, detached=initially_detached)
                self.settle()
                dock = self.page.records[first]['dock']
                container = dock.window() if initially_detached else self.page.workspace.detach_dock(dock)
                second = qt.QMainWindow()
                self.page.launch_document(container.workspace, lambda parent: show_document(second))
                self.settle()
                selected = container.workspace.active_dock
                with patch.object(first.viewer, 'can_close', return_value=False) as prompt:
                    self.assertFalse(container.close()); self.settle()
                    self.assertTrue(document_is_open(first))
                    self.assertTrue(document_is_open(second))
                    self.assertIs(container.workspace.active_dock, selected)
                    prompt.assert_called_once()
                    self.assertTrue(container.isVisible())
                    self.assertIs(dock.workspace, container.workspace)
                    self.assertEqual(self.page.attached_count, 1)
                with patch.object(first.viewer, 'can_close', return_value=True):
                    container.close(); self.settle()
                self.assertFalse(document_is_open(first))
                self.assertTrue(document_is_open(attached))
                self.assertEqual(self.page.count, 1)
                attached.close(); self.settle()

    def test_deferred_reader_hide_retains_its_detached_owner_until_idle(self):
        from commonUtils.ui.document_host import CloseOutcome
        class Reader(qt.QMainWindow):
            idle = qt.Signal()
            ready = False
            attempts = 0

            def preflight_close(self):
                return CloseOutcome.ACCEPTED

            close_without_veto = True

            def closeEvent(self, event):
                self.attempts += 1
                if self.ready:
                    event.accept()
                else:
                    self.hide()
                    event.ignore()

        reader = Reader()
        show_document(reader, detached=True)
        dock = self.page.records[reader].dock
        window = dock.window()
        self.assertFalse(window.close())
        self.settle()
        self.assertFalse(window.close())
        self.assertEqual(reader.attempts, 1)
        self.assertTrue(isValid(window))
        self.assertIs(self.page.records[reader].dock, dock)
        reader.ready = True
        reader.idle.emit()
        self.wait_until(lambda: not isValid(window))
        self.assertEqual(reader.attempts, 2)
        self.assertTrue(isValid(reader))
        self.assertIs(reader.parentWidget(), self.page)
        self.assertIsNone(self.page.records[reader].dock)

    def test_native_hide_retains_hidden_worker_in_page_shutdown(self):
        from commonUtils.ui.document_host import CloseOutcome
        class Reader(qt.QMainWindow):
            def closeEvent(self, event):
                self.hide()
                event.ignore()

        reader = Reader()
        reader.request_close = Mock(return_value=CloseOutcome.PENDING)
        show_document(reader)
        self.assertFalse(reader.close())
        self.settle()
        self.assertIsNone(self.page.records[reader].dock)
        self.assertIs(reader.parentWidget(), self.page)
        self.assertFalse(self.page.prepare_close())
        self.assertFalse(self.page.close_veto)
        reader.request_close.return_value = CloseOutcome.ACCEPTED
        self.assertTrue(self.page.prepare_close())
        self.assertTrue(self.page.prepare_close())
        self.assertEqual(reader.request_close.call_count, 2)

    def test_two_native_only_editors_keep_their_tabs_until_individual_close(self):
        class LegacyEditor(qt.QMainWindow):
            def closeEvent(self, event):
                self.close_count += 1
                super().closeEvent(event)
        first, second = LegacyEditor(), LegacyEditor()
        first.close_count = second.close_count = 0
        show_document(first, detached=True)
        workspace = self.page.records[first].dock.workspace
        self.page.launch_document(workspace, lambda _: show_document(second))
        self.assertFalse(workspace.window().close())
        self.assertEqual((first.close_count, second.close_count), (0, 0))
        self.assertTrue(document_is_open(first))
        self.assertTrue(document_is_open(second))
        self.page.records[second].dock.close()
        self.settle()
        workspace.window().close()
        self.settle()
        self.assertEqual((first.close_count, second.close_count), (1, 1))

    def test_native_only_veto_and_immediate_move_keep_document_and_selection(self):
        from commonUtils.ui.document_host import close_document
        class LegacyEditor(qt.QMainWindow):
            def closeEvent(self, event):
                event.ignore()

        first = qt.QMainWindow()
        show_document(first, detached=True)
        workspace = self.page.records[first].dock.workspace
        second = LegacyEditor()
        self.page.launch_document(workspace, lambda _: show_document(second))
        self.settle()
        selected = workspace.active_dock
        self.assertFalse(workspace.window().close())
        self.assertFalse(close_document(second))
        self.assertTrue(self.page.workspace.adopt(selected))
        self.settle()
        self.assertTrue(document_is_open(first))
        self.assertTrue(document_is_open(second))
        self.assertIs(self.page.records[second].dock, selected)

    def test_save_before_later_veto_keeps_both_documents_and_completed_save(self):
        from commonUtils.ui.markdown import open_markdown
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'draft.md'
            path.write_text('Original')
            first = open_markdown(path, allow_edit=True, detached=True)
            dock = self.page.records[first].dock
            workspace = dock.workspace
            second = self.page.launch_document(workspace, lambda _: open_markdown(None, allow_edit=True))
            self.settle()
            selected = workspace.active_dock
            second.viewer.editor.setPlainText('Retained draft')
            first.viewer.set_editing(True)
            first.viewer.editor.setPlainText('Saved during preflight')
            first.viewer.editor.document().setModified(True)
            with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Save) as saved, \
                 patch.object(second.viewer, 'can_close', return_value=False) as veto:
                self.assertFalse(workspace.window().close())
                self.settle()
                saved.assert_called_once()
                veto.assert_called_once()
            self.assertEqual(path.read_text(), 'Saved during preflight')
            self.assertEqual(workspace.docks, [dock, selected])
            self.assertIs(workspace.active_dock, selected)
            self.assertEqual(second.viewer.editor.toPlainText(), 'Retained draft')
            with patch.object(second.viewer, 'can_close', return_value=True) as approved:
                workspace.window().close()
                self.settle()
                approved.assert_called_once()
            self.assertFalse(document_is_open(first))
            self.assertFalse(document_is_open(second))

    def test_detached_menus_follow_tabs_before_show_and_survive_repeated_transfers(self):
        # Exercise actual adoption/activation rather than calling menu sync directly.
        for platform in ('darwin', 'win32', 'linux'):
            with self.subTest(platform=platform), patch('commonUtils.ui.workspaces.workspace_menus.sys.platform', platform):
                first = qt.QMainWindow(); first.setWindowTitle('First')
                file = first.menuBar().addMenu('File')
                clicked = Mock(); save = file.addAction('Save', clicked)
                second = qt.QMainWindow(); second.menuBar().addMenu('View')
                show_document(first); show_document(second); self.settle()
                first_dock = self.page.records[first]['dock']
                second_dock = self.page.records[second]['dock']
                for _ in range(5):
                    container = self.page.workspace.detach_dock(first_dock); self.settle()
                    bar = container.menuBar()
                    self.assertEqual([a.text() for a in bar.actions()], ['File'] if platform == 'darwin' else [])
                    if platform == 'darwin' and self.app.platformName() == 'cocoa':
                        self.assertTrue(bar.isNativeMenuBar())
                    elif platform != 'darwin':
                        self.assertFalse(bar.isNativeMenuBar())
                        self.assertFalse(bar.isVisible())
                    self.assertEqual(first.menuBar().isVisible(), platform != 'darwin')
                    owner = bar if platform == 'darwin' else first.menuBar()
                    self.assertIs(owner.actions()[0].menu(), file)
                    save.trigger(); self.assertTrue(clicked.called)
                    self.assertTrue(container.workspace.adopt(second_dock)); self.settle()
                    self.assertEqual([a.text() for a in bar.actions()], ['View'] if platform == 'darwin' else [])
                    first_dock.raise_(); container.workspace._activate(first_dock); self.settle()
                    self.assertEqual([a.text() for a in bar.actions()], ['File'] if platform == 'darwin' else [])
                    self.assertTrue(self.page.workspace.adopt(first_dock)); self.settle()
                    self.assertEqual([a.text() for a in bar.actions()], ['View'] if platform == 'darwin' else [])
                    container.dock_to_main(); self.settle()
                    self.assertIs(second_dock.workspace, self.page.workspace)
                first.close(); second.close(); self.settle()

    def test_initial_detached_and_menu_less_documents_restore_container_menus(self):
        for platform in ('darwin', 'win32', 'linux'):
            with self.subTest(platform=platform), patch('commonUtils.ui.workspaces.workspace_menus.sys.platform', platform):
                document = qt.QMainWindow(); document.menuBar().addMenu('File')
                show_document(document, detached=True); self.settle()
                dock = self.page.records[document]['dock']; container = dock.window()
                expected = ['File'] if platform == 'darwin' else []
                self.assertEqual([a.text() for a in container.menuBar().actions()], expected)
                empty = qt.QDialog(); show_document(empty); self.settle()
                self.assertTrue(container.workspace.adopt(self.page.records[empty]['dock'])); self.settle()
                self.assertEqual(container.menuBar().actions(), [])
                dock.raise_(); container.workspace._activate(dock); self.settle()
                self.assertEqual([a.text() for a in container.menuBar().actions()], expected)
                empty.close(); document.close(); self.settle()

    def test_documents_open_embedded_and_detach_reattach_without_losing_state(self):
        window = qt.QMainWindow(); window.setWindowTitle('Document')
        edit = qt.QLineEdit('retained'); window.setCentralWidget(edit)
        show_document(window); self.settle()
        self.assertFalse(window.isWindow())
        self.assertEqual(self.page.attached_count, 1)
        self.page.detach_current(); self.settle()
        self.assertTrue(self.page.records[window]['dock'].is_detached)
        self.assertEqual(self.page.attached_count, 0)
        show_document(window)
        self.assertTrue(self.page.records[window]['dock'].is_detached)  # Keep an explicitly detached document detached.
        self.page.attach(window); self.settle()
        self.assertFalse(window.isWindow())
        self.assertEqual(edit.text(), 'retained')
        show_document(window)
        self.assertEqual(self.page.attached_count, 1)

    def test_text_files_use_separate_host_tabs_without_inner_tabs_or_untitled_buffers(self):
        from features.text_editor.documents.desktop.service import EditorService
        from time import monotonic, sleep
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / 'first.txt'; first.write_text('First')
            second = root / 'second.txt'; second.write_text('Second')
            service = EditorService(self.app, history_path=root/'recent.json', preferences_path=root/'editor.ini')
            first_window = service.open(first)
            second_window = service.open(second)
            self.assertIs(service.open(first), first_window)
            deadline = monotonic() + 5
            while any(window.task.busy for window in service.windows):
                self.assertLess(monotonic(), deadline)
                self.app.processEvents(); sleep(.005)
            self.settle()
            self.assertEqual(self.page.attached_count, 2)
            for window, path in ((first_window, first), (second_window, second)):
                self.assertEqual(len(window.documents), 1)
                self.assertEqual(window.current.path, path.resolve())
                self.assertEqual(window.findChildren(qt.QTabWidget), [])
            self.assertTrue(all(tab is None for window, title, tab, detached in self.page.document_entries()))
            self.page.records[first_window]['dock'].tab_header.close_button.click()
            self.settle()
            self.assertEqual(self.page.count, 1)
            self.assertEqual(service.windows, [second_window])
            self.assertTrue(self.host.isVisible())
            self.assertEqual(second_window.current.editor.toPlainText(), 'Second')
            second_window.close()
            self.settle()

    def test_reordered_document_tabs_close_the_visible_tab_and_list_in_order(self):
        first = qt.QMainWindow(); first.setWindowTitle('First')
        second = qt.QMainWindow(); second.setWindowTitle('Second')
        show_document(first); show_document(second); self.settle()
        bar = next(bar for bar in self.page.workspace.findChildren(qt.QTabBar)
                   if bar.parent() is self.page.workspace and bar.count() == 2)
        bar.moveTab(0, 1); self.settle()
        self.assertEqual([entry[1] for entry in self.page.document_entries()], ['Second', 'First'])
        self.page.close_tab(0); self.settle()
        self.assertTrue(document_is_open(first))
        self.assertFalse(document_is_open(second))

    def test_closed_document_retires_without_recreating_native_window_or_menu(self):
        document = qt.QMainWindow()
        document.menuBar().setNativeMenuBar(True)
        show_document(document); self.settle()
        self.page.records[document]['dock'].tab_header.close_button.click()
        self.settle()
        self.assertEqual(self.page.count, 0)
        self.assertFalse(document.isWindow())
        self.assertIs(document.parentWidget(), self.page)
        self.assertFalse(document.menuBar().isNativeMenuBar())
        self.assertFalse(document.isVisible())
        self.assertTrue(self.host.isVisible())

    def test_background_document_is_open_and_dialog_accept_removes_its_tab(self):
        first = qt.QDialog(); first.setWindowTitle('Metadata')
        second = qt.QMainWindow(); second.setWindowTitle('Reader')
        show_document(first); show_document(second); self.settle()
        self.assertIs(self.page.workspace.active_view.document, second)
        self.assertIn(self.page.records[first]['dock'],
                      self.page.workspace.tabifiedDockWidgets(self.page.records[second]['dock']))
        self.assertTrue(document_is_open(first))
        first.accept(); self.settle()
        self.assertEqual(self.page.attached_count, 1)
        self.assertFalse(document_is_open(first))

    def test_cancel_keeps_dirty_editor_and_detachment_preserves_its_buffer(self):
        from features.text_editor.desktop.window import EditorWindow
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            editor = EditorWindow(history_path=root/'recent.json', preferences_path=root/'preferences.ini')
            editor.current.editor.setPlainText('dirty buffer')
            editor.current.editor.document().setModified(True)
            show_document(editor); self.settle()
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Cancel):
                self.page.close_tab(0); self.settle()
                self.assertEqual(self.page.attached_count, 1)
                self.assertFalse(self.page.prepare_close())
                self.assertTrue(self.page.close_veto)
            self.page.detach_current(); self.page.attach(editor); self.settle()
            self.assertEqual(self.page.attached_count, 1)
            self.assertTrue(document_is_open(editor))
            self.assertEqual(editor.current.editor.toPlainText(), 'dirty buffer')
            editor.current.editor.document().setModified(False)
            self.page.close_tab(0); self.settle()
            self.assertEqual(self.page.attached_count, 0)
            self.assertEqual(editor.service.windows, [])
            self.assertIsNone(editor.service.session.lock)

    def test_origin_controller_leaves_hosted_document_alive(self):
        from features.reading.desktop.books_controller import BooksController
        window = qt.QMainWindow(); window.setWindowTitle('Retained reader')
        window.prepare_close = lambda: True
        controller = BooksController(self.host)
        controller.windows.append(window)
        show_document(window); self.settle()
        self.assertTrue(controller.prepare_close())
        self.assertTrue(document_is_open(window))
        self.assertTrue(window.isVisible())
        self.page.closing = True
        self.assertTrue(controller.prepare_close()); self.settle()
        self.assertFalse(document_is_open(window))

    def test_epub_survives_deleted_origin_controller_and_closes_from_its_tab(self):
        from tests.mobile_runtime.books_fixture import make_book
        from features.reading.desktop.books_controller import BooksController
        from time import monotonic, sleep
        with TemporaryDirectory() as temporary:
            path = Path(temporary)/'sample.epub'; make_book(path)
            origin = qt.QWidget()
            controller = BooksController(origin)
            document = controller.open(path)
            deadline = monotonic() + 5
            while document.reader.worker is not None:
                self.assertLess(monotonic(), deadline); self.app.processEvents(); sleep(.005)
            self.assertTrue(controller.prepare_close())
            origin.deleteLater()
            self.app.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
            self.assertFalse(isValid(controller))
            self.page.records[document]['dock'].tab_header.close_button.click()
            self.settle()
            self.app.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
            self.assertEqual(self.page.count, 0)
            self.assertTrue(self.host.isVisible())

    def test_closed_main_host_does_not_reopen_when_a_standalone_document_opens(self):
        self.host.hide()
        window = qt.QMainWindow()
        show_document(window)
        self.assertTrue(window.isWindow())
        self.assertEqual(self.page.attached_count, 0)
        window.close(); window.deleteLater()

    def test_all_detached_documents_can_return_from_their_window(self):
        window = qt.QMainWindow(); window.setWindowTitle('Detached reader')
        show_document(window); self.settle()
        self.page.detach_current(); self.settle()
        self.assertEqual(self.page.attached_count, 0)
        self.assertEqual(self.page.count, 1)
        dock = self.page.records[window]['dock']
        from PySide6.QtTest import QTest
        dock.return_button.click(); self.settle()
        self.assertEqual(self.page.attached_count, 1)
        self.assertFalse(window.isWindow())
        self.assertFalse(dock.isFloating())
        self.assertNotIn('return_control', self.page.records[window])

    def test_document_tabs_drag_with_full_pane_preview_and_drop_back(self):
        from commonUtils.ui.workspaces.workspace_drag import tab_mime
        window = qt.QMainWindow(); window.setWindowTitle('Dragged reader')
        edit = qt.QLineEdit('retained'); window.setCentralWidget(edit)
        show_document(window); self.settle()
        dock = self.page.records[window]['dock']
        with patch('commonUtils.ui.workspaces.workspace_drag.qt.QDrag') as drag, \
             patch.object(qt.QCursor, 'pos', return_value=qt.QPoint(5000,5000)), \
             patch.object(qt.QApplication, 'mouseButtons', return_value=qt.Qt.MouseButton.NoButton):
            drag.return_value.exec.return_value = qt.Qt.DropAction.IgnoreAction
            self.page.workspace.drag_tab(dock)
            preview = drag.return_value.setPixmap.call_args.args[0]
            self.assertGreater(preview.width(), 300)
            self.assertGreater(preview.height(), 200)
        self.settle(); self.assertFalse(dock.is_detached)  # An ignored drag retains its owner.
        self.page.detach_current(); self.settle()
        self.assertTrue(dock.is_detached)
        point = self.page.workspace.contentsRect().center()
        mime = tab_mime(dock)
        event = qt.QDropEvent(qt.QPointF(point),qt.Qt.DropAction.MoveAction,mime,
                             qt.Qt.MouseButton.LeftButton,qt.Qt.KeyboardModifier.NoModifier)
        self.assertTrue(self.page.workspace.handle_tab_drop(self.page.workspace,event))
        self.settle(); self.assertFalse(dock.isFloating())
        self.assertEqual(edit.text(), 'retained')
        self.assertTrue(dock.tab_header.new_button.isVisible())

    def test_detached_plus_launches_document_in_its_own_container(self):
        from feature_registry.application import registry
        from feature_registry.contributions import DocumentLauncherContribution, RegisteredContribution
        first = qt.QMainWindow(); first.setWindowTitle('First')
        show_document(first); self.settle()
        self.page.detach_current(); self.settle()
        detached = self.page.records[first]['dock'].workspace
        created = []
        def new(parent):
            window = qt.QMainWindow(); window.setWindowTitle('Created here')
            created.append(window)
            return show_document(window)
        entry = RegisteredContribution('test', 'Test',
            DocumentLauncherContribution('test', 'Test editor', new, 'text', 0, new))
        with patch.object(registry, 'get_document_launchers', return_value=[entry]):
            self.page.records[first]['dock'].local_new_button.click()
            self.settle()
            chooser = detached.active_view.document
            self.assertTrue(chooser._document_chooser)
            chooser.centralWidget().editor_new_buttons['test'].click()
        self.settle()
        self.assertEqual(self.page.workspace.docks, [])
        self.assertEqual(len(detached.docks), 2)
        self.assertIs(detached.active_view.document, created[0])
        self.assertTrue(self.page.records[created[0]]['detached'])
        bar = next(bar for bar in detached.findChildren(qt.QTabBar) if bar.parent() is detached and bar.count() == 2)
        self.assertTrue(bar.isVisible())
        self.assertEqual(detached.window().windowTitle(), 'Documents: Created here')
        created[0].setWindowTitle('Renamed *'); self.settle()
        self.assertEqual(detached.window().windowTitle(), 'Documents: Renamed *')

    def test_async_session_restore_keeps_all_documents_in_originating_container(self):
        from time import monotonic, sleep
        from features.text_editor.documents.desktop.document import Document
        from features.text_editor.documents.desktop.session import document_record
        from features.text_editor.documents.desktop.service import EditorService
        from commonUtils.persistence.session import SessionStore
        first = qt.QMainWindow(); show_document(first); self.settle()
        self.page.detach_current(); self.settle()
        detached = self.page.records[first]['dock'].workspace
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            records = []
            for text in ('First recovery', 'Second recovery'):
                document = Document(); document.editor.setPlainText(text)
                records.append(document_record(document)); document.deleteLater()
            checkpoint = root/'recovery.json'
            SessionStore(checkpoint).write({'version': 1, 'documents': records, 'active': 1})
            service = EditorService(self.page, history_path=root/'recent.json', preferences_path=root/'editor.ini')
            with patch.object(service.session, 'previous', return_value=checkpoint):
                placeholder = self.page.launch_document(detached, lambda parent: service.open())
            deadline = monotonic() + 5
            while placeholder.task.busy or len(service.windows) < 2:
                self.assertLess(monotonic(), deadline)
                self.app.processEvents(); sleep(.005)
            self.settle()
            self.assertEqual(self.page.workspace.docks, [])
            self.assertEqual(len(detached.docks), 3)
            self.assertEqual({window.current.editor.toPlainText() for window in service.windows},
                             {'First recovery', 'Second recovery'})
            self.assertTrue(all(self.page.records[window]['dock'].workspace is detached for window in service.windows))
            for window in tuple(service.windows):
                window.current.editor.document().setModified(False)
                window.close()
            first.close(); self.settle()

    def test_detached_text_creation_keeps_service_alive_after_return(self):
        from features.text_editor.documents.desktop.service import EditorService
        from features.text_editor.declaration import new_document
        first = qt.QMainWindow(); show_document(first); self.settle()
        self.page.detach_current(); self.settle()
        detached = self.page.records[first]['dock'].workspace
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            service = EditorService(self.page, history_path=root/'recent.json', preferences_path=root/'editor.ini')
            self.page._text_editor_service = service
            editor = self.page.launch_document(detached, new_document); self.settle()
            self.assertIs(editor.service, service)
            self.assertIs(service.parent(), self.page)
            dock = self.page.records[editor]['dock']
            self.page.workspace.adopt(self.page.records[first]['dock']); self.settle()
            dock.return_button.click(); self.settle()
            self.assertTrue(isValid(service))
            self.assertIs(dock.workspace, self.page.workspace)
            self.assertIs(editor.service, service)
            self.assertEqual(self.page.workspace.detached_windows, [])
            editor.close(); first.close(); self.settle()

    def test_cancelled_detached_creation_preserves_document_until_container_close(self):
        window = qt.QMainWindow(); window.setCentralWidget(qt.QLineEdit('Retained'))
        show_document(window); self.settle()
        self.page.detach_current(); self.settle()
        dock = self.page.records[window]['dock']; detached = dock.workspace
        self.assertIsNone(self.page.launch_document(detached, lambda parent: None))
        self.assertEqual(detached.docks, [dock])
        self.assertIsNone(self.page._creation_workspace)
        detached.window().close(); self.settle()
        self.assertFalse(document_is_open(window))
        self.assertEqual(self.page.count, 0)
        self.assertEqual(self.page.workspace.docks, [])

    def test_readers_can_split_and_browser_tabs_keep_their_own_workspace(self):
        from commonUtils.ui.workspaces.workspace import Workspace
        from commonUtils.ui.workspaces.workspace_drag import tab_mime
        first = qt.QMainWindow(); second = qt.QMainWindow()
        show_document(first); show_document(second); self.settle()
        left = self.page.records[first]['dock']; right = self.page.records[second]['dock']
        self.page.workspace.arrange(right,'right',anchor=left); self.settle()
        self.assertLess(left.geometry().right(), right.geometry().left())
        self.assertTrue(first.isVisible() and second.isVisible())
        show_document(second); self.settle()
        self.assertFalse(self.page.workspace.tabifiedDockWidgets(right))
        browser = Workspace(lambda argument: qt.QWidget(), self.host)
        browser.add_view(); self.addCleanup(browser.deleteLater)
        mime = tab_mime(right)
        event = qt.QDropEvent(qt.QPointF(50,50),qt.Qt.DropAction.MoveAction,mime,
                             qt.Qt.MouseButton.LeftButton,qt.Qt.KeyboardModifier.NoModifier)
        self.assertFalse(browser.handle_tab_drop(browser,event))

    def test_markdown_uses_workspace_and_close_cancel_vetoes_main_close(self):
        from commonUtils.ui.markdown import open_markdown
        with TemporaryDirectory() as temporary:
            path = Path(temporary)/'note.md'; path.write_text('# A note')
            window = open_markdown(path, allow_edit=True); self.settle()
            self.assertFalse(window.isWindow())
            self.assertEqual(self.page.attached_count, 1)
            with patch.object(window.viewer, 'can_close', return_value=False):
                self.assertFalse(self.page.prepare_close())
                self.assertTrue(self.page.close_veto)
            window.close(); self.settle()

    def test_embedded_epub_keeps_its_title_and_close_action_local(self):
        from tests.mobile_runtime.books_fixture import make_book
        from features.reading.epub.reader.desktop.reader import BookWindow
        from time import monotonic, sleep
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'sample.epub'; make_book(path)
            reader = BookWindow(path)
            show_document(reader)
            deadline = monotonic() + 5
            while reader.reader.worker is not None:
                self.assertLess(monotonic(), deadline); self.app.processEvents(); sleep(.005)
            self.assertEqual(self.page.records[reader]['dock'].windowTitle(), path.name)
            self.assertIs(reader.reader.reader_window(), reader)
            reader.reader.close_reader(); self.settle()
            self.assertEqual(self.page.attached_count, 0)
            self.assertTrue(self.host.isVisible())

    def test_embedded_comic_keys_are_scoped_to_the_reader(self):
        from io import BytesIO
        from zipfile import ZipFile
        from PIL import Image
        from features.reading.comics.reader.pages import ComicPages
        from features.reading.comics.reader.desktop.window import ComicReaderWindow
        from time import monotonic, sleep
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'sample.cbz'
            output = BytesIO(); Image.new('RGB', (20, 30), 'red').save(output, 'PNG')
            with ZipFile(path, 'w') as archive:
                for index in range(3): archive.writestr(f'{index}.png', output.getvalue())
            reader = ComicReaderWindow(ComicPages(path)); show_document(reader)
            deadline = monotonic() + 5
            while reader.busy or reader.page_cache.busy:
                self.assertLess(monotonic(), deadline); self.app.processEvents(); sleep(.005)
            with patch.object(reader, 'step') as step:
                event = qt.QKeyEvent(qt.QEvent.Type.KeyPress, qt.Qt.Key.Key_Right, qt.Qt.KeyboardModifier.NoModifier)
                reader.keys.eventFilter(reader.canvas, event)
                step.assert_called_once()
                step.reset_mock()
                unrelated = qt.QLineEdit(self.host)
                self.assertFalse(reader.keys.eventFilter(unrelated, event))
                step.assert_not_called()
            reader.close()
            while isValid(reader) and (reader.busy or reader.page_cache.busy):
                self.assertLess(monotonic(), deadline); self.app.processEvents(); sleep(.005)
            self.settle()

    def test_empty_workspace_shows_cards_and_cancel_keeps_chooser_tab(self):
        from feature_registry.application import registry
        from feature_registry.contributions import DocumentLauncherContribution, RegisteredContribution
        callback = Mock(return_value=None)
        entry = RegisteredContribution('test', 'Test', DocumentLauncherContribution(
            'test', 'Test editor', callback, 'text'))
        with patch.object(registry, 'get_document_launchers', return_value=[entry]):
            self.page._refresh_choosers()
            empty = self.page.workspace._drop_target.widget()
            self.assertIn('test', empty.editor_buttons)
            self.assertNotIn('test', empty.editor_new_buttons)
            window = self.page.workspace.request_new_view(); self.settle()
            window.centralWidget().editor_buttons['test'].click(); self.settle()
            callback.assert_called_once_with(self.host)
            self.assertTrue(document_is_open(window))
            self.assertIs(self.page.workspace.active_view.document, window)
            self.assertIs(self.page.workspace.request_new_view(), window)
            self.assertEqual(len(self.page.workspace.docks), 1)
            with patch.object(registry, 'get_document_launchers', return_value=[]):
                self.page._refresh_choosers()
            self.assertNotIn('test', window.centralWidget().editor_buttons)

    def test_detached_chooser_is_reused_without_reattaching(self):
        document = qt.QMainWindow(); document.setWindowTitle('Detached')
        show_document(document)
        self.page.detach_current(); self.settle()
        workspace = self.page.records[document]['dock'].workspace
        chooser = workspace.request_new_view(); self.settle()
        self.assertIs(workspace.request_new_view(), chooser)
        self.assertIs(self.page.records[chooser]['dock'].workspace, workspace)
        self.assertEqual(self.page.workspace.docks, [])

    def test_moved_chooser_uses_current_owner_and_cancel_does_not_retire_it(self):
        from types import SimpleNamespace
        chooser = self.page.workspace.request_new_view()
        dock = self.page.records[chooser].dock
        window = self.page.workspace.detach_dock(dock)
        scope = window.workspace
        other = qt.QMainWindow()
        self.page.launch_document(scope, lambda unused: show_document(other))
        callback = Mock(return_value=None)
        with patch.object(self.page, 'document_launchers',
                          return_value={'test': SimpleNamespace(open_document=callback)}):
            chooser.centralWidget().document_requested.emit('test', False)
            callback.assert_called_once_with(window)
            self.assertTrue(document_is_open(chooser))
            result = qt.QMainWindow()
            callback.side_effect = lambda parent: show_document(result)
            chooser.centralWidget().document_requested.emit('test', False)
            self.assertIs(self.page.records[result].dock.workspace, scope)
            self.assertFalse(document_is_open(chooser))
            chooser.centralWidget().document_requested.emit('test', False)
            self.assertEqual(callback.call_count, 2)

    def test_rejected_present_preserves_owner_record_and_chooser(self):
        fixed = qt.QMainWindow()
        show_document(fixed, detached=True, allow_new_tabs=False)
        dock = self.page.records[fixed].dock
        chooser = self.page.workspace.request_new_view()
        with self.page.creation_scope(dock.workspace):
            self.assertIsNone(show_document(chooser))
        self.assertFalse(self.page.records[chooser].detached)
        self.assertIs(self.page.records[chooser].dock.workspace, self.page.workspace)
        self.assertIs(dock.workspace.active_view.document, fixed)

    def test_private_open_completion_follows_moved_chooser_and_releases_closed_origin(self):
        from threading import Event
        from types import SimpleNamespace
        from commonUtils.runtime.resources.selection import ResourceChoice
        from ui_toolkit.qt.documents.opening import editors
        for abandon in (False, True):
            chooser = self.page.workspace.request_new_view()
            dock = self.page.records[chooser].dock
            old_window = self.page.workspace.detach_dock(dock)
            self.settle()
            released, prepared = Mock(), SimpleNamespace(resources=Mock())
            choice = ResourceChoice(object(), 'test.txt', released)
            resume = Event()
            def read(*args, **kwargs):
                resume.wait(5)
                return prepared
            result = qt.QMainWindow()
            def publish(received, session, **kwargs):
                self.assertIs(received, choice)
                self.assertIs(session, prepared)
                return show_document(result)
            with patch.object(editors, 'prepare_editor', side_effect=read), \
                 patch.object(editors, 'make_private_editor', side_effect=publish) as make:
                self.page.launch_document(chooser, lambda parent: editors.open_editor_choice(choice, parent))
                if abandon:
                    old_window.close()
                else:
                    self.assertTrue(old_window.dock_to_main())
                self.wait_until(lambda: not isValid(old_window))
                resume.set()
                self.wait_until(lambda: released.called or make.called)
                if abandon:
                    released.assert_called_once()
                    prepared.resources.close.assert_called_once()
                    make.assert_not_called()
                    self.assertNotIn(result, self.page.records)
                else:
                    make.assert_called_once()
                    self.assertIs(self.page.records[result].dock.workspace, self.page.workspace)
                    self.assertFalse(document_is_open(chooser))
                    result.close()
                self.settle()

    def test_chooser_is_not_a_document_tree_entry_or_document_count(self):
        chooser = self.page.workspace.request_new_view(); self.settle()
        self.assertTrue(document_is_open(chooser))
        self.assertEqual(list(self.page.document_entries()), [])
        self.assertEqual(self.page.count, 0)
        self.assertEqual(self.page.attached_count, 0)
        real = qt.QMainWindow(); real.setWindowTitle('Real document')
        show_document(real); self.settle()
        self.assertEqual([entry[1] for entry in self.page.document_entries()], ['Real document'])
        self.assertEqual(self.page.count, 1)



class PublicCloseContractTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])

    def test_pending_owner_does_not_need_private_worker_attributes(self):
        from commonUtils.ui.document_host import CloseOutcome
        host = qt.QMainWindow()
        page = DocumentsPage(lambda: None, host)
        window = qt.QMainWindow()
        window.request_close = lambda: CloseOutcome.PENDING
        page.present(window)
        self.assertFalse(page.prepare_close())
        self.assertFalse(page.close_veto)
        window.request_close = lambda: CloseOutcome.VETOED
        self.assertFalse(page.prepare_close())
        self.assertTrue(page.close_veto)
        window.request_close = lambda: CloseOutcome.ACCEPTED
        self.assertTrue(page.prepare_close())
        host.close()
        host.deleteLater()
