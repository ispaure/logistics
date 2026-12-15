"""Per-window Reading controller for a file browser; the feature declaration installs its capabilities."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from features.reading.comics.desktop.browser_services import ComicBrowserServices


class ReadingBrowserController(qt.QObject, ComicBrowserServices):
    """The file browser's controller for Reading: comics directly, books through a ``BooksController`` made on first use."""

    suggestions_changed = qt.Signal(object)
    idle = qt.Signal()

    def __init__(self, host):
        super().__init__(host)
        self.browser_host = host
        # A book-only host (a standalone page) has no file browser of its own.
        self.file_browser = getattr(host, 'file_browser', host)
        self.model = getattr(self.file_browser, 'model', None)
        self.metadata_windows = []
        self.reader_connections = []
        self.reader_busy = False
        self.close_after_catalog = False
        self.suggestions = {}

    def _metadata_saved(self, path):
        self.file_browser.refresh_item(path)

    def _reader_finished(self):
        ComicBrowserServices._reader_finished(self)
        self._notify_idle()

    def _notify_idle(self):
        if self.close_after_catalog:
            self.idle.emit()

    def prepare_close(self):
        from commonUtils.ui.document_host import host_keeps_document
        self.close_after_catalog = True
        books = getattr(self, '_books_controller', None)
        if books is not None and not books.prepare_close():
            return False
        if self.reader_busy:
            return False
        for window in self.metadata_windows:
            if host_keeps_document(window):
                continue
            if window.busy:
                # Saves may use a new Operation after initial metadata loading.
                window.operation.finished.connect(self._notify_idle)
                return False
            if window.isVisible():
                window.reject()
                if window.isVisible():
                    return False
        return True
