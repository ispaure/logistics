"""Readers publish one command list: their own window's menus and the library both use it."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import unittest

from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.pdf.tests.desktop.test_pdf_reader import pdf_bytes


def labels(window, menu):
    return [action.text() for action in window.command_menus.menus[menu].actions() if not action.isSeparator()]


class ReaderMenuTests(QtTestCase):
    def test_pdf_window_menus_come_from_the_reader(self):
        from features.pdf.reader.desktop.window import PDFWindow
        window = PDFWindow('fixture.pdf', pdf_bytes())
        window.show()
        self.addCleanup(window.close)
        self.assertIn('Close', labels(window, 'File'))
        self.assertIn('Find…', labels(window, 'Edit'))
        view = labels(window, 'View')
        for label in ('Zoom In', 'Zoom Out', 'Fit Page', 'Next Page', 'Full screen'):
            self.assertIn(label, view)
        next_page = next(a for a in window.command_menus.actions if a.text() == 'Next Page')
        next_page.trigger()
        self.assertEqual(window.index, 1)

    def test_library_preview_publishes_the_reader_in_front(self):
        from features.notes_library.files.desktop.preview import LibraryFilePreview
        host = qt.QWidget()
        self.addCleanup(host.deleteLater)
        preview = LibraryFilePreview(host)
        preview.reader.open(pdf_bytes())
        preview.browser.setCurrentWidget(preview.reader)
        ids = [command.id for command in preview.commands()]
        self.assertIn('find', ids)
        self.assertIn('next-page', ids)
        pixmap = qt.QPixmap(20, 20)
        pixmap.fill(qt.QColor('red'))
        preview.browser.setCurrentWidget(preview.browser.scroll)
        preview.browser.scroll.set_pixmap(pixmap)
        self.assertEqual([command.id for command in preview.commands()], ['zoom-in', 'zoom-out', 'fit-page'])
        preview.reader.close_document()


if __name__ == '__main__':
    unittest.main()
