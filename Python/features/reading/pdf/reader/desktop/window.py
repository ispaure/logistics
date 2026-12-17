"""Independent Qt PDF reader window around the shared ``PDFReaderView``."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.documents.keymap import qt_keys
from pathlib import Path
from commonUtils.ui import pyside as qt
from PySide6.QtCore import QTimer
from .reader_view import PDFReaderView
from services.documents.pdf.document import MAX_PDF
from services.documents.storage import read_local_bytes


class PDFWindow(qt.QMainWindow):
    """The reader as its own window: adds full screen, annotation and the saved position."""
    document_editor_id = 'pdf'
    document_editor_name = 'PDF Reader'

    def __init__(self, name, data, *, annotation_provider=None, annotation_path=None):
        super().__init__()
        self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(Path(name).name)
        self.setWindowFilePath(str(name))
        self.resize(850, 1000)
        root = qt.QWidget(self)
        layout = qt.QVBoxLayout(root)
        from commonUtils.ui.readers.layout import READER_LAYOUT
        layout.setContentsMargins(*READER_LAYOUT.desktop_margins)
        layout.setSpacing(READER_LAYOUT.spacing)
        self.reader = PDFReaderView(root)
        try:
            self.reader.open(data)
        except ValueError:
            self.deleteLater()
            raise
        layout.addWidget(self.reader)
        self.setCentralWidget(root)
        # The reader's parts keep their window names for callers and shortcuts.
        reader = self.reader
        self.view, self.pager, self.search, self.zoom = reader.view, reader.pager, reader.search, reader.zoom
        self.previous, self.following = reader.previous, reader.following
        self.find_button, self.undo_jump = reader.find_button, reader.undo_jump
        self.document, self.buffer = reader.document, reader.buffer
        self.position_state = None
        self._position_ready = False
        if annotation_provider is not None or Path(name).is_absolute():
            from hashlib import sha256
            from commonUtils.filesystem.storage import cache_directory
            from services.documents.progress import open_progress

            self.position_state = open_progress(
                annotation_provider, annotation_path if annotation_provider is not None else name,
                cache_directory(create=False), kind='desktop-pdf', revision=sha256(data).hexdigest(),
            )
        self.position_timer = QTimer(self)
        self.position_timer.setSingleShot(True)
        self.position_timer.setInterval(300)
        self.position_timer.timeout.connect(self.flush_position)
        from commonUtils.ui.readers.reader_chrome import reader_button, ReaderFullscreen
        if annotation_provider is not None:
            from features.reading.pdf.annotation.notebook_copies import LABEL
            from ...annotation.desktop.command import annotate_pdf
            self.actions_button = qt.QToolButton()
            self.actions_button.setText('⋯')
            self.actions_button.setAccessibleName('PDF actions')
            self.actions_button.setPopupMode(qt.QToolButton.ToolButtonPopupMode.InstantPopup)
            self.actions_menu = qt.QMenu(self.actions_button)
            self.actions_menu.addAction(LABEL).triggered.connect(
                lambda: annotate_pdf(annotation_provider, annotation_path, self))
            self.actions_button.setMenu(self.actions_menu)
            reader.controls.addWidget(self.actions_button)
        self.fullscreen_action = qt.QAction('Full screen', self)
        self.fullscreen_action.setCheckable(True)
        self.fullscreen_action.setShortcut('F11')
        self.addAction(self.fullscreen_action)
        self.fullscreen = ReaderFullscreen(self, self.fullscreen_action)
        self.fullscreen_action.triggered.connect(self.fullscreen.toggle)
        reader.controls.addWidget(reader_button(self, 'Full screen', action=self.fullscreen_action, icon='fullscreen'))
        self.install_menus(annotation_provider, annotation_path)
        saved = self.position_state.load() if self.position_state is not None else {}
        if (self.position_state is not None and self.position_state.can_import_legacy
                and self.position_state.load_status == 'absent' and self.position_state.mode == 'encrypted'):
            from services.documents.reader_positions import desktop_state

            previous = desktop_state(annotation_provider, annotation_path, 'pdf')
            legacy = previous.load()
            if previous.locked_state:
                self.position_state.load_status = 'locked'
                self.position_state.retire()
            if type(legacy.get('page')) is int and 0 <= legacy['page'] < reader.page_count:
                saved = legacy
                self.position_state.save(saved)
        page = saved.get('page', 0)
        page = page if type(page) is int and 0 <= page < reader.page_count else 0
        self.go(page)
        self._saved_scroll = saved.get('scroll_fraction')
        self._saved_page = page or None
        self.view.verticalScrollBar().valueChanged.connect(self.observe_position)
        self._position_ready = True
        if self.position_state is not None:
            self.position_notice(self.position_state.load_status)

    def install_menus(self, provider, path):
        """File and View around the reader's own Find, zoom and page commands."""
        from ui_toolkit.qt.menus.commands import Command, CommandMenus, adopt_action
        window = [
            Command("close", "Close", self.close, "File", qt_keys('features.reading.pdf.reader', 'close'), group="close"),
            adopt_action(self.fullscreen_action, id="full-screen", menu="View", group="window"),
        ]
        if provider is not None:
            from features.reading.pdf.annotation.notebook_copies import LABEL
            from ...annotation.desktop.command import annotate_pdf
            window.insert(0, Command("annotate", LABEL, lambda: annotate_pdf(provider, path, self), "File",
                                     group="annotate"))
        self.command_menus = CommandMenus(self, lambda: [window, self.reader.commands()])

    # The reader's state, under the window's names.
    @property
    def index(self):
        return self.reader.index

    @property
    def link_return(self):
        return self.reader.link_return

    @property
    def start(self):
        return self.reader.start

    def show_find(self):
        self.reader.show_find()

    def offer_link_return(self, previous):
        self.reader.offer_link_return(previous)

    def undo_link_jump(self):
        self.reader.undo_link_jump()

    def clear_link_return(self):
        self.reader.clear_link_return()

    def go(self, index):
        if not 0 <= index < self.reader.page_count:
            return
        if self._position_ready and not self.isVisible():
            self._saved_scroll, self._saved_page = None, index
        self.reader.go(index)

    def sync_page(self, index):
        self.reader.sync_page(index)

    def showEvent(self, event):
        super().showEvent(event)
        saved, self._saved_scroll = self._saved_scroll, None
        page, self._saved_page = self._saved_page, None
        if type(saved) in (int, float) and 0 <= saved <= 1:
            bar = self.view.verticalScrollBar()
            bar.setValue(round(saved * bar.maximum()))
        elif page is not None:
            self.view.jump(page)

    def observe_position(self):
        if self._position_ready and self.position_state is not None:
            bar = self.view.verticalScrollBar()
            value = dict(page=self.index, scroll_fraction=bar.value() / max(1, bar.maximum()))
            if self.position_state.observe(value) is not None:
                self.position_timer.start()

    def flush_position(self):
        if self.position_state is not None:
            self.position_notice(self.position_state.flush())

    def position_notice(self, status):
        from ui_toolkit.qt.documents.reading_position.position_notice import position_notice

        message = position_notice(self.position_state, status)
        if message:
            self.statusBar().showMessage(message)

    close_without_veto = True

    def closeEvent(self, event):
        self.position_timer.stop()
        self._position_ready = False
        self.flush_position()
        if self.position_state is not None:
            self.position_state.retire()
        self.reader.close_document()
        super().closeEvent(event)


def open_pdf(path, parent=None):
    data = read_local_bytes(path, max_bytes=MAX_PDF)
    from services.documents.storage import local_document_resource
    with local_document_resource(path, max_bytes=MAX_PDF) as resource:
        window = PDFWindow(str(path), data, annotation_provider=resource.provider, annotation_path=resource.path)
    from ui_toolkit.qt.documents.opening.editors import retain
    retain(window)
    return window
