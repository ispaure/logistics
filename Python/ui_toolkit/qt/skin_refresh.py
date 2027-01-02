"""A window-local paper texture and optional refresh pulse."""

import sys
from time import monotonic

from PySide6.QtCore import QEvent, QObject, QRect, Signal, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QStyle, QTabBar, QWidget
from shiboken6 import isValid

from services.skins import paper


def transition(window):
    from PySide6.QtWidgets import QApplication

    effect = getattr(QApplication.instance(), '_paper_effect', None)
    if effect is not None:
        effect.attach(window)
        effect.schedule()


def configure(app, profile):
    effect = getattr(app, '_paper_effect', None)
    if profile.simulate:
        if effect is None:
            effect = app._paper_effect = PaperEffect(app)
        effect.refresh_enabled = profile.refresh
        effect.ghost_enabled = profile.ghost
        effect.attach(app.activeWindow())
    elif effect is not None:
        app.removeEventFilter(effect)
        effect.protection.listeners.discard(effect)
        effect.clear()
        app._paper_effect = None
        effect.deleteLater()


class PaperEffect(QObject):
    conceal = Signal()

    def __init__(self, app):
        super().__init__(app)
        self.refresh_enabled = False
        self.ghost_enabled = False
        from ui_toolkit.qt.documents.protection.clipboard import PROTECTION

        self.protection = PROTECTION
        self.protection.listeners.add(self)
        self.conceal.connect(self.clear_motion)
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
            self.overlay.recolor()
            if not self.refresh_enabled and not self.ghost_enabled:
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

    def protection_changed(self, active):
        if active:
            self.conceal.emit()

    def clear_motion(self):
        self.timer.stop()
        if self.overlay is not None and isValid(self.overlay):
            self.overlay.stop()

    def schedule(self):
        overlay = self.overlay
        if (overlay is None or not isValid(overlay) or reduced_motion(overlay)
                or not (self.refresh_enabled or self.ghost_enabled)):
            return
        if not self.timer.isActive():
            if monotonic() - self.last < paper.REFRESH_COOLDOWN_MS / 1000:
                return
            if self.ghost_enabled and not self.protection.protected():
                overlay.capture()
        self.timer.start()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.WindowActivate, QEvent.Type.Show) and isinstance(watched, QWidget) and watched.isWindow():
            self.attach(watched)
        overlay = self.overlay
        if overlay is None or not isValid(overlay):
            return False
        if kind == QEvent.Type.Resize and watched is overlay.parentWidget():
            overlay.setGeometry(watched.rect())
        if kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide) and watched is overlay.parentWidget():
            self.clear_motion()
        if isinstance(watched, QWidget) and watched.window() is overlay.parentWidget():
            if kind in (QEvent.Type.Wheel, QEvent.Type.Scroll):
                self.schedule()
            elif kind == QEvent.Type.MouseButtonPress and isinstance(watched, QTabBar):
                self.schedule()
            elif kind == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
                self.schedule()
        return False

    def pulse(self):
        overlay = self.overlay
        now = monotonic()
        if overlay is None or not isValid(overlay) or not overlay.isVisible() or reduced_motion(overlay):
            return
        if self.protection.protected() or not self.ghost_enabled:
            overlay.image = QPixmap()
        else:
            overlay.erase_current_ink()
        self.last = now
        overlay.refresh = self.refresh_enabled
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
        self.progress = 1.0
        self.refresh = False
        self.image = QPixmap()
        self.tile = QPixmap()
        self.dark = None
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.setDuration(paper.IMPRINT_CLEAR_MS)
        self.animation.valueChanged.connect(self.advance)
        self.animation.finished.connect(self.stop)
        self.recolor()

    def recolor(self):
        dark = self.parentWidget().palette().window().color().lightness() < 128
        if dark != self.dark:
            self.stop()
            self.dark = dark
            self.tile.loadFromData(paper.texture_png(dark))
            self.tile.setDevicePixelRatio(2)
            self.update()

    def capture(self):
        self.stop()
        self.image = self.sample()

    def sample(self):
        from PIL import Image

        self.hide()
        try:
            image = self.parentWidget().grab().toImage().scaled(
                paper.IMPRINT_MAX_EDGE, paper.IMPRINT_MAX_EDGE,
                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        finally:
            self.show()
            self.raise_()
        if image.isNull():
            return QPixmap()
        image = image.convertToFormat(QImage.Format.Format_RGBA8888)
        frame = Image.frombytes('RGBA', (image.width(), image.height()), bytes(image.constBits()))
        tint, weights, bias = paper.imprint_matrix(self.dark)
        # The transfer is linear in luma. Clear all pixels close to paper
        # before holding the old ink over the freshly rendered view.
        slope = sum(weights)
        alpha = frame.convert('L').point([max(0, min(255, round(slope * value + 255 * bias)))
                                         for value in range(256)])
        residue = Image.new('RGBA', frame.size, (round(tint * 255),) * 3 + (0,))
        residue.putalpha(alpha)
        raw = residue.tobytes()
        mask = QImage(raw, image.width(), image.height(), image.width() * 4, QImage.Format.Format_RGBA8888)
        return QPixmap.fromImage(mask)

    def erase_current_ink(self):
        if self.image.isNull():
            return
        current = self.sample()
        if current.size() != self.image.size():
            self.image = QPixmap()
            return
        with QPainter(self.image) as painter:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.drawPixmap(0, 0, current)

    def advance(self, value):
        self.progress = float(value)
        self.update()

    def stop(self):
        self.animation.stop()
        self.image = QPixmap()
        self.advance(1.)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.drawTiledPixmap(event.rect(), self.tile, event.rect().topLeft())
            if not self.image.isNull() and self.progress < 1:
                painter.setOpacity(paper.IMPRINT_ALPHA * (1. - self.progress) ** 2)
                painter.drawPixmap(self.rect(), self.image)
                painter.setOpacity(1.)
            duration = paper.REFRESH_DURATION_MS / paper.IMPRINT_CLEAR_MS
            if self.refresh and self.progress < duration:
                fraction = self.progress / duration
                color = QColor(250, 249, 245) if self.dark else QColor(24, 25, 23)
                color.setAlphaF(.07 * (1. - fraction))
                height = max(2, self.height() // 38)
                y = round(fraction * (self.height() + 2 * height)) - height
                painter.fillRect(QRect(0, y, self.width(), height), color)
