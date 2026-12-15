"""Independent reading/editing windows share the browser's close lifecycle."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from features.reading.epub.reader.desktop.reader import BookWindow
from features.reading.library.metadata_editor.desktop.window import MetadataWindow


class BooksController(qt.QObject):
    idle = qt.Signal()

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.browser = getattr(host, 'file_browser', host)
        self.windows = []

    def open(self, path, *, edit=False):
        window = MetadataWindow(path, parent=self.host) if edit else BookWindow(path, parent=self.host)
        self.windows.append(window)
        def removed():
            if window in self.windows:
                self.windows.remove(window)
            from shiboken6 import isValid
            if isValid(self):
                self.idle.emit()
        window.destroyed.connect(removed)
        if edit:
            window.idle.connect(self.idle)
            refresh = getattr(self.browser, 'refresh_item', None)
            if refresh:
                window.saved.connect(refresh)
        else:
            window.reader.idle.connect(self.idle)
        from commonUtils.ui.document_host import show_document
        if edit:
            window.show()
            window.raise_()
            window.activateWindow()
        else:
            show_document(window)
        return window

    def prepare_close(self):
        from commonUtils.ui.document_host import host_keeps_document
        ready = True
        for window in tuple(self.windows):
            if host_keeps_document(window):
                continue
            if window.prepare_close():
                window.close()
            else:
                ready = False
        return ready


def books_controller(context):
    """The book controller of an action's browser: the action's own, or one made on first use beside it."""
    controller = context.controller
    if isinstance(controller, BooksController):
        return controller
    books = getattr(controller, '_books_controller', None)
    if books is None:
        books = BooksController(context.host)
        controller._books_controller = books
        books.idle.connect(controller._notify_idle)
    return books
