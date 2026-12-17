"""Scoped Notes Library tab groups retain independent drafts and provider leases."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage
TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
from threading import Event
from time import monotonic
from unittest.mock import patch
from shiboken6 import isValid
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from commonUtils.runtime.resources.local import LocalFiles
from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary


def wait_for_cancellation(cancelled):
    deadline = monotonic() + 10
    pause = Event()
    while not cancelled():
        if monotonic() >= deadline:
            raise TimeoutError('Synthetic document worker was not cancelled')
        pause.wait(.01)


class NotesLibraryTabTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.enterContext(patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Discard))
    def opened(self, root):
        (root / '.obsidian').mkdir()
        (root / 'A.md').write_text('# A')
        (root / 'B.md').write_text('# B')
        owner = TabbedNotesLibrary(lambda: LocalFiles(root), 'Tabs')
        owner.show()
        self.addCleanup(lambda: owner.close() if isValid(owner) else None)
        self.wait_until(lambda: not owner.progress.busy)
        return owner

    def note(self, owner, path):
        child = owner.open_note(path, new_tab=True)
        self.wait_until(lambda: not child.progress.busy and child.index >= 0)
        return child

    def test_library_file_drop_opens_at_the_previewed_boundary(self):
        from types import SimpleNamespace
        from ui_toolkit.qt.documents.file_drops import add_library_paths, library_token
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'C.md').write_text('# C')
            owner = self.opened(root)
            first, second = self.note(owner, 'A.md'), self.note(owner, 'B.md')
            group = owner.document_tabs.active_group
            bar = group.tabBar()
            point = bar.tabRect(1).topLeft() + qt.QPoint(4, 8)
            mime = add_library_paths(qt.QMimeData(), library_token(owner), [('C.md', False)])
            accepted = []
            event = SimpleNamespace(source=lambda: owner.tree, mimeData=lambda: mime,
                                    position=lambda: qt.QPointF(point),
                                    possibleActions=lambda: qt.Qt.DropAction.CopyAction,
                                    setDropAction=accepted.append, accept=lambda: None,
                                    ignore=lambda: self.fail('File drop should be accepted'))
            bar.dragEnterEvent(event)
            self.assertEqual(bar.insertion.slot, 1)
            self.assertEqual(group.count(), 2)
            bar.dropEvent(event)
            self.assertFalse(bar.insertion.isVisible())
            inserted = group.widget(1)
            self.wait_until(lambda: not inserted.progress.busy and inserted.index >= 0)
            self.assertEqual(group.tabText(1), 'C.md')
            self.assertEqual([group.widget(0), group.widget(2)], [first, second])
            self.assertEqual(accepted, [qt.Qt.DropAction.CopyAction] * 2)
            owner.close()

    def test_document_pane_has_no_duplicate_library_navigator(self):
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            child = self.note(owner, 'A.md')
            self.assertIsInstance(child, qt.QWidget)
            self.assertEqual(child.breadcrumbs.entries, [('A.md', None)])
            self.assertNotIsInstance(child, qt.QMainWindow)
            for name in ('tree', 'panel_tabs', 'calendar', 'search_results', 'aux'):
                self.assertFalse(hasattr(child, name), name)
            self.assertIsNot(child.library, owner.library)
            self.assertIs(child.provider, owner.provider)
            with patch.object(owner, 'reveal_folder') as reveal:
                child.breadcrumbs.linkActivated.emit('0')
                reveal.assert_not_called()
                child.up.click()
                reveal.assert_called_once_with('')
            owner.close()

    def test_closing_tab_frames_unexpanded_note_in_files_without_selecting_it(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            nested = root / 'Deep' / 'Inner'
            nested.mkdir(parents=True)
            for index in range(60):
                (nested / f'{index:02}.md').write_text('# Note')
            owner = self.opened(root)
            owner.resize(900, 400)
            # A Recent open records no expanded folders in the sidebar.
            self.assertNotIn('Deep', owner.loaded)
            child = self.note(owner, 'Deep/Inner/30.md')
            owner.tree.clearSelection()
            with patch.object(owner.tree, 'scrollToItem', wraps=owner.tree.scrollToItem) as scroll:
                self.assertTrue(owner.document_tabs.close_tab(child, frame=True))
                self.wait_until(lambda: owner.items.get('Deep/Inner/30.md') is not None
                                and not owner.progress.busy and scroll.called)
            item = owner.items['Deep/Inner/30.md']
            self.assertTrue(owner.items['Deep'].isExpanded())
            self.assertTrue(owner.items['Deep/Inner'].isExpanded())
            scroll.assert_called_with(item, qt.QAbstractItemView.ScrollHint.PositionAtCenter)
            self.assertFalse(item.isSelected())
            self.assertEqual(owner.tree.selectedItems(), [])
            self.assertIsNone(owner.reveal_path)

    def test_direct_video_uses_full_player_without_replacing_library_tab(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'clip.mp4').write_bytes(b'fixture')
            owner = self.opened(root)
            child = self.note(owner, 'A.md')
            before = len(owner.document_tabs.documents)
            with patch('desktop.documents.catalog.open_resource') as opened:
                result = owner.open_note('clip.mp4')
                opened.assert_called_once_with(child.provider, 'clip.mp4', child)
                self.assertIs(result, opened.return_value)
            self.assertEqual(len(owner.document_tabs.documents), before)
            self.assertIs(owner.document_tabs.current, child)
            self.assertEqual(child.history[child.index], 'A.md')
            owner.close()

    def test_native_image_preview_does_not_serialize_html(self):
        from features.notes_library.files.previews import PreviewContent
        with self.temporary_directory() as directory:
            root = Path(directory)
            image = qt.QImage(2, 2, qt.QImage.Format.Format_RGB32)
            image.fill(qt.QColor('white'))
            self.assertTrue(image.save(str(root / 'image.png')))
            owner = self.opened(root)
            with patch.object(PreviewContent, 'html', side_effect=AssertionError('Native image needs no HTML')):
                child = self.note(owner, 'image.png')
                self.assertFalse(child.file_preview.browser.pixmap.isNull())
            owner.close()

    def test_browsing_reuses_active_tab_and_cancel_keeps_draft(self):
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            first = self.note(owner, 'A.md')
            self.assertIs(owner.open_note('B.md'), first)
            self.wait_until(lambda: not first.progress.busy)
            self.assertEqual(len(owner.document_tabs.documents), 1)
            self.assertEqual(first.history[first.index], 'B.md')
            self.assertEqual(owner.document_tabs.active_group.tabText(0), 'B.md')
            first.viewer.set_editing(True)
            first.viewer.set_edit_mode('source')
            first.viewer.editor.insertPlainText('Keep this draft ')
            with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Cancel):
                owner.open_note('A.md')
            self.assertEqual(first.history[first.index], 'B.md')
            self.assertIn('Keep this draft', first.viewer.editor.toPlainText())
            owner.close()

    def test_links_panel_belongs_to_its_tab_and_document_uses_available_space(self):
        from commonUtils.ui.appearance.status_line import StatusLine
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            (root / 'A.md').write_text('# A\n[B](B.md)')
            first = self.note(owner, 'A.md')
            second = self.note(owner, 'B.md')
            self.assertFalse(second.links_button.isHidden())
            navigation = second.document_controls
            self.assertEqual(navigation.indexOf(second.links_button), navigation.count() - 1)
            self.assertEqual(navigation.indexOf(second.document_actions_button), navigation.count() - 2)
            self.assertTrue(owner.controls_bar.isHidden())
            self.assertFalse(second.controls_bar.isHidden())
            second.links_button.click()
            self.wait_until(lambda: not second.connections_progress.busy)
            self.assertTrue(second.links_tree.isVisible())
            self.assertTrue(second.isAncestorOf(second.links_tree))
            self.assertEqual(second.backlinks_tree.topLevelItem(0).text(0), 'Backlinks (1)')
            owner.open_note('A.md', new_tab=True)
            self.assertTrue(first.links_panel.isHidden())
            self.assertFalse(first.links_button.isChecked())
            owner.open_note('B.md', new_tab=True)
            self.assertTrue(second.links_tree.isVisible())
            second.links_button.click()
            self.app.processEvents()
            second.viewer.status.setText('Formatted edits normalize Markdown syntax.')
            self.app.processEvents()
            self.assertLessEqual(second.viewer.status.height(), StatusLine().sizeHint().height())
            self.assertEqual(second.viewer.geometry().left(), 0)
            self.assertEqual(second.viewer.geometry().right(), second.document_stack.width() - 1)
            second.viewer.status.clear()
            self.wait_until(lambda: owner.operation_footer.height() <= 1)
            self.assertTrue(second.viewer.status.isHidden())
            self.assertLessEqual(second.operation_footer.height(), 1)
            self.assertLessEqual(owner.operation_footer.height(), 1)
            owner.close()

    def test_links_panel_keeps_its_place_for_boards_and_other_files(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            import json
            from features.notes_library.better_canvas.package import BoardArchive, new_board
            board = json.dumps(dict(nodes=[dict(id='a', type='file', file='A.md',
                                                x=0, y=0, width=100, height=100)], edges=[]))
            (root / 'Board.canvas').write_text(board)
            package = BoardArchive.from_bytes(new_board())
            (root / 'Board.bettercanvas').write_bytes(package.with_board(board.encode()).to_bytes())
            (root / 'unknown.binary').write_bytes(b'\x00binary')
            child = self.note(owner, 'A.md')
            child.links_button.click()
            self.wait_until(lambda: not child.connections_progress.busy)
            for path in ('Board.canvas', 'Board.bettercanvas', 'unknown.binary'):
                owner.open_note(path)
                self.wait_until(lambda: not child.progress.busy and not child.connections_progress.busy)
                self.assertTrue(child.links_panel.isVisible())
                self.assertTrue(child.links_button.isChecked())
                self.assertEqual(child.document_controls.indexOf(child.links_button), child.document_controls.count() - 1)
                outgoing = child.links_tree.topLevelItem(0)
                if path.endswith(('canvas', 'bettercanvas')):
                    self.assertEqual(outgoing.child(0).text(0), 'A.md')
                self.assertTrue(child.controls_bar.isVisible())
                owner.open_note('A.md')
                self.wait_until(lambda: not child.progress.busy and not child.connections_progress.busy)
                self.assertTrue(child.links_tree.isVisible())
                self.assertTrue(child.links_button.isVisible())
                self.assertTrue(child.controls_bar.isVisible())
                self.assertEqual(child.links_tree.topLevelItem(0).text(0), '2 words · 3 characters')
            owner.close()

    def test_background_note_and_reactivated_tab_refresh_their_own_links(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            (root / 'C.md').write_text('# C\n[B](B.md)')
            first = self.note(owner, 'A.md')
            first.links_button.click()
            self.wait_until(lambda: not first.connections_progress.busy)
            self.note(owner, 'B.md')
            first.open_note('C.md')
            self.wait_until(lambda: not first.progress.busy and not first.connections_progress.busy)
            self.assertFalse(first.isVisible())
            self.assertEqual(first.links_tree.topLevelItem(1).text(0), 'Outgoing links (1)')
            (root / 'C.md').write_text('# C\n[Missing](Missing.md)')
            owner.open_note('C.md', new_tab=True)
            self.wait_until(lambda: not first.connections_progress.busy)
            self.assertEqual(first.links_tree.topLevelItem(1).text(0), 'Outgoing links (0)')
            self.assertEqual(first.links_tree.topLevelItem(2).child(0).text(0), 'Missing.md')
            owner.close()

    def test_library_mutation_refreshes_connections_in_other_tabs(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            (root / 'A.md').write_text('# A\n[B](B.md)')
            first = self.note(owner, 'A.md')
            first.links_button.click()
            self.wait_until(lambda: not first.connections_progress.busy)
            second = self.note(owner, 'B.md')
            owner.move_entry('B.md', 'Renamed.md')
            self.wait_until(lambda: not owner.progress.busy and not second.progress.busy
                            and not first.connections_progress.busy)
            # The move repairs A's link, and A's Links panel follows it.
            self.assertEqual((root / 'A.md').read_text(), '# A\n[B](./Renamed.md)')
            self.assertEqual(first.links_tree.topLevelItem(1).text(0), 'Outgoing links (1)')
            self.assertEqual(first.links_tree.topLevelItem(1).child(0).text(0), 'Renamed.md')
            owner.close()

    def test_saved_links_refresh_backlinks_in_another_split_group(self):
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            first = self.note(owner, 'A.md')
            first.links_button.click()
            self.wait_until(lambda: not first.connections_progress.busy)
            second = self.note(owner, 'B.md')
            tabs = owner.document_tabs
            self.assertTrue(tabs.move(second, tabs.active_group, 'right'))
            second.viewer.set_editing(True)
            second.viewer.set_edit_mode('source')
            second.viewer.editor.selectAll()
            second.viewer.editor.insertPlainText('# B\n[A](A.md)')
            second.save_current_document()
            self.wait_until(lambda: not second.progress.busy and not first.connections_progress.busy)
            self.assertTrue(first.links_tree.isVisible())
            self.assertEqual(first.backlinks_tree.topLevelItem(0).text(0), 'Backlinks (1)')
            self.assertEqual(first.backlinks_tree.topLevelItem(0).child(0).text(0), 'B.md')
            owner.close()

    def lend_pdf_reader(self, lent):
        """Reading lends its PDF reader when it starts; without it PDFs preview as page images."""
        from services.documents import embedded_readers
        from features.reading.pdf.embedding import install
        embedded_readers.withdraw('pdf', 'desktop')
        if lent:
            install()
        self.addCleanup(embedded_readers.withdraw, 'pdf', 'desktop')

    def test_pdf_previews_as_a_page_image_when_no_reader_is_lent(self):
        self.lend_pdf_reader(False)
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            writer = qt.QPdfWriter(str(root / 'Document.pdf'))
            painter = qt.QPainter(writer)
            painter.drawText(20, 40, 'First page')
            painter.end()
            del writer
            child = self.note(owner, 'A.md')
            self.assertIs(owner.open_note('Document.pdf'), child)
            self.wait_until(lambda: not child.progress.busy)
            self.assertIsNone(child.file_preview.reader)
            self.assertIs(child.file_preview.browser.currentWidget(), child.file_preview.browser.scroll)

    def test_images_pdf_and_unknown_files_remain_in_same_library_tab(self):
        self.lend_pdf_reader(True)
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            image = qt.QImage(32, 24, qt.QImage.Format.Format_RGB32)
            image.fill(qt.QColor('red'))
            image.save(str(root / 'Image.png'))
            writer = qt.QPdfWriter(str(root / 'Document.pdf'))
            painter = qt.QPainter(writer)
            painter.drawText(20, 40, 'First page')
            writer.newPage()
            painter.drawText(20, 40, 'Second page')
            painter.end()
            del writer
            (root / 'Unknown.binary').write_bytes(b'\x00binary')
            child = self.note(owner, 'A.md')
            with patch('desktop.documents.catalog.open_resource', side_effect=AssertionError('Must remain inside library')):
                for path in ('Image.png', 'Document.pdf', 'Unknown.binary', 'B.md'):
                    self.assertIs(owner.open_note(path), child)
                    self.wait_until(lambda: not child.progress.busy)
                    self.assertEqual(child.history[child.index], path, child.viewer.status.text())
                    self.assertEqual(len(owner.document_tabs.documents), 1)
                    self.assertEqual(child.document_resource_path, root / path)
                    if path != 'B.md':
                        self.assertIs(child.document_stack.currentWidget(), child.file_preview)
                        if path == 'Document.pdf':
                            self.assertEqual(child.file_preview.preview.count, 2)
                            pdf = child.file_preview.pdf
                            bar = pdf.verticalScrollBar()
                            child.file_preview.show_page(1)
                            self.assertEqual(child.file_preview.index, 1)
                            boundary = bar.value()
                            self.assertGreater(boundary, 30)
                            for offset in (25, 50, 20):
                                bar.setValue(boundary - offset)
                                self.assertEqual(bar.value(), boundary - offset)
                            child.file_preview.show_page(0)
                            self.assertEqual(child.file_preview.index, 0)
                            # The page field goes to a typed page.
                            pager = child.file_preview.pager
                            self.assertIs(pager.parentWidget(), child.file_preview.footer)
                            self.assertTrue(pager.isVisibleTo(child))
                            self.assertEqual((pager.number.text(), pager.total.text()), ('1', 'of 2'))
                            pager.number.setText('2')
                            pager.number.editingFinished.emit()
                            self.assertEqual(child.file_preview.index, 1)
                            self.assertEqual(pager.number.validator().validate('x', 0)[0],
                                             qt.QValidator.State.Invalid)
                            zoom = child.file_preview.zoom
                            self.assertTrue(child.file_preview.footer.isVisibleTo(child))
                            self.assertTrue(zoom.page.isChecked())
                            zoom.zoom(1.0)
                            zoom.step(1)
                            self.assertEqual(zoom.level.text(), '110%')
                            zoom.width.click()
                            self.assertTrue(zoom.width.isChecked())
                            self.assertFalse(zoom.page.isChecked())
                        if path == 'Image.png':
                            self.assertIn('data:image/png', child.file_preview.browser.toHtml())
                            self.assertFalse(child.file_preview.browser.pixmap.isNull())
            owner.close()

    def test_extensionless_file_links_keep_exact_filename_priority(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            (root / 'LICENSE').write_text('License text')
            (root / 'LICENSE.md').write_text('# Markdown license')
            self.assertEqual(owner.library.link('A.md', 'LICENSE')[0], 'LICENSE')
            self.assertEqual(owner.library.link('A.md', 'B')[0], 'B.md')
            child = self.note(owner, 'A.md')
            child.open_note('LICENSE', resolve_link=True)
            self.wait_until(lambda: not child.progress.busy)
            self.assertEqual(child.history[child.index], 'LICENSE')
            self.assertIs(child.document_stack.currentWidget(), child.file_preview)
            owner.close()

    def test_history_shortcuts_follow_document_controls_across_markdown_and_text(self):
        import sys
        from PySide6.QtTest import QTest
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            (root / 'plain.txt').write_text('Plain text')
            first = self.note(owner, 'A.md')
            child = self.note(owner, 'B.md')
            tabs = owner.document_tabs
            self.assertTrue(tabs.move(first, tabs.active_group, 'right'))
            self.assertIs(owner.open_note('B.md', new_tab=True), child)
            owner.open_note('A.md')
            self.wait_until(lambda: not child.progress.busy)
            owner.activateWindow()

            def press(widget, key, expected):
                if self.app.platformName() == 'cocoa':
                    from tests.support.cocoa_menus import CocoaMenus
                    CocoaMenus().foreground()
                    owner.raise_()
                    owner.activateWindow()
                self.app.setActiveWindow(owner)
                widget.setFocus()
                self.wait_until(lambda: self.app.focusWidget() is widget)
                if sys.platform == 'darwin':
                    bracket = qt.Qt.Key.Key_BracketLeft if key == qt.Qt.Key.Key_Left else qt.Qt.Key.Key_BracketRight
                    QTest.keyClick(widget, bracket, qt.Qt.KeyboardModifier.ControlModifier)
                else:
                    QTest.keyClick(widget, key, qt.Qt.KeyboardModifier.AltModifier)
                self.wait_until(lambda: not child.progress.busy)
                self.assertEqual(child.history[child.index], expected)
                self.assertEqual(first.history, ['A.md'])

            press(child.viewer.browser, qt.Qt.Key.Key_Left, 'B.md')
            press(child.viewer.browser, qt.Qt.Key.Key_Right, 'A.md')
            owner.open_note('plain.txt')
            self.wait_until(lambda: not child.progress.busy)
            press(child.text_document.editor, qt.Qt.Key.Key_Left, 'A.md')
            press(child.viewer.browser, qt.Qt.Key.Key_Right, 'plain.txt')
            self.assertIs(child.document_stack.currentWidget(), child.text_document)
            owner.close()

    def test_loading_tab_restores_cancel_footer_and_clears_previous_projection(self):
        from threading import Event
        from features.notes_library.core.library import NotesLibrary
        from commonUtils.runtime.operations import OperationCancelled
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            first = self.note(owner, 'A.md')
            started, release = Event(), Event()
            original = NotesLibrary.load_note
            def read(library, path, *, cancelled, **kwargs):
                if path == 'B.md':
                    started.set()
                    while not release.wait(.01):
                        if cancelled():
                            raise OperationCancelled()
                return original(library, path, cancelled=cancelled, **kwargs)
            with patch.object(NotesLibrary, 'load_note', read):
                second = owner.open_note('B.md', new_tab=True)
                try:
                    self.wait_until(started.is_set)
                    group = owner.document_tabs.active_group
                    group.setCurrentWidget(first)
                    self.assertTrue(second.operation_footer.isHidden())
                    group.setCurrentWidget(second)
                    self.assertTrue(second.progress.isVisible())
                    self.assertFalse(first.operation_footer.isVisible())
                    self.assertEqual(owner.history, [])
                    self.assertEqual(owner.index, -1)
                    self.assertIsNone(owner.document_resource_path)
                    second.progress.cancel_button.click()
                    self.wait_until(lambda: not second.progress.busy)
                finally:
                    release.set()
                    self.wait_until(lambda: not second.progress.busy)
            self.assertTrue(owner.document_tabs.close_tab(second))
            self.assertEqual(owner.history, ['A.md'])
            self.assertTrue(owner.document_tabs.close_tab(first))
            self.assertEqual(owner.history, [])
            self.assertEqual(owner.index, -1)
            self.assertIsNone(owner.document_resource_path)
            self.assertFalse(owner.save_current_document())
            owner.close()

    def test_moving_dirty_source_retains_selection_scroll_and_navigation(self):
        self.enterContext(patch('features.notes_library.document.desktop.autosave.autosaves', return_value=False))
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            (root / 'C.md').write_text('a line of markdown\n' * 300)
            first = self.note(owner, 'A.md')
            self.note(owner, 'B.md')
            owner.open_note('A.md', new_tab=True)
            owner.open_note('C.md')
            self.wait_until(lambda: first.index == 1 and not first.progress.busy)
            first.viewer.set_editing(True)
            first.viewer.set_edit_mode('source')
            editor = first.viewer.editor
            cursor = editor.textCursor()
            cursor.setPosition(1700)
            editor.setTextCursor(cursor)
            editor.insertPlainText('draft ')
            cursor = editor.textCursor()
            cursor.setPosition(1690, qt.QTextCursor.MoveMode.KeepAnchor)
            editor.setTextCursor(cursor)
            editor.verticalScrollBar().setValue(75)
            editor.setFocus()
            scroll = editor.verticalScrollBar().value()
            self.assertGreater(scroll, 0)
            tabs = owner.document_tabs
            group = tabs.active_group
            self.assertTrue(tabs.move(first, group, 'right'))
            self.app.processEvents()
            self.assertIs(tabs.current, first)
            self.assertIs(first.viewer.editor, editor)
            self.assertEqual((editor.textCursor().anchor(), editor.textCursor().position()), (1706, 1690))
            self.assertEqual(editor.verticalScrollBar().value(), scroll)
            self.assertEqual(first.history, ['A.md', 'C.md'])
            self.assertEqual(owner.history, first.history)
            self.assertIn('draft ', editor.toPlainText())
            self.assertTrue(first.property('workspace_tab_dirty'))
            with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Cancel):
                self.assertFalse(tabs.close_tab(first))
            self.assertEqual(tabs.groups, [group, tabs.documents[first]['group']])
            self.assertIs(tabs.current, first)

    def test_pending_read_moves_with_its_pane_and_refuses_close_until_idle(self):
        from features.notes_library.core.library import NotesLibrary
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            first = self.note(owner, 'A.md')
            started, release = Event(), Event()
            original = NotesLibrary.load_note

            def read(library, path, **kwargs):
                if path == 'B.md':
                    started.set()
                    if not release.wait(8):
                        raise TimeoutError('Test read was never released')
                return original(library, path, **kwargs)

            tabs = owner.document_tabs
            with patch.object(NotesLibrary, 'load_note', read):
                second = owner.open_note('B.md', new_tab=True)
                try:
                    self.wait_until(started.is_set)
                    self.assertTrue(tabs.move(second, tabs.active_group, 'right'))
                    group = tabs.documents[second]['group']
                    self.assertIs(group.currentWidget(), second)
                    self.assertFalse(second.operation_footer.isHidden())
                    self.assertTrue(first.operation_footer.isHidden())
                    self.assertFalse(tabs.close_tab(second))
                    self.assertIs(group.currentWidget(), second)
                    self.assertFalse(tabs.move(second, tabs.groups[0]))
                    self.assertTrue(isValid(second))
                finally:
                    release.set()
                    self.wait_until(lambda: not second.progress.busy)
            self.wait_until(lambda: second not in tabs.documents)
            self.assertEqual(len(tabs.groups), 1)
            self.assertIs(tabs.current, first)

    def test_navigation_and_loading_footer_follow_active_document(self):
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            first = self.note(owner, 'A.md')
            second = self.note(owner, 'B.md')
            self.assertTrue(owner.navigation.isHidden())
            self.assertEqual(second.document_controls.indexOf(second.navigation), 0)
            self.assertGreaterEqual(second.viewer.toolbar.indexOf(second.save_button), 0)
            self.assertFalse(second.back.isHidden())
            self.assertFalse(first.back.isEnabled())
            self.assertFalse(second.back.isEnabled())
            self.assertIs(second.operation_footer.parentWidget(), owner.operation_footer)
            self.assertTrue(first.operation_footer.isHidden())
            self.assertFalse(second.operation_footer.isHidden())
            self.assertIs(owner.open_note('A.md'), second)
            self.wait_until(lambda: not second.progress.busy)
            self.assertEqual(second.history, ['B.md', 'A.md'])
            second.back.click()
            self.wait_until(lambda: not second.progress.busy)
            self.assertIs(owner.document_tabs.current, second)
            self.assertEqual(second.history[second.index], 'B.md')
            self.assertEqual(first.history, ['A.md'])
            self.assertFalse(first.back.isEnabled())
            self.assertTrue(second.forward.isEnabled())
            second.forward.click()
            self.wait_until(lambda: not second.progress.busy)
            self.assertEqual(second.history[second.index], 'A.md')
            second.back.click()
            self.wait_until(lambda: not second.progress.busy)
            self.assertTrue(owner.document_tabs.close_tab(first))
            self.app.processEvents()
            self.assertFalse(second.operation_footer.isHidden())
            from threading import Event
            from commonUtils.runtime.operations import OperationCancelled
            started = Event()
            def lookup(*args, cancelled, **kwargs):
                started.set()
                wait_for_cancellation(cancelled)
                raise OperationCancelled()
            with patch.object(second.library, 'link', side_effect=lookup):
                second.open_note('Missing', resolve_link=True)
                self.wait_until(started.is_set)
                self.assertTrue(second.progress.isVisible())
                self.assertGreater(second.progress.mapTo(owner, qt.QPoint()).y(),
                                   owner.split.geometry().bottom())
                self.assertGreater(second.progress.width(), owner.split.width() * .9)
                second.progress.cancel_button.click()
                self.wait_until(lambda: not second.progress.busy)
            self.assertEqual(second.history[second.index], 'B.md')
            self.assertTrue(second.progress.isHidden())
            owner.close()

    def test_data_view_loading_uses_bottom_footer_and_follows_active_tab(self):
        from threading import Event
        from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.desktop.views import DesktopViews
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            first = self.note(owner, 'A.md')
            second = self.note(owner, 'B.md')
            views = second.viewer.data_views = DesktopViews(second.viewer)
            started = Event()
            def read(report, cancelled):
                started.set()
                wait_for_cancellation(cancelled)
            views.progress.start(read, message='Reading data view files…')
            try:
                self.wait_until(started.is_set)
                self.app.processEvents()
                self.assertTrue(views.progress.isVisible())
                self.assertGreater(views.progress.mapTo(owner, qt.QPoint()).y(),
                                   owner.split.geometry().bottom())
                self.assertGreater(views.progress.width(), owner.split.width() * .9)
                group = owner.document_tabs.active_group
                group.setCurrentWidget(first)
                self.app.processEvents()
                self.assertFalse(views.progress.isVisible())
                group.setCurrentWidget(second)
                self.app.processEvents()
                self.assertTrue(views.progress.isVisible())
                views.progress.cancel_button.click()
                self.wait_until(lambda: not views.progress.busy)
                self.assertTrue(views.progress.isHidden())
            finally:
                views.progress.request_cancel()
                self.wait_until(lambda: not views.progress.busy)
            self.assertTrue(owner.document_tabs.close_tab(second))
            self.app.processEvents()
            owner.close()

    def test_concurrent_loading_and_notice_share_one_footer_row(self):
        from threading import Event
        from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.desktop.views import DesktopViews
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            child = self.note(owner, 'A.md')
            viewer = child.viewer
            viewer.set_editing(True)
            viewer.set_editing(False)
            self.assertEqual(viewer.status.text(), '')
            views = viewer.data_views = DesktopViews(viewer)
            started = Event()
            def read(report, cancelled):
                started.set()
                wait_for_cancellation(cancelled)
            views.progress.start(read, message='Reading data view files…')
            try:
                self.wait_until(started.is_set)
                self.app.processEvents()
                row_height = owner.operation_footer.height()
                notice = 'Cannot save note: storage is read-only. ' * 12
                viewer.status.setText(notice)
                viewer.page_loading.show()
                self.app.processEvents()
                self.assertEqual(owner.operation_footer.height(), row_height)
                self.assertTrue(viewer.status.isVisible())
                self.assertEqual(viewer.status.toolTip(), notice)
                self.assertEqual(viewer.status.accessibleDescription(), notice)
                for widget in (viewer.status, viewer.page_loading, views.progress):
                    self.assertTrue(widget.isVisible())
                    self.assertGreater(widget.width(), 0)
                    self.assertLessEqual(widget.height(), row_height)
                self.assertTrue(views.progress.cancel_button.isVisible())
                self.assertTrue(views.progress.cancel_button.isEnabled())
                views.progress.cancel_button.click()
                self.wait_until(lambda: not views.progress.busy)
                self.assertTrue(views.progress.isHidden())
                self.assertTrue(viewer.status.isVisible())
            finally:
                views.progress.request_cancel()
                self.wait_until(lambda: not views.progress.busy)
                viewer.page_loading.hide()
                viewer.status.clear()
            self.wait_until(lambda: owner.operation_footer.height() <= 1)
            owner.close()

    def test_markdown_render_progress_uses_bottom_footer(self):
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            child = self.note(owner, 'A.md')
            viewer = child.viewer
            def render(url, scroll=None):
                self.app.processEvents()
                self.assertTrue(viewer.page_loading.isVisible())
                self.assertGreater(viewer.page_loading.mapTo(owner, qt.QPoint()).y(),
                                   owner.split.geometry().bottom())
                self.assertLessEqual(viewer.page_loading.width(), 140)
                return True
            with patch.object(viewer, '_render_page', side_effect=render):
                self.assertTrue(viewer._render(qt.QUrl.fromLocalFile(str(Path(directory) / 'A.md'))))
            self.assertTrue(viewer.page_loading.isHidden())
            owner.close()

    def test_status_messages_follow_split_focus_at_workspace_bottom(self):
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            first = self.note(owner, 'A.md')
            second = self.note(owner, 'B.md')
            tabs = owner.document_tabs
            self.assertTrue(tabs.move(second, tabs.active_group, 'right'))
            first.viewer.status.setText('First document notice')
            second.viewer.status.setText('Second document notice')
            for child, other in ((first, second), (second, first)):
                tabs.activate(tabs.documents[child]['group'])
                self.app.processEvents()
                self.assertTrue(child.viewer.status.isVisible())
                self.assertFalse(other.viewer.status.isVisible())
                self.assertGreater(child.viewer.status.mapTo(owner, qt.QPoint()).y(),
                                   owner.split.geometry().bottom())
            self.assertTrue(tabs.close_tab(second))
            self.app.processEvents()
            self.assertTrue(first.viewer.status.isVisible())
            self.assertTrue(tabs.close_tab(first))
            self.wait_until(lambda: owner.operation_footer.height() <= 1)
            owner.close()

    def test_source_save_progress_uses_bottom_footer_and_follows_active_tab(self):
        from threading import Event
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            first = self.note(owner, 'A.md')
            (root / 'source.py').write_text('original = True\n')
            second = self.note(owner, 'source.py')
            editor = second.text_document
            editor.editor.setPlainText('saved = True\n')
            started, release = Event(), Event()
            save = editor.resource.save
            def write(*args, **kwargs):
                started.set()
                release.wait(5)
                return save(*args, **kwargs)
            with patch.object(editor.resource, 'save', side_effect=write):
                try:
                    self.assertTrue(editor.save())
                    self.wait_until(started.is_set)
                    self.app.processEvents()
                    self.assertTrue(editor.operation.isVisible())
                    self.assertGreater(editor.operation.mapTo(owner, qt.QPoint()).y(),
                                       owner.split.geometry().bottom())
                    self.assertGreater(editor.operation.width(), owner.split.width() * .9)
                    group = owner.document_tabs.active_group
                    group.setCurrentWidget(first)
                    self.app.processEvents()
                    self.assertFalse(editor.operation.isVisible())
                    group.setCurrentWidget(second)
                    self.app.processEvents()
                    self.assertTrue(editor.operation.isVisible())
                finally:
                    release.set()
                    self.wait_until(lambda: not editor.busy)
            self.assertTrue(editor.operation.isHidden())
            self.assertEqual((root / 'source.py').read_text(), 'saved = True\n')
            self.assertFalse(editor.dirty)
            self.app.processEvents()
            self.assertEqual(editor.status.text(), 'Saved.')
            self.assertGreater(editor.status.mapTo(owner, qt.QPoint()).y(),
                               owner.split.geometry().bottom())
            owner.open_note('B.md')
            self.wait_until(lambda: not second.progress.busy)
            self.app.processEvents()
            self.assertTrue(editor.status.isHidden())
            owner.close()

    def test_each_split_tab_keeps_history_and_parent_folder(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            (root / 'Folder').mkdir()
            (root / 'Folder/C.md').write_text('# C')
            (root / 'D.md').write_text('# D')
            first = self.note(owner, 'A.md')
            owner.open_note('Folder/C.md')
            self.wait_until(lambda: not first.progress.busy)
            second = self.note(owner, 'B.md')
            owner.open_note('D.md')
            self.wait_until(lambda: not second.progress.busy)
            tabs = owner.document_tabs
            tabs.move(second, tabs.active_group, 'right')
            self.assertEqual(first.history, ['A.md', 'Folder/C.md'])
            self.assertEqual(second.history, ['B.md', 'D.md'])
            first.back.click()
            self.wait_until(lambda: not first.progress.busy)
            self.assertEqual(first.history[first.index], 'A.md')
            self.assertEqual(second.history[second.index], 'D.md')
            self.assertTrue(first.forward.isEnabled())
            self.assertFalse(second.forward.isEnabled())
            first.forward.click()
            self.wait_until(lambda: not first.progress.busy)
            with patch.object(owner, 'reveal_folder') as reveal:
                first.up.click()
                reveal.assert_called_once_with('Folder')
            self.assertIs(tabs.current, first)
            second.back.click()
            self.wait_until(lambda: not second.progress.busy)
            self.assertEqual(second.history[second.index], 'B.md')
            self.assertEqual(first.history[first.index], 'Folder/C.md')
            tabs.activate(tabs.documents[second]['group'])
            self.assertIs(owner.open_note('A.md'), second)
            self.wait_until(lambda: not second.progress.busy)
            self.assertEqual(second.history, ['B.md', 'A.md'])
            self.assertFalse(second.forward.isEnabled())
            self.assertEqual(first.history, ['A.md', 'Folder/C.md'])
            owner.close()

    def test_folder_toggle_switches_between_collapse_and_expand_all(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Folder/Inner').mkdir(parents=True)
            (root / 'Folder/Inner/C.md').write_text('# C')
            owner = self.opened(root)
            toggle = owner.collapse_button
            # The tree starts with the top-level folders closed (no library-root row).
            self.assertEqual(toggle.accessibleName(), 'Expand all folders')
            layout = owner.note_controls.layout()
            self.assertEqual(layout.indexOf(owner.neural_view_button), layout.indexOf(toggle) + 1)
            toggle.click()
            # Expand all lists unloaded folders until every level is open.
            self.wait_until(lambda: 'Folder/Inner' in owner.loaded and not owner.progress.busy)
            self.assertTrue(owner.items['Folder'].isExpanded())
            self.assertTrue(owner.items['Folder/Inner'].isExpanded())
            self.assertIn('Folder/Inner/C.md', owner.items)
            self.assertEqual(toggle.accessibleName(), 'Collapse all folders')
            owner.items['Folder/Inner'].setExpanded(False)
            self.assertEqual(toggle.accessibleName(), 'Collapse all folders')
            toggle.click()
            self.assertEqual(toggle.accessibleName(), 'Expand all folders')
            self.assertFalse(any(item.isExpanded() for item in owner.folder_items()))
            owner.close()

    def test_neural_view_is_a_history_entry_of_the_active_tab(self):
        from features.notes_library.core.documents import NEURAL_VIEW_ENTRY
        with self.temporary_directory() as directory:
            self.enterContext(patch.dict('os.environ', {'COMMONUTILS_STORAGE_ROOT': str(Path(directory) / 'storage')}))
            owner = self.opened(Path(directory))
            first = self.note(owner, 'A.md')
            second = self.note(owner, 'B.md')
            tabs = owner.document_tabs
            tabs.move(second, tabs.active_group, 'right')
            left = tabs.documents[first]['group']
            tabs.activate(left)
            owner.neural_view_button.click()
            # The Neural view opens in the active tab like any document; the other group stays.
            self.assertIs(tabs.current, first)
            self.assertEqual(first.history, ['A.md', NEURAL_VIEW_ENTRY])
            graph = owner.neural_view
            self.assertIs(graph, first.neural_view_page)
            self.assertIs(first.document_stack.currentWidget(), graph)
            self.assertEqual(left.tabText(left.indexOf(first)), 'Neural view')
            self.assertEqual(first.breadcrumbs.entries, [('Neural view', None)])
            self.assertIs(tabs.documents[second]['group'].currentWidget(), second)
            # The shared header: history on the left, Neural view controls on the right.
            self.assertTrue(first.controls_bar.isVisible())
            self.assertTrue(first.navigation.isVisibleTo(first.controls_bar))
            self.assertTrue(graph.controls.isVisibleTo(first.controls_bar))
            self.assertEqual([b.text() for b in graph.controls.panels.values()], ['Nodes', 'Settings'])
            self.assertTrue(first.back.isEnabled())
            self.assertFalse(first.forward.isEnabled())
            self.assertFalse(first.up.isEnabled())
            self.assertFalse(owner.up.isEnabled())
            graph.actions('[{"kind": "panel", "path": "settings"}]')
            self.assertEqual([b.isChecked() for b in graph.controls.panels.values()], [False, True])
            # Count, notices, the selection and the view buttons share the window's bottom row.
            row = graph.footer
            self.assertTrue(owner.operation_footer.isAncestorOf(row))
            self.assertTrue(row.isVisible())
            self.assertEqual([b.text() for b in graph.view_controls.values()], ['−', '+', 'Fit'])
            self.assertLessEqual(row.mapTo(owner, qt.QPoint()).x(), owner.split.mapTo(owner, qt.QPoint()).x())
            self.wait_until(lambda: graph.page.loadFinished and graph.ready, timeout=15)
            result = []
            graph.page.runJavaScript(
                "getComputedStyle(document.querySelector('footer')).display + '/' + "
                "getComputedStyle(document.getElementById('notice')).display", 0, result.append)
            self.wait_until(lambda: bool(result), timeout=5)
            self.assertEqual(result[0], 'none/none')
            graph.actions('[{"kind": "count", "path": "2 nodes · 0 links"}, {"kind": "notice", "path": ""}]')
            self.assertEqual(graph.status.text(), '2 nodes · 0 links')
            graph.actions('[{"kind": "notice", "path": "Refreshing library…"}]')
            self.assertEqual(graph.status.text(), 'Refreshing library…')
            graph.actions('[{"kind": "selection", "path": "B.md", "title": "B.md", "open": true}]')
            self.assertTrue(graph.selection.isVisibleTo(row))
            self.assertTrue(graph.open_button.isVisibleTo(row))
            graph.actions('[{"kind": "selection", "path": "", "title": "", "open": false}]')
            self.assertFalse(graph.open_button.isVisibleTo(row))
            # Opening a file from the Neural view adds it after the Neural view.
            first.open_note('B.md')
            self.wait_until(lambda: not first.progress.busy and first.index == 2)
            self.assertEqual(first.history, ['A.md', NEURAL_VIEW_ENTRY, 'B.md'])
            self.assertIsNone(first.neural_view_page)
            self.assertFalse(isValid(graph) and graph.isVisible())
            self.assertEqual(left.tabText(left.indexOf(first)), 'B.md')
            first.back.click()
            self.assertIs(first.document_stack.currentWidget(), first.neural_view_page)
            self.assertEqual(first.index, 1)
            self.assertTrue(first.forward.isEnabled())
            first.forward.click()
            self.wait_until(lambda: not first.progress.busy and first.index == 2)
            self.assertIsNone(first.neural_view_page)
            self.assertEqual(first.history[first.index], 'B.md')
            # Choosing the Neural view again from a file adds a new entry.
            owner.neural_view_button.click()
            self.assertEqual(first.history, ['A.md', NEURAL_VIEW_ENTRY, 'B.md', NEURAL_VIEW_ENTRY])
            # Closing the tab closes its graph with it.
            left.tabCloseRequested.emit(left.indexOf(first))
            self.wait_until(lambda: first not in tabs.documents)
            self.assertIsNone(owner.neural_view)
            owner.close()

    def test_neural_view_without_documents_opens_its_own_tab(self):
        with self.temporary_directory() as directory:
            self.enterContext(patch.dict('os.environ', {'COMMONUTILS_STORAGE_ROOT': str(Path(directory) / 'storage')}))
            owner = self.opened(Path(directory))
            tabs = owner.document_tabs
            owner.neural_view_button.click()
            self.wait_until(lambda: owner.neural_view is not None)
            child = tabs.current
            self.assertIs(tabs.currentWidget(), tabs.splitter)
            self.assertFalse(child.back.isEnabled())
            group = tabs.documents[child]['group']
            self.assertEqual(group.tabText(group.indexOf(child)), 'Neural view')
            group.tabCloseRequested.emit(group.indexOf(child))
            self.wait_until(lambda: tabs.currentWidget() is owner.welcome)
            owner.close()

    def test_independent_drafts_scoped_groups_and_cancelled_close(self):
        # The prompt path, as on storage that cannot autosave.
        self.enterContext(patch('features.notes_library.document.desktop.autosave.autosaves', return_value=False))
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            from desktop.browser.location_context import document_title
            self.assertEqual(owner.windowTitle(), root.name)
            first = self.note(owner, 'A.md')
            self.assertEqual(document_title(owner), root.name)
            first.viewer.set_editing(True)
            first.viewer.set_edit_mode('source')
            first.viewer.editor.insertPlainText('Unsaved A ')
            with patch.object(qt.QMessageBox, 'warning', side_effect=AssertionError('Switching tabs must retain drafts')):
                second = self.note(owner, 'B.md')
            self.assertIn('Unsaved A', first.viewer.editor.toPlainText())
            tabs = owner.document_tabs
            group = tabs.active_group
            self.assertTrue(tabs.move(second, group, 'right'))
            self.assertEqual(len(tabs.groups), 2)
            self.assertEqual(tabs.groups[0].widget(0), first)
            self.assertEqual(tabs.groups[1].widget(0), second)
            self.assertIs(owner.open_note('A.md', new_tab=True), first)
            self.assertIs(tabs.current, first)
            with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Cancel):
                self.assertFalse(tabs.close_tab(first))
            self.assertIn(first, tabs.documents)
            from PySide6.QtTest import QTest
            owner.activateWindow()
            first.viewer.editor.setFocus()
            self.app.processEvents()
            self.assertIs(self.app.focusWidget(), first.viewer.editor)
            combination = first.save_action.shortcut()[0]
            QTest.keyClick(first.viewer.editor, combination.key(), combination.keyboardModifiers())
            self.wait_until(lambda: not first.progress.busy)
            self.assertIn('Unsaved A', (root / 'A.md').read_text(),
                          (first.save_action.shortcut().toString(), first.save_action.isEnabled(), self.app.activeWindow()))
            self.assertTrue(tabs.close_tab(first))
            self.assertNotIn(first, tabs.documents)
            owner.close()

    def test_mutations_preserve_each_tabs_history_occurrences_and_identity(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            first = self.note(owner, 'A.md')
            for path in ('B.md', 'A.md'):
                owner.open_note(path)
                self.wait_until(lambda: not first.progress.busy)
            second = self.note(owner, 'B.md')
            for path in ('A.md', 'B.md'):
                owner.open_note(path)
                self.wait_until(lambda: not second.progress.busy)
            tabs = owner.document_tabs
            def settled():
                return not owner.progress.busy and all(not child.progress.busy for child in tabs.documents)
            owner.move_entry('A.md', 'Renamed.md')
            self.wait_until(settled)
            self.assertEqual(set(tabs.documents), {first, second})
            self.assertEqual(first.history, ['Renamed.md', 'B.md', 'Renamed.md'])
            self.assertEqual(first.index, 2)
            self.assertEqual(second.history, ['B.md', 'Renamed.md', 'B.md'])
            self.assertEqual(second.index, 2)
            first.back.click()
            self.wait_until(settled)
            self.assertEqual(first.history[first.index], 'B.md')
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes):
                owner.delete_entry('Renamed.md')
                self.wait_until(settled)
            self.assertEqual(first.history, ['B.md'])
            self.assertEqual(first.index, 0)
            self.assertEqual(second.history, ['B.md', 'B.md'])
            self.assertEqual(second.index, 1)
            second.back.click()
            self.wait_until(settled)
            self.assertEqual(second.index, 0)
            self.assertTrue(second.forward.isEnabled())
            owner.move_entry('B.md', 'Moved.md')
            self.wait_until(settled)
            self.assertEqual(set(tabs.documents), {first, second})
            self.assertEqual(first.history, ['Moved.md'])
            self.assertEqual(second.history, ['Moved.md', 'Moved.md'])
            self.assertEqual(second.index, 0)
            self.assertEqual(first.document_resource_path, root / 'Moved.md')
            self.assertEqual(second.document_resource_path, root / 'Moved.md')
            owner.close()

    def test_mutation_does_not_race_pending_document_read(self):
        from threading import Event
        from commonUtils.runtime.operations import OperationCancelled
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            child = self.note(owner, 'A.md')
            started = Event()
            def read(*args, cancelled, **kwargs):
                started.set()
                wait_for_cancellation(cancelled)
                raise OperationCancelled()
            with patch.object(child.library, 'load_note', side_effect=read):
                owner.open_note('B.md')
                self.wait_until(started.is_set)
                owner.move_entry('A.md', 'Renamed.md')
                self.assertFalse(owner.progress.busy)
                self.assertTrue((root / 'A.md').exists())
                child.progress.cancel_button.click()
                self.wait_until(lambda: not child.progress.busy)
            owner.move_entry('A.md', 'Renamed.md')
            self.wait_until(lambda: not owner.progress.busy and not child.progress.busy)
            self.assertEqual(child.history, ['Renamed.md'])
            self.assertEqual(child.document_resource_path, root / 'Renamed.md')
            owner.close()

    def test_deleting_inactive_dirty_tab_can_be_cancelled(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            first = self.note(owner, 'A.md')
            first.viewer.set_editing(True)
            first.viewer.set_edit_mode('source')
            first.viewer.editor.insertPlainText('Keep this draft ')
            second = self.note(owner, 'B.md')
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes), \
                    patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Cancel):
                owner.delete_entry('A.md')
            self.assertFalse(owner.progress.busy)
            self.assertTrue((root / 'A.md').exists())
            self.assertIn(first, owner.document_tabs.documents)
            self.assertIn('Keep this draft', first.viewer.editor.toPlainText())
            self.assertIs(owner.document_tabs.current, second)
            owner.close()

    def test_failed_history_open_preserves_cursor_and_forward_branch(self):
        with self.temporary_directory() as directory:
            owner = self.opened(Path(directory))
            child = self.note(owner, 'A.md')
            owner.open_note('B.md')
            self.wait_until(lambda: not child.progress.busy)
            with patch.object(child.library, 'load_note', side_effect=ValueError('Read rejected')):
                child.back.click()
                self.wait_until(lambda: not child.progress.busy)
            self.assertEqual(child.history, ['A.md', 'B.md'])
            self.assertEqual(child.index, 1)
            self.assertTrue(child.back.isEnabled())
            self.assertFalse(child.forward.isEnabled())
            child.back.click()
            self.wait_until(lambda: not child.progress.busy)
            self.assertEqual(child.index, 0)
            self.assertTrue(child.forward.isEnabled())
            self.assertEqual(owner.history, child.history)
            self.assertEqual(owner.index, child.index)
            owner.close()

    def test_rename_and_delete_update_all_open_document_tabs(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            owner = self.opened(root)
            first = self.note(owner, 'A.md')
            second = self.note(owner, 'B.md')
            owner.document_tabs.move(second, owner.document_tabs.active_group, 'right')
            first_group = owner.document_tabs.documents[first]['group']
            owner.move_entry('A.md', 'Renamed.md')
            self.wait_until(lambda: not owner.progress.busy and (root / 'Renamed.md').exists())
            self.wait_until(lambda: any(child.index >= 0 and child.history[child.index] == 'Renamed.md'
                                       for child in owner.document_tabs.documents))
            self.assertFalse(any(owner.document_tabs.path(child) == 'A.md' for child in owner.document_tabs.documents))
            moved = next(child for child in owner.document_tabs.documents if owner.document_tabs.path(child) == 'Renamed.md')
            self.assertIs(owner.document_tabs.documents[moved]['group'], first_group)
            self.wait_until(lambda: not moved.progress.busy)
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes):
                owner.delete_entry('B.md')
                self.wait_until(lambda: not owner.progress.busy)
            self.assertFalse(any(owner.document_tabs.path(child) == 'B.md' for child in owner.document_tabs.documents))
            owner.close()

    def test_private_tabs_share_a_lease_until_all_documents_close(self):
        from io import BytesIO
        from features.rclone.remote import executable
        from tests.support.local_crypt_fixture import crypt_fixture
        binary = executable.get_rclone_path()
        if not binary.is_file():
            self.skipTest('Pinned rclone is unavailable')
        with self.temporary_directory() as directory, crypt_fixture(directory, binary) as fixture:
            provider = fixture.provider
            provider.mkdir('.obsidian')
            provider.create_file('B.md', BytesIO(b'# B'))
            owner = TabbedNotesLibrary(lambda: provider, 'Private tabs')
            owner.show()
            self.wait_until(lambda: not owner.progress.busy)
            first = self.note(owner, 'note.md')
            second = self.note(owner, 'B.md')
            tabs = owner.document_tabs
            self.assertTrue(tabs.move(second, tabs.active_group, 'right'))
            self.assertIs(second.provider, provider)
            self.assertIs(first.provider, provider)
            self.assertTrue(tabs.close_tab(first))
            self.assertIs(tabs.current, second)
            self.assertFalse(provider.closed)
            owner.close()
            self.wait_until(lambda: provider.closed)
