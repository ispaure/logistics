"""Desktop web pages that open without a white flash in dark mode."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from PySide6.QtCore import QObject, QEvent
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid

from services.skins import media
from services.skins.web import update_script


def _apply_media(page):
    if isValid(page):
        page.runJavaScript(update_script())
    else:
        media.unfollow(page)

def window_color():
    """The app's window colour, which document pages also use behind their content."""
    return QApplication.palette().color(QPalette.ColorRole.Window)


class _PageAppearance(QObject):
    """Follow the palette and reapply document presentation after navigation."""

    def __init__(self, page, view):
        super().__init__(page)
        self.page = page
        if view is not None:
            view.installEventFilter(self)
        media.follow(page, _apply_media)
        page.loadFinished.connect(self.loaded)

    def loaded(self, ok):
        if ok and media.current() != media.MediaPreferences():
            _apply_media(self.page)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.PaletteChange:
            self.page.setBackgroundColor(window_color())
        return False


def match_theme(page, view=None):
    """Paint ``page`` in the window colour until its own content draws.

    A web page is white until its first frame, which flashes on a dark theme
    while a notebook, board or Neural view is built. Call this as soon as the page
    exists, before it loads; pass its ``view`` to follow later theme changes.
    """
    page.setBackgroundColor(window_color())
    if not getattr(page, '_appearance_binding', None):
        page._appearance_binding = _PageAppearance(page, view)
    return page
