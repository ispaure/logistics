"""Library file preview: images, details and video, and PDFs through the reader the shared document layer lends."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt


def prepare_file_preview(content):
    """Decode into a QImage on the document worker, before widget publication."""
    image = None
    if content.image:
        from features.images.viewer.desktop.decoding import read_oriented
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
        # The image viewer's own surface, fitted to the page width here.
        from features.images.viewer.desktop.image_view import ImageView
        self.scroll = ImageView(fit_width=True)
        self.canvas = self.scroll.canvas
        self.canvas.setStyleSheet('background: white')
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
            self.scroll.set_pixmap(self.pixmap)
        else:
            self.details.setHtml(content.html())
            self.setCurrentWidget(self.details)

    def toHtml(self):
        return self.content.html() if self.content is not None else ''

    def toPlainText(self):
        return self.details.toPlainText()

    def fit_image(self):
        self.scroll.fit()

    def clear(self):
        if self.video is not None:
            self.removeWidget(self.video)
            self.video.retire()
            self.video = None
        self.content, self.pixmap = None, qt.QPixmap()
        self.scroll.clear()
        self.details.clear()


class LibraryFilePreview(qt.QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.preview, self.index = None, 0
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # The same reader as the PDF window (Find, link undo, drag to scroll,
        # zoom along the bottom), when a feature lends one. Its controls row,
        # with the page field and Find, is the document's own row under the
        # breadcrumbs (line 3). Without it, a PDF shows its pages as images.
        from services.documents.embedded_readers import find
        self.browser = PreviewBrowser()
        layout.addWidget(self.browser, 1)
        reader = find('pdf', 'desktop')
        self.reader = reader(pager_in_controls=True) if reader is not None else None
        self.pager = self.pdf = self.zoom = self.footer = None
        if self.reader is not None:
            self.reader.page_changed.connect(self.sync_page)
            self.browser.addWidget(self.reader)
            self.pager, self.pdf = self.reader.pager, self.reader.view
            self.zoom, self.footer = self.reader.zoom, self.reader.footer
        # Switching between a PDF and an image changes the menus (Find, pages, zoom).
        changed = getattr(parent, 'commands_changed', None)
        if changed is not None:
            self.browser.currentChanged.connect(changed)

    def commands(self):
        """The commands of the reader in front: the PDF reader's or the image viewer's."""
        current = self.browser.currentWidget()
        if current is self.reader and self.reader is not None:
            return self.reader.commands()
        if current is self.browser.scroll:
            return self.browser.scroll.commands()
        return []

    def hideEvent(self, event):
        if self.browser.video is not None:
            self.browser.video.player.pause()
        if self.pager is not None:
            self.pager.hide()
        super().hideEvent(event)

    def load(self, preview, prepared):
        self.clear()
        self.preview, self.index = preview, 0
        if preview.document is not None and self.reader is not None:
            self.reader.open(preview.document.data)
            self.browser.setCurrentWidget(self.reader)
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
        if self.pager is None:
            return
        self.pager.setVisible(self.reader.page_count > 1 and self.isVisible()
                              and self.browser.currentWidget() is self.reader)

    def showEvent(self, event):
        super().showEvent(event)
        self.update_controls()

    def show_page(self, index):
        if self.reader is not None:
            self.reader.go(index)

    def sync_page(self, index):
        self.index = index
        self.update_controls()

    def clear(self):
        if self.reader is not None:
            self.reader.close_document()
        self.browser.clear()
        if self.preview is not None:
            self.preview.close()
            self.preview = None
