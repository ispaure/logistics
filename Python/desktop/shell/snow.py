"""A small, input-transparent seasonal decoration owned by the desktop shell."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from random import Random
from time import monotonic

from commonUtils.ui import pyside as qt
from feature_registry.settings import settings_store
from services.seasonal import snow_enabled

CONFIG = Path(__file__).resolve().parents[2] / 'configFile.ini'
FIELD = ('Appearance', 'seasonal_snow_bool')


class SnowOverlay(qt.QWidget):
    def __init__(self, surface):
        super().__init__(surface)
        self.setAttribute(qt.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(qt.Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(qt.Qt.FocusPolicy.NoFocus)
        self.store = settings_store(CONFIG)
        rng = Random(15)
        self.flakes = [(rng.random(), rng.random(), rng.uniform(12, 28),
                        rng.uniform(1.5, 3)) for _ in range(32)]
        self.started = monotonic()
        self.animation = qt.QTimer(self)
        self.animation.setInterval(33)
        self.animation.timeout.connect(self.update)
        self.poll = qt.QTimer(self)
        self.poll.setInterval(1000)
        self.poll.timeout.connect(self.refresh)
        self.poll.start()
        surface.installEventFilter(self)
        window = surface.window()
        if window is not surface:
            window.installEventFilter(self)
        self.style_hints = qt.QApplication.instance().styleHints()
        self.accessibility = self.style_hints.accessibility()
        self.accessibility.contrastPreferenceChanged.connect(self.refresh)
        self.refresh()

    def refresh(self, *args):
        surface = self.parentWidget()
        if not surface.isVisible():
            self.hide()
            self.animation.stop()
            return
        high_contrast = (self.accessibility.contrastPreference() ==
                         qt.Qt.ContrastPreference.HighContrast)
        from services.skins import media
        high_contrast = high_contrast or media.current().profile.high_contrast
        enabled = self.store.safe_values().get(FIELD, 'true').lower() == 'true'
        active = snow_enabled(enabled, high_contrast)
        self.setVisible(active)
        if active:
            self.setGeometry(surface.rect())
            self.raise_()
        window = surface.window()
        if active and not window.isMinimized() and window.isActiveWindow():
            if not self.animation.isActive():
                self.animation.start()
        else:
            self.animation.stop()

    def eventFilter(self, watched, event):
        if event.type() in (qt.QEvent.Type.Resize, qt.QEvent.Type.Show,
                            qt.QEvent.Type.Hide, qt.QEvent.Type.WindowActivate,
                            qt.QEvent.Type.WindowDeactivate, qt.QEvent.Type.WindowStateChange):
            self.refresh()
        return False

    def paintEvent(self, event):
        painter = qt.QPainter(self)
        painter.setRenderHint(qt.QPainter.RenderHint.Antialiasing)
        painter.setPen(qt.Qt.PenStyle.NoPen)
        painter.setBrush(qt.QColor(180, 204, 228, 155))
        elapsed = monotonic() - self.started
        for x, y, speed, radius in self.flakes:
            painter.drawEllipse(qt.QPointF((x * self.width() + elapsed * 4) % max(1, self.width()),
                (y * self.height() + elapsed * speed) % max(1, self.height())), radius, radius)
