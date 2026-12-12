"""Library-owned read-only file preview with continuous PDF scrolling."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from PySide6.QtCore import QByteArray
from features.pdf.ui.continuous import ContinuousPDFView, load_pdf


def prepare_file_preview(content):
    """Decode into a QImage on the document worker, before widget publication."""
    image = None
    if content.image:
        from features.images.ui.decoding import read_oriented
        buffer = qt.QBuffer()
        buffer.setData(content.image)
        buffer.open(qt.QIODevice.OpenModeFlag.ReadOnly)
        try:
            image = read_oriented(qt.QImageReader(buffer), content.image)
        finally:
            buffer.close()
    return content, image


class PreviewBrowser(qt.QStackedWidget):
    def __init__(self):
        super().__init__()
        self.content, self.pixmap = None, qt.QPixmap()
        self.video = None
        self.details = qt.QTextBrowser()
        self.details.setOpenLinks(False)
        self.details.setOpenExternalLinks(False)
        self.scroll = qt.QScrollArea()
        self.scroll.setAlignment(qt.Qt.AlignmentFlag.AlignHCenter | qt.Qt.AlignmentFlag.AlignTop)
        self.canvas = qt.QLabel()
        self.canvas.setStyleSheet('background: white')
        self.scroll.setWidget(self.canvas)
        self.addWidget(self.details)
        self.addWidget(self.scroll)

    def set_content(self, content, image):
        self.clear()
        self.content = content
        if image is not None:
            self.pixmap = qt.QPixmap.fromImage(image)
            if self.pixmap.isNull():
                self.details.setPlainText('Cannot decode this image.')
                self.setCurrentWidget(self.details)
                return
            self.setCurrentWidget(self.scroll)
            self.fit_image()
            self.scroll.verticalScrollBar().setValue(0)
        else:
            self.details.setHtml(content.html())
            self.setCurrentWidget(self.details)

    def toHtml(self):
        return self.content.html() if self.content is not None else ''

    def toPlainText(self):
        return self.details.toPlainText()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_image()

    def fit_image(self):
        if not self.pixmap.isNull():
            width = min(self.pixmap.width(), max(1, self.scroll.viewport().width() - 16))
            scaled = self.pixmap.scaledToWidth(width, qt.Qt.TransformationMode.SmoothTransformation)
            self.canvas.setPixmap(scaled)
            self.canvas.resize(scaled.size())

    def clear(self):
        if self.video is not None:
            self.removeWidget(self.video)
            self.video.retire()
            self.video = None
        self.content, self.pixmap = None, qt.QPixmap()
        self.canvas.clear()
        self.details.clear()


class LibraryFilePreview(qt.QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.preview, self.index = None, 0
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # The page field sits beside the breadcrumbs (the document page places
        # it there); zoom sits at the right of a bar along the bottom, as in
        # the desktop notebook editor.
        from features.pdf.ui.page_controls import PageField, ZoomControls
        self.pager = PageField()
        self.pager.page_requested.connect(self.show_page)
        self.pager.hide()
        self.browser = PreviewBrowser()
        layout.addWidget(self.browser, 1)
        self.pdf = ContinuousPDFView()
        self.pdf.pageNavigator().currentPageChanged.connect(self.sync_page)
        self.browser.addWidget(self.pdf)
        self.footer = qt.QWidget()
        footer = qt.QHBoxLayout(self.footer)
        footer.setContentsMargins(8, 0, 8, 0)
        footer.addStretch(1)
        self.zoom = ZoomControls(self.pdf, self.footer)
        footer.addWidget(self.zoom)
        layout.addWidget(self.footer)
        self.browser.currentChanged.connect(lambda: self.footer.setVisible(self.browser.currentWidget() is self.pdf))
        self.footer.hide()
        self.pdf_buffer = None

    def hideEvent(self, event):
        if self.browser.video is not None:
            self.browser.video.player.pause()
        self.pager.hide()
        super().hideEvent(event)

    def load(self, preview, prepared):
        self.clear()
        self.preview, self.index = preview, 0
        if preview.document is not None:
            document, self.pdf_buffer = load_pdf(self.pdf, preview.document.data)
            self.pdf.setDocument(document)
            self.pdf.verticalScrollBar().setValue(0)
            self.pdf.jump(0)
            self.browser.setCurrentWidget(self.pdf)
        else:
            self.browser.set_content(*prepared)
        if preview.video_url:
            from pathlib import PurePosixPath
            from commonUtils.ui.markdown.videos import VideoCard
            self.browser.video = VideoCard(self.browser, preview.video_url, PurePosixPath(preview.path).name)
            self.browser.addWidget(self.browser.video)
            self.browser.setCurrentWidget(self.browser.video)
        self.update_controls()

    def update_controls(self):
        count = self.preview.count if self.preview else 0
        if self.pager.count != count:
            self.pager.set_count(count)
        self.pager.set_page(self.index)
        self.pager.setVisible(count > 1 and self.isVisible())

    def showEvent(self, event):
        super().showEvent(event)
        self.update_controls()

    def show_page(self, index):
        if self.pdf.document() is not None and 0 <= index < self.pdf.document().pageCount():
            self.pdf.jump(index)

    def sync_page(self, index):
        self.index = index
        self.update_controls()

    def clear(self):
        document = self.pdf.document()
        if document is not None:
            self.pdf.setDocument(None)
            document.close()
            document.deleteLater()
            self.pdf_buffer.close()
            self.pdf_buffer.setData(QByteArray())
            self.pdf_buffer.deleteLater()
            self.pdf_buffer = None
        self.browser.clear()
        if self.preview is not None:
            self.preview.close()
            self.preview = None
