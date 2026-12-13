"""The desktop PDF reader itself, embedded by the PDF window and the Notes Library.

``PDFReaderView`` is the reading surface with its own controls: the page field
("‹ [page] of N ›"), Find (Ctrl+F), "Undo page jump" after following a link,
drag to scroll, and zoom at the right of a bar along the bottom. Hosts add
only what belongs to them (the window: full screen, annotation and saved
position) and decide where the page field sits (``pager_in_controls``; the
library places it beside its breadcrumbs).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from PySide6.QtCore import QByteArray, QEvent, QTimer, Signal
from .continuous import ContinuousPDFView, load_pdf


class PDFReaderView(qt.QWidget):
    page_changed = Signal(int)

    def __init__(self, parent=None, *, pager_in_controls=True):
        super().__init__(parent)
        from commonUtils.ui.readers.reader_chrome import reader_button
        from .page_controls import PageField, ZoomControls
        self.document = self.buffer = self.search = None
        self.index, self.start, self.dragged, self.link_return = 0, None, False, None
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.controls = qt.QHBoxLayout()
        # "‹ [page] of N ›": type a page number and press Enter to go there.
        self.pager = PageField(self)
        self.pager.page_requested.connect(self.go)
        self.previous, self.following = self.pager.previous, self.pager.following
        if pager_in_controls:
            self.controls.addWidget(self.pager)
        else:
            self.pager.hide()
        self.undo_jump = qt.QPushButton('Undo page jump')
        self.undo_jump.hide()
        self.undo_jump.clicked.connect(self.undo_link_jump)
        self.controls.addWidget(self.undo_jump)
        self.link_timer = QTimer(self)
        self.link_timer.setSingleShot(True)
        self.link_timer.timeout.connect(self.clear_link_return)
        self.controls.addStretch(1)
        self.find_button = reader_button(self, 'Find in PDF', text='Find in PDF')
        self.find_button.setCheckable(True)
        self.controls.addWidget(self.find_button)
        layout.addLayout(self.controls)
        self.search_slot = qt.QVBoxLayout()
        self.search_slot.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self.search_slot)
        from PySide6.QtGui import QShortcut, QKeySequence
        self.find_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self)
        self.find_shortcut.setContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.find_shortcut.activated.connect(self.show_find)
        self.view = ContinuousPDFView(self)
        self.view.viewport().installEventFilter(self)
        self.view.installEventFilter(self)
        layout.addWidget(self.view, 1)
        # Zoom at the right of a bar along the bottom, as in the notebook editor.
        self.footer = qt.QWidget(self)
        footer = qt.QHBoxLayout(self.footer)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addStretch(1)
        self.zoom = ZoomControls(self.view, self.footer)
        footer.addWidget(self.zoom)
        layout.addWidget(self.footer)
        self.view.pageNavigator().currentPageChanged.connect(self.sync_page)

    # --- Document ---------------------------------------------------------------------------------------------------

    def open(self, data):
        """Show a PDF from its bytes; raises ValueError when it cannot be read."""
        self.close_document()
        self.document, self.buffer = load_pdf(self.view, data)
        self.view.setDocument(self.document)
        self.pager.set_count(self.document.pageCount())
        from .search import PDFSearchBar
        self.search = PDFSearchBar(data, self.go, self)
        self.search.hide()
        self.search_slot.addWidget(self.search)
        self.find_button.toggled.connect(self.search.setVisible)
        self.index = 0
        self.view.verticalScrollBar().setValue(0)
        self.view.jump(0)
        self.sync_page(self.view.pageNavigator().currentPage())

    @property
    def page_count(self):
        return self.document.pageCount() if self.document is not None else 0

    def close_document(self):
        self.clear_link_return()
        if self.search is not None:
            self.find_button.toggled.disconnect(self.search.setVisible)
            self.find_button.setChecked(False)
            self.search.dispose()
            self.search_slot.removeWidget(self.search)
            self.search.deleteLater()
            self.search = None
        if self.document is not None:
            self.view.setDocument(None)
            self.document.close()
            self.document.deleteLater()
            self.document = None
        if self.buffer is not None:
            self.buffer.close()
            self.buffer.setData(QByteArray())
            self.buffer.deleteLater()
            self.buffer = None

    # --- Navigation -------------------------------------------------------------------------------------------------

    def go(self, index):
        if not 0 <= index < self.page_count:
            return
        self.clear_link_return()
        from services.documents.ui.page_transition import page_slide
        slide = page_slide(self.view.viewport())
        slide.begin(index - self.index, vertical=True)
        self.view.jump(index)
        self.sync_page(self.view.pageNavigator().currentPage())
        slide.finish()

    def sync_page(self, index):
        if index != self.index:
            self.clear_link_return()
        self.index = index
        self.pager.set_page(index)
        self.page_changed.emit(index)

    def show_find(self):
        if self.search is None:
            return
        self.find_button.setChecked(True)
        self.search.input.setFocus()
        self.search.input.selectAll()

    def clear_link_return(self):
        self.link_timer.stop()
        self.link_return = None
        self.undo_jump.hide()

    def offer_link_return(self, previous):
        if self.index != previous:
            self.link_return = previous
            self.undo_jump.show()
            self.link_timer.start(3000)

    def undo_link_jump(self):
        previous = self.link_return
        self.clear_link_return()
        if previous is not None:
            self.go(previous)

    def eventFilter(self, watched, event):
        # Drag the page to scroll; a click that follows a link offers to go back.
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == qt.Qt.MouseButton.LeftButton:
            self.start = event.position()
            self.dragged = False
        elif kind == QEvent.Type.MouseMove and self.start is not None:
            delta = event.position() - self.start
            if self.dragged or delta.manhattanLength() >= qt.QApplication.startDragDistance():
                bar = self.view.verticalScrollBar()
                bar.setValue(bar.value() - round(delta.y()))
                self.start = event.position()
                self.dragged = True
                return True
        elif kind == QEvent.Type.MouseButtonRelease and self.start is not None:
            self.start = None
            if self.dragged:
                return True
            previous = self.index
            QTimer.singleShot(0, self, lambda: self.offer_link_return(previous))
        return super().eventFilter(watched, event)
