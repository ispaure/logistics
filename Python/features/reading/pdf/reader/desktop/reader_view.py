"""The desktop PDF reader itself, embedded by the PDF window and the Notes Library.

``PDFReaderView`` is the reading surface with its own controls: the page field
("‹ [page] of N ›"), Find (Ctrl+F), "Undo page jump" after following a link,
and drag to scroll. Pages Overview, the page field and zoom share a bottom
bar, as in the desktop notebook editor.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.documents.keymap import qt_keys
from commonUtils.ui import pyside as qt
from PySide6.QtCore import QByteArray, QEvent, QTimer, Signal
from .continuous import ContinuousPDFView, load_pdf


class PDFReaderView(qt.QWidget):
    page_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        from commonUtils.ui.readers.reader_chrome import document_tool_row, reader_button
        from .page_controls import PageField, ZoomControls
        self.document = self.buffer = self.search = None
        self.overview = None
        self.index, self.start, self.dragged, self.link_return = 0, None, False, None
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.controls = document_tool_row(layout)
        # "‹ [page] of N ›": type a page number and press Enter to go there.
        self.pager = PageField(self)
        self.pager.page_requested.connect(self.go)
        self.previous, self.following = self.pager.previous, self.pager.following
        self.undo_jump = qt.QPushButton('Undo page jump')
        self.undo_jump.hide()
        self.undo_jump.clicked.connect(self.undo_link_jump)
        self.controls.addWidget(self.undo_jump)
        self.link_timer = QTimer(self)
        self.link_timer.setSingleShot(True)
        self.link_timer.timeout.connect(self.clear_link_return)
        self.find_button = reader_button(self, 'Find in PDF', text='Find in PDF')
        self.find_button.setCheckable(True)
        self.controls.addWidget(self.find_button)
        self.search_slot = qt.QVBoxLayout()
        self.search_slot.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self.search_slot)
        self.view = ContinuousPDFView(self)
        self.view.viewport().installEventFilter(self)
        self.view.installEventFilter(self)
        layout.addWidget(self.view, 1)
        # Keep page navigation with zoom, as in the notebook editor.
        self.footer = qt.QWidget(self)
        footer = qt.QHBoxLayout(self.footer)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addStretch(1)
        self.overview_button = reader_button(self.footer, 'Pages Overview', text='Pages Overview')
        self.overview_button.clicked.connect(self.show_overview)
        self.overview_button.setEnabled(False)
        footer.addWidget(self.overview_button)
        footer.addWidget(self.pager)
        self.zoom = ZoomControls(self.view, self.footer)
        footer.addWidget(self.zoom)
        layout.addWidget(self.footer)
        self.view.pageNavigator().currentPageChanged.connect(self.sync_page)
        # Paper appearance is one choice for every PDF; System follows the app.
        from services.documents.paper_appearance import watch
        watch(self)
        qt.QApplication.instance().paletteChanged.connect(self.refresh_paper)
        self.refresh_paper()

    # --- Paper appearance -------------------------------------------------------------------------------------------

    @staticmethod
    def paper_appearance():
        from ui_toolkit.qt.documents.paper_appearance import load_appearance
        return load_appearance('pdf')

    def refresh_paper(self, *_):
        from services.documents.paper_appearance import dark_paper
        palette = qt.QApplication.palette()
        app_dark = palette.color(qt.QPalette.ColorRole.Window).lightness() < 128
        self.view.set_dark_paper(dark_paper(self.paper_appearance(), app_dark=app_dark))

    def paper_changed(self, kind, value):
        if kind == 'pdf':
            self.refresh_paper()

    def set_paper_appearance(self, value):
        """Save System, Light or Dark for every PDF; open readers follow."""
        from ui_toolkit.qt.documents.paper_appearance import save_appearance
        try:
            save_appearance('pdf', value)
        except (OSError, ValueError) as error:
            qt.QMessageBox.warning(self.window(), 'Paper appearance', str(error))
        self.refresh_paper()

    # --- Document ---------------------------------------------------------------------------------------------------

    def open(self, data):
        """Show a PDF from its bytes; raises ValueError when it cannot be read."""
        self.close_document()
        self.document, self.buffer = load_pdf(self.view, data)
        self.view.setDocument(self.document)
        self.pager.set_count(self.document.pageCount())
        self.overview_button.setEnabled(self.page_count > 0)
        from ...search.desktop.controls import PDFSearchBar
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
        if self.overview is not None:
            self.overview.close()
        self.overview_button.setEnabled(False)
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

    def show_overview(self):
        if not self.page_count or self.overview is not None:
            return
        from .page_overview import PDFPageOverview
        self.overview = PDFPageOverview(self.document, self.index, self.go, self)
        self.overview.finished.connect(lambda _: setattr(self, 'overview', None))
        self.overview.open()

    # --- Commands -------------------------------------------------------------------------------------------------

    def commands(self):
        """Find, zoom and pages, for whichever host shows this reader.

        The PDF window turns them into its menus; the Notes Library publishes
        them with its own document commands, so the keys are the same in both.
        """
        from ui_toolkit.qt.menus.commands import Command
        from PySide6.QtPdfWidgets import QPdfView
        ready = lambda: self.document is not None
        return [
            Command("find", "Find…", self.show_find, "Edit", qt_keys('features.reading.pdf.reader', 'find'), lambda: self.search is not None,
                    group="find"),
            Command("zoom-in", "Zoom In", lambda: self.zoom.step(1), "View", qt_keys('features.reading.pdf.reader', 'zoom-in'), ready,
                    group="zoom"),
            Command("zoom-out", "Zoom Out", lambda: self.zoom.step(-1), "View", qt_keys('features.reading.pdf.reader', 'zoom-out'), ready, group="zoom"),
            Command("fit-page", "Fit Page", lambda: self.zoom.fit(QPdfView.ZoomMode.FitInView), "View", qt_keys('features.reading.pdf.reader', 'fit-page'),
                    ready, group="zoom"),
            Command("fit-width", "Fit Width", lambda: self.zoom.fit(QPdfView.ZoomMode.FitToWidth), "View", None,
                    ready, group="zoom"),
            Command("pages-overview", "Pages Overview", self.show_overview, "View", None,
                    ready, group="pages"),
            Command("previous-page", "Previous Page", lambda: self.go(self.index - 1), "View", qt_keys('features.reading.pdf.reader', 'previous-page'),
                    lambda: ready() and self.index > 0, group="pages", scope="document"),
            Command("next-page", "Next Page", lambda: self.go(self.index + 1), "View", qt_keys('features.reading.pdf.reader', 'next-page'),
                    lambda: ready() and self.index + 1 < self.page_count, group="pages", scope="document"),
            Command("first-page", "First Page", lambda: self.go(0), "View", qt_keys('features.reading.pdf.reader', 'first-page'), ready, group="pages",
                    scope="document"),
            Command("last-page", "Last Page", lambda: self.go(self.page_count - 1), "View", qt_keys('features.reading.pdf.reader', 'last-page'), ready,
                    group="pages", scope="document"),
            Command("back-from-link", "Back to Previous Page", self.undo_link_jump, "View", None,
                    lambda: self.link_return is not None, group="pages"),
            *self.paper_commands(),
        ]

    def paper_commands(self):
        """View > Paper Appearance: Follow system, Light or Dark, as for notebooks."""
        from ui_toolkit.qt.menus.commands import Command
        from services.documents.paper_appearance import CHOICES
        labels = {'system': 'Follow System', 'light': 'Light', 'dark': 'Dark'}
        return [Command("pdf-paper-" + value, labels[value], lambda value=value: self.set_paper_appearance(value),
                        "View", None, checked=lambda value=value: self.paper_appearance() == value,
                        group="paper", submenu="Paper Appearance") for value in CHOICES]

    # --- Navigation -------------------------------------------------------------------------------------------------

    def go(self, index):
        if not 0 <= index < self.page_count:
            return
        self.clear_link_return()
        from ui_toolkit.qt.documents.page_transition import page_slide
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
