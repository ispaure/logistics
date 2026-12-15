"""
Generic folder sources, selection, and feature actions.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.appearance.typography import point_size, setting_size
from pathlib import Path
from subprocess import SubprocessError

from commonUtils.ui import desktop_actions, pyside
from commonUtils.ui.tasks.operation_progress import OperationProgress

from feature_registry.application import registry
from feature_registry.contributions import UIAction
from services.folders.labels import local_source_label, RCLONE_REMOTES
from desktop.pages.workspaces.sources import discover_folder_sources
from desktop.pages.workspaces.source_categories import SOURCE_NAMES, source_category, workspace_remote_sources
from desktop.pages.workspaces.panes import WorkspacePanes, WORKSPACE_PANES_LOCKED
from desktop.pages.workspaces.tree import WorkspaceTree
from ui_toolkit.qt.workspace_visibility import workspace_visibility
from desktop.shell.actions import execute_action
from services.workflow_host import StateAttribute
from .controller import FolderController


LOCAL_SOURCE_NAME = 'Local'


class WorkspacesPage(pyside.QWidget):
    browse_requested = pyside.Signal(object)
    _refresh_generation = StateAttribute('controller', 'refresh_generation')
    _refresh_pending = StateAttribute('controller', 'refresh_pending')

    def __init__(self, parent=None, *, panes_locked=WORKSPACE_PANES_LOCKED):
        super().__init__(parent)
        from .tree_presentation import FolderTreePresentation
        self.tree_presentation = FolderTreePresentation(self)

        self.controller = FolderController()
        self.panes_locked = panes_locked
        self._browser_view = None
        self._actions_unlock_view = None
        self._browser_key = None
        self._retired_browsers = []
        self._sources = None
        self.source_tabs = pyside.QTabBar()
        self.source_tabs.setExpanding(True)
        self.source_tabs.setAccessibleName('Folder sources')
        self.local_source_tabs = pyside.QTabBar()
        self.local_source_tabs.setExpanding(True)
        self.local_source_tabs.setAccessibleName('Local folder sources')
        for name in ('Dropbox', 'Rclone', 'Others'):
            index = self.local_source_tabs.addTab(local_source_label(name))
            self.local_source_tabs.setTabData(index, name)
        self.local_source_tabs.setCurrentIndex(1)
        self.cloud_source_tabs = pyside.QTabBar()
        self.cloud_source_tabs.setExpanding(True)
        self.cloud_source_tabs.setAccessibleName('Cloud folder sources')
        self.cloud_source_tabs.addTab(RCLONE_REMOTES)
        # Server holds computer shares and, like mobile, the reMarkable tablet.
        self.server_source_tabs = pyside.QTabBar()
        self.server_source_tabs.setExpanding(True)
        self.server_source_tabs.setAccessibleName('Server sources')
        self.server_source_tabs.addTab('Computer')
        if registry.is_feature_enabled('notebooks'):
            self.server_source_tabs.addTab('reMarkable')
        self.tablet_panel = None
        self.credential_combo = pyside.QComboBox()
        self.credential_label = pyside.QLabel('Credential')
        self._remote_sources = []
        self._local_folders = []
        self._selected_entry_key = None
        self._folder_features = []
        self._refresh_generation = 0
        self._refresh_pending = False
        self._closing = False
        self.visibility = workspace_visibility()
        self.refresh_button = pyside.QToolButton()
        self.refresh_button.setIcon(self.style().standardIcon(pyside.QStyle.StandardPixmap.SP_BrowserReload))
        self.refresh_button.setToolTip('Refresh folders')
        self.refresh_button.setAccessibleName('Refresh folders')
        self.refresh_button.setAutoRaise(True)
        self.refresh_button.clicked.connect(self.refresh)
        self.rclone_credentials_button = pyside.QToolButton()
        self.rclone_credentials_button.setText('+')
        self.rclone_credentials_button.setToolTip('Open rclone credentials')
        self.rclone_credentials_button.setAccessibleName('Open rclone credentials')
        self.rclone_credentials_button.setAutoRaise(True)
        self.rclone_credentials_button.clicked.connect(self._add_rclone)
        self.add_server_button = pyside.QPushButton('Add server…')
        self.add_server_button.hide()
        self.add_server_button.clicked.connect(lambda: self._connect_server())
        self.server_actions_button = pyside.QToolButton()
        self.server_actions_button.hide()
        self.server_actions_button.setText('Server actions')
        self.server_actions_button.setPopupMode(pyside.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.server_menu = pyside.QMenu(self.server_actions_button)
        self.server_menu.aboutToShow.connect(self._populate_server_menu)
        self.server_actions_button.setMenu(self.server_menu)
        self.discovery = OperationProgress(self)
        self.discovery.completed.connect(self._discovered)
        self.details = OperationProgress(self)
        self.details.completed.connect(self._details_ready)

        self.folder_tree = WorkspaceTree()
        self.folder_tree.setHeaderHidden(True)
        self.folder_tree.setMinimumWidth(140)

        self.selected_entry_name = None
        self._entry_items = {}
        self._folder_icons = {}
        self._folder_icon_palette = None

        # Details fit the column width; sections wrap or stack rather than scroll sideways.
        no_sideways = pyside.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        self.detail_scroll = pyside.resizable_scroll_area(framed=False, horizontal_policy=no_sideways)
        self.info_scroll = pyside.resizable_scroll_area(framed=False, horizontal_policy=no_sideways)
        self.details_tabs = pyside.QTabWidget()
        self.details_tabs.setDocumentMode(True)
        # The pane separator above already draws the edge; avoid a second line.
        self.details_tabs.tabBar().setDrawBase(False)
        self.details_tabs.setAccessibleName('Workspace details')
        self.details_tabs.addTab(self.info_scroll, 'Info')
        self.details_tabs.addTab(self.detail_scroll, 'Actions')
        self.details_tabs.setCurrentWidget(self.detail_scroll)

        self._build_layout()
        self._connect_signals()
        self.refresh()

    def _build_layout(self):
        root_layout = pyside.QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        left_widget = pyside.QWidget()
        # The source column is a sidebar: its list sits on the window colour.
        left_widget.setProperty('sidebar', True)
        outer_left = pyside.QVBoxLayout(left_widget)
        # The folder list runs to the pane edge so its scroll bar lines up with
        # the Info/Actions scroll bar below; only the controls keep side padding.
        outer_left.setContentsMargins(0, 0, 0, 0)
        outer_left.setSpacing(6)
        left_layout = pyside.QVBoxLayout()
        left_layout.setContentsMargins(8, 0, 8, 0)
        left_layout.setSpacing(6)
        outer_left.addLayout(left_layout)
        for tabs in (self.local_source_tabs, self.cloud_source_tabs, self.server_source_tabs):
            # Second-level sources read as a segmented switch, not another tab row.
            tabs.setProperty('segmented', True)
            tabs.setDrawBase(False)

        source_font = self.credential_label.font()
        source_font.setBold(True)
        self.credential_label.setFont(source_font)

        header = pyside.QHBoxLayout()
        header.addWidget(self.source_tabs, 1)
        left_layout.addLayout(header)
        left_layout.addWidget(self.local_source_tabs)
        left_layout.addWidget(self.cloud_source_tabs)
        left_layout.addWidget(self.server_source_tabs)
        left_layout.addWidget(self.credential_label)
        credential_row = pyside.QHBoxLayout()
        credential_row.addWidget(self.credential_combo, 1)
        credential_row.addWidget(self.rclone_credentials_button)
        credential_row.addWidget(self.add_server_button, 1)
        credential_row.addWidget(self.server_actions_button)
        credential_row.addWidget(self.refresh_button)
        left_layout.addLayout(credential_row)
        self.folder_list_panel = pyside.QFrame()
        self.folder_list_panel.setFrameShape(pyside.QFrame.Shape.NoFrame)
        self.folder_tree.setFrameShape(pyside.QFrame.Shape.NoFrame)
        folder_list_layout = pyside.QVBoxLayout(self.folder_list_panel)
        folder_list_layout.setSpacing(0)
        folder_list_layout.addWidget(self.folder_tree, 1)
        folder_list_layout.setContentsMargins(8, 0, 0, 0)
        outer_left.addWidget(self.folder_list_panel, 1)
        # Server › reMarkable hides the folder list; this spacer then takes its
        # height so the source tabs stay packed at the top instead of spreading out.
        outer_left.addStretch(0)

        self.browser_stack = pyside.QStackedWidget()
        self.browser_notice = pyside.QLabel('Select a folder to browse its files.')
        self.browser_notice.setAlignment(pyside.Qt.AlignmentFlag.AlignCenter)
        self.browser_notice.setWordWrap(True)
        self.browser_notice.setMargin(12)
        self.browser_stack.addWidget(self.browser_notice)
        self.cloud_setup = pyside.QWidget()
        setup_layout = pyside.QVBoxLayout(self.cloud_setup)
        setup_layout.addStretch()
        card = pyside.QWidget()
        card.setMaximumWidth(420)
        card_layout = pyside.QVBoxLayout(card)
        card_layout.setSpacing(14)
        title = pyside.QLabel('Connect your cloud storage')
        font = title.font()
        font.setBold(True)
        font.setPointSizeF(point_size(setting_size(font) + 3))
        title.setFont(font)
        title.setAlignment(pyside.Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(title)
        self.cloud_setup_note = pyside.QLabel()
        self.cloud_setup_note.setWordWrap(True)
        self.cloud_setup_note.setMinimumHeight(self.cloud_setup_note.fontMetrics().lineSpacing() * 4)
        self.cloud_setup_note.setAlignment(pyside.Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(self.cloud_setup_note)
        self.add_rclone_button = pyside.QPushButton('+ rclone')
        self.add_rclone_button.setMinimumHeight(36)
        self.add_rclone_button.setAccessibleName('Add an rclone account')
        self.add_rclone_button.clicked.connect(self._add_rclone)
        card_layout.addWidget(self.add_rclone_button, alignment=pyside.Qt.AlignmentFlag.AlignHCenter)
        setup_layout.addWidget(card, alignment=pyside.Qt.AlignmentFlag.AlignHCenter)
        setup_layout.addStretch()
        self.browser_stack.addWidget(self.cloud_setup)
        self.panes = WorkspacePanes(self.browser_stack, self.details_tabs, self,
                                    sources=left_widget, locked=self.panes_locked)
        root_layout.addWidget(self.panes, 1)
        # The source column opens just wide enough for Local's
        # Dropbox / Rclone Copies / On This Computer row, whichever source is
        # showing, and keeps any width the person drags instead.
        from ui_toolkit.qt.pane_widths import fit_dock
        margins = left_layout.contentsMargins()
        self.sources_width = fit_dock(
            self.panes, self.panes.docks[2], self.panes.docks[0],
            lambda: self.local_source_tabs.sizeHint().width() + margins.left() + margins.right(),
            'workspaces.sources')
        # One full-width status bar below the source column and the files,
        # shared with the File Browser. Source discovery reports in the same row.
        from commonUtils.ui.file_browser.status import ViewIndexStatus
        from commonUtils.ui.appearance.status_line import compact_operation_footer
        self.index_status = ViewIndexStatus(self.panes, empty_message='No folder open.')
        self.index_status.refresh()
        compact_operation_footer(self.discovery, self.index_status.row)
        self.index_status.row.add_widget(self.discovery, 1)

    def _connect_signals(self):
        self.source_tabs.currentChanged.connect(self._source_changed)
        self.credential_combo.currentIndexChanged.connect(self._credential_changed)
        self.local_source_tabs.currentChanged.connect(self._local_source_changed)
        self.server_source_tabs.currentChanged.connect(self._local_source_changed)
        self.folder_tree.currentItemChanged.connect(self._selection_changed)
        self.folder_tree.setContextMenuPolicy(pyside.Qt.ContextMenuPolicy.CustomContextMenu)
        self.folder_tree.customContextMenuRequested.connect(self._folder_context_menu)
        self.visibility.changed.connect(self._visibility_changed)

    def _folder_context_menu(self, position):
        item = self.folder_tree.itemAt(position)
        entry = item.data(0, pyside.Qt.ItemDataRole.UserRole) if item is not None else None
        source = self._get_selected_source()
        record = self._server_record(entry)
        if record is not None and source is not None and source[0] == 'remote':
            menu = pyside.QMenu(self)
            self._server_actions(menu, record)
            menu.exec(self.folder_tree.viewport().mapToGlobal(position))
            return
        if entry is None or entry.local is None or source is None or source[0] != 'local':
            return
        menu = pyside.QMenu(self)
        action = menu.addAction(desktop_actions.reveal_label())
        action.triggered.connect(lambda: self._reveal_folder(entry.local.path))
        menu.exec(self.folder_tree.viewport().mapToGlobal(position))

    def _reveal_folder(self, path):
        try:
            desktop_actions.reveal(path)
        except (OSError, RuntimeError, SubprocessError) as error:
            pyside.QMessageBox.warning(self, 'Reveal folder', str(error))

    def refresh(self):
        """Refresh source groups while preserving the selected credential and folder."""

        if self._closing:
            return
        self._refresh_generation += 1
        if self.discovery.busy:
            self._refresh_pending = True
            self.discovery.request_cancel()
            return
        self._start_discovery()

    def _start_discovery(self):
        # Resolve declarations on the GUI thread; only provider I/O runs in the worker.
        remotes = tuple(registry.get_remote_folder_sources())
        self.add_server_button.setEnabled(any(source.feature_name == 'rclone' for source in remotes))
        locals_ = tuple(registry.get_local_folder_sources())
        self._folder_features = sorted(registry.get_folder_features(),
            key=lambda registered: (registered.contribution.order, registered.contribution.name.casefold()))
        self.discovery.start(self.controller.discovery_work(remotes, locals_, discover_folder_sources),
                             message='Loading folder sources…')

    def _discovered(self, result, error):
        if self._closing:
            self.window().close()
            return
        if self._refresh_pending:
            self._refresh_pending = False
            self._start_discovery()
            return
        if error or result is None or result[0] != self._refresh_generation:
            return
        try:
            self._apply_sources(result[1])
        except Exception as error:
            self.discovery.message.setText(f'Folder display failed: {error}')
            return
        self.discovery.hide()

    def _apply_sources(self, sources):
        selected_source_key = self._source_key(self.source_tabs.currentIndex())
        selected_credential = self.credential_combo.currentData()
        self._sources = sources
        from desktop.browser.location_context import location_catalog
        location_catalog().publish(sources)
        self._remote_sources = workspace_remote_sources(sources)
        self._local_folders = sources.local_folders
        with pyside.QSignalBlocker(self.source_tabs):
            self._rebuild_source_tabs(selected_source_key)
        self.source_tabs.setVisible(self.source_tabs.count() > 0)
        self.source_tabs.updateGeometry()
        if self._source_key(self.source_tabs.currentIndex()) != selected_source_key:
            selected_credential = None
        self._refresh_credentials(selected_credential)
        self.tree_presentation.refresh()

    def _rebuild_source_tabs(self, selected_source_key):
        """Keep the same three source categories as mobile, including empty ones."""
        while self.source_tabs.count():
            self.source_tabs.removeTab(0)
        for name in SOURCE_NAMES:
            index = self.source_tabs.addTab('Server' if name == 'Home Server' else name)
            sources = [source for source in self._remote_sources
                       if source_category(source) == name]
            self.source_tabs.setTabData(index, ('local', None) if name == 'Local' else ('remote', None, sources))
        self.source_tabs.setCurrentIndex(self._find_source_index(selected_source_key))

    def _source_key(self, index):
        data = self.source_tabs.tabData(index)
        if data is None:
            return ('local', None, LOCAL_SOURCE_NAME)
        return (data[0], data[1], SOURCE_NAMES[index])

    def _find_source_index(self, source_key) -> int:
        for index in range(self.source_tabs.count()):
            if self._source_key(index) == source_key:
                return index
        return 0

    def _source_changed(self, _index):
        self._selected_entry_key = None
        self._refresh_credentials()
        self.tree_presentation.refresh()
        # A source can change while the hub remains open (for example when
        # credentials are loaded in another window). Show the cached list now,
        # then reconcile it without blocking the tab switch.
        self.refresh()

    def _local_source_changed(self, _index):
        self._selected_entry_key = None
        self._refresh_credentials()
        self.tree_presentation.refresh()

    def _credential_changed(self, _index):
        self._selected_entry_key = None
        self.tree_presentation.refresh()

    def _visibility_changed(self):
        if self._closing or self._sources is None:
            return
        self._refresh_credentials(self.credential_combo.currentData())
        self.tree_presentation.refresh()

    def _get_selected_source(self):
        return self.source_tabs.tabData(self.source_tabs.currentIndex())

    def _refresh_credentials(self, selected_credential=None):
        """Filter local rclone copies and Cloud by their credential group."""
        selected_source = self._get_selected_source()
        is_remote = selected_source is not None and selected_source[0] == 'remote'
        category = self._source_key(self.source_tabs.currentIndex())[2]
        local_rclone = not is_remote and self.local_source_tabs.tabData(self.local_source_tabs.currentIndex()) == 'Rclone'
        cloud = is_remote and category == 'Cloud'
        server = is_remote and category == 'Home Server'
        sources = (selected_source[2] if cloud else
                   [source for source in self._sources.remote_sources if source.feature_name == 'rclone'])
        with pyside.QSignalBlocker(self.credential_combo):
            self.credential_combo.clear()
            self.credential_combo.addItem('All', None)
            if cloud or local_rclone:
                for source in sources:
                    name = source.source.name
                    if self.visibility.visible(credential=name):
                        self.credential_combo.addItem(name, source.source.context)
            if selected_credential is not None:
                for index in range(self.credential_combo.count()):
                    current = self.credential_combo.itemData(index)
                    association = getattr(selected_credential, 'item', None)
                    same_account = False
                    if association is not None and isinstance(current, Path):
                        from features.rclone.credentials import application_session as session
                        same_account = current == association.context and session.package_path(current) == association.package
                    if current == selected_credential or same_account:
                        self.credential_combo.setCurrentIndex(index)
                        break
        self.local_source_tabs.setVisible(not is_remote)
        self.cloud_source_tabs.setVisible(cloud)
        self.credential_label.setText('Credential')
        self.credential_label.setVisible(cloud or local_rclone)
        self.credential_combo.setVisible(cloud or local_rclone)
        self.rclone_credentials_button.setVisible(cloud or local_rclone)
        tablet = server and self.server_source_tabs.tabText(self.server_source_tabs.currentIndex()) == 'reMarkable'
        self.server_source_tabs.setVisible(server and self.server_source_tabs.count() > 1)
        self.refresh_button.setVisible(cloud or local_rclone or (server and not tablet))
        self.add_server_button.setVisible(server and not tablet)
        self.server_actions_button.setVisible(server and not tablet)
        self.server_actions_button.setEnabled(False)
        self.folder_list_panel.setVisible(not tablet)
        self._show_tablet(tablet)

    def _show_tablet(self, visible):
        """Server › reMarkable: connect to and browse the tablet in the files area."""
        if visible and self.tablet_panel is None:
            from features.notebooks.remarkable.desktop.retrieval import RetrievalDialog
            self.tablet_panel = RetrievalDialog(self.browser_stack).embed()
            self.browser_stack.addWidget(self.tablet_panel)
        if visible:
            self.browser_stack.setCurrentWidget(self.tablet_panel)
        elif self.tablet_panel is not None and self.browser_stack.currentWidget() is self.tablet_panel:
            self.browser_stack.setCurrentWidget(self.browser_notice)

    @staticmethod
    def _entry_key(entry):
        """Keep same-named folders from different credentials independently selectable."""

        context = (str(Path(entry.remote_context)) if entry.remote_source == 'rclone'
                   and entry.remote_context is not None else str(entry.remote_context))
        return (entry.name, entry.remote_source, context,
                str(entry.local.path) if entry.local is not None else None)


    def _selection_changed(self, current, _previous):
        if current is None:
            return

        entry = current.data(0, pyside.Qt.ItemDataRole.UserRole)

        if entry is None:
            return

        self.selected_entry_name = entry.name
        self._selected_entry_key = self._entry_key(entry)
        self.server_actions_button.setEnabled(self._server_record(entry) is not None)
        self._show_entry(entry)
        if self.isVisible():
            self._browse_entry(entry)

    def showEvent(self, event):
        super().showEvent(event)
        item = self.folder_tree.currentItem()
        entry = item.data(0, pyside.Qt.ItemDataRole.UserRole) if item is not None else None
        if entry is not None and not self._closing:
            self._browse_entry(entry)

    def _style_folder_item(self, item, entry):
        from desktop.pages.workspaces.icons import folder_icon
        private = getattr(entry.local, 'private', False)
        state = None
        source = self._get_selected_source()
        online = source is not None and source[0] == 'remote'
        if online and entry.remote_source == 'rclone':
            from features.rclone.credentials import application_session as session
            context = Path(entry.remote_context) if entry.remote_context is not None else None
            association = getattr(entry.remote_context, 'item', None)
            if context is None or (context.suffix == '.session' and
                    (session.credentials(context) is None or (association is not None
                     and session.package_path(context) != association.package))):
                state = 'locked'
            elif context.suffix == '.session' or any(
                    source.source.context == entry.remote_context and entry.remote_name in source.encrypted_remote_names
                    for source in self._remote_sources):
                state = 'unlocked'
        elif private:
            from features.rclone.credentials import application_session as session
            connection = entry.local.connection
            unlocked = (session.credentials(connection.context) is not None
                        and session.package_path(connection.context) == connection.package)
            state = 'unlocked' if unlocked else 'locked'
        palette_key = self.palette().cacheKey()
        if palette_key != self._folder_icon_palette:
            self._folder_icons.clear()
            self._folder_icon_palette = palette_key
        if state not in self._folder_icons:
            self._folder_icons[state] = folder_icon(self, state)
        icon = self._folder_icons[state]
        if item.icon(0).cacheKey() != icon.cacheKey():
            item.setIcon(0, icon)
        storage = 'Remote' if online else getattr(entry.local, 'storage_label', 'Local')
        description = storage.replace('LocalCrypt', 'Encrypted Copy') + (', ' + state if state else '')
        role = pyside.Qt.ItemDataRole.AccessibleDescriptionRole
        if item.data(0, role) != description:
            item.setData(0, role, description)

    def _browse_entry(self, entry, *, force=False):
        source = self._get_selected_source()
        online = source is not None and source[0] == 'remote'
        server = self._server_record(entry)
        key = (online, self._entry_key(entry))
        if server is not None:
            key += (server.connected,)
        if key == self._browser_key and not force:
            return
        self._clear_browser('Opening workspace…')
        try:
            location, association = self._entry_browser_source(entry, online=online)
            view = (self.open_browser_location(location, package=association.package) if association
                    else self.open_browser_location(location))
            if view is not None:
                self._browser_key = key
                item = self._entry_items.get(self._entry_key(entry))
                if item is not None:
                    self._style_folder_item(item, entry)
            else:
                self.browser_notice.setText('Unlock this workspace to browse its files. Reselect the folder to try again.')
        except Exception as error:
            self.browser_notice.setText(f'Cannot browse this workspace: {error}')

    @staticmethod
    def _entry_browser_source(entry, *, online):
        """Resolve the selected copy and retained credential association before mounting."""
        if online:
            if entry.remote_context is None:
                raise ValueError('Load the matching credential package in Settings, then refresh folders.')
            from features.rclone.remote.desktop.browser import RemoteLocation
            location = RemoteLocation(Path(entry.remote_context), entry.remote_name)
        elif getattr(entry.local, 'private', False):
            from desktop.browser.file_browser import _PrivateBrowserLocation
            location = _PrivateBrowserLocation(entry.local.connection, entry.local.path)
        elif entry.local is not None:
            location = entry.local.path
        else:
            raise ValueError('This workspace has no available local copy.')
        association = getattr(entry.remote_context, 'item', None) if online else None
        return location, association

    def open_browser_location(self, location, *, package=None):
        """Feature Browse actions stay in this page's docked browser."""
        self._clear_browser('Opening workspace…')
        view = self._create_browser(location, package=package) if package is not None else self._create_browser(location)
        if view is None:
            return None
        from features.rclone.credentials.desktop.workspace_unlock import WorkspaceUnlockView
        from features.rclone.smb.desktop.connection import ServerReconnectView
        self.panes.set_actions_available(not isinstance(view, (WorkspaceUnlockView, ServerReconnectView)))
        self._browser_view = view
        self.browser_stack.addWidget(view)
        self.browser_stack.setCurrentWidget(view)
        view.idle.connect(self._browser_idle)
        self.index_status.set_view(view)
        return view

    def _create_browser(self, location, *, package=None):
        from desktop.browser.file_browser import _browser_view
        from features.rclone.smb.desktop_servers import record_for
        from features.rclone.smb.desktop.connection import ServerReconnectView
        from features.rclone.credentials.desktop.workspace_unlock import unlock_target, WorkspaceUnlockView
        config = getattr(location, 'config', None)
        server = record_for(config) if config is not None else None
        if server is not None and not server.connected:
            return ServerReconnectView(self, server, lambda: self._connect_server(server))
        target = unlock_target(location, package=package)
        if target is not None:
            name = getattr(location, 'remote', None) or getattr(getattr(location, 'item', None), 'remote', None)
            view = WorkspaceUnlockView(*target, parent=self, workspace_name=name or self.selected_entry_name)
            view.unlocked.connect(lambda: self._workspace_unlocked(view, location))
            return view
        view = _browser_view(location)
        if server is not None:
            guard = view._private_view_guard
            guard.revoked.connect(
                lambda: pyside.QTimer.singleShot(0, self, lambda: self._server_view_revoked(view)))
        browser = getattr(view, 'file_browser', None)
        if browser is not None:
            browser.preview_toggle.setChecked(False)
        return view

    def _workspace_unlocked(self, view, location):
        if self._closing or self._browser_view is not view:
            return
        key = self._browser_key
        try:
            self.open_browser_location(location)
        except Exception as error:
            self._clear_browser(f'Cannot browse this workspace: {error}')
        else:
            self._browser_key = key
        self._refresh_lock_icons()
        self.refresh()
        item = self.folder_tree.currentItem()
        entry = item.data(0, pyside.Qt.ItemDataRole.UserRole) if item is not None else None
        if entry is not None:
            self._show_entry(entry)

    def _refresh_lock_icons(self):
        # One credential ZIP can unlock several workspace roots at once.
        for item in self._entry_items.values():
            entry = item.data(0, pyside.Qt.ItemDataRole.UserRole)
            if entry is not None:
                self._style_folder_item(item, entry)

    @staticmethod
    def _entry_unlock_target(entry):
        from features.rclone.credentials.desktop.workspace_unlock import unlock_target
        from features.rclone.remote.desktop.browser import RemoteLocation
        from desktop.browser.file_browser import _PrivateBrowserLocation
        if getattr(entry.local, 'private', False):
            return unlock_target(_PrivateBrowserLocation(entry.local.connection, entry.local.path))
        if entry.remote_source == 'rclone' and entry.remote_context is not None:
            association = getattr(entry.remote_context, 'item', None)
            return unlock_target(RemoteLocation(Path(entry.remote_context), entry.remote_name),
                                 package=association.package if association else None)
        return None

    def _retire_actions_unlock(self):
        view, self._actions_unlock_view = self._actions_unlock_view, None
        if view is not None:
            # Retain the parent until any password worker has discarded its result.
            self._retired_browsers.append(view)
            view.setParent(self.browser_stack)
            view.hide()
            self._browser_idle()

    def _actions_unlocked(self, view, entry):
        if self._closing or self._actions_unlock_view is not view:
            return
        self._refresh_lock_icons()
        self._show_entry(entry)
        if self._selected_entry_key == self._entry_key(entry):
            self.refresh()

    def _clear_browser(self, message):
        self.panes.set_actions_available(True)
        self._browser_key = None
        view, self._browser_view = self._browser_view, None
        self.browser_notice.setText(message)
        tablet = self.tablet_panel is not None and not self.folder_list_panel.isVisibleTo(self)
        self.browser_stack.setCurrentWidget(self.tablet_panel if tablet else self.browser_notice)
        self.index_status.set_view(None)
        if view is not None:
            self._retired_browsers.append(view)
        self._browser_idle()

    def _browser_idle(self):
        for view in list(self._retired_browsers):
            if view.prepare_close():
                self._retired_browsers.remove(view)
                self.browser_stack.removeWidget(view)
                view.deleteLater()
        if self._closing:
            pyside.QTimer.singleShot(0, self.window().close)

    def _add_rclone(self):
        from desktop.settings.window import open_settings
        page = open_settings(self.window(), category='accounts:cloud')
        page.scope_selector.setCurrentIndex(page.scope_selector.findData('personal'))
        connections = page.panels.get('connections')
        panel = connections.show_section('cloud') if connections is not None else None
        if panel is not None:
            panel.page.import_button.setFocus()

    @staticmethod
    def _server_record(entry):
        from features.rclone.smb.desktop_servers import record_for
        if entry is not None and entry.remote_source == 'rclone' and entry.remote_context is not None:
            return record_for(Path(entry.remote_context))
        return None

    def _populate_server_menu(self):
        self.server_menu.clear()
        item = self.folder_tree.currentItem()
        entry = item.data(0, pyside.Qt.ItemDataRole.UserRole) if item is not None else None
        record = self._server_record(entry)
        if record is not None:
            self._server_actions(self.server_menu, record)

    def _server_actions(self, menu, record):
        if record.connected:
            menu.addAction('Disconnect', lambda: self._disconnect_server(record))
        else:
            menu.addAction('Reconnect…', lambda: self._connect_server(record))
        menu.addAction('Forget connection…', lambda: self._disconnect_server(record, forget=True))

    def _connect_server(self, record=None):
        from features.rclone.smb.desktop.connection import ServerConnectionDialog
        dialog = ServerConnectionDialog(self, record)
        if dialog.exec() == pyside.QDialog.DialogCode.Accepted:
            from services.folders.managed_folders import FolderEntry
            entry = FolderEntry(dialog.record.name, remote_name=dialog.record.name,
                                remote_source='rclone', remote_context=dialog.record.context)
            self._selected_entry_key = self._entry_key(entry)
            self._browser_key = None
            self.refresh()
        dialog.deleteLater()

    def _disconnect_server(self, record, *, forget=False):
        from features.rclone.smb import desktop_servers as desktop_smb
        from features.rclone.composition.desktop_service import service
        from ui_toolkit.qt.documents.protection.private_views import prepare_credential_lock
        if forget:
            buttons = pyside.QMessageBox.StandardButton
            answer = pyside.QMessageBox.question(self, 'Forget server connection',
                'Remove this server connection and any saved credentials from this device?',
                buttons.Yes | buttons.Cancel, buttons.Cancel)
            if answer != buttons.Yes:
                return
        if not prepare_credential_lock([record.context]):
            pyside.QMessageBox.information(self, 'Disconnect from server',
                'Finish or cancel the active file operation, then try again.')
            return
        try:
            if forget:
                desktop_smb.forget(record)
            else:
                service.credentials.lock(record.context)
        except (OSError, ValueError) as error:
            pyside.QMessageBox.warning(self, 'Server connection', str(error))
        else:
            self._browser_key = None
            self.refresh()

    def _server_view_revoked(self, view):
        if self._closing or self._browser_view is not view or not view._private_view_guard.locked:
            return
        self._clear_browser('Server credentials were locked. Reconnect to browse.')
        self.refresh()

    def _show_empty_state(self, message=None):
        self.panes.set_actions_available(True)
        self._retire_actions_unlock()
        self.selected_entry_name = None
        self._selected_entry_key = None
        self.server_actions_button.setEnabled(False)
        self.controller.clear_detail()
        self.details.request_cancel()
        self._tools_status = None
        widget = pyside.QWidget()
        layout = pyside.QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)

        selected_source = self._get_selected_source()
        source_type = selected_source[0] if selected_source is not None else 'local'

        if message is None:
            if self._source_key(self.source_tabs.currentIndex())[2] == 'Home Server':
                message = ('Choose Add server to connect to a Mac, PC, or NAS over SMB.'
                           if self.add_server_button.isEnabled() else 'Enable rclone in Settings to add an SMB server.')
            else:
                message = ('No local copies were found for this source. Choose another source to browse its workspaces.'
                       if source_type == 'local' else
                       'No visible remote folders. Add an account, choose another credential, or enable Legacy in Settings if needed.')

        label = pyside.QLabel(message)
        label.setWordWrap(True)

        layout.addWidget(label)
        layout.addStretch()

        self.detail_scroll.setWidget(widget)
        info = pyside.QLabel(message)
        info.setWordWrap(True)
        info.setMargin(8)
        info.setAlignment(pyside.Qt.AlignmentFlag.AlignTop)
        self.info_scroll.setWidget(info)
        self._clear_browser(message)
        if (source_type == 'remote' and not self._entry_items
                and self.source_tabs.tabText(self.source_tabs.currentIndex()) == 'Cloud'):
            has_remotes = any(source.remote_names for source in selected_source[2])
            self.cloud_setup_note.setText(
                'No folders match this view. Choose another credential or enable Show Legacy in Settings.'
                if has_remotes else
                'Import a credential ZIP to add an account.\nRemembered accounts ask for a password.')
            self.panes.set_actions_available(False)
            self.browser_stack.setCurrentWidget(self.cloud_setup)

    def _show_entry(self, entry):
        self._retire_actions_unlock()
        self.details.request_cancel()
        online = self._get_selected_source()[0] == 'remote'
        target, needs_credentials = self.controller.select_detail(
            entry, self._folder_features, scope='remote' if online else 'local',
            unlock_target=self._entry_unlock_target)
        self._tools_status = None
        self._show_info(entry)
        self.panes.set_actions_available(not (target is not None and
            (online or getattr(entry.local, 'private', False))))
        if target is not None or needs_credentials:
            self._show_actions_unlock(entry, target, needs_credentials, online)
            return
        self._show_loading_actions(entry)
        self._start_details()

    def _show_actions_unlock(self, entry, target, needs_credentials, online):
        widget = pyside.QWidget()
        layout = pyside.QVBoxLayout(widget)
        label = pyside.QLabel('Unlock the workspace credentials to load its actions.')
        label.setWordWrap(True)
        layout.addWidget(label)
        if needs_credentials:
            label.setText('Load the matching credential package in Settings to load this workspace’s actions.')
        elif not online and not getattr(entry.local, 'private', False):
            # Plain local files remain browsable; only the remote actions need a password.
            from features.rclone.credentials.desktop.workspace_unlock import WorkspaceUnlockView
            view = WorkspaceUnlockView(*target, parent=widget, purpose='load this workspace’s actions',
                                       workspace_name=entry.name)
            self._actions_unlock_view = view
            view.unlocked.connect(lambda: self._actions_unlocked(view, entry))
            view.idle.connect(self._browser_idle)
            layout.addWidget(view)
        else:
            label.setText('Unlock this workspace in Files to load its actions.')
        layout.addStretch()
        self.detail_scroll.setWidget(widget)

    def _show_loading_actions(self, entry):
        widget = pyside.QWidget()
        layout = pyside.QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        title_label = pyside.QLabel(entry.name)
        title_label.setTextFormat(pyside.Qt.TextFormat.PlainText)
        title_label.setWordWrap(True)
        title_font = title_label.font()
        title_font.setPointSizeF(point_size(setting_size(title_font) + 3))
        title_font.setBold(True)
        title_label.setFont(title_font)

        layout.addWidget(title_label)
        scope = pyside.QLabel('Actions apply to this workspace root. Browsing or selecting files in Files does not change this target.')
        scope.setWordWrap(True)
        layout.addWidget(scope)
        self._tools_status = pyside.QLabel('Checking workspace tools…')
        layout.addWidget(self._tools_status)
        layout.addStretch()
        self.detail_scroll.setWidget(widget)

    def _start_details(self):
        request = self.controller.start_detail()
        if request is not None:
            self.details.start(request.detect, show_progress=False)

    def _details_ready(self, result, error):
        completion = self.controller.complete_detail(result, error, unlock_target=self._entry_unlock_target)
        if self._closing:
            if not self.discovery.busy:
                self.window().close()
            return
        if completion.outcome == 'stale':
            self._start_details()
        elif completion.outcome == 'credentials_changed':
            self._show_entry(completion.entry)
            self._refresh_lock_icons()
        elif completion.outcome == 'failed':
            self._tools_status.setText(f'Workspace tools unavailable: {completion.error}')
        elif completion.outcome == 'ready':
            self._mount_action_sections(completion.entry, completion.actions)

    def _mount_action_sections(self, entry, found):
        """Mount the accepted detail result on the GUI thread."""
        layout = self.detail_scroll.widget().layout()
        self._tools_status.hide()
        try:
            for contribution, actions in found:
                if contribution.create_widget is not None:
                    widget = contribution.create_widget(entry, self)
                elif actions:
                    widget = self._create_action_section(contribution.name, actions, entry.name,
                                                         horizontal=contribution.actions_horizontal)
                else:
                    continue
                if widget is not None:
                    layout.insertWidget(layout.count() - 1, widget)
        except Exception as error:
            self._tools_status.setText(f'Workspace tools unavailable: {error}')
            self._tools_status.show()

    def _show_info(self, entry):
        widget = pyside.QWidget()
        layout = pyside.QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)
        title = pyside.QLabel(entry.name)
        title.setTextFormat(pyside.Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(self._create_general_section(entry))
        layout.addStretch()
        self.info_scroll.setWidget(widget)

    def _create_general_section(self, entry):
        group = pyside.QGroupBox('General')
        layout = pyside.QVBoxLayout(group)
        layout.setSpacing(8)

        status_layout = pyside.QGridLayout()

        status_layout.addWidget(pyside.QLabel('Local:'), 0, 0)
        status_layout.addWidget(
            pyside.QLabel('Available' if entry.has_local else 'Not available'),
            0,
            1
        )

        status_layout.addWidget(pyside.QLabel('Remote:'), 1, 0)
        status_layout.addWidget(
            pyside.QLabel('Configured' if entry.has_remote else 'Not configured'),
            1,
            1
        )

        next_row = 2

        if entry.local is not None:
            status_layout.addWidget(pyside.QLabel('Local path:'), next_row, 0)

            status_layout.addWidget(pyside.selectable_path(entry.local.path), next_row, 1)

            next_row += 1

        if entry.remote_name is not None:
            status_layout.addWidget(pyside.QLabel('Remote name:'), next_row, 0)

            remote_label = pyside.QLabel(entry.remote_name)
            remote_label.setTextFormat(pyside.Qt.TextFormat.PlainText)
            remote_label.setTextInteractionFlags(
                pyside.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            status_layout.addWidget(remote_label, next_row, 1)

        server = self._server_record(entry)
        if server is not None:
            retention = 'Encrypted credentials saved on this device.' if server.encrypted else 'Session-only credentials.'
            status = 'Connected.' if server.connected else 'Disconnected.'
            status_layout.addWidget(pyside.QLabel(f'{status} {retention}'), next_row + 1, 0, 1, 2)
        elif entry.remote_source == 'rclone' and entry.remote_context is not None:
            if Path(entry.remote_context).suffix == '.session':
                note = pyside.QLabel(
                    'Session-only credentials enable Cloud browsing and transfers. '
                    'A session-loaded crypt remote can create an encrypted local copy; '
                    'its encrypted files remain on disk when credentials lock.')
                note.setWordWrap(True)
                status_layout.addWidget(note, next_row + 1, 0, 1, 2)

        status_layout.setColumnStretch(1, 1)
        layout.addLayout(status_layout)

        return group

    def _create_action_section(
        self,
        title: str,
        actions: list[UIAction],
        entry_name: str,
        horizontal: bool = False
    ):
        group = pyside.QGroupBox(title)
        layout = pyside.QHBoxLayout(group) if horizontal else pyside.QVBoxLayout(group)
        layout.setSpacing(8)

        for action in actions:
            button = pyside.QPushButton(action.name)
            button.setEnabled(action.enabled)

            if action.description is not None:
                button.setToolTip(action.description)

            button.clicked.connect(
                lambda _checked=False, action=action, entry_name=entry_name:
                self._execute_action(action, entry_name)
            )

            layout.addWidget(button)

        return group

    def _execute_action(self, action: UIAction, entry_name: str):
        return execute_action(action, self, subject=entry_name, refresh=self.refresh)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == pyside.QEvent.Type.PaletteChange and hasattr(self, '_entry_items'):
            for item in self._entry_items.values():
                self._style_folder_item(item, item.data(0, pyside.Qt.ItemDataRole.UserRole))

    def prepare_close(self):
        self._closing = True
        self._refresh_pending = False
        self.controller.clear_detail()
        for task in (self.discovery, self.details):
            task.request_cancel()
        browsers_ready = True
        for view in [self._browser_view, self._actions_unlock_view, *self._retired_browsers]:
            if view is not None and not view.prepare_close():
                browsers_ready = False
        if self.tablet_panel is not None and self.tablet_panel.stop_embedded():
            browsers_ready = False
        return not (self.discovery.busy or self.details.busy) and browsers_ready

    def closeEvent(self, event):
        if self.prepare_close():
            event.accept()
        else:
            event.ignore()
