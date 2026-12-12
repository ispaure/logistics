"""Qt's continuous document view and its memory-only input."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import QScroller


class ContinuousPDFView(QPdfView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPageMode(QPdfView.PageMode.MultiPage)
        self.setPageSpacing(10)
        self.setZoomMode(QPdfView.ZoomMode.FitInView)
        QScroller.grabGesture(self.viewport(), QScroller.ScrollerGestureType.TouchGesture)

    def wheelEvent(self, event):
        # Ctrl/Cmd+wheel zooms, as in the notebook editor; the wheel scrolls.
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            step = event.angleDelta().y() or event.pixelDelta().y()
            if step:
                factor = self.zoomFactor() if self.zoomMode() == QPdfView.ZoomMode.Custom else self.fitted_factor()
                self.setZoomMode(QPdfView.ZoomMode.Custom)
                self.setZoomFactor(max(0.25, min(4.0, factor * pow(1.0015, step))))
            event.accept()
            return
        # Trackpads provide pixel deltas. Qt's standard scroll bar handles
        # angle deltas from a mouse wheel, including partial wheel steps.
        delta = event.pixelDelta()
        if delta.isNull():
            super().wheelEvent(event)
            return
        QScroller.scroller(self.viewport()).stop()
        vertical = self.verticalScrollBar()
        horizontal = self.horizontalScrollBar()
        vertical.setValue(vertical.value() - delta.y())
        horizontal.setValue(horizontal.value() - delta.x())
        event.accept()

    def fitted_factor(self):
        """The zoom a fit mode shows now, worked out from the first page."""
        document = self.document()
        if document is None or not document.pageCount():
            return 1.0
        size = document.pagePointSize(0)
        dpi = self.logicalDpiX() / 72
        margins = self.documentMargins()
        viewport = self.viewport()
        across = (viewport.width() - margins.left() - margins.right()) / max(1, size.width() * dpi)
        if self.zoomMode() == QPdfView.ZoomMode.FitToWidth:
            return max(0.05, across)
        down = (viewport.height() - margins.top() - margins.bottom()) / max(1, size.height() * dpi)
        return max(0.05, min(across, down))

    def jump(self, index):
        QScroller.scroller(self.viewport()).stop()
        navigator = self.pageNavigator()
        if navigator.currentPage() == index:
            # A repeat jump also returns to the top of the selected page.
            navigator.currentPageChanged.emit(index)
        else:
            navigator.jump(index, QPointF())


def load_pdf(parent, data):
    buffer = QBuffer(parent)
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    document = QPdfDocument(parent)
    document.load(buffer)
    if document.status() != QPdfDocument.Status.Ready or not document.pageCount():
        document.close()
        buffer.close()
        buffer.setData(QByteArray())
        document.deleteLater()
        buffer.deleteLater()
        raise ValueError('Cannot open PDF. It may be damaged or password protected.')
    return document, buffer
