"""Desktop library search, daily notes, connections and rooted file commands."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import posixpath
from pathlib import PurePosixPath
from commonUtils.ui import pyside as qt
from commonUtils.ui.entry_views import configure_file_tree
from commonUtils.ui.tasks.operation_progress import OperationProgress
from commonUtils.search.names import search_terms
from features.notes_library.files import operations as file_operations
from ...browser.desktop.icons import entry_icon
from .connections import LibraryConnections
from ...playlists.desktop.panel import PlaylistPanel


class SearchNotice(qt.QLabel):
    """Reserve a sidebar row only while there is a search message."""
    changed = qt.Signal()
    def __init__(self):
        super().__init__()
        self.hide()

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))
        self.changed.emit()

    def clear(self):
        self.setText('')


class FolderPageTree(qt.QTreeWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        configure_file_tree(self)
        self.setMouseTracking(True)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        item = self.itemAt(event.position().toPoint())
        point = event.position().toPoint()
        linked_folder = (item is not None and item.font(0).underline()
                         and self.columnAt(point.x()) == 0 and self.visualItemRect(item).contains(point))
        self.viewport().setCursor(qt.Qt.CursorShape.PointingHandCursor if linked_folder
                                  else qt.Qt.CursorShape.ArrowCursor)


class LibrarySearchTree(FolderPageTree):
    def keyPressEvent(self, event):
        if event.key() in (qt.Qt.Key.Key_Return, qt.Qt.Key.Key_Enter) and self.currentItem() is not None:
            self.itemActivated.emit(self.currentItem(), self.currentColumn())
            event.accept()
            return
        super().keyPressEvent(event)


class LibraryPanels(LibraryConnections):
    def init_panels(self, files, *, searchable):
        qt.QApplication.instance().paletteChanged.connect(self.refresh_entry_icons)
        self.positions = {}
        self.folder_pages = {}
        self.aux_generation = 0
        self.aux_pending = None
        self.aux = OperationProgress(self)
        self.aux.completed.connect(self.aux_completed)
        self.aux_snapshot.connect(self.search_snapshot)
        self.search_mode = qt.QComboBox()
        self.search_mode.addItems(['Search within Documents', 'Search in File Names'])
        self.search_inputs = qt.QStackedWidget()
        self.search_footers = qt.QStackedWidget()
        self.search_results_stack = qt.QStackedWidget()
        self._search_interfaces = []
        for index, placeholder in enumerate(('Search in documents', 'Search file names')):
            control = qt.QLineEdit() if searchable else None
            if control is not None:
                control.setPlaceholderText(placeholder)
                qt.connect_search(control, lambda control=control: self.filter_search_input(control))
            self.search_inputs.addWidget(control if control is not None else qt.QWidget())
            results = LibrarySearchTree()
            results.setHeaderLabels(['Name', 'Type', 'Size', 'Path'])
            results.header().setStretchLastSection(False)
            results.header().setSectionResizeMode(0, qt.QHeaderView.ResizeMode.Stretch)
            for column in (1, 2):
                results.header().setSectionResizeMode(column, qt.QHeaderView.ResizeMode.ResizeToContents)
            results.setColumnWidth(3, 260)
            results.itemClicked.connect(self.choose_result)
            results.itemActivated.connect(self.choose_result)
            more = qt.QPushButton('Show more notes')
            more.clicked.connect(lambda checked=False, index=index:
                self.more_results() if self._search_scope == index else None)
            more.hide()
            notice = SearchNotice()
            notice.changed.connect(lambda index=index:
                self.sync_search_footer() if self._search_scope == index else None)
            footer = qt.QWidget()
            footer_layout = qt.QVBoxLayout(footer)
            footer_layout.setContentsMargins(0, 0, 0, 0)
            footer_layout.addWidget(more)
            footer_layout.addWidget(notice)
            self.search_footers.addWidget(footer)
            self.search_results_stack.addWidget(results)
            self._search_interfaces.append(dict(search=control, search_results=results,
                search_more=more, search_notice=notice, search_rows=[], search_shown=50,
                search_query=None, search_paused=False))
        self._search_scope = 1
        self.search_mode.setCurrentIndex(self._search_scope)
        self.search_inputs.setCurrentIndex(self._search_scope)
        self.search_footers.setCurrentIndex(self._search_scope)
        self.search_results_stack.setCurrentIndex(self._search_scope)
        for name, value in self._search_interfaces[self._search_scope].items():
            setattr(self, name, value)
        self.search_mode.currentIndexChanged.connect(self.select_search_scope)
        self.panel_tabs = qt.QTabWidget()
        self.panel_tabs.setDocumentMode(True)
        self.panel_tabs.tabBar().setProperty('segmented', True)
        # Sidebar views sit on the window colour; the document keeps the page colour.
        self.panel_tabs.setProperty('sidebar', True)
        self.files_panel = files
        self.panel_tabs.addTab(self.files_panel, 'Files')
        self.search_panel = qt.QWidget()
        search_layout = qt.QVBoxLayout(self.search_panel)
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_layout.addWidget(self.search_mode)
        search_layout.addWidget(self.search_inputs)
        search_layout.addWidget(self.search_results_stack, 1)
        search_layout.addWidget(self.search_footers)
        self.search_footers.hide()
        search_tab = self.panel_tabs.addTab(self.search_panel, 'Search')
        self.panel_tabs.setTabEnabled(search_tab, searchable)
        self.calendar_panel = qt.QWidget()
        layout = qt.QVBoxLayout(self.calendar_panel)
        # The sidebar opens as wide as its tab row; week numbers would widen it.
        layout.setContentsMargins(0, 8, 0, 0)
        self.calendar = qt.QCalendarWidget()
        self.calendar.setGridVisible(True)
        self.calendar.setVerticalHeaderFormat(qt.QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.clicked.connect(self.open_daily_note)
        self.calendar_notice = qt.QLabel('')
        self.calendar_notice.setWordWrap(True)
        refresh = qt.QPushButton('Refresh daily notes')
        refresh.clicked.connect(self.refresh_calendar)
        layout.addWidget(self.calendar)
        layout.addWidget(self.calendar_notice)
        layout.addWidget(refresh)
        layout.addStretch()
        self.calendar_entries = None
        self.panel_tabs.addTab(self.calendar_panel, 'Calendar')
        self.playlist_panel = PlaylistPanel(self)
        self.panel_tabs.addTab(self.playlist_panel, 'Playlist')
        self.panel_tabs.currentChanged.connect(self.panel_changed)
        self.init_connections()
        self.document_saved.connect(self.invalidate_search_interfaces)
        for tree in (self.tree, *(state['search_results'] for state in self._search_interfaces)):
            tree.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
            tree.customContextMenuRequested.connect(lambda point, tree=tree: self.file_actions(tree, point))
            # Shift+F10 opens the same actions menu for the selected entry.
            shortcut = qt.QShortcut(qt.QKeySequence('Shift+F10'), tree)
            shortcut.setContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda tree=tree: self.selected_file_actions(tree))

    def remember_search_interface(self):
        state = self._search_interfaces[self._search_scope]
        for name in tuple(state):
            state[name] = getattr(self, name)

    def filter_search_input(self, control):
        # A hidden field can still have a queued debounce callback.
        if control is self.search:
            self.filter()

    def select_search_scope(self, index):
        active = self.panel_tabs.currentWidget() is self.search_panel
        if active:
            self.cancel_aux()
        self.remember_search_interface()
        self._search_scope = index
        for name, value in self._search_interfaces[index].items():
            setattr(self, name, value)
        self.search_inputs.setCurrentIndex(index)
        self.search_footers.setCurrentIndex(index)
        self.search_results_stack.setCurrentIndex(index)
        self.sync_search_footer()
        if active:
            self.resume_search_interface()

    def resume_search_interface(self):
        query = self.search.text() if self.search is not None else ''
        if self.search_paused or self.search_query != query:
            self.filter()

    def invalidate_search_interfaces(self):
        for state in self._search_interfaces:
            state['search_query'] = None
        self.search_query = None

    def clear_search_interfaces(self):
        for state in self._search_interfaces:
            state['search_results'].clear()
            state['search_rows'].clear()
            state['search_notice'].clear()
            state['search_more'].hide()
            state['search_query'] = None
            state['search_paused'] = False
            if state['search'] is not None:
                with qt.QSignalBlocker(state['search']):
                    state['search'].clear()
        self.search_rows = []
        self.search_query = None
        self.search_paused = False
        self.search_footers.hide()

    def sync_search_footer(self):
        self.search_footers.setVisible(bool(self.search_notice.text())
            or len(self.search_rows) > self.search_shown)

    def decorate_entry(self, item, path, directory):
        landing = directory and bool(self.folder_pages.get(path))
        item.setIcon(0, entry_icon(directory, landing_page=landing))
        font = item.font(0)
        font.setUnderline(landing)
        item.setFont(0, font)
        item.setToolTip(0, ('Folder with same-named note' if landing else 'Folder' if directory else 'File')
                        + ' · ' + path)

    def refresh_entry_icons(self, *args):
        for tree in (self.tree, *(state['search_results'] for state in self._search_interfaces)):
            iterator = qt.QTreeWidgetItemIterator(tree)
            while iterator.value() is not None:
                item = iterator.value()
                entry = item.data(0, qt.Qt.ItemDataRole.UserRole)
                if entry:
                    path, directory = entry
                    self.decorate_entry(item, path, directory)
                iterator += 1

    def request_aux(self, kind, work):
        self.aux_generation += 1
        self.aux_pending = (self.aux_generation, kind, work)
        self.aux.request_cancel()
        self.start_aux()

    def start_aux(self):
        if self.aux.busy or self.aux_pending is None or self.closing or self.locked:
            return
        generation, kind, work = self.aux_pending
        self.aux_pending = None
        self.aux_kind, self.aux_running = kind, generation
        self.aux.start(work, show_progress=False)

    def aux_completed(self, result, error):
        if self.closing or self.locked:
            self.close()
            return
        if self.aux_running == self.aux_generation and self.check_provider():
            if self.aux_kind == 'search':
                if error:
                    self.search_notice.setText(error)
                else:
                    self.search_snapshot(self.aux_running, result)
                    self.search_notice.setText('' if result.complete else 'Some items could not be searched.')
                self.search_query = self._search_running_query
                self.search_paused = False
                self.sync_search_footer()
            elif self.aux_kind == 'calendar':
                self.calendar_entries = None if error else result
                self.calendar_notice.setText(error or 'Marked days have daily notes. Select a day to open or create one.')
                self.mark_daily_notes()
        self.start_aux()

    def cancel_aux(self):
        if ((self.aux.busy and getattr(self, 'aux_kind', None) == 'search'
                and self.aux_running == self.aux_generation)
                or (self.aux_pending is not None and self.aux_pending[1] == 'search')):
            self.search_paused = True
        self.aux_generation += 1
        self.aux_pending = None
        self.aux.request_cancel()

    def filter(self, *args):
        if not hasattr(self, 'aux') or self.library is None or self.locked or self.closing:
            return
        # A debounced Search callback may arrive after another tab was selected.
        # Tab switching owns cancellation; hidden search must not cancel its scan.
        if self.panel_tabs.currentWidget() is not self.search_panel or self.search is None:
            return
        query = self.search.text()
        searching = bool(search_terms(query))
        self.search_more.hide()
        if not searching:
            self.cancel_aux()
            self.search_notice.clear()
            self.search_rows = []
            self.search_results.clear()
            self.search_query = ''
            self.search_paused = False
            self.sync_search_footer()
            return
        library = self.library
        file_operations.focus(library)
        include_text = self.search_mode.currentIndex() == 0
        generation = self.aux_generation + 1
        self._search_running_query = query
        self.search_query = None
        self.search_paused = False
        self.search_notice.setText('Searching…')
        self.sync_search_footer()
        self.search_shown = 50
        def scan(report, cancelled):
            return file_operations.search(library, query, include_text=include_text, cancelled=cancelled,
                progress=lambda result: self.aux_snapshot.emit(generation, result))
        self.request_aux('search', scan)

    def search_snapshot(self, generation, result):
        if generation != self.aux_generation or self.closing or self.locked:
            return
        self.search_rows = file_operations.ranked_search_rows(result.rows)
        if result.cached:
            self.search_notice.setText('Cached results · Checking…')
        self.render_results()

    def render_results(self, *, append=False):
        from commonUtils.filesystem import format_size
        from services.documents.storage import display_path

        current = self.search_results.currentItem()
        selected = current.data(0, qt.Qt.ItemDataRole.UserRole) if current is not None else None
        position = self.search_results.verticalScrollBar().value()
        start = self.search_results.topLevelItemCount() if append else 0
        if not append:
            self.search_results.clear()
        items = []
        restore = None
        muted = self.search_results.palette().brush(qt.QPalette.ColorRole.PlaceholderText)
        for row in self.search_rows[start:self.search_shown]:
            name = PurePosixPath(row['path']).name
            item = qt.QTreeWidgetItem([name, 'Folder' if row['directory'] else PurePosixPath(name).suffix.lstrip('.').upper() or 'File',
                '' if row['directory'] or row.get('size') is None else format_size(row['size']),
                display_path(self.provider, row['path'])])
            for column in range(4):
                item.setToolTip(column, item.text(column))
            item.setForeground(3, muted)
            item.setData(0, qt.Qt.ItemDataRole.UserRole, (row['path'], row['directory']))
            self.decorate_entry(item, row['path'], row['directory'])
            items.append(item)
            if item.data(0, qt.Qt.ItemDataRole.UserRole) == selected:
                restore = item
        self.search_results.addTopLevelItems(items)
        if restore is not None:
            self.search_results.setCurrentItem(restore)
        self.search_results.verticalScrollBar().setValue(position)
        self.search_more.setVisible(len(self.search_rows) > self.search_shown)
        self.sync_search_footer()

    def more_results(self):
        self.search_shown += 50
        self.render_results(append=True)

    def choose_result(self, item, *args):
        path, directory = item.data(0, qt.Qt.ItemDataRole.UserRole)
        page = self.folder_pages.get(path) if directory else None
        if page:
            self.open_note(page)
        elif directory:
            self.search.clear()
            self.filter()
            self.reveal_folder(path)
        else:
            self.open_note(path)

    def reveal_folder(self, path, *, frame=False):
        """Expand to ``path``; ``frame`` centers it unselected without switching panels."""
        self.reveal_path, self.reveal_frame = path, frame
        if not frame:
            self.split.widget(0).show()
            self.panel_tabs.setCurrentWidget(self.files_panel)
        parts = PurePosixPath(path).relative_to(self.library.root or '.').parts
        parent = self.library.root
        for part in parts:
            if parent not in self.loaded:
                self.list_folder(parent)
                return
            parent = posixpath.join(parent, part)
            item = self.items.get(parent)
            if item is not None and (not frame or parent != path):
                item.setExpanded(True)
            if self.progress.busy:
                return
        item = self.items.get(path)
        if item is not None and frame:
            self.tree.clearSelection()
            self.tree.scrollToItem(item, qt.QAbstractItemView.ScrollHint.PositionAtCenter)
        elif item is not None:
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)
        self.reveal_path, self.reveal_frame = None, False

    def frame_note(self, path):
        """After a note closes, show it in Files even if it was opened from Recent."""
        if (path and self.library is not None and not self.locked and not self.closing
                and self.panel_tabs.currentWidget() is self.files_panel):
            try:
                path = self.library.contained(path)
            except ValueError:
                return
            self.reveal_folder(path, frame=True)

    def show_in_files(self, path):
        """Select a file in Files, opening the folders above it (Show in Files on a board card)."""
        if self.library is None or self.locked or self.closing:
            return
        try:
            path = self.library.contained(path)
        except ValueError:
            return
        self.reveal_folder(path)

    def panel_changed(self):
        self.cancel_aux()
        if self.panel_tabs.currentWidget() is self.calendar_panel:
            self.refresh_calendar()
        elif self.panel_tabs.currentWidget() is self.search_panel:
            self.resume_search_interface()
        elif self.panel_tabs.currentWidget() is self.playlist_panel:
            if self.playlist_panel.catalog is None and self.library is not None and not self.locked:
                self.playlist_panel.connect_library()
            else:
                self.playlist_panel.refresh()

    def refresh_calendar(self, *args):
        if (self.library is None or self.locked or self.closing
                or self.panel_tabs.currentWidget() is not self.calendar_panel):
            return
        library = self.library
        self.calendar_entries = None
        self.calendar_notice.setText('Finding daily notes…')
        self.request_aux('calendar', lambda report, cancelled: file_operations.daily_notes(library, cancelled=cancelled))

    def mark_daily_notes(self):
        self.calendar.setDateTextFormat(qt.QDate(), qt.QTextCharFormat())
        for key in self.calendar_entries or {}:
            style = qt.QTextCharFormat()
            style.setFontWeight(qt.QFont.Weight.Bold)
            style.setFontUnderline(True)
            self.calendar.setDateTextFormat(qt.QDate.fromString(key, 'yyyy-MM-dd'), style)

    def open_daily_note(self, day):
        if self.calendar_entries is None or self.progress.busy or self.locked:
            return
        key = day.toString('yyyy-MM-dd')
        paths = self.calendar_entries.get(key, [])
        if paths:
            path = paths[0]
            if len(paths) > 1:
                path, accepted = qt.QInputDialog.getItem(self, 'Choose daily note', key, paths, 0, False)
                if not accepted:
                    return
            self.open_note(path)
        elif not self.library.supports('create'):
            self.calendar_notice.setText('This library is read-only. Choose a day with an existing note.')
        elif qt.QMessageBox.question(self, 'Create daily note?',
                'Create ' + key + '.md at the top level of the library?',
                qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.No,
                qt.QMessageBox.StandardButton.No) == qt.QMessageBox.StandardButton.Yes:
            self.mutate(lambda cancelled: self.library.create(key, self.library.root, cancelled=cancelled), created=True)

    def selected_file_actions(self, tree=None):
        tree = tree or self.tree
        item = tree.currentItem()
        if item is None:
            self.viewer.status.setText('Select a file or folder first.')
            return
        tree.scrollToItem(item)
        self.file_actions(tree, tree.visualItemRect(item).center())

    def file_actions(self, tree, point):
        if self.library is None or self.progress.busy or self.locked:
            return
        item = tree.itemAt(point)
        creates = tree is getattr(self, 'tree', None) and hasattr(self, 'add_create_actions')
        if item is None or item.data(0, qt.Qt.ItemDataRole.UserRole)[0] == self.library.root:
            # Empty space or the root: create at the top of the library.
            if not creates:
                return
            tree.setCurrentItem(item)
            if item is None:
                tree.clearSelection()
            menu = qt.QMenu(self)
            self.add_create_actions(menu, parent=self.library.root)
            if not menu.isEmpty():
                menu.exec(tree.viewport().mapToGlobal(point))
            return
        tree.setCurrentItem(item)
        path, directory = item.data(0, qt.Qt.ItemDataRole.UserRole)
        menu = qt.QMenu(self)
        self.add_entry_actions(menu, path, directory, creates=creates)
        if not menu.isEmpty():
            menu.exec(tree.viewport().mapToGlobal(point))

    def add_entry_actions(self, menu, path, directory, *, creates=False, new_tab=True):
        """A file or folder's actions, shared by the Files tree and a document's ⋯ menu."""
        from commonUtils.ui.menus import menu_group
        from ui_toolkit.qt.menus.commands import commands_from, fill_command_menu
        with menu_group(menu):
            if directory and creates:
                self.add_create_actions(menu, parent=path)
        for section in self.entry_action_groups(path, directory, new_tab=new_tab):
            with menu_group(menu):
                fill_command_menu(menu, commands_from(section))

    def entry_action_groups(self, path, directory, *, new_tab=True):
        from services.editor_controls import Control
        from ...file_commands.commands import entry_mutations
        opening = []
        try:
            playlist_note = self.library.playlist_note(path)
        except (OSError, ValueError):
            playlist_note = None
        if not directory and new_tab and getattr(self, 'document_tabs', None) is not None:
            opening.append(Control('open-new-tab', 'Open in New Tab', run=lambda: self.open_note(path, new_tab=True)))
        if playlist_note is not None:
            def add():
                if self.playlist_panel.catalog is None:
                    self.playlist_panel.connect_library()
                self.playlist_panel.add_note(playlist_note)
            opening.append(Control('playlist', 'Add to Playlist…', run=add))
        organise, removal = entry_mutations(self.library,
            rename=lambda: self.rename_path(path), move=lambda: self.move_path(path),
            copy=lambda: self.copy_entry(path), duplicate=lambda: self.duplicate_entry(path),
            delete=lambda: self.delete_entry(path))
        reveal = getattr(self, 'reveal_action', None)
        showing = reveal(path) if reveal is not None else None
        return opening, organise, [showing] if showing is not None else [], removal

    def rename_path(self, path):
        original = PurePosixPath(path).name
        name, accepted = qt.QInputDialog.getText(self, f'Rename {original}', 'New name', text=original)
        if accepted:
            self.rename_tree_entry(path, name)

    def _entry_destination(self, path):
        from commonUtils.ui.resources.picker import choose_resource
        projection = file_operations.LibraryFolderProvider(self.library, exclude=path)
        choice = choose_resource([('Notes Library', lambda: (projection,
            projection.acquire() if hasattr(projection, 'acquire') else lambda: None))],
            parent=self, mode='folder')
        if choice is not None:
            try:
                return posixpath.join(projection.library_path(choice.path), PurePosixPath(path).name)
            finally:
                choice.close()

    def move_path(self, path):
        destination = self._entry_destination(path)
        if destination is not None and destination != path:
            self.move_entry(path, destination)

    def copy_entry(self, path):
        destination = self._entry_destination(path)
        if destination == path:
            self.duplicate_entry(path)
        elif destination is not None:
            self.mutate(lambda cancelled: file_operations.copy(self.library, path, destination, cancelled=cancelled), leave=False)

    def duplicate_entry(self, path):
        self.mutate(lambda cancelled: file_operations.copy(self.library, path, cancelled=cancelled), leave=False)

    def delete_entry(self, path):
        if qt.QMessageBox.question(self, 'Delete ' + PurePosixPath(path).name + '?',
                'Permanently delete this item and its contents? Links are not rewritten.',
                qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.No,
                qt.QMessageBox.StandardButton.No) == qt.QMessageBox.StandardButton.Yes:
            current = self.history[self.index] if self.index >= 0 else None
            leaving = current is not None and (current == path or current.startswith(path + '/'))
            self.mutate(lambda cancelled: (file_operations.remove(self.library, path, cancelled=cancelled), path)[1],
                        deleted=path, leave=leaving)
