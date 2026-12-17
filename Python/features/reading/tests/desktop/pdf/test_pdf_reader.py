"""Real PDF decoding, page navigation and provider memory boundaries."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch

from commonUtils.tests.qt_test_case import QtTestCase
from services.documents.pdf.document import PDFDocument, page_index
from services.documents.readers import PrivateReader


def pdf_bytes(texts=None):
    # Small standards-compliant fixture without another PDF runtime dependency.
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >>']
    texts = texts if texts is not None else ('Alpha needle first needle', 'Beta page', 'Last NEEDLE')
    for index, width in enumerate((300, 400, 500)):
        objects.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} 600] /Resources << /Font << /F1 6 0 R >> >> /Contents {7 + index} 0 R >>'.encode())
    objects.append(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
    for text in texts:
        content = f'BT /F1 18 Tf 20 500 Td ({text}) Tj ET'.encode()
        objects.append(f'<< /Length {len(content)} >>\nstream\n'.encode() + content + b'\nendstream')
    result = b'%PDF-1.4\n'
    offsets = [0]
    for number, data in enumerate(objects, 1):
        offsets.append(len(result))
        result += f'{number} 0 obj\n'.encode() + data + b'\nendobj\n'
    start = len(result)
    result += f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode()
    result += b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets[1:])
    return result + f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n'.encode()


class PDFReaderTests(QtTestCase):
    def test_notebook_text_highlight_round_trips_with_native_geometry_and_undo(self):
        from features.notebooks.ink.commands import Editor
        from features.notebooks.ink.native_ink import ss
        from features.notebooks.documents.notebook import Notebook
        from features.reading.pdf.annotation.notebook_copies import notebook_from_pdf

        book = notebook_from_pdf(pdf_bytes(), 'Selectable').to_bytes()
        editor = Editor(Notebook.read(book))
        ink = editor.notebook.page(0)
        layer = ink.layers[0][0]
        action = dict(op='highlight-text', start=[.067, .155], end=[.21, .16], color=13, layer=layer)
        editor.apply(action)
        self.assertTrue(editor.state()['can_snap_to_text'])
        self.assertFalse(editor.state()['snap_to_text'])
        self.assertEqual(len(editor.state()['text_highlights']), 1)
        frame, = [block for block in ink._blocks if isinstance(block, ss.SceneGlyphItemBlock)]
        self.assertEqual(frame.item.value.text, 'Alpha')
        original, = ink.text_highlights
        editor.apply(dict(op='stroke', points=[[100, 100, .5]], layer=layer))
        reopened = Notebook.read(editor.notebook.to_bytes())
        self.assertEqual(reopened.page(0).text_highlights, (original,))
        self.assertEqual(len(reopened.page(0).strokes), 1)
        x, y, w, h = original.rectangles[0]
        editor = Editor(reopened)
        editor.apply(dict(op='erase', points=[[x + w / 2, y + h / 2, .5]], radius=16, kind='whole'))
        self.assertFalse(Notebook.read(reopened.to_bytes()).page(0).text_highlights)
        editor.apply(dict(op='undo'))
        self.assertEqual(reopened.page(0).text_highlights, (original,))

    def test_desktop_page_turn_animates_only_the_pdf_viewport(self):
        from features.reading.pdf.reader.desktop.window import PDFWindow
        from ui_toolkit.qt.documents.page_transition import page_slide
        window = PDFWindow('fixture.pdf', pdf_bytes())
        window.show()
        self.addCleanup(window.close)
        slide = page_slide(window.view.viewport())
        window.go(1)
        self.assertEqual(window.index, 1)
        self.assertEqual(slide.direction, 1)
        self.assertTrue(slide.vertical)
        self.assertFalse(slide.image.isNull())
        window.go(1)
        self.assertTrue(slide.image.isNull())
        window.go(0)
        self.assertEqual(slide.direction, -1)

    def test_real_pages_from_memory_and_close(self):
        document = PDFDocument(pdf_bytes())
        self.assertEqual(document.count, 3)
        for index in range(3):
            self.assertTrue(document.page(index).startswith(b'\x89PNG'))
        with self.assertRaises(ValueError):
            document.page(3)
        document.close()
        self.assertEqual(document.data, b'')
        with self.assertRaises(ValueError):
            document.page(0)

    def test_invalid_and_oversized_documents(self):
        for data in (b'', b'not a pdf'):
            with self.assertRaises(ValueError):
                PDFDocument(data)
        with self.assertRaisesRegex(ValueError, 'PDF reading is limited'):
            PDFDocument(pdf_bytes(), max_bytes=8)

    def test_provider_reads_bounded_memory_without_filesystem_fallback(self):
        data = pdf_bytes()
        class Provider:
            @contextmanager
            def open(self, name):
                self.limit = None
                provider = self
                class Stream(BytesIO):
                    def read(self, size=-1):
                        provider.limit = size
                        return super().read(size)
                with Stream(data) as stream:
                    yield stream
        provider = Provider()
        reader = PrivateReader('private.pdf', source=provider)
        self.assertEqual(provider.limit, 1024 * 1024)
        self.assertEqual(reader.labels, ['Page 1', 'Page 2', 'Page 3'])
        self.assertFalse(reader.editable)
        self.assertTrue(reader.read_only)
        self.assertEqual(reader.page(2)[0], 'image')

    def test_bounded_reads_support_large_remote_range_sources(self):
        from commonUtils.runtime.resources.range_reader import RangeReader
        from services.documents.pdf.document import read_pdf
        data = b'x' * (17 * 1024 * 1024)
        with RangeReader(len(data), lambda start, count: data[start:start + count],
                         max_read=16 * 1024 * 1024, cache_blocks=1) as stream:
            self.assertEqual(read_pdf(stream), data)
        with patch('services.documents.pdf.document.MAX_PDF', 16):
            with self.assertRaises(ValueError):
                read_pdf(BytesIO(data))

    def test_desktop_private_choice_uses_provider_stream(self):
        from commonUtils.runtime.resources.selection import ResourceChoice
        from ui_toolkit.qt.documents.opening.readers import open_reader_choice
        class Provider:
            root = Path('/virtual-private-pdf')
            private = True
            @contextmanager
            def open(self, path):
                self.opened = path
                with BytesIO(pdf_bytes()) as stream:
                    yield stream
        provider = Provider()
        released = []
        choice = ResourceChoice(provider, 'private.pdf', lambda: released.append(True))
        window = open_reader_choice(choice, None, 'pdf')
        self.assertIsNotNone(window)
        self.assertEqual(provider.opened, provider.root / 'private.pdf')
        window.pager.number.setText('2')
        window.pager.number.editingFinished.emit()
        self.assertEqual(window.index, 1)
        window.close()
        from commonUtils.ui import pyside as qt
        qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
        self.assertTrue(released)

    def test_cancel_measured_provider_open_retires_before_releasing_choice(self):
        from threading import Event
        from commonUtils.runtime.resources.range_reader import RangeReader
        from commonUtils.runtime.resources.selection import ResourceChoice
        from commonUtils.ui.resources.picker import ResourceTaskDialog
        from ui_toolkit.qt.documents.opening.readers import open_reader_choice

        source = pdf_bytes() + bytes(256 * 1024)
        waiting = Event()
        released = []
        observed = []
        class Provider:
            root = Path('/fixture')
            private = True

            @contextmanager
            def open(self, path):
                def read(start, count):
                    if start == 0 and not waiting.wait(5):
                        raise TimeoutError('The dialog never displayed the measured read')
                    return source[start:start + count]
                try:
                    with RangeReader(len(source), read) as stream:
                        yield stream
                finally:
                    released.append('stream')

        def observe(dialog):
            def progress(done, total, message):
                if not observed and total:
                    observed.append((dialog.operation.bar.maximum(), message))
                    dialog.reject()
                    dialog.reject()
                    observed.append((dialog.operation.cancel_button.isEnabled(), list(released)))
                    waiting.set()
            dialog.operation.progress_changed.connect(progress)
            return ResourceTaskDialog.exec(dialog)

        choice = ResourceChoice(Provider(), 'generated.pdf', lambda: released.append('choice'))
        class ObservedDialog(ResourceTaskDialog):
            exec = observe
        with patch('ui_toolkit.qt.documents.opening.readers.ResourceTaskDialog', ObservedDialog):
            self.assertIsNone(open_reader_choice(choice, None, 'pdf'))
        self.assertEqual(observed, [(1000, 'Reading 0%'), (False, [])])
        self.assertEqual(released, ['stream', 'choice'])

    def test_page_numbers(self):
        self.assertEqual(page_index(' 3 ', 3), 2)
        for value in ('0', '4', '-1', 'one', '1.5', ''):
            with self.assertRaises(ValueError):
                page_index(value, 3)

    def test_desktop_navigation_and_close_clear_buffer(self):
        from features.reading.pdf.reader.desktop.window import PDFWindow
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QApplication
        window = PDFWindow('fixture.pdf', pdf_bytes())
        window.show()
        self.assertEqual(window.index, 0)
        window.pager.number.setText('3')
        window.pager.number.editingFinished.emit()
        self.assertEqual(window.index, 2)
        self.assertEqual((window.pager.number.text(), window.pager.total.text()), ('3', 'of 3'))
        window.pager.number.setText('9')
        window.pager.number.editingFinished.emit()
        self.assertEqual((window.index, window.pager.number.text()), (2, '3'))
        self.assertFalse(window.following.isEnabled())
        window.go(-1)
        self.assertEqual(window.index, 2)
        bar = window.view.verticalScrollBar()
        last = bar.value()
        bar.setValue(last - 125)
        view = window.view.viewport()
        point = QPointF(view.rect().center())
        for delta, expected in ((-10, last - 115), (20, last - 135)):
            event = QWheelEvent(point, QPointF(view.mapToGlobal(point.toPoint())), QPoint(0, delta),
                                QPoint(), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.ScrollUpdate, False)
            QApplication.sendEvent(view, event)
            self.assertEqual(bar.value(), expected)
        window.go(1)
        self.assertEqual(window.index, 1)
        window.close()
        self.assertEqual(bytes(window.buffer.data()), b'')

    def test_ctrl_wheel_eases_in_small_steps_around_the_pointer(self):
        from features.reading.pdf.reader.desktop.window import PDFWindow
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QApplication
        from services import smooth_zoom
        window = PDFWindow('fixture.pdf', pdf_bytes())
        window.resize(700, 600)
        window.show()
        pdf = window.view
        pdf.zoom_now(1.0)
        view = pdf.viewport()
        point = QPointF(view.width() * .3, view.height() * .4)
        bars = pdf.horizontalScrollBar(), pdf.verticalScrollBar()
        def page_point():
            left, top, size = pdf._page_rects(pdf.zoomFactor(), pdf.zoomMode())[0]
            return ((bars[0].value() + point.x() - left) / size.width(),
                    (bars[1].value() + point.y() - top) / size.height())

        spot = page_point()

        def wheel(notch, pixels=QPoint()):
            QApplication.sendEvent(view, QWheelEvent(
                point, QPointF(view.mapToGlobal(point.toPoint())), pixels, QPoint(0, notch),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False))

        wheel(120)
        self.assertGreater(pdf.zoomFactor(), 1.0)
        self.assertLess(pdf.zoomFactor(), smooth_zoom.NOTCH)
        self.wait_until(lambda: not pdf._zoom_timer.isActive(), timeout=2)
        self.assertAlmostEqual(pdf.zoomFactor(), smooth_zoom.NOTCH, places=3)
        for before, now in zip(spot, page_point()):
            self.assertAlmostEqual(before, now, delta=.015)
        # Buttons ease too, and a fit chosen mid-way wins.
        from PySide6.QtPdfWidgets import QPdfView
        window.zoom.step(1)
        self.assertTrue(pdf._zoom_timer.isActive())
        self.assertAlmostEqual(pdf.zoom_target(), 1.25)
        pdf.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.assertFalse(pdf._zoom_timer.isActive())
        self.assertEqual(pdf.zoomMode(), QPdfView.ZoomMode.FitToWidth)
        window.close()

    def test_pdf_footer_pages_overview_can_jump_and_retires_on_close(self):
        from PySide6.QtWidgets import QListView
        from features.reading.pdf.reader.desktop.window import PDFWindow
        window = PDFWindow('fixture.pdf', pdf_bytes(['First', 'Second', 'Third']))
        window.show()
        reader = window.reader
        self.assertIs(reader.pager.parentWidget(), reader.footer)
        reader.overview_button.click()
        overview = reader.overview
        tiles = overview.findChild(QListView)
        self.wait_until(lambda: len(overview.pages.thumbnails) >= 1)
        tiles.activated.emit(tiles.model().index(2))
        self.assertEqual(window.index, 2)
        self.assertIsNone(reader.overview)
        self.assertIsNone(overview.pages.document)
        window.close()

    def test_search_real_pdf_case_insensitive_matches_and_limits(self):
        from features.reading.pdf.search.text_search import search_pdf, result_text
        results = search_pdf(pdf_bytes(), 'NEEDLE')
        self.assertEqual([match.page for match in results.matches], [0, 0, 2])
        self.assertIn('Alpha needle', results.matches[0].snippet)
        self.assertIn('Page 3', result_text(results, 2))
        self.assertFalse(results.limited)
        self.assertFalse(search_pdf(pdf_bytes(), 'absent').matches)
        self.assertFalse(search_pdf(pdf_bytes(), '  ').matches)
        with patch('features.reading.pdf.search.text_search.MAX_MATCHES', 2):
            limited = search_pdf(pdf_bytes(), 'needle')
        self.assertTrue(limited.limited)
        self.assertEqual(len(limited.matches), 2)
        self.assertFalse(search_pdf(pdf_bytes(('', '', '')), 'needle').matches)
        with self.assertRaises(ValueError):
            search_pdf(pdf_bytes(), 'x' * 257)
        from commonUtils.runtime.operations import OperationCancelled
        with self.assertRaises(OperationCancelled):
            search_pdf(pdf_bytes(), 'needle', cancelled=lambda: True)

    def test_search_worker_start_failure_retains_retryable_controls(self):
        from features.reading.pdf.search.desktop.controls import PDFSearchBar
        for error in (RuntimeError('thread unavailable'), RuntimeError()):
            with self.subTest(error=str(error)):
                search = PDFSearchBar(pdf_bytes(), lambda page: None)
                self.addCleanup(search.deleteLater)
                self.addCleanup(search.dispose)
                search.input.setText('needle')
                with patch.object(search.executor, 'submit', side_effect=error):
                    search.find(1)
                self.assertIsNone(search.future)
                self.assertFalse(search.controller.state.busy)
                self.assertTrue(search.previous.isEnabled())
                self.assertTrue(search.following.isEnabled())
                self.assertFalse(search.timer.isActive())
                self.assertIn(str(error) or 'RuntimeError', search.status.text())
                search.find(1)
                self.wait_until(lambda: search.future is None)
                self.assertIn('Match 1 of 3', search.status.text())

    def test_search_query_edit_rejects_late_worker_success_and_error(self):
        from concurrent.futures import Future
        from features.reading.pdf.search.text_search import search_pdf
        from features.reading.pdf.search.desktop.controls import PDFSearchBar
        for failure in (False, True):
            with self.subTest(failure=failure):
                pages = []
                search = PDFSearchBar(pdf_bytes(), pages.append)
                self.addCleanup(search.deleteLater)
                self.addCleanup(search.dispose)
                pending = Future()
                search.input.setText('needle')
                with patch.object(search.executor, 'submit', return_value=pending):
                    search.find(1)
                search.input.setText('missing')
                self.assertFalse(search.following.isEnabled())
                if failure:
                    pending.set_exception(RuntimeError('old query failed'))
                else:
                    pending.set_result(search_pdf(pdf_bytes(), 'needle'))
                search.poll()
                self.assertEqual(pages, [])
                self.assertEqual(search.status.text(), '')
                self.assertTrue(search.following.isEnabled())
                search.find(1)
                self.wait_until(lambda: search.future is None)
                self.assertIn('No matches', search.status.text())

    def test_search_navigation_error_does_not_overwrite_changed_query(self):
        from features.reading.pdf.search.text_search import search_pdf
        from features.reading.pdf.search.desktop.controls import PDFSearchBar
        def navigate(page):
            search.input.setText('new query')
            raise ValueError('obsolete page error')
        search = PDFSearchBar(pdf_bytes(), navigate)
        self.addCleanup(search.deleteLater)
        self.addCleanup(search.dispose)
        search.input.setText('needle')
        request = search.controller.step(1)
        match = search.controller.complete(request, search_pdf(pdf_bytes(), 'needle'))
        search.show_match(match)
        search.render()
        self.assertEqual(search.controller.state.query, 'new query')
        self.assertEqual(search.status.text(), '')

    def test_search_dispose_rejects_inflight_completion(self):
        from concurrent.futures import Future
        from features.reading.pdf.search.text_search import search_pdf
        from features.reading.pdf.search.desktop.controls import PDFSearchBar
        pages = []
        search = PDFSearchBar(pdf_bytes(), pages.append)
        self.addCleanup(search.deleteLater)
        self.addCleanup(search.dispose)
        pending = Future()
        search.input.setText('needle')
        with patch.object(search.executor, 'submit', return_value=pending):
            search.find(1)
        request = search.request
        search.dispose()
        pending.set_result(search_pdf(pdf_bytes(), 'needle'))
        search.poll()
        self.assertTrue(request.cancelled.is_set())
        self.assertEqual(pages, [])
        self.assertEqual(search.status.text(), '')
        self.assertFalse(search.following.isEnabled())
        self.assertEqual(search.data, b'')

    def test_desktop_search_navigates_wraps_and_clears(self):
        # Measure asynchronous search/navigation, not pypdf's cold import under
        # PySide's module-inspection hook on a fresh Fedora runtime.
        from importlib import import_module
        import_module('pypdf')
        from features.reading.pdf.reader.desktop.window import PDFWindow
        window = PDFWindow('search.pdf', pdf_bytes())
        self.addCleanup(window.close)
        window.show()
        self.assertTrue(window.search.isHidden())
        window.show_find()
        self.assertFalse(window.search.isHidden())
        self.assertTrue(window.find_button.isChecked())
        search = window.search
        search.input.setText('needle')
        search.find(1)
        self.wait_until(lambda: search.future is None)
        self.assertIn('Match 1 of 3', search.status.text())
        search.find(-1)
        self.assertEqual(window.index, 2)
        self.assertIn('Match 3 of 3', search.status.text())
        search.find(1)
        self.assertEqual(window.index, 0)
        search.input.setText('missing')
        search.find(1)
        self.wait_until(lambda: search.future is None)
        self.assertIn('No matches', search.status.text())
        search.input.clear()
        self.assertFalse(search.controller.results.matches)
        self.assertEqual(search.status.text(), '')
        window.close()
        self.assertEqual(search.data, b'')
        self.assertTrue(search.controller.disposed)

    def test_remote_policy(self):
        from features.rclone.remote.policy import direct_kind, LocalCopyRequired
        self.assertEqual(direct_kind('report.PDF', 2048), 'pdf')
        with self.assertRaises(LocalCopyRequired):
            direct_kind('report.pdf', 32 * 1024 * 1024 + 1)

    def test_feature_registration(self):
        from features.reading import register
        feature = register()
        self.assertEqual(feature.id, 'reading')
        self.assertIn('pdf', [launcher.editor_id for launcher in feature.document_launchers])


if __name__ == '__main__':
    unittest.main()
