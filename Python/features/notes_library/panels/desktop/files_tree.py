"""The desktop Files tree: its rows, renaming and drags, listing folders and boards, and expanding them."""

from pathlib import PurePosixPath
from commonUtils.ui import pyside as qt
from .panels import FolderPageTree


# Rows inside a board in Files carry the stored member they show.
BOARD_MEMBER_ROLE = qt.Qt.ItemDataRole.UserRole + 7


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
        self._drop_folder = self._drag_payload = None
        self.setDragDropMode(qt.QAbstractItemView.DragDropMode.DragDrop)
        self.setDropIndicatorShown(False)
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

    def startDrag(self, supported_actions):
        items = [item for item in self.selectedItems() if item.flags() & qt.Qt.ItemFlag.ItemIsDragEnabled]
        if not items:
            return
        # The tab strip and open documents use copy, the Files tree uses move.
        drag = qt.QDrag(self)
        drag.setMimeData(self.mimeData(items))
        rect = self.visualItemRect(items[0]).intersected(self.viewport().rect())
        if not rect.isEmpty():
            drag.setPixmap(self.viewport().grab(rect))
            drag.setHotSpot(self.viewport().mapFromGlobal(qt.QCursor.pos()) - rect.topLeft())
        drag.exec(qt.Qt.DropAction.MoveAction | qt.Qt.DropAction.CopyAction, qt.Qt.DropAction.MoveAction)
        drag.deleteLater()

    def _payload(self, event):
        from ui_toolkit.qt.documents.file_drops import library_token, read_drop
        owner = self.owner
        if owner.library is None or owner.locked or owner.progress.busy or not owner.library.writable:
            return None
        dropped = read_drop(event.mimeData(), encode=False)
        if not dropped or not dropped.entries or not owner.library.supports('rename'):
            return None
        if event.source() is self:
            if dropped.library == library_token(owner) and len(dropped.entries) == 1:
                return dropped
        elif (dropped.local and event.possibleActions() & qt.Qt.DropAction.CopyAction
              and owner.library.supports('create') and not any(folder for _, folder in dropped.entries)):
            return dropped
        return None

    def _target(self, event, dropped):
        if dropped is None or self.owner.library is None or self.owner.locked or self.owner.progress.busy:
            return None
        target = self.itemAt(event.position().toPoint())
        folder = self.owner.library.root
        if target is not None:
            entry = target.data(0, qt.Qt.ItemDataRole.UserRole)
            if target.data(0, BOARD_MEMBER_ROLE) is not None or not isinstance(entry, (tuple, list)):
                return None
            path, directory = entry
            folder = path if directory else path.rpartition('/')[0]
        if not dropped.local:
            source = dropped.entries[0][0]
            if (source == self.owner.library.root or source.rpartition('/')[0] == folder
                    or folder == source or folder.startswith(source + '/')):
                return None
        return folder

    def _highlight_drop(self, folder):
        if self._drop_folder != folder:
            self._drop_folder = folder
            self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drop_folder is not None:
            parent = self.owner.items.get(self._drop_folder)
            rect = self.visualItemRect(parent) if parent is not None else self.viewport().rect()
            painter = qt.QPainter(self.viewport())
            painter.setPen(qt.QPen(self.palette().highlight().color(), 2))
            painter.drawRect(rect.adjusted(1, 1, -1, -1))
            painter.end()

    def dragEnterEvent(self, event):
        self._drag_payload = self._payload(event)
        if self._drag_payload is not None:
            event.setDropAction(qt.Qt.DropAction.CopyAction if self._drag_payload.local else qt.Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        # Avoid re-reading URL metadata on every mouse movement.
        dropped = self._drag_payload
        folder = self._target(event, dropped)
        self._highlight_drop(folder)
        if folder is None:
            event.ignore()
            return
        event.setDropAction(qt.Qt.DropAction.CopyAction if dropped.local else qt.Qt.DropAction.MoveAction)
        event.accept()

    def dragLeaveEvent(self, event):
        self._drag_payload = None
        self._highlight_drop(None)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._drag_payload = None
        self._highlight_drop(None)
        dropped = self._payload(event)
        folder = self._target(event, dropped)
        if folder is None:
            event.ignore()
            return
        if dropped.local:
            event.setDropAction(qt.Qt.DropAction.CopyAction)
            event.accept()
            self.owner.import_files(folder, [path for path, _ in dropped.entries])
        else:
            path = dropped.entries[0][0]
            event.setDropAction(qt.Qt.DropAction.MoveAction)
            event.accept()
            self.owner.move_entry(path, '/'.join(filter(None, (folder, PurePosixPath(path).name))))


class FilesTree:
    """List folders and boards into the Files tree, expand them and open the chosen row."""

    def refresh_mutated_tree(self, mutation, *, reveal):
        """Keep expanded folders and make a newly created or moved item easy to find."""
        change = mutation.change
        expanded = (path for path in self.loaded if path in self.items and self.items[path].isExpanded())
        selected = self.tree.currentItem()
        entry = selected.data(0, qt.Qt.ItemDataRole.UserRole) if selected else None
        expanded, target = change.tree_state(expanded, entry[0] if entry else None, reveal=reveal)
        self.tree.clear()
        self.items.clear()
        self.loaded.clear()
        self.folder_pages.clear()
        for folder, (entries, pages) in mutation.folders:
            self.populate(folder, entries, pages)
        for path in expanded & self.loaded:
            if path in self.items:
                self.items[path].setExpanded(True)
        item = self.items.get(target)
        if item is not None:
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)

    def list_folder(self, path):
        if self.progress.busy or self.library is None or self.locked:
            return
        from ...files.operations import focus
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
            self.list_board(path)

    def list_board(self, path):
        """A board opens like a folder in Files, listing its notes and files."""
        if self.progress.busy or self.library is None or self.locked:
            return
        from ...better_canvas.package import board_contents
        library = self.library
        self.pending = ('board', path)
        self.progress.start(lambda report, cancelled: board_contents(library, path, cancelled=cancelled),
                            message='Loading board files…')

    def show_board_entries(self, path, rows, error=''):
        item = self.items.get(path)
        if item is None:
            return
        if not rows:
            empty = qt.QTreeWidgetItem([error or 'Nothing stored in this board yet.'])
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
        from ...better_canvas.members import split_member_path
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
        from ...browser.desktop.icons import ActionArtwork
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

    def reveal_action(self, path):
        """Local libraries can show an entry in the system file manager."""
        from commonUtils.ui import desktop_actions
        from services.documents.storage import ordinary_local_path
        from services.editor_controls import Control
        target = ordinary_local_path(self.provider, path)
        if target is not None:
            return Control('reveal', desktop_actions.reveal_label(), run=lambda: self.reveal_entry(target))

    def reveal_entry(self, target):
        from subprocess import SubprocessError
        from commonUtils.ui import desktop_actions
        try:
            desktop_actions.reveal(target)
        except (OSError, RuntimeError, SubprocessError) as error:
            qt.QMessageBox.warning(self, desktop_actions.reveal_label(), str(error))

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
        editable = self.library.supports('rename')
        children = []
        for row in rows:
            item = qt.QTreeWidgetItem([row['name']])
            item.setData(0, qt.Qt.ItemDataRole.UserRole, (row['path'], row['directory']))
            if editable:
                item.setFlags(item.flags() | qt.Qt.ItemFlag.ItemIsEditable)
            self.decorate_entry(item, row['path'], row['directory'])
            self.items[row['path']] = item
            if row['directory'] or row['path'].lower().endswith('.bettercanvas'):
                item.setChildIndicatorPolicy(qt.QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            children.append(item)
        (parent.addChildren if parent else self.tree.addTopLevelItems)(children)
        self.sync_folder_toggle()
        self.invalidate_search_interfaces()
        if self.search and self.search.text():
            self.filter()
