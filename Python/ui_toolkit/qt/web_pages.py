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


def window_color():
    """The app's window colour, which document pages also use behind their content."""
    return QApplication.palette().color(QPalette.ColorRole.Window)


class _FollowPalette(QObject):
    """Repaint the page background when the app switches between light and dark."""

    def __init__(self, page, view):
        super().__init__(page)
        self.page = page
        view.installEventFilter(self)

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
    if view is not None:
        _FollowPalette(page, view)
    return page
