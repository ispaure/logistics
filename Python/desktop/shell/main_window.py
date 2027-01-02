"""
Main window for Logistics.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside
from commonUtils.configuration.settings import get_setting
from feature_registry.application import registry
from desktop.pages.debug import DebugPage
from desktop.pages.workspaces.page import WorkspacesPage
from desktop.settings.page import SettingsPage
from desktop.browser.file_browser import FileBrowserPage
from desktop.documents.workspace import DocumentsPage, register_document_host
from desktop.shell.sidebar import DestinationRail
from desktop.shell.landing import LandingPage, LaunchSurface
from desktop.pages.workspace_actions import WorkspaceActionsPage
from commonUtils.ui.tasks.process_host import register_process_host


CORE_TABS = (
    (0, 'File Browser', FileBrowserPage),
    (5, 'Workspaces', WorkspacesPage),
    (90, 'Settings', SettingsPage),
    (100, 'Debug', DebugPage),
)


class _CloseGuard(pyside.QObject):
    def __init__(self, owner):
        super().__init__(owner.dlg)
        self.owner = owner
        self.quit_requested = False
        self.app = pyside.QApplication.instance()
        # Qt can otherwise visit detached native windows first during Quit.
        self.app.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is self.app and event.type() == pyside.QEvent.Type.Quit and self.owner.dlg.isVisible():
            from commonUtils.ui.document_host import current_document_host
            if current_document_host() is self.owner.documents:
                self.quit_requested = True
                self.owner.dlg.close()
                event.ignore()
                return True
        if watched is self.owner.dlg and event.type() == pyside.QEvent.Type.Close:
            if not self.owner.can_close():
                if not self.owner._closing:
                    self.quit_requested = False
                    self.owner.pending_update = None
                event.ignore()
                return True
            if self.quit_requested or self.owner.pending_update is not None:
                self.quit_requested = False
                pyside.QTimer.singleShot(0, self.app, self.app.quit)
        return False


class _ToastStatusGuard(pyside.QObject):
    """Reserve footer space only while the transient notice is shown."""
    def __init__(self, toast, status_bar):
        super().__init__(toast)
        self.status_bar = status_bar
        toast.installEventFilter(self)
        toast.hide()
        status_bar.hide()

    def eventFilter(self, watched, event):
        if event.type() == pyside.QEvent.Type.ShowToParent:
            self.status_bar.show()
        elif event.type() == pyside.QEvent.Type.HideToParent:
            self.status_bar.hide()
        return super().eventFilter(watched, event)


class MainWindow(pyside.Window):
    def __init__(self):
        super().__init__('Logistics', main_window=True)
        from features.rclone.localcrypt.storage_locations import install_local_storage_policy
        install_local_storage_policy()
        from ui_toolkit.qt.documents.opening.editors import install_editor_dialogs
        install_editor_dialogs()

        self.updates = None
        self.pending_update = None
        self.width = 1250
        self.height = 800
        self.dlg.resize(self.width, self.height)
        self.dlg.setMinimumSize(850, 550)
        self.dlg.open_browser_location = self._open_browser_location

        self.tabs = pyside.QTabWidget()
        self.tabs.tabBar().hide()
        self.documents = DocumentsPage(self._show_documents, self.dlg)
        self.documents.hide()  # Added to the tab host only when first opened.
        self.actions = WorkspaceActionsPage(self._show_actions, self.dlg)
        self.actions.hide()
        self.sidebar = DestinationRail(self.documents, self.dlg)
        self.sidebar.actions = self.actions
        self.sidebar.selected.connect(self._destination_changed)
        self.sidebar.home_requested.connect(self._show_landing)
        self.documents.changed.connect(self._documents_changed)
        self.documents.idle.connect(self._retry_close)
        self.actions.changed.connect(self._actions_changed)
        self.actions.idle.connect(self._retry_close)
        self._docking_preview = False
        self._closing = False
        self.bulk_rename = None
        self._launch_mode = 'landing'
        self._standalone_page = None

        self._build_layout()
        self._core_pages = []
        self._feature_pages = {}
        try:
            self._populate_tabs()
            for _, _, page in self._core_pages:
                if isinstance(page, SettingsPage):
                    page.reveal = self._show_settings
            self._unsubscribe = registry.subscribe(self._features_changed)
            self.dlg.destroyed.connect(self._unsubscribe)
            self.tabs.currentChanged.connect(self._tab_changed)
            self._close_guard = _CloseGuard(self)
            self._last_destination = self.tabs.currentWidget()
            self._bind_docking_preview(self.documents)
            for _, _, page in self._core_pages:
                self._bind_docking_preview(page)
            register_document_host(self.documents)
            register_process_host(self.actions)
            register_document_host(self.actions, destination='workspace-actions')
            try:
                from features.system_tools.subfeatures.bulk_rename.desktop.window import register_bulk_rename_host
            except ModuleNotFoundError:
                pass  # Bulk Rename is an optional sub-feature of System Tools.
            else:
                register_bulk_rename_host(self._show_bulk_rename)
            from ..notifications.routing import notification_service, Toast
            self.toast = Toast(notification_service(), self.dlg, queue=True,
                accepts=lambda notice: notice.source != 'transfer' or not notice.native)
            self.dlg.statusBar().addWidget(self.toast, 1)
            self._toast_status_guard = _ToastStatusGuard(self.toast, self.dlg.statusBar())
            self._refresh_sidebar()
            self._update_window_title()
            self.dlg.workspace_menu_document = self._menu_document
            from .header_menus import HeaderMenus
            self.header_menus = HeaderMenus(self)
            self.dlg.workspace_publish_menus = True
            self.dlg.workspace_menu_actions = [self.header_menus.menu.menuAction()]
            self.documents.workspace.active_changed.connect(self._sync_menus)
            self._sync_menus()

            from .snow import SnowOverlay
            self.snow = SnowOverlay(self.landing)
        except BaseException:
            self._cleanup_failed_startup()
            raise

    def _build_layout(self):
        central_widget = self.launch_surface = LaunchSurface()
        outer = pyside.QVBoxLayout(central_widget)
        outer.setContentsMargins(0, 0, 0, 0)
        self.launch_stack = pyside.QStackedWidget(central_widget)
        outer.addWidget(self.launch_stack)
        self.landing = LandingPage()
        self.landing.launch_requested.connect(self._launch)
        self.landing.chooser_requested.connect(self._show_document_chooser)
        self.landing.workspace_settings_requested.connect(lambda: self._show_settings(category='workspaces'))
        self.landing.document_requested.connect(self._launch_document)
        self.launch_stack.addWidget(self.landing)
        self.hub = pyside.QWidget()
        layout = pyside.QHBoxLayout(self.hub)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.tabs, 1)
        self.launch_stack.addWidget(self.hub)
        self.launch_stack.currentChanged.connect(self._update_offer_visibility)
        self.sidebar.hide()

        self.settings_button = central_widget.settings_button
        menu = pyside.QMenu(self.settings_button)
        self.show_settings_action = menu.addAction('Settings', self._show_settings)
        menu.addSeparator()
        self.return_to_tool_action = menu.addAction('Return to tool', self._return_to_tool)
        self.open_documents_action = menu.addAction('Open Documents', self._show_documents)
        self.choose_launch_mode_action = menu.addAction('Landing Page', self._show_landing)
        self.open_hub_action = menu.addAction('Open full hub with sidebar', lambda: self._launch('hub'))
        self.settings_button.setMenu(menu)
        menu.aboutToShow.connect(self._update_navigation_menu)
        rail_settings = self.sidebar.buttons['settings']
        rail_settings.clicked.disconnect()
        rail_settings.setCheckable(False)
        rail_settings.setMenu(menu)
        rail_settings.setPopupMode(pyside.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.return_to_tool_action.setEnabled(False)
        central_widget.position_settings()

        self.dlg.setCentralWidget(central_widget)

    def start_updates(self):
        from .updater import UpdateController
        self.updates = UpdateController(self)
        self.updates.idle.connect(self._retry_close)

    def _update_offer_visibility(self, *args):
        self.launch_surface.version_label.setVisible(self.launch_stack.currentWidget() is self.landing)
        button = self.launch_surface.update_button
        button.setVisible(self.updates is not None and self.updates.available is not None
                          and self.launch_stack.currentWidget() is self.landing)
        self.launch_surface.position_settings()

    def _update_navigation_menu(self):
        showing_hub = self.launch_stack.currentWidget() is self.hub
        current = self.tabs.currentWidget() if showing_hub else None
        settings = next((page for _, _, page in self._core_pages if isinstance(page, SettingsPage)), None)
        self.show_settings_action.setVisible(current is not settings or settings is None)
        self.open_documents_action.setVisible(current is not self.documents)
        self.choose_launch_mode_action.setVisible(self.launch_stack.currentWidget() is not self.landing)
        self.open_hub_action.setVisible(self._launch_mode != 'hub')
        self.return_to_tool_action.setVisible(self._standalone_page is not None and current is not self._standalone_page)

    def _show_document_chooser(self):
        self._show_documents()
        return self.documents.new_document_chooser(self.documents.workspace)

    @staticmethod
    def _launch_key(feature, page_id):
        from .launch_catalog import launch_key
        return launch_key(feature, page_id)

    def _launch_catalog(self, *, refresh=False):
        if not refresh and hasattr(self, 'launch_catalog'):
            return self.launch_catalog
        from .launch_catalog import LaunchCatalog
        catalog = LaunchCatalog(core_types={'browser': FileBrowserPage, 'folders': WorkspacesPage,
                                            'settings': SettingsPage, 'debug': DebugPage})
        self.launch_catalog = catalog.snapshot(self._core_pages, self._feature_pages,
                                is_present=lambda page: self.tabs.indexOf(page) >= 0,
                                actions=self.actions, bulk_rename=self.bulk_rename)
        return self.launch_catalog

    def _launch_targets(self):
        return self._launch_catalog().targets

    def _tool_launchers(self):
        return [entry.card for entry in self._launch_catalog().destinations]

    def _launch(self, mode):
        from ui_toolkit.qt.skin_refresh import transition
        transition(self)
        if mode == 'bulk_rename' and self.bulk_rename is None and registry.is_feature_enabled('system_tools.bulk_rename'):
            self._show_bulk_rename()
        targets = self._launch_targets()
        page = targets.get(mode)
        if mode != 'hub' and (page is None or self.tabs.indexOf(page) < 0):
            return
        use_sidebar = mode == 'hub' or get_setting('Menus', 'launch_with_sidebar_bool', True)
        self._launch_mode = 'hub' if use_sidebar else mode
        self._standalone_page = None if use_sidebar else page
        self.sidebar.setVisible(use_sidebar)
        self.settings_button.setVisible(not use_sidebar)
        self.return_to_tool_action.setText('Return to tool')
        self.return_to_tool_action.setEnabled(self._standalone_page is not None)
        if page is None:
            page = targets.get('browser')
        if isinstance(page, FileBrowserPage):
            page.ensure_initial_view()
        if page is not None:
            self.tabs.setCurrentWidget(page)
        self.launch_stack.setCurrentWidget(self.hub)
        self.launch_surface.position_settings()
        self._update_window_title()
        self._sync_menus()

    def _show_landing(self):
        from ui_toolkit.qt.skin_refresh import transition
        transition(self)
        self._launch_mode = 'landing'
        self._standalone_page = None
        self.return_to_tool_action.setEnabled(False)
        self.sidebar.hide()
        self.launch_stack.setCurrentWidget(self.landing)
        self.settings_button.show()
        self.launch_surface.position_settings()
        self._update_window_title()
        self._sync_menus()

    def _show_settings(self, *, category=None):
        settings = next((page for _, _, page in self._core_pages
                         if isinstance(page, SettingsPage)), None)
        if settings is not None:
            from ui_toolkit.qt.skin_refresh import transition
            transition(self)
            if category is not None:
                settings.show_category(category)
            self.tabs.setCurrentWidget(settings)
            self._reveal_hub()

    def _launch_document(self, key, new=False):
        from .launch_catalog import launch_document
        # Successful openers reveal the existing document host. Cancellation
        # preserves the current chooser and standalone/hub presentation.
        return launch_document(self._launch_catalog().documents, key, self.documents, new=new)

    def _return_to_tool(self):
        page = self._standalone_page
        if page is not None and self.tabs.indexOf(page) >= 0:
            self.tabs.setCurrentWidget(page)

    def _reveal_hub(self):
        """Hosted documents and jobs may reveal content from the launch screen."""
        if self.launch_stack.currentWidget() is self.landing:
            use_sidebar = get_setting('Menus', 'launch_with_sidebar_bool', True)
            self.sidebar.setVisible(use_sidebar)
            self.settings_button.setVisible(not use_sidebar)
            if use_sidebar:
                self._launch_mode = 'hub'
        self.launch_stack.setCurrentWidget(self.hub)
        self.launch_surface.position_settings()
        self._update_window_title()
        self._sync_menus()

    def _populate_tabs(self):
        """Build core and feature-contributed tabs in one ordered list."""
        # Validate the full startup roster before any factory runs.
        contributions = list(self._discover_feature_pages())
        # Keep each constructed page owned even if a later page fails at startup.
        for order, name, page_type in CORE_TABS:
            options = {'defer_initial': True} if page_type is FileBrowserPage else {}
            page = page_type(parent=self.dlg, **options)
            self._core_pages.append((order, name, page))
            if page_type is FileBrowserPage:
                def prepare_browser(browser=page):
                    if not self._closing and self.landing.isVisible() and self.dlg.isActiveWindow():
                        browser.prepare_controls()
                pyside.QTimer.singleShot(1200, page, prepare_browser)
            if isinstance(page, WorkspacesPage):
                page.browse_requested.connect(self._browse_folder)
        entries = [*self._core_pages, *self._feature_tab_entries(contributions)]
        for name, page in self._ordered_tabs(entries):
            self.tabs.addTab(page, name)

    @staticmethod
    def _discover_feature_pages():
        seen_page_ids = set()
        for registered in registry.get_pages():
            contribution = registered.contribution
            page_id = contribution.page_id
            if page_id in seen_page_ids:
                raise ValueError(f'Duplicate contributed page ID: {page_id}')
            seen_page_ids.add(page_id)
            yield (registered.feature_name, page_id), contribution

    def _feature_tab_entries(self, contributions):
        for key, contribution in contributions:
            page = self._feature_pages.get(key)
            if page is None:
                page = self._create_feature_page(contribution)
                # Startup cleanup must be able to find the page if property setup fails.
                self._feature_pages[key] = page
                page.setProperty('navigation_icon', contribution.navigation_icon)
            yield contribution.order, contribution.name, page

    @staticmethod
    def _ordered_tabs(entries):
        return [(name, page) for _, name, page in
                sorted(entries, key=lambda entry: (entry[0], entry[1].casefold()))]

    def _cleanup_failed_startup(self):
        """Retire a failed construction/launch, draining workers before destruction."""
        self._aborting = self._closing = True
        self.dlg.setEnabled(False)
        unsubscribe = getattr(self, '_unsubscribe', None)
        if unsubscribe is not None:
            unsubscribe()
        # A failed constructor has no interactive save/close decision to make.
        guard = getattr(self, '_close_guard', None)
        if guard is not None:
            guard.app.removeEventFilter(guard)
        pages = [page for _, _, page in self._core_pages] + list(self._feature_pages.values())
        if self.updates is not None:
            pages.append(self.updates)
        self._stop_page_workers(pages)
        self.dlg.close()
        self.dlg.deleteLater()

    @staticmethod
    def _stop_page_workers(pages):
        """Keep failed pages alive until their cooperative cancellation finishes."""
        loop = pyside.QEventLoop()
        timer = pyside.QTimer()
        timer.setInterval(20)

        def stopped():
            ready = True
            for page in pages:
                if not getattr(page, 'prepare_close', lambda: True)():
                    ready = False
            return ready

        def check():
            if stopped():
                loop.quit()

        if not stopped():
            timer.timeout.connect(check)
            timer.start()
            loop.exec()
            timer.stop()

    def _bind_docking_preview(self, page):
        from commonUtils.ui.workspaces.workspace import Workspace
        for workspace in page.findChildren(Workspace):
            workspace.drop_reveal = lambda target=page: self._preview_docking(target)

    def _preview_docking(self, page):
        previous = self.tabs.currentWidget()
        previous_destination = self._last_destination
        focus = pyside.QApplication.focusWidget()
        self._docking_preview = True
        try:
            if self.tabs.indexOf(page) < 0:
                self.tabs.addTab(page, 'Open documents')
            self.tabs.setCurrentWidget(page)
        finally:
            self._docking_preview = False
        def restore():
            from shiboken6 import isValid
            if not isValid(self.tabs) or previous is None or not isValid(previous):
                return
            self._docking_preview = True
            try:
                self.tabs.setCurrentWidget(previous)
                self._last_destination = previous_destination
                if focus is not None and isValid(focus):
                    focus.setFocus()
            finally:
                self._docking_preview = False
        return restore

    def _create_feature_page(self, contribution):
        page = contribution.create_page(self.dlg)
        try:
            if getattr(page, 'retain_when_disabled', False):
                page.activate = lambda: self._destination_changed(page)
                page.changed.connect(lambda: pyside.QTimer.singleShot(0, self.dlg, self._library_sessions_changed))
                page.workspace.active_changed.connect(self._sync_menus)
            if contribution.page_id in ('git.workspace', 'lm.chat'):
                page.working_file_opener = self._open_git_file_in_ide
            settings_requested = getattr(page, 'feature_settings_requested', None)
            if settings_requested is not None:
                settings_requested.connect(self._show_feature_settings)
            self._bind_docking_preview(page)
            idle = getattr(page, 'idle', None)
            if idle is not None and callable(getattr(idle, 'connect', None)):
                idle.connect(self._retry_close)
        except BaseException:
            # The caller cannot retain this page until wiring has succeeded.
            self._stop_page_workers([page])
            page.deleteLater()
            raise
        return page

    def _open_git_file_in_ide(self, path):
        page = self._feature_pages.get(('ide', 'ide.workspace'))
        if page is None or self.tabs.indexOf(page) < 0:
            return False
        if not page.open_registered_file(path):
            return False
        if self._launch_mode == 'hub':
            self.tabs.setCurrentWidget(page)
            self._reveal_hub()
        else:
            self._launch('ide')
        return True

    def _show_feature_settings(self, feature):
        settings = next(page for _, _, page in self._core_pages if isinstance(page, SettingsPage))
        settings.show_feature(feature)
        self.tabs.setCurrentWidget(settings)
        self._reveal_hub()

    def _features_changed(self):
        pyside.QTimer.singleShot(0, self._sync_feature_pages)

    def _sync_feature_pages(self, *, skip_unchanged=False):
        from shiboken6 import isValid
        if not isValid(self.dlg):
            return
        current = self.tabs.currentWidget()
        entries = list(self._core_pages)
        # Once opened, Documents remains a destination even with zero tabs.
        # Feature refresh must not remove it based on attached document count.
        if self.tabs.indexOf(self.documents) >= 0:
            entries.append((80, 'Open documents', self.documents))
        if self.actions.count:
            entries.append((85, 'Workspace actions', self.actions))
        if self.bulk_rename is not None and registry.is_feature_enabled('system_tools.bulk_rename'):
            entries.append((86, 'Bulk Rename', self.bulk_rename))
        entries.extend(self._feature_tab_entries(self._discover_feature_pages()))
        active_pages = {page for _, _, page in entries}
        for page in self._feature_pages.values():
            if page not in active_pages and getattr(page, 'retain_when_disabled', False) and page.count:
                entries.append((17, 'Notes Library', page))
        ordered_tabs = self._ordered_tabs(entries)
        if skip_unchanged and ordered_tabs == [
                (self.tabs.tabText(index), self.tabs.widget(index)) for index in range(self.tabs.count())]:
            return
        with pyside.QSignalBlocker(self.tabs):
            while self.tabs.count():
                page = self.tabs.widget(0)
                self.tabs.removeTab(0)
                page.hide()
            for name, page in ordered_tabs:
                self.tabs.addTab(page, name)
            index = self.tabs.indexOf(current)
            if index >= 0:
                self.tabs.setCurrentIndex(index)
        self._tab_changed(self.tabs.currentIndex())
        self._refresh_sidebar()

    def _library_sessions_changed(self):
        self._sync_menus()
        # Title updates can come from the active Workspaces scan. Reconcile
        # retained destinations only if the tab list actually needs to change.
        self._sync_feature_pages(skip_unchanged=True)

    def _refresh_sidebar(self):
        catalog = self._launch_catalog(refresh=True)
        self.sidebar.refresh(self.tabs, self._core_pages, catalog=catalog)
        self.landing.set_document_launchers(catalog.documents)
        self.landing.set_tool_launchers([entry.card for entry in catalog.destinations])
        if self._standalone_page is not None and self.tabs.indexOf(self._standalone_page) < 0:
            self._show_landing()

    def _destination_changed(self, page):
        if page is not None and self.tabs.indexOf(page) >= 0:
            self.tabs.setCurrentWidget(page)
            self._reveal_hub()

    def _browse_folder(self, path):
        page = next((page for _, _, page in self._core_pages if isinstance(page, FileBrowserPage)), None)
        if page is None:
            return
        view = page.ensure_initial_view()
        root = view.file_browser.navigation.library if view is not None and view.file_browser is not None else None
        if root is not None and (path == root or root in path.parents):
            view.file_browser.navigate(path)
        else:
            page.workspace.add_view(path)
        self.tabs.setCurrentWidget(page)

    def _open_browser_location(self, location):
        """Host a typed browser location supplied by a feature-owned workflow."""
        page = next((page for _, _, page in self._core_pages if isinstance(page, FileBrowserPage)), None)
        if page is None:
            return None
        view = page.workspace.add_view(location)
        if view is not None:
            self.tabs.setCurrentWidget(page)
            self._reveal_hub()
        return view

    def _show_documents(self):
        if self._launch_mode == 'landing':
            self._launch_mode = 'documents'
            self._standalone_page = self.documents
            self.return_to_tool_action.setText('Return to documents')
            self.return_to_tool_action.setEnabled(True)
        if self.tabs.currentWidget() is not self.documents:
            self._last_destination = self.tabs.currentWidget()
        if self.tabs.indexOf(self.documents) < 0:
            self.tabs.addTab(self.documents, 'Open documents')
        self.tabs.setCurrentWidget(self.documents)
        self._reveal_hub()
        self.dlg.show(); self.dlg.raise_(); self.dlg.activateWindow()

    def _show_bulk_rename(self, directory=None, *, paths=()):
        from features.system_tools.subfeatures.bulk_rename.desktop.widget import BulkRenameWidget
        if self.bulk_rename is None:
            self.bulk_rename = BulkRenameWidget(directory, self.dlg, paths=paths)
            self.bulk_rename.idle.connect(self._retry_close)
            self.tabs.addTab(self.bulk_rename, 'Bulk Rename')
        elif directory is not None or paths:
            self.bulk_rename.set_inputs(directory, paths=paths)
        self.tabs.setCurrentWidget(self.bulk_rename)
        self._reveal_hub()
        self.dlg.show(); self.dlg.raise_(); self.dlg.activateWindow()
        self._refresh_sidebar()
        return self.bulk_rename

    def _show_actions(self):
        if self.tabs.indexOf(self.actions) < 0:
            self.tabs.addTab(self.actions, 'Workspace actions')
        self.tabs.setCurrentWidget(self.actions)
        self._reveal_hub()
        self.dlg.show(); self.dlg.raise_(); self.dlg.activateWindow()
        self.actions.acknowledge_current()

    def _actions_changed(self):
        from shiboken6 import isValid
        if not isValid(self.tabs):
            return
        if not self.actions.count and self.tabs.indexOf(self.actions) >= 0:
            self.tabs.removeTab(self.tabs.indexOf(self.actions))
        self._refresh_sidebar()

    def _documents_changed(self):
        from shiboken6 import isValid
        if not isValid(self.tabs):
            return
        self.sidebar.refresh_documents()

    def _retry_close(self):
        from shiboken6 import isValid
        if self._closing and not getattr(self, '_aborting', False) and isValid(self.dlg):
            pyside.QTimer.singleShot(0, self.dlg, self._finish_close)

    def _finish_close(self):
        from shiboken6 import isValid
        if self._closing and not getattr(self, '_aborting', False) and isValid(self.dlg):
            self.dlg.close()

    def _update_window_title(self):
        index = self.tabs.currentIndex()
        name = self.tabs.tabText(index) if index >= 0 else ''
        if self.launch_stack.currentWidget() is self.landing:
            name = ''
        self.dlg.setWindowTitle(f'Logistics: {name}' if name else 'Logistics')

    def _tab_changed(self, _index):
        """Refresh the active page when that page exposes a refresh method."""

        current_widget = self.tabs.currentWidget()
        self._update_window_title()
        self.sidebar.set_current(current_widget)
        self._sync_menus()
        if self._docking_preview:
            return
        if current_widget is self.actions:
            pyside.QTimer.singleShot(0, self.actions, self.actions.acknowledge_current)
        if current_widget is not self.documents:
            self._last_destination = current_widget

        if current_widget is None:
            return

        refresh = getattr(current_widget, 'refresh', None)

        if callable(refresh):
            refresh()

    def _menu_document(self):
        if self.launch_stack.currentWidget() is self.landing:
            return None
        page = self.tabs.currentWidget()
        workspace = getattr(page, 'workspace', None)
        view = workspace.active_view if workspace is not None else page
        document = view if isinstance(view, pyside.QMainWindow) else getattr(view, 'document', None)
        if document is None and hasattr(self, 'header_menus'):
            document = self.header_menus.context_document(page)
        return document

    def _sync_menus(self, *args):
        from commonUtils.ui.workspaces.workspace_menus import sync_native_menus
        sync_native_menus(self.dlg, self._menu_document())

    def _cancel_close(self, pages):
        self._closing = self.documents.closing = self.actions.closing = False
        for page in (self.documents, self.actions, *pages):
            workspace = getattr(page, 'workspace', None)
            if hasattr(workspace, 'cancel_close'):
                workspace.cancel_close()
            if getattr(page, 'retain_when_disabled', False):
                page.closing = False
        return False

    def can_close(self):
        if getattr(self, '_checking_close', False):
            return False
        self._checking_close = True
        try:
            return self._prepare_shutdown()
        finally:
            self._checking_close = False

    def _prepare_shutdown(self):
        pages = [page for _, _, page in self._core_pages] + list(self._feature_pages.values())
        # Resolve unsaved settings before asking browser workers/controllers to stop.
        if not all(getattr(page, 'can_close', lambda: True)() for page in pages):
            return self._cancel_close(pages)
        self._closing = True
        self.documents.closing = True
        self.actions.closing = True
        from commonUtils.ui.document_host import CloseOutcome
        from commonUtils.ui.workspaces.workspace import Workspace
        workspaces = list(dict.fromkeys(page.workspace for page in (self.documents, self.actions, *pages)
                                        if isinstance(getattr(page, 'workspace', None), Workspace)))
        native_decisions = [dock for workspace in workspaces for dock in workspace.native_close_decisions()]
        if len(native_decisions) > 1:
            native_decisions[0].workspace.explain_native_close()
            return self._cancel_close(pages)
        for workspace in workspaces:
            decision = workspace.preflight_close(retry_window=self.dlg)
            if decision is CloseOutcome.VETOED:
                return self._cancel_close(pages)
            if decision is CloseOutcome.PENDING:
                return False
        for dock in native_decisions:
            decision = dock.commit_close(remove=False)
            if decision is CloseOutcome.VETOED:
                return self._cancel_close(pages)
            if decision is CloseOutcome.PENDING:
                return False
        if not all(workspace.finish_close_decisions() for workspace in workspaces):
            return self._cancel_close(pages)
        from commonUtils.ui.tasks.process_progress import prepare_close_all
        from commonUtils.ui.resources.picker import resource_tasks_pending
        ready = not resource_tasks_pending(self.dlg)
        ready = prepare_close_all(self.dlg.close) and ready
        ready = self.documents.prepare_close() and ready
        ready = self.actions.prepare_close() and ready
        if self.bulk_rename is not None:
            ready = self.bulk_rename.prepare_close() and ready
        if self.documents.close_veto or self.actions.close_veto:
            return self._cancel_close(pages)
        for page in pages:
            if getattr(page, 'retain_when_disabled', False):
                page.closing = True
            if not getattr(page, 'prepare_close', lambda: True)():
                ready = False
            if getattr(page, 'close_veto', False):
                return self._cancel_close(pages)
        if self.updates is not None:
            ready = self.updates.prepare_close() and ready
        return ready
