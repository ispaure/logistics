"""Open and retain independent native comic reader windows."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.ui import pyside as qt
from ..pages import ComicPages
from .window import ComicReaderWindow
from commonUtils.archives.zip_access import ArchivePasswordError
from ui_toolkit.qt.documents.archive_password import ask_password

_windows = []


def reload_saved_metadata(path, *, source=None):
    """Refresh readers of this archive in the same provider context."""
    for window in tuple(_windows):
        if window.pages.document.source is source:
            window.reload_saved_metadata(path)


def open_reader(comic, *, prepare_window=None):
    """Called on the GUI thread, optionally with pages prepared in a worker."""
    if isinstance(comic, ComicPages):
        pages = comic
    else:
        password = None
        while True:
            try:
                pages = ComicPages(Path(comic).absolute(), password=password)
                break
            except ArchivePasswordError as error:
                password = ask_password(Path(comic), str(error))
                if password is None:
                    return None
    existing = next((window for window in _windows if window.pages.path == pages.path
                     and window.pages.document.source is pages.document.source
                     and not window.closing
                     and window.pages.document.unchanged()), None)
    if existing is not None:
        # Returning to an already-open reader should preserve full screen or
        # maximization. Only a minimized reader needs its normal state restored.
        from commonUtils.ui.document_host import show_document
        return show_document(existing)
    window = ComicReaderWindow(pages)
    if prepare_window is not None:
        prepare_window(window)
    _windows.append(window)
    window.destroyed.connect(lambda: _windows.remove(window) if window in _windows else None)
    qt.QApplication.instance().aboutToQuit.connect(window.shutdown)
    from commonUtils.ui.document_host import show_document
    if show_document(window) is None:
        window.close()
        return None
    return window
