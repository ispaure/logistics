"""One look for mobile "busy" feedback: a thin progress strip or a small spinner.

Screens that show work in progress (opening, copying, transferring, counting)
take their bar or spinner from here so height and spacing match everywhere.
Page-sized loading inside an article uses commonUtils' ``PageLoading``; its
spinner shares ``SPINNER_SIZE``. Feature packages may import this module
directly; it depends only on Toga.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__status__ = "Production"

import toga
from toga.style import Pack
from toga.style.pack import CENTER, ROW

BUSY_BAR_HEIGHT = 6
BUSY_MARGIN = 8
SPINNER_SIZE = 24


def busy_bar(*, max=None, value=0):
    """A progress strip; ``max=None`` runs indeterminately once started."""
    bar = toga.ProgressBar(max=max, style=Pack(height=BUSY_BAR_HEIGHT, margin_top=BUSY_MARGIN,
                                               margin_bottom=BUSY_MARGIN))
    if max is not None:
        bar.value = value
    return bar


def busy_spinner():
    return toga.ActivityIndicator(style=Pack(width=SPINNER_SIZE, height=SPINNER_SIZE, margin_right=BUSY_MARGIN))


def busy_row(*children, running=True):
    """A spinner followed by its caption, aligned on one line."""
    spinner = busy_spinner()
    if running:
        spinner.start()
    row = toga.Box(children=[spinner, *children], style=Pack(direction=ROW, align_items=CENTER))
    row.spinner = spinner
    return row
