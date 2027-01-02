"""A window-local paper texture and optional refresh pulse."""

import sys
from time import monotonic

from PySide6.QtCore import QEvent, QObject, Signal, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QStyle, QTabBar, QWidget
from shiboken6 import isValid

from services.skins import media, paper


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
            self.overlay.apply_profile(self.refresh_enabled, self.ghost_enabled)
            if not (self.refresh_enabled or self.ghost_enabled):
                self.timer.stop()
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
            if self.protection.protected():
                return
            overlay.capture()
        if overlay.previous is not None:
            self.timer.start()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.WindowActivate, QEvent.Type.Show) and isinstance(watched, QWidget) and watched.isWindow():
            self.attach(watched)
        overlay = self.overlay
        if overlay is None or not isValid(overlay):
            return False
        if kind == QEvent.Type.Resize and watched is overlay.parentWidget():
            self.clear_motion()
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
        if self.protection.protected():
            self.clear_motion()
            return
        self.last = now
        overlay.refresh(self.refresh_enabled, self.ghost_enabled)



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
        self.elapsed = 0.
        self.previous = None
        self.layers = {}
        self.tile = QPixmap()
        self.dark = None
        self.texture = None
        self.started = 0.
        self.animation = QTimer(self)
        self.animation.timeout.connect(self.advance)
        self.recolor()

    def recolor(self):
        dark = self.parentWidget().palette().window().color().lightness() < 128
        texture_level = media.current().profile.texture
        if (dark, texture_level) != (self.dark, self.texture):
            if dark != self.dark:
                self.stop()
            self.dark, self.texture = dark, texture_level
            self.tile.loadFromData(paper.texture_png(dark, texture_level))
            self.tile.setDevicePixelRatio(2)
            self.update()

    def capture(self):
        self.stop()
        self.previous = self.sample()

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
            return None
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
        return residue

    def apply_profile(self, refresh, ghost):
        if not refresh:
            self.layers.pop('refresh', None)
        if not ghost:
            self.layers.pop('ghost', None)
        if not self.layers:
            self.animation.stop()
        if not (refresh or ghost):
            self.stop()
        self.update()

    def refresh(self, refresh, ghost):
        before, self.previous = self.previous, None
        if before is None or not (refresh or ghost):
            return
        after = self.sample()
        if after is None or before.size != after.size:
            return
        if ghost:
            self.add_layer('ghost', paper.ink_change(before, after), paper.IMPRINT_STOPS, paper.IMPRINT_CLEAR_MS)
        if refresh:
            self.add_layer('refresh', paper.ink_change(after, before), paper.stepped_refresh_stops(), paper.REFRESH_DURATION_MS)
        if self.layers:
            self.raise_()
            self.started = monotonic()
            self.elapsed = 0.
            self.update()
            self.animation.start(paper.REFRESH_FRAME_MS)

    def add_layer(self, kind, image, stops, duration):
        if image is None or image.getchannel('A').getbbox() is None:
            return
        raw = image.tobytes()
        mask = QImage(raw, image.width, image.height, image.width * 4, QImage.Format.Format_RGBA8888)
        self.layers[kind] = QPixmap.fromImage(mask), stops, duration

    def advance(self):
        self.elapsed = (monotonic() - self.started) * 1000
        self.layers = {kind: layer for kind, layer in self.layers.items() if self.elapsed < layer[2]}
        if not self.layers:
            self.animation.stop()
        elif self.elapsed >= paper.REFRESH_DURATION_MS and self.animation.interval() != 250:
            self.animation.setInterval(250)
        self.update()

    def stop(self):
        self.animation.stop()
        self.previous = None
        self.layers.clear()
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.drawTiledPixmap(event.rect(), self.tile, event.rect().topLeft())
            for image, stops, duration in self.layers.values():
                fraction = self.elapsed / duration
                opacity = paper.waveform_opacity(stops, fraction)
                if opacity > 0:
                    painter.setOpacity(opacity)
                    painter.drawPixmap(self.rect(), image)
