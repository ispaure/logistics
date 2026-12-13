"""Library documents save themselves while you edit (desktop).

One helper serves every editor the library embeds (Markdown, text, notebooks,
canvases, boards, bases and Kanban): once the document in front has unsaved
changes and the keyboard, mouse and pen have been quiet for a moment, it
saves through the page's own ``save_current_document``, exactly as Ctrl+S
would. Only lasting, writable storage autosaves; session-only or read-only
libraries keep asking on leave and show their Save button.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QTimer
from commonUtils.ui import pyside as qt

QUIET_MS = 1500     # Input pause before a save, so a save never lands mid-stroke or mid-word.
CHECK_MS = 750

_INPUT = frozenset((
    QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
    QEvent.Type.MouseButtonDblClick, QEvent.Type.Wheel, QEvent.Type.TabletPress, QEvent.Type.TabletMove,
    QEvent.Type.TabletRelease, QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd,
    QEvent.Type.InputMethod,
))


def autosaves(page):
    """Whether documents in this library page save themselves."""
    library = getattr(page, 'library', None)
    if library is None or not library.writable or getattr(page, 'locked', False):
        return False
    from services.documents.storage import DocumentPolicy
    try:
        return bool(DocumentPolicy.for_provider(page.provider).persistent)
    except (AttributeError, OSError, ValueError):
        return False


def unsaved(page):
    """Whether the document in front has changes its editor can save."""
    current = page.document_stack.currentWidget()
    if current is None or current is getattr(page, 'file_preview', None):
        return False
    if current in page.structured_editors.values():
        return bool(getattr(current, 'dirty', False))
    if current is page.text_document and current is not None:
        return current.dirty and getattr(current, 'writable', False)
    if current is page.canvas and current is not None:
        document = current.document
        return document is not None and document.dirty and document.can_autosave
    viewer = page.viewer
    return bool(viewer.allow_edit and viewer.is_modified and viewer.document_state.loaded_path is not None)


class LibraryAutoSave(QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.quiet = QElapsedTimer()
        self.quiet.start()
        self.timer = QTimer(self)
        self.timer.setInterval(CHECK_MS)
        self.timer.timeout.connect(self.check)
        self.timer.start()
        qt.QApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in _INPUT:
            self.quiet.restart()
        return False

    def check(self):
        page = self.page
        if (self.quiet.elapsed() < QUIET_MS or getattr(page, 'closing', False) or not page.isVisible()
                or page.document_saving or not autosaves(page)):
            return
        try:
            if unsaved(page):
                page.save_current_document()
        except (AttributeError, RuntimeError):
            pass  # The page is changing documents; the next check looks again.
