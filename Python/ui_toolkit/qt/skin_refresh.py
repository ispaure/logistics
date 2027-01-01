"""A window-local paper texture and optional refresh pulse."""

import sys
from time import monotonic

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QStyle, QWidget
from shiboken6 import isValid

from services.skins import paper


def configure(app, profile):
    effect = getattr(app, '_paper_effect', None)
    if profile.simulate:
        if effect is None:
            effect = app._paper_effect = PaperEffect(app)
        effect.refresh_enabled = profile.refresh
        effect.attach(app.activeWindow())
    elif effect is not None:
        app.removeEventFilter(effect)
        effect.clear()
        app._paper_effect = None
        effect.deleteLater()


class PaperEffect(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.refresh_enabled = False
        self.overlay = None
        self.last = -1.0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(paper.REFRESH_IDLE_MS)
        self.timer.timeout.connect(self.pulse)
        app.installEventFilter(self)

    def attach(self, window):
        if window is None or not isValid(window) or not window.isVisible():
            return
        if self.overlay is not None and isValid(self.overlay) and self.overlay.parentWidget() is window:
            self.overlay.raise_()
            if not self.refresh_enabled:
                self.overlay.stop()
            return
        self.clear()
        self.overlay = Overlay(window)
        self.overlay.show()
        self.overlay.raise_()

    def clear(self):
        self.timer.stop()
        if self.overlay is not None and isValid(self.overlay):
            self.overlay.stop()
            self.overlay.hide()
            self.overlay.deleteLater()
        self.overlay = None

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.WindowActivate, QEvent.Type.Show) and isinstance(watched, QWidget) and watched.isWindow():
            self.attach(watched)
        overlay = self.overlay
        if overlay is None or not isValid(overlay):
            return False
        if kind == QEvent.Type.Resize and watched is overlay.parentWidget():
            overlay.setGeometry(watched.rect())
        if self.refresh_enabled and isinstance(watched, QWidget) and watched.window() is overlay.parentWidget():
            if kind in (QEvent.Type.Wheel, QEvent.Type.Scroll):
                self.timer.start()
            elif kind == QEvent.Type.KeyRelease and event.key() in (Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
                self.timer.start()
        return False

    def pulse(self):
        overlay = self.overlay
        now = monotonic()
        if (self.refresh_enabled and overlay is not None and isValid(overlay) and overlay.isVisible()
                and now - self.last >= paper.REFRESH_COOLDOWN_MS / 1000
                and not reduced_motion(overlay)):
            self.last = now
            overlay.raise_()
            overlay.animation.start()


def reduced_motion(widget):
    if not widget.style().styleHint(QStyle.StyleHint.SH_Widget_Animate, None, widget):
        return True
    if sys.platform == 'darwin':
        try:
            from AppKit import NSWorkspace
            return bool(NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion())
        except ImportError:
            return False
    if sys.platform == 'win32':
        from ctypes import byref, c_int, windll
        enabled = c_int(1)
        windll.user32.SystemParametersInfoW(0x1042, 0, byref(enabled), 0)
        return not enabled.value
    return False


class Overlay(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(parent.rect())
        self.opacity = 0.0
        self.ink = QColor(paper.REFRESH_INK)
        self.tile = QPixmap(3, 3)
        self.tile.fill(Qt.GlobalColor.transparent)
        with QPainter(self.tile) as painter:
            painter.setPen(QColor(41, 40, 32, 17))
            painter.drawPoint(1, 1)
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(.115)
        self.animation.setEndValue(0.0)
        self.animation.setDuration(paper.REFRESH_DURATION_MS)
        self.animation.valueChanged.connect(self._opacity)

    def _opacity(self, value):
        self.opacity = value
        self.update()

    def stop(self):
        self.animation.stop()
        self._opacity(0.0)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.drawTiledPixmap(event.rect(), self.tile, event.rect().topLeft())
            if self.opacity:
                self.ink.setAlphaF(self.opacity)
                painter.fillRect(event.rect(), self.ink)
