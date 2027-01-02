"""A lazy Notes Library document over local, encrypted or remote providers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath
from commonUtils.ui import pyside as qt
from features.notes_library.core.library import NotesLibrary
from services.documents.storage import document_operation
from ...panels.desktop.panels import LibraryPanels

from ...document.desktop.presentation import DocumentPresentation
from ...panels.desktop.files_tree import FilesTree, NotesTree
from ...file_commands.desktop.entries import EntryCommands


class NotesLibraryWindow(FilesTree, EntryCommands, LibraryPanels, DocumentPresentation, qt.QMainWindow):
    idle = qt.Signal()
    document_saved = qt.Signal()
    revoked = qt.Signal()
    aux_snapshot = qt.Signal(int, object)

    def __init__(self, factory, label, *, remote=False, root=""):
        super().__init__()
        self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle('Notes Library — ' + label)
        self.resize(1000, 750)
        self.init_document(remote=remote)
        self.items, self.loaded = {}, set()
        self.tree = NotesTree(self)
        self.tree.setHeaderHidden(True)
        self.tree.itemExpanded.connect(self.expand)
        self.tree.itemActivated.connect(self.choose)
        self.tree.itemClicked.connect(lambda item, column: self.choose(item)
                                      if not self.tree.rename_click else None)
        sidebar = qt.QWidget()
        side = qt.QVBoxLayout(sidebar)
        side.setContentsMargins(12, 8, 8, 8)
        side.setSpacing(8)
        self.library_title = qt.QLabel(label)
        self.library_title.setToolTip('Notes Library · File names')
        title_font = self.library_title.font()
        title_font.setBold(True)
        self.library_title.setFont(title_font)
        side.addWidget(self.library_title)
        self.note_controls = qt.QWidget()
        note_controls = qt.QHBoxLayout(self.note_controls)
        note_controls.setContentsMargins(0, 0, 0, 0)
        from commonUtils.ui.appearance.icons import set_painted_icon
        from .icons import ActionArtwork
        self.new_note_button = qt.QToolButton()
        self.new_folder_button = qt.QToolButton()
        self.collapse_button = qt.QToolButton()
        for button, icon, label in ((self.new_note_button, 'file_add', 'New Markdown note'),
                                    (self.new_folder_button, 'folder_add', 'New folder')):
            set_painted_icon(button, ActionArtwork, icon)
            button.setAccessibleName(label)
            button.setToolTip(label)
        self.folder_toggle_mode = None
        self.expand_queue = []
        self.collapse_button.clicked.connect(self.toggle_folders)
        self.tree.itemExpanded.connect(lambda item: self.sync_folder_toggle())
        self.tree.itemCollapsed.connect(lambda item: self.sync_folder_toggle())
        self.sync_folder_toggle()
        formats = qt.QMenu(self.new_note_button)
        formats.aboutToShow.connect(lambda: self.populate_new_document_menu(formats))
        self.new_note_button.setMenu(formats)
        self.new_note_button.setStyleSheet('QToolButton { min-width: 32px; padding-right: 14px; }')
        self.new_note_button.setPopupMode(qt.QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.new_note_button.clicked.connect(lambda: self.new_entry())
        self.new_folder_button.clicked.connect(lambda: self.new_entry(folder=True))
        for button in (self.new_note_button, self.new_folder_button, self.collapse_button):
            # Pane toolbar commands are plain icons, like Back and Forward (editor-controls.md).
            button.setAutoRaise(True)
            note_controls.addWidget(button)
        note_controls.addStretch()
        # Remote libraries browse without editing; folder and Neural views stay.
        for button in (self.new_note_button, self.new_folder_button):
            button.setVisible(not remote)
        side.addWidget(self.note_controls)
        self.file_listing_status = qt.QLabel()
        self.file_listing_status.setWordWrap(True)
        self.file_listing_status.hide()
        side.addWidget(self.file_listing_status)
        self.tree.setProperty('paperOutline', True)
        side.addWidget(self.tree)
        self.menu = qt.QToolButton()
        self.menu.setText('▤')
        self.menu.setAccessibleName('Browse Notes Library')
        self.menu.hide()
        self.init_panels(sidebar, searchable=not remote)
        self.split = qt.QSplitter()
        self.split.addWidget(self.panel_tabs)
        self.split.addWidget(self.document_stack)
        self.split.addWidget(self.links_panel)
        self.split.setStretchFactor(1, 1)
        self.split.setCollapsible(0, False)
        self.split.setSizes([260, 740])
        # The side panel keeps its tab row's width as the window grows, until
        # the divider is dragged; a dragged width is kept in pixels and saved.
        from ui_toolkit.qt.pane_widths import fit_side
        self.side_width = fit_side(self.split, 0, self.side_panel_width, 'notes_library.side')
        body = qt.QWidget()
        layout = qt.QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.controls_bar)
        layout.addWidget(self.tools_bar)
        layout.addWidget(self.split, 1)
        layout.addWidget(self.operation_footer)
        self.setCentralWidget(body)
        self.place_navigation()
        self.revoked.connect(self.retire)
        self.pending = ('initial',)
        def initial(report, cancelled):
            provider = factory()
            release = provider.acquire() if hasattr(provider, 'acquire') else lambda: None
            library = None
            try:
                library = NotesLibrary(provider, root)
                with document_operation(provider, cancelled):
                    rows = provider.list(library.root, cancelled=cancelled)
                notes = library.visible_rows(rows)
                if cancelled():
                    raise ValueError('Notes Library closed.')
                pages = library.folder_pages(notes, cancelled=cancelled)
                return provider, release, library, notes, pages
            except BaseException:
                if library is not None:
                    library.close()
                release()
                raise
        self.progress.start(initial, message='Opening Notes Library…')
        self.tree.setEnabled(False)
        self.viewer.setEnabled(False)
        from .commands import install_library_menus
        install_library_menus(self)

    def refresh_commands(self):
        """Rebuild menus and shortcuts for the library and the document in front."""
        menus = getattr(self, 'command_menus', None)
        from shiboken6 import isValid
        if menus is not None and isValid(self):
            menus.rebuild()

    def refresh_document_entries(self):
        self.refresh_entry_icons()

    def set_navigation_enabled(self, enabled):
        self.tree.setEnabled(enabled)
        self.note_controls.setEnabled(enabled)

    def showEvent(self, event):
        super().showEvent(event)
        if self.library is not None and not self.locked:
            from ...files.operations import focus
            focus(self.library)
        self.refresh_connections()

    def side_panel_width(self):
        """Just wide enough for the side panel's Files/Search/Calendar/Playlist row."""
        row = self.panel_tabs.tabBar().sizeHint().width()
        if (self.calendar.horizontalHeaderFormat() != qt.QCalendarWidget.HorizontalHeaderFormat.SingleLetterDayNames
                and self.calendar_panel.minimumSizeHint().width() > row):
            # Wide system fonts: one-letter day names keep the calendar within the row.
            self.calendar.setHorizontalHeaderFormat(qt.QCalendarWidget.HorizontalHeaderFormat.SingleLetterDayNames)
            self.calendar_panel.layout().invalidate()
            self.calendar.updateGeometry()
        return max(self.panel_tabs.minimumSizeHint().width(), row)

    def hideEvent(self, event):
        if self.library is not None:
            from ...files.operations import clear_focus
            clear_focus(self.library)
        super().hideEvent(event)

    def show_sidebar(self, visible):
        self.panel_tabs.setVisible(True)
        self.open_card.hide()


    def completed(self, result, error):
        kind, *values = self.pending
        if self.closing or self.locked:
            if kind == 'initial' and result:
                result[2].close()
                result[1]()
            elif kind == 'note':
                self.discard_note_result(result)
            self.close()
            self.idle.emit()
            return
        self.tree.setEnabled(True)
        self.note_controls.setEnabled(True)
        self.progress.hide()
        if kind == 'note' and self.progress.cancelled.is_set():
            self.discard_note_result(result)
            result, error = None, error or 'Opening cancelled.'
        self.viewer.setEnabled(self.storage.path is not None or (kind == 'note' and not error))
        if kind == 'save':
            self.complete_save(values, error)
            return
        if kind == 'board':
            if self.check_provider():
                self.show_board_entries(values[0], result, error)
            self.idle.emit()
            return
        if error:
            if kind == 'note':
                current = self.history[self.index] if self.index >= 0 else None
                self.library.release_media(current)
            self.viewer.status.setText(error)
            if kind in {'initial', 'folder'}:
                subject = 'Open library' if kind == 'initial' else 'Load folder'
                self.file_listing_status.setText(subject + ' failed. ' + error)
                self.file_listing_status.show()
            if kind == 'mutation':
                # Mutations cancel background readers before dispatch, including
                # those that fail without changing any files.
                if self.panel_tabs.currentWidget() is self.calendar_panel:
                    self.refresh_calendar()
                elif self.search is not None and self.search.text():
                    self.filter()
                self.refresh_connections()
            elif kind == 'folder':
                self.reveal_path, self.reveal_frame = None, False
                self.expanding_all = 0
            self.idle.emit()
            return
        if kind == 'mutation':
            if not self.check_provider():
                return
            self._publish_mutation(result, *values)
            self.idle.emit()
            return
        if kind == 'initial':
            self.provider, self.release, self.library, rows, pages = result
            from features.notes_library.core.discovery import library_name
            self.document_container_title = library_name(self.provider, self.library.root)
            self.setWindowTitle(self.document_container_title)
            self.welcome_title.setText(self.document_container_title)
            from ui_toolkit.qt.documents.protection.private_views import protect_private_view
            protect_private_view(self, self.provider)
            if not self.check_provider():
                return
            self.populate(self.library.root, rows, pages)
            if self.panel_tabs.currentWidget() is self.playlist_panel:
                self.playlist_panel.connect_library()
            self.new_note_button.setEnabled(self.library.supports('create'))
            self.new_card.setEnabled(self.library.supports('create'))
            self.new_folder_button.setEnabled(self.library.supports('create'))
            self.tree.setDragEnabled(self.library.supports('rename'))
            self.tree.setAcceptDrops(self.library.supports('rename'))
        elif kind == 'folder':
            if not self.check_provider():
                return
            rows, pages = result
            self.populate(values[0], rows, pages)
            if getattr(self, 'reveal_path', None) is not None:
                self.reveal_folder(self.reveal_path, frame=getattr(self, 'reveal_frame', False))
            elif getattr(self, 'expanding_all', 0):
                qt.QTimer.singleShot(0, self, self.continue_expand_all)
        else:
            self.publish_note(values, result)
        self.idle.emit()


    def _publish_mutation(self, mutation, source, deleted, created, reveal):
        change = mutation.change
        self.library.connection_index.invalidate()
        self._relocate_references(mutation, source, deleted)
        current = self.history[self.index] if self.index >= 0 else None
        reopen = change.reload_path(current)
        self.history, self.index = change.history(self.history, self.index)
        self.positions = change.positions(self.positions)
        if change.removes(current):
            self.clear_document()
            self.index = -1
        if deleted:
            self.back.setEnabled(self.index > 0)
            self.forward.setEnabled(0 <= self.index < len(self.history) - 1)
        self.refresh_mutated_tree(mutation, reveal=reveal and not deleted)
        if self.panel_tabs.currentWidget() is self.calendar_panel:
            self.refresh_calendar()
        if created:
            self.edit_created = change.destination
            self.open_note(change.destination)
        elif reopen is not None:
            if self.storage.path is not None:
                self.storage.path = (self.provider.root / reopen).resolve()
            self.open_note(reopen, remember=False)
        elif self.links_panel.isVisible():
            self.refresh_connections()

    def _relocate_references(self, mutation, source, deleted):
        from desktop.documents.catalog import relocate
        change = mutation.change
        moves = ((None, change.destination),) if deleted is not None else (
            change.reference_moves() if source is not None else ())
        for before, after in moves:
            try:
                relocate(self.provider, before, after, deleted=deleted)
            except (OSError, ValueError):
                mutation.reference_errors.append('Some saved references could not be updated.')
        notices = list(dict.fromkeys(mutation.reference_errors))
        if mutation.refresh_errors:
            notices.append('Files updated. Some folders could not refresh. ' + mutation.refresh_errors[0])
        if notices:
            self.viewer.status.setText(' '.join(notices))

    def parent_folder(self):
        if self.index < 0:
            return
        parent = str(PurePosixPath(self.history[self.index]).parent)
        parent = '' if parent == '.' else parent
        self.reveal_folder(parent)


    def clear_content(self):
        self._after_document_save = None
        self.playlist_panel.close_library()
        if self.library is not None:
            self.library.close()
        self.cancel_aux()
        self.cancel_connections()
        self.clear_document()
        self.file_listing_status.clear()
        self.file_listing_status.hide()
        self.expanding_all = 0
        self.tree.clear()
        self.sync_folder_toggle()
        self.items.clear()
        self.history.clear()
        self.loaded.clear()
        self.positions.clear()
        self.folder_pages.clear()
        self.clear_search_interfaces()
        self.links_tree.clear()
        self.backlinks_tree.clear()
        self.search_notice.clear()
        self.calendar_notice.clear()
        self.calendar_entries = None
        self.mark_daily_notes()
        if self.search is not None:
            self.search.clear()

    def retire(self):
        self.locked = True
        self.document_container_title = None
        self.progress.request_cancel()
        self.clear_content()
        self.setWindowTitle('Notes Library locked')
        self.setEnabled(False)
        if not self.progress.busy and not self.aux.busy and not self.connections_progress.busy:
            self.close()

    def preflight_close(self):
        from commonUtils.ui.document_host import CloseOutcome
        if self.closing or self.locked:
            return CloseOutcome.ACCEPTED
        if self.document_saving:
            return CloseOutcome.PENDING
        if self.can_leave_document(defer_discard=True):
            return CloseOutcome.ACCEPTED
        return CloseOutcome.PENDING if self.document_saving else CloseOutcome.VETOED

    def prepare_close(self):
        from commonUtils.ui.document_host import close_is_approved
        if not self.closing and not self.locked and (
                self.document_saving):
            self.pending_close = True
            self._after_document_save = None
            return False
        if not close_is_approved(self) and not self.closing and not self.locked and not self.can_leave_document():
            self.pending_close = self.document_saving
            if self.pending_close:
                self._after_document_save = None
            return False
        self._after_document_save = None
        self.closing = True
        self.viewer.clear_data_views()
        for editor in self.structured_editors.values():
            # Card previews and other reads stop now instead of finishing.
            getattr(editor, 'cancel_reads', lambda: None)()
        if self.text_document is not None:
            self.text_document.operation.request_cancel()
            self.text_document.search.close_panel()
        self.progress.request_cancel()
        self.cancel_aux()
        self.cancel_connections()
        return (not self.progress.busy and not self.aux.busy and not self.connections_progress.busy
                and not (self.viewer.data_views and self.viewer.data_views.progress.busy)
                and not any(getattr(editor, 'settling', editor.busy) for editor in self.structured_editors.values())
                and not (self.text_document and (self.text_document.busy or self.text_document.search.busy)))


    def closeEvent(self, event):
        if not self.prepare_close():
            event.ignore()
            return
        self.clear_content()
        self.unsubscribe()
        self.release()
        event.accept()


def open_notes(factory, label, *, remote=False, root=""):
    from commonUtils.ui.document_host import show_document, current_document_host
    host = current_document_host(destination='notes_library')
    application_host = current_document_host()
    if host is not None or application_host is not None:
        from feature_registry.application import registry
        if not registry.is_feature_enabled('notes_library'):
            raise ValueError('Enable Notes Library to open a library.')
        if ((host is not None and host.closing)
                or (application_host is not None and application_host.closing)):
            raise ValueError('Notes Library is closing. Finish or cancel closing before opening a library.')
    if host is not None:
        return host.open_library(factory, label, remote=remote, root=root)
    from ui_toolkit.qt.documents.opening.editors import retain
    from .tabs import TabbedNotesLibrary
    window = TabbedNotesLibrary(factory, label, remote=remote, root=root)
    retain(window)
    return show_document(window)
