"""Offscreen reader controls, browser registration and worker lifetimes."""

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
from zipfile import ZipFile
from commonUtils.tests.qt_test_case import QtTestCase
from unittest.mock import patch
from tests.mobile_runtime.books_fixture import make_book, isolate_appearance
from commonUtils.ui import pyside as qt
from features.reading import register
from features.reading.epub.package import EPUBBook, BookError
from features.reading.epub.reader.desktop.reader import BooksPage, BookWindow
from features.reading.library.metadata_editor.desktop.editor import MetadataEditor
from features.reading.epub.reader.reading_state import ReadingState


class ReaderTests(QtTestCase):
    def test_whole_book_screen_counts_match_live_chapters_and_recount_on_resize(self):
        from PySide6.QtTest import QTest
        book = self.page.book
        original = book.read
        sources = {book.spine[0]: '<html><body><p>' + 'Long first chapter. ' * 1600 + '</p></body></html>',
                   book.spine[1]: '<html><body><p>' + 'Short second. ' * 80 + '</p></body></html>'}
        def read(path):
            return sources[path].encode() if path in sources else original(path)
        def counted():
            for _ in range(40):
                QTest.qWait(50)
                if self.page.book_progress.pages.complete:
                    return list(self.page.book_progress.pages.counts)
            self.fail('Screen-page counting did not finish')
        with patch.object(book, 'read', side_effect=read):
            self.page.go_chapter(0)
            before = counted()
            self.assertGreater(before[0], before[1])
            for chapter, expected in enumerate(before):
                self.page.go_chapter(chapter)
                QTest.qWait(180)
                self.assertEqual(self.page.text.page_count, expected)
            label = self.page.progress_label.text()
            self.assertLess(label.index('%'), label.index('Page'))
            self.assertLess(label.index('Page'), label.index('Chapter'))
            self.page.resize(750, 560)
            after = counted()
            self.assertNotEqual(after, before)
            self.assertIn(f'of {sum(after)}', self.page.progress_label.text())
            self.page.close_reader()
            self.assertIsNone(self.page.book_progress.book)
            self.assertFalse(self.page.book_progress.counter.isActive())

    def test_speech_continues_to_book_end_but_selection_does_not(self):
        from commonUtils.tests.appearance.test_read_aloud import SilentEngine
        speech = self.page.speech
        speech.engine_factory = SilentEngine
        speech.show()
        with patch('commonUtils.ui.readers.read_aloud.passage_language', return_value=''):
            speech.start()
            for _ in range(50):
                if speech.session.state == 'speaking':
                    speech.session.completed(speech.session.token)
                self.app.processEvents()
                self.app.processEvents()
            self.assertEqual(self.page._current, 1)
            self.assertEqual(speech.session.state, 'stopped')
            self.assertTrue(any('First chapter' in text for text in speech.engine.spoken))
            self.assertTrue(any('Second chapter' in text for text in speech.engine.spoken))
            self.page.go_chapter(0)
            self.app.processEvents()
            cursor = self.page.text.textCursor()
            cursor.setPosition(0)
            cursor.setPosition(5, qt.QTextCursor.MoveMode.KeepAnchor)
            self.page.text.setTextCursor(cursor)
            speech.start()
            speech.session.completed(speech.session.token)
            self.app.processEvents()
            self.assertEqual(self.page._current, 0)

    def test_time_skip_crosses_an_empty_chapter_in_both_directions(self):
        from commonUtils.tests.appearance.test_read_aloud import SilentEngine
        book = self.page.book
        first, last = book.spine
        book.spine = [first, 'empty.xhtml', last]
        self.page.book_progress.set_book(book)
        original = book.read
        first_words = [f'first{i}' for i in range(20)]
        last_words = [f'last{i}' for i in range(60)]
        sources = {first: ' '.join(first_words), 'empty.xhtml': '…', last: ' '.join(last_words)}

        def read(path):
            if path in sources:
                return f'<html><body><p>{sources[path]}</p></body></html>'.encode()
            return original(path)

        speech = self.page.speech
        speech.engine_factory = SilentEngine
        speech.show()
        with (patch.object(book, 'read', side_effect=read),
              patch('commonUtils.ui.readers.read_aloud.passage_language', return_value='')):
            self.page.go_chapter(0)
            self.app.processEvents()
            speech.start()
            speech.session.pause()
            speech.forward.click()
            self.app.processEvents()
            expected = len(' '.join(last_words[:25])) + 1
            self.assertEqual(self.page._current, 2)
            self.assertEqual(speech.session.state, 'paused')
            self.assertEqual(self.page.text.read_pointer, expected)
            self.assertEqual(speech.session.position, expected)
            speech.back.click()
            self.app.processEvents()
            self.assertEqual(self.page._current, 0)
            self.assertEqual(speech.session.position, 0)
            self.assertEqual(speech.session.state, 'paused')

    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        standalone_host = patch.object(self.app, "_commonutils_document_host", None, create=True)
        standalone_host.start()
        self.addCleanup(standalone_host.stop)
        self.temp = self.temporary_directory()
        self.folder = Path(self.temp.name)
        self.appearance_stores = isolate_appearance(self, self.folder)
        self.path = make_book(self.folder / 'book.epub')
        self.page = BooksPage(state_folder=self.folder / 'state')
        self.addCleanup(self.page.deleteLater)
        self.page.resize(1150, 850)
        self.page.show()
        self.page._loaded(EPUBBook(self.path))
        self.app.processEvents()

    def test_unrelated_shared_styling_skips_chapter_import_but_reading_changes_apply(self):
        from commonUtils.ui.appearance.styling import styling
        controller = styling()
        original = dict(controller.values)
        self.addCleanup(lambda: controller.values.update(original))
        with patch.object(self.page, '_render', wraps=self.page._render) as render:
            controller.changed.emit()
            controller.values['code_font_size_int'] += 1
            controller.changed.emit()
            render.assert_not_called()
            self.appearance_stores[0].save({('Styling', 'reading_font_size_int'): '18'})
            controller.changed.emit()
            render.assert_called_once()
            self.assertEqual(self.page.text.document().defaultFont(), self.page.reading_font())
            render.reset_mock()
            controller.changed.emit()
            render.assert_not_called()

    def test_shared_accent_reimports_slate_chapter_only_when_effective_colors_change(self):
        from dataclasses import replace
        from commonUtils.ui.appearance.theme import configured_colors
        self.page._save_appearance('theme', 'slate')
        self.app.processEvents()
        colors = replace(configured_colors(True), surface='#203040')
        with patch('commonUtils.ui.appearance.theme.configured_colors', return_value=colors), \
                patch.object(self.page, '_render', wraps=self.page._render) as render:
            self.page._shared_settings_changed()
            self.page._shared_settings_changed()
            render.assert_called_once()
            self.assertIn('#203040', self.page.text.styleSheet())

    def test_reader_header_and_window_use_filename_with_extension(self):
        self.assertEqual(self.page.title.text(), self.path.name)
        window = BookWindow(EPUBBook(self.path))
        self.addCleanup(window.deleteLater)
        self.assertEqual(window.windowTitle(), self.path.name)
        self.assertEqual(Path(window.windowFilePath()).resolve(), self.path.resolve())

    def test_arrows_from_chapter_sidebar_and_wheel_turn_pages_without_scrolling(self):
        from PySide6.QtTest import QTest
        from unittest.mock import Mock
        self.page.turn_page = Mock()
        self.page.chapters.setFocus()
        QTest.keyClick(self.page.chapters, qt.Qt.Key.Key_Right)
        self.page.turn_page.assert_called_once_with(1)
        self.page.turn_page.reset_mock()
        QTest.keyClick(self.page.chapters, qt.Qt.Key.Key_Left)
        self.page.turn_page.assert_called_once_with(-1)
        before = self.page.text.verticalScrollBar().value()
        self.page.turn_page.reset_mock()
        for key in (qt.Qt.Key.Key_Up, qt.Qt.Key.Key_Down):
            QTest.keyClick(self.page.text, key)
        self.assertEqual(self.page.text.verticalScrollBar().value(), before)

        self.page.turn_page.assert_not_called()
        turns = Mock()
        self.page.text.pageTurn.connect(turns)
        event = qt.QWheelEvent(qt.QPointF(10,10), qt.QPointF(10,10), qt.QPoint(), qt.QPoint(0,-120),
                              qt.Qt.MouseButton.NoButton, qt.Qt.KeyboardModifier.NoModifier,
                              qt.Qt.ScrollPhase.NoScrollPhase, False)
        self.app.sendEvent(self.page.text.viewport(), event)
        turns.assert_called_once_with(1)
        self.assertEqual(self.page.text.verticalScrollBar().value(), before)
        # Find inputs keep their normal caret arrows.
        self.page.query.setText('abc')
        self.page.query.setCursorPosition(1)
        QTest.keyClick(self.page.query, qt.Qt.Key.Key_Right)
        self.assertEqual(self.page.query.cursorPosition(), 2)


    def test_book_track_has_nested_markers_and_click_seeks_to_another_chapter(self):
        from PySide6.QtTest import QTest
        track = self.page.book_progress
        self.wait_until(lambda: not self.page._loading and track.pages.complete)
        self.assertEqual([marker[1] for marker in track.markers], [0, 1, 0])
        self.assertGreater(track.markers[1][0], track.markers[0][0])
        QTest.mouseClick(track, qt.Qt.MouseButton.LeftButton,
                         pos=qt.QPoint(track.width() - 6, 12))
        self.wait_until(lambda: self.page._current == 1 and not self.page._loading
                        and track.pages.complete and track.fraction > track.boundaries[1])
        self.assertEqual(self.page._current, 1)
        self.assertGreater(track.fraction, track.boundaries[1])

    def test_section_markers_allow_comments_and_processing_instructions(self):
        from features.reading.tests.desktop.epub.test_books_pagination import replace_members
        replace_members(self.path, {'OPS/Text/one.xhtml':
            '<html xmlns="http://www.w3.org/1999/xhtml"><!-- comment --><?reader note?>'
            '<body><p>Beginning.</p><!-- invisible --><h2 id="nested">Section</h2></body></html>'})
        book = EPUBBook(self.path)
        self.assertGreater(book.section_offsets[('OPS/Text/one.xhtml', 'nested')], 0)

    def test_manual_page_turn_discards_an_earlier_resize_anchor(self):
        from PySide6.QtTest import QTest
        self.page.text.setHtml('<p>' + 'A long reading passage. ' * 500 + '</p>')
        self.page.text.repaginate()
        self.page.text._resize_anchor = 0
        self.page.text.show_page(2)
        from ui_toolkit.qt.documents.page_transition import page_slide
        slide = page_slide(self.page.reading_area)
        finish = slide.finish
        def capture_with_pending_resize():
            finish()
            # Some Qt backends queue a stale layout anchor while grabbing the
            # outgoing page, after turn_page has cleared the previous resize.
            self.page.text._resize_anchor = 0
        with patch.object(slide, 'finish', side_effect=capture_with_pending_resize):
            self.page.turn_page(1)
        anchor = self.page.text.location()
        self.page.resize(900, 650); QTest.qWait(200)
        cursor = qt.QTextCursor(self.page.text.document()); cursor.setPosition(anchor)
        self.assertTrue(self.page.text.viewport().rect().contains(self.page.text.cursorRect(cursor).center()))

    def test_wide_spread_turns_two_pages_and_resize_retains_the_text_anchor(self):
        from PySide6.QtTest import QTest
        self.page.text.setHtml(''.join(f'<p>Paragraph {i}: ' + 'Readable text. ' * 30 + '</p>'
                                       for i in range(100)))
        self.page.resize(1600, 650); QTest.qWait(200)
        self.assertTrue(self.page.spread.enabled)
        self.assertTrue(self.page.spread.second.isVisible())
        self.page.text.show_page(2)
        self.page.turn_page(1)
        self.assertEqual(self.page.text.page_index, 4)
        self.assertEqual(self.page.spread.second.page_index, 5)
        anchor = self.page.text.location()
        self.page.resize(950, 650); QTest.qWait(200)
        self.assertFalse(self.page.spread.enabled)
        cursor = qt.QTextCursor(self.page.text.document()); cursor.setPosition(anchor)
        self.assertTrue(self.page.text.viewport().rect().contains(self.page.text.cursorRect(cursor).center()))

    def test_speech_skip_replaces_highlight_in_both_pages_of_spread(self):
        from commonUtils.tests.appearance.test_read_aloud import SilentEngine
        self.page.text.setHtml('<p>' + ' '.join(f'word{i}' for i in range(400)) + '</p>')
        self.app.processEvents()
        speech = self.page.speech
        speech.engine_factory = SilentEngine
        speech.show(); speech.start()
        tag = qt.QTextFormat.Property.UserProperty + 77
        for direction in (15, -15, 15):
            speech.skip(direction)
            current = speech._highlight_widget
            expected = [entry.cursor.selectedText() for entry in current.extraSelections() if entry.format.property(tag)]
            self.assertEqual(len(expected), 1)
            for widget in (self.page.text, self.page.spread.second):
                selected = [entry.cursor.selectedText() for entry in widget.extraSelections() if entry.format.property(tag)]
                self.assertEqual(selected, expected)
        speech.stop()
        self.assertEqual(self.page.text.extraSelections(), [])
        self.assertEqual(self.page.spread.second.extraSelections(), [])

    def test_read_aloud_follows_the_word_and_resize_centers_its_pointer(self):
        from PySide6.QtTest import QTest
        from commonUtils.tests.appearance.test_read_aloud import SilentEngine
        from PySide6.QtTextToSpeech import QTextToSpeech
        self.page.text.setHtml('<p>' + 'A paragraph to read. ' * 600 + '</p>')
        QTest.qWait(200)
        speech = self.page.speech
        speech.engine_factory = SilentEngine
        speech.show()
        speech.engine.engineCapabilities = lambda: QTextToSpeech.Capability.WordByWordProgress
        speech.start()
        initial_pointer = self.page.text.read_pointer
        self.assertIsNotNone(initial_pointer)
        speech.engine.sayingWord.emit('paragraph', 0, 1200, 9)
        self.assertEqual(self.page.text.read_pointer, initial_pointer + 1200)
        self.page.resize(920, 600); QTest.qWait(200)
        cursor = qt.QTextCursor(self.page.text.document()); cursor.setPosition(self.page.text.read_pointer)
        midpoint = self.page.text.cursorRect(cursor).center().y()
        self.assertLess(abs(midpoint - self.page.text.viewport().height() / 2), 50)
        speech.stop()
        self.assertIsNone(self.page.text.read_pointer)
        self.assertEqual(self.page.text.extraSelections(), [])
        self.assertEqual(self.page.spread.second.extraSelections(), [])
    def wait_idle(self, page):
        loop = qt.QEventLoop()
        page.idle.connect(loop.quit)
        timeout = qt.QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(3000)
        if page.worker:
            loop.exec()
        page.idle.disconnect(loop.quit)
        self.assertIsNone(page.worker, 'Book worker did not finish')
        self.app.processEvents()

    def test_chapters_nested_navigation_internal_links_and_boundaries(self):
        self.assertEqual(self.page.chapters.topLevelItemCount(), 2)
        self.assertEqual(self.page.chapters.topLevelItem(0).childCount(), 1)
        self.page.go_chapter(1)
        self.assertIn('Another chapter', self.page.text.toPlainText())
        self.assertFalse(self.page.next.isEnabled())
        self.page.go_chapter(-1)
        self.assertEqual(self.page._current, 1)
        self.page._link_clicked(qt.QUrl('one.xhtml#nested'))
        self.assertEqual(self.page._current, 0)
        self.page._link_clicked(qt.QUrl('https://example.com'))
        self.assertIn('inside the EPUB', self.page.status.text())

    def test_failed_chapter_navigation_keeps_visible_and_saved_location(self):
        page = self.page
        for error_type in (OSError, BookError):
            for command in ('chapter', 'contents', 'link', 'next', 'previous', 'progress', 'bookmark'):
                with self.subTest(error=error_type.__name__, command=command):
                    current, target = (1, 0) if command == 'previous' else (0, 1)
                    page.go_chapter(target)
                    self.app.processEvents()
                    page.go_chapter(current)
                    self.app.processEvents()
                    page.text.show_page(page.text.page_count - 1 if command == 'next' else 0)
                    target_path = page.book.spine[target]
                    page._bookmarks = [dict(label='Destination', path=target_path, position=0, location=0)]
                    actions = {
                        'chapter': lambda: page.go_chapter(target),
                        'contents': lambda: page._chapter_selected(page._chapter_items[(target_path, '')]),
                        'link': lambda: page._link_clicked(qt.QUrl('epub:/' + target_path)),
                        'next': lambda: page.turn_page(1),
                        'previous': lambda: page.turn_page(-1),
                        'progress': lambda: page.seek_book(target, .5),
                        'bookmark': lambda: page.open_bookmark(0),
                    }
                    visible, path, location = page.text.toPlainText(), page._path, page.text.location()
                    read = page.book.read
                    def unavailable(member):
                        if member == target_path:
                            raise error_type('Chapter is unavailable')
                        return read(member)
                    with patch.object(page.book, 'read', side_effect=unavailable):
                        actions[command]()
                    self.assertEqual(page.status.text(), 'Chapter is unavailable')
                    self.assertEqual(page.text.toPlainText(), visible)
                    self.assertEqual(page._path, path)
                    self.assertEqual(page._current, current)
                    self.assertFalse(page._loading)
                    page._save_state()
                    saved = page._state.load()
                    self.assertEqual((saved['path'], saved['chapter'], saved['location']),
                                     (path, current, location))
                    actions[command]()
                    self.app.processEvents()
                    self.assertEqual(page._current, target)
                    self.assertEqual(page._path, target_path)
                    self.assertNotEqual(page.text.toPlainText(), visible)

    def test_automatic_font_keeps_application_family_and_normal_space_metrics(self):
        font = self.page.text.document().defaultFont()
        self.assertTrue(font.family())
        expected = qt.QFont(self.app.font())
        expected.setPointSize(font.pointSize())
        self.assertEqual(qt.QFontInfo(font).family(), qt.QFontInfo(expected).family())
        self.assertAlmostEqual(qt.QFontMetricsF(font).horizontalAdvance(' '),
                               qt.QFontMetricsF(expected).horizontalAdvance(' '))

    def test_appearance_changes_write_shared_personal_settings_and_reload_back(self):
        shared, books = self.appearance_stores
        self.page.font_size.setValue(23)
        self.page.spacing.setValue(175)
        self.assertEqual(shared.overrides()['Styling', 'reading_font_size_int'], '23')
        self.assertEqual(books.overrides()['Reader', 'line_spacing_int'], '175')
        self.assertEqual(self.page.text.document().defaultFont().pointSize(), 23)
        self.assertNotIn(('Styling', 'reading_font_family_str'), shared.overrides())
        shared.save({('Styling', 'reading_font_size_int'): '19'})
        books.save({('Reader', 'line_spacing_int'): '125'})
        self.page._check_settings()
        self.assertEqual(self.page.font_size.value(), 19)
        self.assertEqual(self.page.spacing.value(), 125)
        self.assertEqual(self.page.text.document().defaultFont().pointSize(), 19)
        self.assertIn('reading_font_size_int = 15', shared.defaults.read_text())

    def test_failed_appearance_save_restores_displayed_value(self):
        shared, books = self.appearance_stores
        with patch.object(shared, 'save', side_effect=OSError('settings unavailable')), \
                patch('desktop.notifications.routing.notify') as notification:
            self.page.font_size.setValue(24)
        self.assertEqual(self.page.font_size.value(), 15)
        self.assertEqual(self.page.text.document().defaultFont().pointSize(), 15)
        notification.assert_called_once()

    def test_font_themes_search_and_resource_blocking(self):
        from commonUtils.ui.appearance.theme import apply_theme
        apply_theme(mode='dark')
        self.page.font_size.setValue(27)
        self.page.spacing.setValue(140)
        self.app.processEvents()
        self.assertEqual(self.page.text.document().defaultFont().pointSize(), 24)
        self.assertEqual(self.page.text.document().begin().next().blockFormat().lineHeight(), 140)
        self.page.theme.setCurrentIndex(self.page.theme.findData('dark'))
        from commonUtils.ui.appearance.theme import configured_colors
        self.assertIn(configured_colors(True).surface, self.page.text.styleSheet())
        self.page.query.setText('hello')
        self.page.find_next()
        self.assertEqual(self.page.text.textCursor().selectedText(), 'HELLO')
        self.assertIsNone(self.page.text.loadResource(qt.QTextDocument.ResourceType.ImageResource, qt.QUrl('file:///etc/passwd')))
        self.assertIsNone(self.page.text.loadResource(qt.QTextDocument.ResourceType.ImageResource, qt.QUrl('https://example.com/image.png')))

    def test_reader_menus_sidebar_appearance_and_search_are_discoverable(self):
        from PySide6.QtTest import QTest
        self.assertEqual([action.text().replace('&', '') for action in self.page.menus.bar.actions()],
                         ['File', 'Edit', 'View', 'Navigate'])
        self.assertFalse(self.page.find_panel.isVisible())
        self.page.activateWindow()
        self.page.text.setFocus()
        self.app.processEvents()
        QTest.keyClick(self.page.text, qt.Qt.Key.Key_F, qt.Qt.KeyboardModifier.ControlModifier)
        self.app.processEvents()
        self.assertTrue(self.page.find_panel.isVisible())
        self.page.sidebar_action.trigger()
        self.assertFalse(self.page.sidebar.isVisible())
        self.page.show_bookmarks()
        self.assertTrue(self.page.sidebar.isVisible())
        self.assertEqual(self.page.sidebar.currentIndex(), 1)
        self.page.reading_width.setValue(600)
        self.assertEqual(self.page.text.maximumWidth(), 600)
        QTest.qWait(20)
        self.assertEqual(self.page.text.width(), 600)
        self.assertGreaterEqual(self.page.progress_label.width(),
                                self.page.progress_label.fontMetrics().horizontalAdvance(self.page.progress_label.text()))
        self.page.show_appearance()
        self.assertTrue(self.page.appearance.isVisible())
        self.page.appearance.hide()

    def test_embedded_close_keeps_the_logistics_page_available(self):
        self.page.menus.close_action.trigger()
        self.assertIsNone(self.page.book)
        self.assertTrue(self.page.isVisible())
        self.assertFalse(self.page.menus.metadata_action.isEnabled())

    def test_embedded_image_loading_preserves_aspect_ratio(self):
        image = qt.QImage(20, 40, qt.QImage.Format.Format_RGB32)
        image.fill(qt.QColor('green'))
        buffer = qt.QBuffer()
        buffer.open(qt.QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, 'PNG')
        with ZipFile(self.path, 'a') as archive:
            archive.writestr('OPS/picture.png', bytes(buffer.data()))
        self.page._loaded(EPUBBook(self.path))
        loaded = self.page.text.loadResource(qt.QTextDocument.ResourceType.ImageResource, qt.QUrl('epub:/OPS/picture.png'))
        self.assertEqual((loaded.width(), loaded.height()), (20, 40))

    def test_malformed_saved_state_does_not_break_opening(self):
        state = ReadingState(self.path, folder=self.folder / 'state')
        state.path.parent.mkdir(parents=True, exist_ok=True)
        state.path.write_text('{"theme": [], "font_size": "huge", "position": NaN, "bookmarks": "invalid"}')
        self.page._loaded(EPUBBook(self.path))
        self.app.processEvents()
        self.assertIn('First chapter', self.page.text.toPlainText())

    def test_page_close_retries_parent_after_worker_completion(self):
        closed = []
        with patch.object(self.page, 'close', side_effect=lambda: closed.append(True)):
            self.page.open_book(self.path)
            self.assertFalse(self.page.prepare_close())
            self.wait_idle(self.page)
        self.assertTrue(closed)

    def test_bookmarks_and_saved_chapter_keep_appearance_in_global_settings(self):
        self.page.go_chapter(1)
        self.page.font_size.setValue(25)
        self.app.processEvents()
        with patch.object(qt.QInputDialog, 'getText', return_value=('My place', True)):
            self.page.add_bookmark()
        self.page._save_state()
        state = self.page._state.load()
        self.assertNotIn('font_size', state)
        self.assertNotIn('theme', state)
        self.assertEqual(state['path'], 'OPS/Text/two.xhtml')
        self.assertEqual(state['bookmarks'][0]['label'], 'My place')
        self.page.go_chapter(0)
        self.page.open_bookmark(0)
        self.assertEqual(self.page._current, 1)
        self.page.delete_bookmark()
        self.assertEqual(self.page.bookmarks.count(), 0)

    def test_open_task_and_failed_open_keep_current_book(self):
        self.page.open_book(self.path)
        self.wait_idle(self.page)
        self.assertEqual(self.page.book.title, 'Sample Book')
        self.page.open_book(self.folder / 'missing.epub')
        self.wait_idle(self.page)
        self.assertEqual(self.page.book.title, 'Sample Book')
        self.assertIn('missing.epub', self.page.status.text())

    def test_metadata_dialog_updates_direct_book_and_reader_title(self):
        def accept(dialog):
            dialog.fields['title'].setText('Edited from reader')
            return qt.QDialog.DialogCode.Accepted
        with patch.object(MetadataEditor, 'exec', accept):
            self.page.edit_metadata()
        self.wait_idle(self.page)
        self.assertEqual(EPUBBook(self.path).title, 'Edited from reader')
        self.assertEqual(self.page.title.text(), 'book.epub')
        self.assertTrue((self.folder / 'book.epub.bak').is_file())

    def test_metadata_form_keeps_additional_titles_and_languages(self):
        from features.reading.epub.metadata import save_metadata
        book, _ = save_metadata(self.page.book, {'title': ['Main title', 'Titre français'], 'language': ['en', 'fr']})
        dialog = MetadataEditor(book)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.changes(), {})
        dialog.fields['publisher'].setText('Publisher')
        self.assertEqual(dialog.changes(), {'publisher': ['Publisher']})
        dialog.fields['title'].setText('Revised title')
        self.assertEqual(dialog.changes()['title'], ['Revised title', 'Titre français'])

    def test_lazy_feature_registration_and_browser_controller(self):
        from commonUtils.formats.registry import FileTypeRegistry
        from features.reading.epub.file_type import EPUBFile
        definition = register()
        self.assertEqual(definition.id, 'reading')
        self.assertEqual(definition.requires, ('images',))
        self.assertEqual(definition.pages, [])
        registry = FileTypeRegistry()
        registry.register(EPUBFile, extensions='epub')
        self.assertIsInstance(registry.create(self.path), EPUBFile)
        reading, controller = self.book_controllers(definition)
        window = controller.open(self.path)
        # Reading state is not touched by this fixture's initial open until idle.
        window.reader._state_folder = self.folder / 'state'
        self.wait_idle(window.reader)
        self.assertEqual(window.reader.book.title, 'Sample Book')
        self.assertTrue(reading.prepare_close())
        self.app.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
        self.assertEqual(controller.windows, [])

    def book_controllers(self, definition=None):
        """The reading controller for this page and the book controller it makes on first use."""
        from types import SimpleNamespace
        from features.reading.desktop.books_controller import books_controller
        reading = (definition or register()).browser.create_controller(self.page)
        return reading, books_controller(SimpleNamespace(controller=reading, host=self.page))

    def test_browser_metadata_action_opens_only_editor_and_saves(self):
        from features.reading.library.metadata_editor.desktop.window import MetadataWindow
        reading, controller = self.book_controllers()
        with patch('features.reading.desktop.books_controller.BookWindow', side_effect=AssertionError('Reader should not open')), \
                patch('commonUtils.ui.document_host.show_document', side_effect=AssertionError('Metadata must stay a popup')):
            window = controller.open(self.path, edit=True)
            self.wait_idle(window)
        self.assertIsInstance(window, MetadataWindow)
        self.assertTrue(window.isWindow())
        self.assertIsNone(window.findChild(qt.QTextBrowser))
        self.assertEqual(window.editor.fields['title'].text(), 'Sample Book')
        window.editor.fields['title'].setText('Edited without reader')
        window.editor._accept()
        self.wait_idle(window)
        # A failed save keeps the window open with its error in the status.
        title = EPUBBook(self.path).title
        if title != 'Edited without reader':
            self.fail(f'Metadata was not saved: {window.status.text()}')
        self.assertTrue((self.folder / 'book.epub.bak').is_file())
        self.app.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
        self.assertEqual(controller.windows, [])

    def test_standalone_metadata_save_failure_keeps_editor_open_for_retry(self):
        reading, controller = self.book_controllers()
        window = controller.open(self.path, edit=True)
        self.wait_idle(window)
        window.editor.fields['title'].setText('Keep my edit')
        with patch('features.reading.library.metadata_editor.desktop.window.save_metadata', side_effect=OSError('Cannot save here')):
            window.editor._accept()
            self.wait_idle(window)
        self.assertTrue(window.isVisible())
        self.assertTrue(window.editor.isEnabled())
        self.assertEqual(window.editor.fields['title'].text(), 'Keep my edit')
        self.assertIn('Cannot save here', window.status.text())
        self.assertEqual(EPUBBook(self.path).title, 'Sample Book')
        window.close()

    def test_standalone_metadata_close_waits_for_loading(self):
        reading, controller = self.book_controllers()
        window = controller.open(self.path, edit=True)
        self.assertFalse(reading.prepare_close())
        self.wait_idle(window)
        self.app.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
        self.assertEqual(controller.windows, [])

    def test_window_close_waits_for_its_worker(self):
        window = BookWindow(self.path)
        window.reader._state_folder = self.folder / 'state'
        window.show()
        destroyed = []
        window.destroyed.connect(lambda: destroyed.append(True))
        self.assertIsNotNone(window.reader.worker)
        window.close()
        self.assertTrue(window._close_pending)
        self.wait_idle(window.reader)
        self.assertTrue(destroyed or not window.isVisible())


class BookProgressWidgetTests(QtTestCase):
    def test_book_progress_knob_is_visible_above_track_and_minor_markers_are_shorter(self):
        from features.reading.epub.reader.desktop.progress import BookProgress
        track = BookProgress()
        self.addCleanup(track.deleteLater)
        track.resize(212, 20)
        palette = track.palette()
        palette.setColor(qt.QPalette.ColorRole.Window, qt.QColor('white'))
        palette.setColor(qt.QPalette.ColorRole.Highlight, qt.QColor('#2266ee'))
        track.setPalette(palette); track.setAutoFillBackground(True)
        track.setEnabled(True); track.fraction = .5
        image = track.grab().toImage()
        self.assertEqual(image.pixelColor(106, 6), qt.QColor('#2266ee'))
        self.assertEqual(track._marker_height(1), 10)
        self.assertLess(track._marker_height(2), track._marker_height(1))
