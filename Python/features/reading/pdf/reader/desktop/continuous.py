"""Qt's continuous document view and its memory-only input."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from PySide6.QtCore import QBuffer, QByteArray, QElapsedTimer, QIODevice, QPointF, QSizeF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import QScroller

from services import smooth_zoom
from ui_toolkit.qt.documents.native_pinch import NativePinch
from ui_toolkit.qt.media_appearance import MediaEffect

MIN_ZOOM, MAX_ZOOM = 0.25, 4.0


class ContinuousPDFView(QPdfView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPageMode(QPdfView.PageMode.MultiPage)
        self.setPageSpacing(10)
        self.setZoomMode(QPdfView.ZoomMode.FitInView)
        QScroller.grabGesture(self.viewport(), QScroller.ScrollerGestureType.TouchGesture)
        self._pinch = NativePinch(self.viewport(), self._magnify)
        # Wheel notches and zoom buttons ease to their level with the same
        # curve as the web editors (services.smooth_zoom).
        self._zoom_target = self._zoom_anchor = None
        self._zoom_applying = False
        self._zoom_clock = QElapsedTimer()
        self._zoom_timer = QTimer(self)
        self._zoom_timer.setInterval(16)
        self._zoom_timer.timeout.connect(self._zoom_frame)
        # A fit chosen while easing wins over the rest of the animation.
        self.zoomModeChanged.connect(self._zoom_mode_changed)
        self._dark_paper = False
        self._applying_palette = False
        self._media_effect = MediaEffect(self.viewport(), 'image')

    # --- Dark paper ---------------------------------------------------------------------------------------------
    # Dark paper inverts what Qt painted, as the notebook editor inverts a PDF
    # page behind its ink: white paper turns black and black text turns white.
    # The space between pages is painted pre-inverted, so it keeps its colour.

    @property
    def dark_paper(self):
        return self._dark_paper

    def set_dark_paper(self, dark):
        dark = bool(dark)
        if dark == self._dark_paper:
            return
        self._dark_paper = dark
        self._apply_gutter()
        self.viewport().update()

    def _apply_gutter(self):
        from PySide6.QtWidgets import QApplication
        self._applying_palette = True
        try:
            if self._dark_paper:
                palette = QApplication.palette(self)
                color = palette.color(QPalette.ColorRole.Dark)
                palette.setColor(QPalette.ColorRole.Dark, QColor(255 - color.red(), 255 - color.green(),
                                                                 255 - color.blue()))
                self.setPalette(palette)
            else:
                self.setPalette(QPalette())
        finally:
            self._applying_palette = False

    def changeEvent(self, event):
        super().changeEvent(event)
        # A new app appearance brings a new gutter colour to invert.
        if (event.type() in (event.Type.PaletteChange, event.Type.ApplicationPaletteChange)
                and self._dark_paper and not self._applying_palette):
            self._apply_gutter()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._dark_paper:
            painter = QPainter(self.viewport())
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Difference)
            painter.fillRect(event.rect(), Qt.GlobalColor.white)
            painter.end()

    def current_factor(self):
        return self.zoomFactor() if self.zoomMode() == QPdfView.ZoomMode.Custom else self.fitted_factor()

    def zoom_toward(self, factor, anchor=None):
        """Ease to ``factor``, keeping the viewport point ``anchor`` still (the centre by default)."""
        self._zoom_target = max(MIN_ZOOM, min(MAX_ZOOM, factor))
        self._zoom_anchor = anchor
        if not self._zoom_timer.isActive():
            self._zoom_clock.start()
            self._zoom_frame(first=True)
            if self._zoom_target is not None:
                self._zoom_timer.start()

    def zoom_now(self, factor, anchor=None):
        self.stop_zoom()
        self._set_factor(max(MIN_ZOOM, min(MAX_ZOOM, factor)), anchor)

    def stop_zoom(self):
        self._zoom_timer.stop()
        self._zoom_target = self._zoom_anchor = None

    def zoom_target(self):
        return self._zoom_target if self._zoom_target is not None else self.current_factor()

    def _zoom_frame(self, first=False):
        if self._zoom_target is None:
            self._zoom_timer.stop()
            return
        elapsed = 16 if first else self._zoom_clock.restart()
        target, anchor = self._zoom_target, self._zoom_anchor
        step = smooth_zoom.eased(self.current_factor(), target, elapsed)
        if step == target:
            self.stop_zoom()
        self._set_factor(step, anchor)

    def _set_factor(self, factor, anchor):
        viewport = self.viewport()
        point = anchor if anchor is not None else QPointF(viewport.width() / 2, viewport.height() / 2)
        before = self.current_factor()
        horizontal, vertical = self.horizontalScrollBar(), self.verticalScrollBar()
        across, down = horizontal.value() + point.x(), vertical.value() + point.y()
        pages = self._page_rects(before, self.zoomMode())
        page = next((index for index, (_, top, size) in enumerate(pages)
                     if down < top + size.height() + self.pageSpacing() / 2), len(pages) - 1)
        self._zoom_applying = True
        try:
            self.setZoomMode(QPdfView.ZoomMode.Custom)
            self.setZoomFactor(factor)
        finally:
            self._zoom_applying = False
        ratio = factor / before if before > 0 else 1
        updated = self._page_rects(factor, QPdfView.ZoomMode.Custom)
        if 0 <= page < min(len(pages), len(updated)):
            left, top, size = pages[page]
            new_left, new_top, new_size = updated[page]
            across = new_left + (across - left) * new_size.width() / max(1, size.width())
            down = new_top + (down - top) * new_size.height() / max(1, size.height())
        else:
            across, down = across * ratio, down * ratio
        horizontal.setValue(round(across - point.x()))
        vertical.setValue(round(down - point.y()))

    def _page_rects(self, factor, mode):
        """Qt centers each PDF page and leaves margins and gaps unscaled."""
        document = self.document()
        if document is None or document.status() != QPdfDocument.Status.Ready:
            return []
        viewport = self.viewport()
        margins, spacing = self.documentMargins(), self.pageSpacing()
        inset = margins.left() + margins.right()
        dpi = self.logicalDpiX() / 72
        viewport_size = viewport.size()
        viewport_size.setWidth(max(1, viewport.width() - inset))
        viewport_size.setHeight(max(1, viewport.height() - spacing))
        sizes = []
        for page in range(document.pageCount()):
            pixels = document.pagePointSize(page) * dpi
            if mode == QPdfView.ZoomMode.Custom:
                size = (pixels * factor).toSize()
            elif mode == QPdfView.ZoomMode.FitInView:
                size = pixels.toSize().scaled(viewport_size, Qt.AspectRatioMode.KeepAspectRatio)
            else:
                pixels = QSizeF(pixels.toSize())
                size = (pixels * (viewport_size.width() / max(1, pixels.width()))).toSize()
            sizes.append(size)
        width = max(viewport.width(), max((size.width() for size in sizes), default=0) + inset)
        top = margins.top()
        rects = []
        for size in sizes:
            rects.append(((width - size.width()) // 2, top, size))
            top += size.height() + spacing
        return rects

    def _magnify(self, factor, point):
        QScroller.scroller(self.viewport()).stop()
        self.zoom_now(self.current_factor() * factor, point)

    def _zoom_mode_changed(self, mode):
        if not self._zoom_applying and mode != QPdfView.ZoomMode.Custom:
            self.stop_zoom()

    def wheelEvent(self, event):
        # Ctrl/Cmd+wheel zooms, as in the notebook editor; the wheel scrolls.
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            QScroller.scroller(self.viewport()).stop()
            anchor = event.position()
            zoom, ease = smooth_zoom.qt_wheel_target(
                self.current_factor(), self.zoom_target(), angle=event.angleDelta().y(),
                pixels=event.pixelDelta().y(), trackpad=event.phase() != Qt.ScrollPhase.NoScrollPhase,
                minimum=MIN_ZOOM, maximum=MAX_ZOOM)
            (self.zoom_toward if ease else self.zoom_now)(zoom, anchor)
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
