"""The desktop image surface, embedded by the image viewer window and the Notes Library.

The picture first fits its space (the whole window, or the page width in the
library). Ctrl/Cmd+wheel and a trackpad zoom in and out from there with the same smooth
easing as the PDF reader and the editors; ``commands`` gives hosts the Zoom
In/Out and Fit keys (Ctrl/Cmd +, - and 0). Zooming keeps the point under the
pointer still.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, Qt, QTimer
from services import smooth_zoom

MIN_ZOOM, MAX_ZOOM = 1.0, 8.0  # Relative to the fitted size.


class ImageView(qt.QScrollArea):
    def __init__(self, parent=None, *, fit_width=False):
        super().__init__(parent)
        self.fit_width = fit_width
        self.pixmap, self.zoom = qt.QPixmap(), 1.0
        self.setAlignment(qt.Qt.AlignmentFlag.AlignCenter if not fit_width
                          else qt.Qt.AlignmentFlag.AlignHCenter | qt.Qt.AlignmentFlag.AlignTop)
        self.canvas = qt.QLabel()
        self.canvas.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        self.setWidget(self.canvas)
        self._target = self._anchor = None
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._frame)

    # --- Content ----------------------------------------------------------------------------------------------------

    def set_pixmap(self, pixmap):
        self.stop_zoom()
        self.pixmap, self.zoom = pixmap, 1.0
        self.render()
        self.horizontalScrollBar().setValue(0)
        self.verticalScrollBar().setValue(0)

    def clear(self):
        self.stop_zoom()
        self.pixmap, self.zoom = qt.QPixmap(), 1.0
        self.canvas.clear()
        self.canvas.resize(0, 0)

    def fit_scale(self):
        if self.pixmap.isNull():
            return 1.0
        viewport = self.viewport().size()
        if self.fit_width:
            # The page width, never larger than the picture itself.
            return min(1.0, max(1, viewport.width() - 16) / self.pixmap.width())
        return min(max(1, viewport.width()) / self.pixmap.width(), max(1, viewport.height()) / self.pixmap.height())

    def render(self, anchor=None):
        if self.pixmap.isNull():
            return
        bars = self.horizontalScrollBar(), self.verticalScrollBar()
        before = self.canvas.size()
        point = anchor if anchor is not None else QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        fractions = [(bar.value() + offset) / max(1, extent)
                     for bar, offset, extent in zip(bars, (point.x(), point.y()), (before.width(), before.height()))]
        scale = self.fit_scale() * self.zoom
        size = self.pixmap.size() * scale
        scaled = self.pixmap.scaled(size, qt.Qt.AspectRatioMode.KeepAspectRatio,
                                    qt.Qt.TransformationMode.SmoothTransformation)
        self.canvas.setPixmap(scaled)
        self.canvas.resize(scaled.size())
        if before.width() and before.height():
            for bar, fraction, offset, extent in zip(bars, fractions, (point.x(), point.y()),
                                                     (scaled.width(), scaled.height())):
                bar.setValue(round(fraction * extent - offset))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.render()

    def commands(self):
        from services.documents.ui.commands import Command
        keys = qt.QKeySequence.StandardKey
        shown = lambda: not self.pixmap.isNull()
        return [
            Command("zoom-in", "Zoom In", lambda: self.zoom_by(smooth_zoom.BUTTON), "View", (keys.ZoomIn, "Ctrl+="),
                    shown, group="zoom"),
            Command("zoom-out", "Zoom Out", lambda: self.zoom_by(1 / smooth_zoom.BUTTON), "View", keys.ZoomOut,
                    shown, group="zoom"),
            Command("fit-page", "Fit Image", self.fit, "View", "Ctrl+0", shown, group="zoom"),
        ]

    # --- Zoom -------------------------------------------------------------------------------------------------------

    def fit(self):
        self.stop_zoom()
        self.zoom = 1.0
        self.render()

    def zoom_target(self):
        return self._target if self._target is not None else self.zoom

    def zoom_by(self, factor, anchor=None):
        self.zoom_toward(self.zoom_target() * factor, anchor)

    def zoom_toward(self, factor, anchor=None):
        self._target = max(MIN_ZOOM, min(MAX_ZOOM, factor))
        self._anchor = anchor
        if not self._timer.isActive():
            self._clock.start()
            self._frame(first=True)
            if self._target is not None:
                self._timer.start()

    def zoom_now(self, factor, anchor=None):
        self.stop_zoom()
        self.zoom = max(MIN_ZOOM, min(MAX_ZOOM, factor))
        self.render(anchor)

    def stop_zoom(self):
        self._timer.stop()
        self._target = self._anchor = None

    def _frame(self, first=False):
        if self._target is None:
            self._timer.stop()
            return
        elapsed = 16 if first else self._clock.restart()
        target, anchor = self._target, self._anchor
        step = smooth_zoom.eased(self.zoom, target, elapsed)
        if step == target:
            self.stop_zoom()
        self.zoom = step
        self.render(anchor)

    def wheelEvent(self, event):
        modifiers = qt.Qt.KeyboardModifier.ControlModifier | qt.Qt.KeyboardModifier.MetaModifier
        if not event.modifiers() & modifiers or self.pixmap.isNull():
            super().wheelEvent(event)
            return
        anchor = event.position()
        if not event.pixelDelta().isNull():
            # A trackpad follows the fingers directly.
            self.zoom_now(smooth_zoom.target_after_wheel(self.zoom, -event.pixelDelta().y(), pinch=True,
                                                         minimum=MIN_ZOOM, maximum=MAX_ZOOM), anchor)
        elif event.angleDelta().y():
            pixels = -event.angleDelta().y() * smooth_zoom.NOTCH_PIXELS / 120
            self.zoom_toward(smooth_zoom.target_after_wheel(self.zoom_target(), pixels,
                                                            minimum=MIN_ZOOM, maximum=MAX_ZOOM), anchor)
        event.accept()

    def event(self, event):
        # A trackpad pinch on macOS arrives as a native zoom gesture.
        if event.type() == QEvent.Type.NativeGesture and not self.pixmap.isNull():
            if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                self.zoom_now(self.zoom * (1 + event.value()), event.position())
                return True
        return super().event(event)
