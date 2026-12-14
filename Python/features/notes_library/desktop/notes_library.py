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
from .library_panels import LibraryPanels, FolderPageTree
from ..core.path_changes import PathChange, MutationResult

# Rows inside a board in Files carry the stored member they show.
BOARD_MEMBER_ROLE = qt.Qt.ItemDataRole.UserRole + 7
from .document import DocumentPresentation

# Expand all lists unloaded folders sequentially; bound remote libraries.
EXPAND_ALL_FOLDER_LOADS = 200


class NotesNameDelegate(qt.QStyledItemDelegate):
    """Keep the displayed name authoritative until the provider move succeeds."""
    def createEditor(self, parent, option, index):
        owner = self.parent().owner
        if owner.library is None or owner.progress.busy or owner.locked:
            return None
        return super().createEditor(parent, option, index)

    def setModelData(self, editor, model, index):
        path, _ = index.data(qt.Qt.ItemDataRole.UserRole)
        self.parent().owner.rename_tree_entry(path, editor.text())


class NotesTree(FolderPageTree):
    """Internal drops request a provider move; only success changes the tree."""
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.rename_click = False
        self.setDragDropMode(qt.QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(qt.Qt.DropAction.MoveAction)
        self.setEditTriggers(qt.QAbstractItemView.EditTrigger.SelectedClicked |
                             qt.QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setItemDelegate(NotesNameDelegate(self))

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        self.rename_click = bool(item is not None and item.isSelected() and
            item.flags() & qt.Qt.ItemFlag.ItemIsEditable and
            event.button() == qt.Qt.MouseButton.LeftButton and
            event.modifiers() == qt.Qt.KeyboardModifier.NoModifier)
        super().mousePressEvent(event)

    def mimeData(self, items):
        """Dragged rows also carry their library paths, for drops on open documents."""
        from ui_toolkit.qt.documents.file_drops import add_library_paths, library_token
        mime = super().mimeData(items)
        role = qt.Qt.ItemDataRole.UserRole
        entries = [item.data(0, role) for item in items
                   if item.data(0, BOARD_MEMBER_ROLE) is None and isinstance(item.data(0, role), (tuple, list))]
        if mime is not None and entries and self.owner.library is not None:
            add_library_paths(mime, library_token(self.owner), entries)
        return mime

    def dropEvent(self, event):
        event.ignore()
        if event.source() is not self:
            return
        source = self.currentItem()
        if source is None:
            return
        target = self.itemAt(event.position().toPoint())
        role = qt.Qt.ItemDataRole.UserRole
        path, _ = source.data(0, role)
        if path == self.owner.library.root:
            return
        parent = self.owner.library.root
        if target is not None:
            target_path, directory = target.data(0, role)
            parent = target_path if directory else str(PurePosixPath(target_path).parent)
            parent = '' if parent == '.' else parent
        self.owner.move_entry(path, '/'.join(filter(None, (parent, PurePosixPath(path).name))))


class NotesLibraryWindow(LibraryPanels, DocumentPresentation, qt.QMainWindow):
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
        from .library_icons import ActionArtwork
        self.new_note_button = qt.QToolButton()
        self.new_folder_button = qt.QToolButton()
        self.collapse_button = qt.QToolButton()
        for button, icon, label in ((self.new_note_button, 'file_add', 'New document'),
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
        self.new_note_button.clicked.connect(self.new_note)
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
        from .library_commands import install_library_menus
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
            from ..library_files import focus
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
            from ..library_files import clear_focus
            clear_focus(self.library)
        super().hideEvent(event)

    def show_sidebar(self, visible):
        self.panel_tabs.setVisible(True)
        self.open_card.hide()

    def list_folder(self, path):
        if self.progress.busy or self.library is None or self.locked:
            return
        from ..library_files import focus
        focus(self.library, path)
        self.pending = ('folder', path)
        self.file_listing_status.hide()
        self.tree.setEnabled(False)
        def read(report, cancelled):
            rows = self.library.folders(path, cancelled=cancelled)
            pages = self.library.folder_pages(rows, cancelled=cancelled)
            return rows, pages
        self.progress.start(read, message='Loading notes…')

    def expand(self, item):
        path, directory = item.data(0, qt.Qt.ItemDataRole.UserRole)
        if directory and path not in self.loaded:
            self.list_folder(path)
        elif not directory and path.lower().endswith('.bettercanvas') and not item.childCount():
            self.list_board(item, path)

    def list_board(self, item, path):
        """A board opens like a folder in Files, listing its notes and files."""
        from ..better_canvas.package import board_contents
        try:
            rows = board_contents(self.library, path)
        except (OSError, ValueError) as error:
            rows, message = [], str(error)
        else:
            message = 'Nothing stored in this board yet.'
        if not rows:
            empty = qt.QTreeWidgetItem([message])
            empty.setFlags(qt.Qt.ItemFlag.NoItemFlags)
            item.addChild(empty)
            return
        for member, label in rows:
            child = qt.QTreeWidgetItem([label])
            child.setData(0, qt.Qt.ItemDataRole.UserRole, (path, False))
            child.setData(0, BOARD_MEMBER_ROLE, member)
            child.setFlags(qt.Qt.ItemFlag.ItemIsSelectable | qt.Qt.ItemFlag.ItemIsEnabled)
            self.decorate_entry(child, member, False)
            child.setToolTip(0, PurePosixPath(path).name + ' › ' + label)
            item.addChild(child)

    def open_board_member(self, board, member):
        """Open a note or file stored in a board in the current tab, like any
        other document: a notebook opens in the notebook editor (its breadcrumb
        showing the board), anything else opens the board with its card selected."""
        from ..better_canvas.members import split_member_path
        if split_member_path(board + '/' + member)[1]:
            return self.open_note(board + '/' + member)
        tabs = getattr(self, 'document_tabs', None)
        if tabs is None:
            return self.show_board_member(board, member)
        child = self.open_note(board)
        if child is not None:
            child.show_board_member(board, member, load=False)
        return child

    def folder_items(self):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            item = stack.pop()
            data = item.data(0, qt.Qt.ItemDataRole.UserRole)
            if data and data[1]:
                yield item
                stack.extend(item.child(i) for i in range(item.childCount()))

    def sync_folder_toggle(self):
        """Offer Collapse all while any folder is open, otherwise Expand all."""
        folders = list(self.folder_items())
        mode = 'expand' if folders and not any(item.isExpanded() for item in folders) else 'collapse'
        if mode == self.folder_toggle_mode:
            return
        self.folder_toggle_mode = mode
        from commonUtils.ui.appearance.icons import set_painted_icon
        from .library_icons import ActionArtwork
        label = 'Collapse all folders' if mode == 'collapse' else 'Expand all folders'
        set_painted_icon(self.collapse_button, ActionArtwork, mode)
        self.collapse_button.setAccessibleName(label)
        self.collapse_button.setToolTip(label)

    def toggle_folders(self):
        if self.folder_toggle_mode == 'collapse':
            self.expanding_all = 0
            self.tree.collapseAll()
        else:
            self.expanding_all = EXPAND_ALL_FOLDER_LOADS
            self.continue_expand_all()
        self.sync_folder_toggle()

    def continue_expand_all(self):
        """Open loaded folders, then list unloaded ones one at a time."""
        if not getattr(self, 'expanding_all', 0) or self.library is None or self.locked:
            self.expanding_all = 0
            return
        # Loading is driven here, so bulk expansion must not start listings.
        blocked = self.tree.blockSignals(True)
        try:
            pending = None
            for item in self.folder_items():
                item.setExpanded(True)
                path = item.data(0, qt.Qt.ItemDataRole.UserRole)[0]
                if pending is None and path not in self.loaded:
                    pending = path
        finally:
            self.tree.blockSignals(blocked)
        self.sync_folder_toggle()
        if pending is None or self.progress.busy:
            self.expanding_all = 0 if pending is None else self.expanding_all
            return
        self.expanding_all -= 1
        self.list_folder(pending)

    def choose(self, item, *args):
        path, directory = item.data(0, qt.Qt.ItemDataRole.UserRole)
        member = item.data(0, BOARD_MEMBER_ROLE)
        if member:
            self.open_board_member(path, member)
        elif not directory:
            self.open_note(path)
        elif self.folder_pages.get(path):
            self.open_note(self.folder_pages[path])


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
            source, deleted, created = values
            mutation = result
            self.library.connection_index.invalidate()
            change = mutation.change
            destination = change.destination
            reference_moves = ((None, destination),) if deleted is not None else (
                change.reference_moves() if source is not None else ())
            for before, after in reference_moves:
                try:
                    from desktop.documents.catalog import relocate
                    relocate(self.provider, before, after, deleted=deleted)
                except (OSError, ValueError, PermissionError):
                    mutation.reference_errors.append('Some saved references could not be updated.')
                    self.viewer.status.setText('Files changed; ' + mutation.reference_errors[0])
            if mutation.refresh_errors:
                self.viewer.status.setText('Files updated; some folders could not refresh. ' + mutation.refresh_errors[0])
            current = self.history[self.index] if self.index >= 0 else None
            self.history, self.index = change.history(self.history, self.index)
            self.positions = change.positions(self.positions)
            if change.removes(current):
                self.clear_document()
                current = None
                self.index = -1
            if deleted:
                self.back.setEnabled(self.index > 0)
                self.forward.setEnabled(0 <= self.index < len(self.history) - 1)
            self.tree.clear()
            self.items.clear()
            self.loaded.clear()
            self.folder_pages.clear()
            for folder, rows in mutation.folders:
                entries, pages = rows
                self.populate(folder, entries, pages)
            if self.panel_tabs.currentWidget() is self.calendar_panel:
                self.refresh_calendar()
            if created:
                self.edit_created = destination
                self.open_note(destination)
            elif current is not None and change.remap(current) != current:
                if self.storage.path is not None:
                    self.storage.path = (self.provider.root / change.remap(current)).resolve()
                self.open_note(change.remap(current), remember=False)
            elif self.links_panel.isVisible():
                self.refresh_connections()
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

    def add_reveal_action(self, menu, path):
        """Local libraries can show an entry in the system file manager."""
        from commonUtils.ui import desktop_actions
        from services.documents.storage import ordinary_local_path
        target = ordinary_local_path(self.provider, path)
        if target is None:
            return
        menu.addAction(desktop_actions.reveal_label(), lambda: self.reveal_entry(target))

    def reveal_entry(self, target):
        from subprocess import SubprocessError
        from commonUtils.ui import desktop_actions
        try:
            desktop_actions.reveal(target)
        except (OSError, RuntimeError, SubprocessError) as error:
            qt.QMessageBox.warning(self, desktop_actions.reveal_label(), str(error))

    def selected_parent(self):
        tree = self.search_results if self.panel_tabs.currentWidget() is self.search_panel else self.tree
        item = tree.currentItem()
        if item is None:
            return self.library.root
        path, directory = item.data(0, qt.Qt.ItemDataRole.UserRole)
        parent = path if directory else str(PurePosixPath(path).parent)
        return '' if parent == '.' else parent


    def new_note(self, *args):
        if self.progress.busy or self.locked or self.library is None or not self.library.supports('create'):
            return
        menu = qt.QMenu(self)
        self.add_document_types(menu)
        menu.exec(qt.QCursor.pos())

    def add_document_types(self, menu):
        """Add one action per creatable document type to a menu."""
        from commonUtils.ui.appearance.icons import painted_icon
        from feature_registry.application import registry
        from ..core.documents import DOCUMENT_LABELS
        from .library_icons import ActionArtwork

        for extension in ('rmdoc', 'md', 'canvas', 'bettercanvas', 'base', 'kanban'):
            action = menu.addAction(painted_icon(ActionArtwork, 'format_' + extension), DOCUMENT_LABELS[extension])
            action.setEnabled(extension != 'rmdoc' or registry.is_feature_enabled('notebooks'))
            action.triggered.connect(lambda checked=False, ext=extension: self.new_entry(extension=ext))

    def add_create_actions(self, menu):
        """New folder and New document › <type> for the selected location."""
        if self.library is None or not self.library.supports('create'):
            return
        from commonUtils.ui.appearance.icons import painted_icon
        from .library_icons import ActionArtwork, SeparatedSubmenuStyle

        style = SeparatedSubmenuStyle()
        style.setParent(menu)
        menu.setStyle(style)
        menu.addAction(painted_icon(ActionArtwork, 'folder_add'), 'New Folder…', lambda: self.new_entry(folder=True))
        submenu = menu.addMenu(painted_icon(ActionArtwork, 'file_add'), 'New Document')
        submenu.setStyle(style)
        self.add_document_types(submenu)

    def new_entry(self, *, folder=False, extension='md'):
        from feature_registry.application import registry
        if extension == 'rmdoc' and not registry.is_feature_enabled('notebooks'):
            self.viewer.status.setText('Enable Notebooks to create Remarkable Documents.')
            return
        if self.progress.busy or self.locked or self.library is None or not self.library.supports('create'):
            return
        from ..core.documents import DOCUMENT_LABELS
        title = 'New folder' if folder else 'New ' + DOCUMENT_LABELS[extension]
        name, accepted = qt.QInputDialog.getText(self, title, 'Folder name' if folder else 'File name')
        if not accepted:
            return
        parent = self.selected_parent()
        if not folder:
            known = {path for path, item in self.items.items() if item.data(0, qt.Qt.ItemDataRole.UserRole)[1]}
            folders = sorted(set(self.loaded) | known | {self.library.root, parent})
            labels = ['./' if folder == self.library.root else str(PurePosixPath(folder).relative_to(self.library.root or '.')) + '/' for folder in folders]
            selected, accepted = qt.QInputDialog.getItem(self, 'Save inside Notes Library',
                'Library folder (choose or enter a relative path)', labels, folders.index(parent), True)
            if not accepted:
                return
            try:
                parent = (folders[labels.index(selected)] if selected in labels
                          else self.library.contained(str(PurePosixPath(self.library.root) / selected)))
            except ValueError as error:
                self.viewer.status.setText(str(error))
                return
        def create(cancelled):
            if folder:
                return self.library.create_folder(name, parent, cancelled=cancelled)
            if extension == 'rmdoc':
                from features.notebooks.notebook import DESKTOP_MAX_ARCHIVE
                return self.library.create(name, parent, extension=extension, notebook_max_bytes=DESKTOP_MAX_ARCHIVE,
                                           cancelled=cancelled)
            return self.library.create(name, parent, extension=extension, cancelled=cancelled)
        self.mutate(create, created=not folder)

    def move_entry(self, source, destination):
        if self.library is None or not self.library.supports('rename'):
            return
        self.mutate(lambda cancelled: self.library.move_with_change(source, destination, cancelled=cancelled), source=source)

    def rename_tree_entry(self, source, name):
        if name == PurePosixPath(source).name:
            return
        from ..library_files import renamed_path
        try:
            destination = renamed_path(source, name)
        except ValueError as error:
            self.viewer.status.setText(str(error))
            return
        self.move_entry(source, destination)

    def mutate(self, work, *, source=None, created=False, deleted=None, leave=True):
        if self.progress.busy or self.locked:
            return
        if leave and not self.can_leave_document():
            self.defer_after_save(lambda: self.mutate(work, source=source, created=created,
                                                     deleted=deleted, leave=leave))
            return
        folders = set(self.loaded)
        self.remember_position()
        self.cancel_aux()
        self.cancel_connections()
        self.pending = ('mutation', source, deleted, created)
        self.tree.setEnabled(False)
        self.note_controls.setEnabled(False)
        self.viewer.setEnabled(False)
        def run(report, cancelled):
            result = work(cancelled)
            change = result if isinstance(result, PathChange) else PathChange(source, result, deleted)
            destination = change.destination
            paths = {change.remap(path) for path in folders} | {self.library.root, str(PurePosixPath(destination).parent)}
            from commonUtils.runtime.operations import OperationCancelled
            rows, errors = [], []
            for path in sorted(paths, key=lambda path: (len(PurePosixPath(path).parts), path)):
                if deleted and (path == deleted or path.startswith(deleted + '/')):
                    continue
                try:
                    entries = self.library.folders(path, cancelled=cancelled)
                    pages = self.library.folder_pages(entries, cancelled=cancelled)
                    rows.append((path, (entries, pages)))
                except (OSError, ValueError, OperationCancelled) as error:
                    errors.append(str(error))
            # Once published, retain the new path even if refreshing is cancelled.
            return MutationResult(change, rows, errors)
        # The worker returns the authoritative destination, including an added .md.
        self.progress.start(run, message='Updating Notes Library…')


    def populate(self, path, rows, pages=None):
        self.folder_pages.update(pages or {})
        # The library's own folder is never a row: its entries are the top level.
        # Dropping on empty space moves an entry back to that top level.
        parent = None if path == self.library.root else self.items.get(path)
        if parent:
            parent.takeChildren()
        elif path == self.library.root:
            # Same as takeChildren() for a folder row: replace the top level only.
            while self.tree.topLevelItemCount():
                self.tree.takeTopLevelItem(0)
        self.loaded.add(path)
        for row in rows:
            item = qt.QTreeWidgetItem([row['name']])
            item.setData(0, qt.Qt.ItemDataRole.UserRole, (row['path'], row['directory']))
            if self.library.supports('rename'):
                item.setFlags(item.flags() | qt.Qt.ItemFlag.ItemIsEditable)
            self.decorate_entry(item, row['path'], row['directory'])
            self.items[row['path']] = item
            if row['directory'] or row['path'].lower().endswith('.bettercanvas'):
                item.setChildIndicatorPolicy(qt.QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            (parent.addChild if parent else self.tree.addTopLevelItem)(item)
        self.sync_folder_toggle()
        self.invalidate_search_interfaces()
        if self.search and self.search.text():
            self.filter()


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

    def prepare_close(self):
        if not self.closing and not self.locked and (
                self.document_saving):
            self.pending_close = True
            self._after_document_save = None
            return False
        if not self.closing and not self.locked and not self.can_leave_document():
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
    from .library_workspace import TabbedNotesLibrary
    window = TabbedNotesLibrary(factory, label, remote=remote, root=root)
    retain(window)
    return show_document(window)
