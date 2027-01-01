"""General browser host enriched by available Logistics feature contributions."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.filesystem.native_paths import native_path
from dataclasses import dataclass, replace
from pathlib import Path
from functools import lru_cache
import time
import sys
from commonUtils.ui import pyside as qt
from commonUtils.ui.file_browser import FileBrowser
from feature_registry.application import registry
from commonUtils.ui.workspaces.workspace import Workspace
from commonUtils.ui.workspaces.workspace_policy import WorkspacePolicy
from commonUtils.ui.file_browser.status import WorkspaceIndexStatus


BROWSER_POLICY = WorkspacePolicy(allow_last_tab_detach=False, minimum_main_tabs=1, split_pane_width=560,
                                 show_single_tab_in_main=True,
                                 show_single_tab_in_detached=False,
                                 detached_title='{title} — File Browser')


def _bulk_rename_actions(selected, context):
    """Offer Bulk Rename on a selection while that System Tools sub-feature is on and installed."""
    if not registry.is_feature_enabled('system_tools.bulk_rename'):
        return ()
    from features.system_tools.subfeatures.bulk_rename.desktop.browser_actions import bulk_rename_actions
    return bulk_rename_actions(selected, context)


def refresh_download_directory(destination):
    """Ask Qt to relist browsers already at the published destination's parent."""
    parent = native_path(Path(destination).parent).resolve()
    from commonUtils.filesystem.index import directory_cache
    directory_cache.invalidate(parent)
    for view in qt.QApplication.allWidgets():
        if not isinstance(view, BrowserView) or view.closing:
            continue
        browser = view.file_browser
        directory = browser.navigation.directory
        if directory is None or native_path(directory).resolve() != parent:
            continue
        # Keep the same model indexes, selection and viewport. Retarget the
        # gatherer without changing the browser's navigation or watcher root.
        model = browser.model
        previous = model.rootPath()
        with qt.QSignalBlocker(model):
            model.setRootPath('')
            model.setRootPath(str(directory))
            if previous != str(directory):
                model.setRootPath(previous)
        browser.refresh_changed((directory,))


@lru_cache(maxsize=8)
def _crypt_copies(root, record_revision, interval):
    # Model callbacks are frequent. Refresh on publication and at least once a
    # second for external record edits; cache identities, never decoded names.
    from features.rclone.localcrypt.mapping import connections
    return tuple(connections(root))


def _crypt_boundaries(root=None):
    from features.rclone.localcrypt.mapping import storage_root
    configured_root = Path(root if root is not None else storage_root()).absolute()
    try:
        revision = (configured_root / '.connections').stat().st_mtime_ns
    except FileNotFoundError:
        revision = None
    copies = _crypt_copies(configured_root, revision, int(time.monotonic()))
    configured_root = native_path(configured_root)
    return configured_root, configured_root.resolve(), tuple((native_path(item.data).resolve(), item) for item in copies)


def _crypt_location(path, *, root=None, boundaries=None):
    """Resolve raw paths/aliases only at the host's provider boundary."""
    configured_root, root, copies = _crypt_boundaries(root) if boundaries is None else boundaries
    path = native_path(Path(path).absolute())
    # Compare one physical namespace, including aliases and Windows long paths.
    resolved = path.resolve()
    if resolved == root:
        return None, False
    parents = resolved.parents
    for target, item in copies:
        if resolved == target or target in parents:
            return item, True
    if root not in parents and configured_root not in path.parents:
        return None, False
    # Schema-1 package containers are navigable to their mapped copy roots.
    if any(resolved in target.parents for target, _ in copies):
        return None, False
    return None, True


@dataclass(frozen=True)
class _PrivateBrowserLocation:
    item: object
    directory: Path


class _LogisticsFileBrowser(FileBrowser):
    move_actions = None
    _comic_thumbnail_folder = None

    def _directory_changed(self, path):
        if path != self._comic_thumbnail_folder:
            from features.reading.comics.archive.browser_support import local_thumbnail_passwords
            local_thumbnail_passwords.discard(path)
            self._comic_thumbnail_folder = path
        super()._directory_changed(path)

    def refresh(self):
        from features.reading.comics.archive.browser_support import local_thumbnail_passwords
        local_thumbnail_passwords.discard(self.navigation.directory)
        return super().refresh()

    def context_menu_for(self, index, *, directory=None):
        menu = super().context_menu_for(index, directory=directory)
        if menu is None:
            return None
        paste_key = qt.QKeySequence(qt.QKeySequence.StandardKey.Paste)
        paste = next((action for action in menu.actions() if action.shortcut() == paste_key), None)
        if paste is not None and self.move_actions is not None:
            source = self.views.source_index(index)
            target = (Path(self.model.filePath(source)) if source.isValid()
                      else directory or self.views.browsing_directory())
            from .moves import PrivateMoveMime
            if isinstance(qt.QApplication.clipboard().mimeData(), PrivateMoveMime):
                paste.setEnabled(target is not None and not self.stopping and not self.move_actions.busy)
            paste.triggered.disconnect()
            paste.triggered.connect(lambda: self._run(lambda: self.move_actions.paste(target)))
        return menu


def _sqlite_write_allowed(path):
    """Opt ordinary host files in; encrypted-copy paths remain provider-owned."""
    if _crypt_location(path)[1]:
        raise PermissionError('Open encrypted copies through their private provider; SQLite editing is unavailable.')
    return True


def _sqlite_readonly_paths():
    from commonUtils.filesystem.index import directory_cache
    database = directory_cache.database
    return database, database.with_suffix('.jobs.sqlite3')


def _browser_view(path=None, *, root_path=None, filesystem_scope=False, prepared=None):
    from features.rclone.localcrypt.storage_locations import install_local_storage_policy
    install_local_storage_policy()
    initial = path or root_path or Path.home()
    from features.rclone.remote.desktop.browser import RemoteLocation, RemoteBrowserView
    if isinstance(initial, RemoteLocation):
        view = RemoteBrowserView(initial, published=refresh_download_directory)
    else:
        item, directory = ((initial.item, initial.directory) if isinstance(initial, _PrivateBrowserLocation)
                           else (_crypt_location(initial)[0], None))
        if item is not None:
            from features.rclone.localcrypt.desktop.views import CryptBrowserView, ensure_session
            if not ensure_session(item.context, package=item.package, parent=qt.QApplication.activeWindow()):
                return None
            view = CryptBrowserView(item, directory=directory if directory is not None else item.data, hosted=True)
        else:
            if prepared is None:
                view = BrowserView(root_path=initial, filesystem_scope=filesystem_scope)
            else:
                view = prepared
                view.open_initial_location(initial)
    if view.file_browser is not None:
        from commonUtils.ui.file_browser.compact_toolbar import CompactBrowserToolbar
        from .header_commands import install_view_button
        browser = view.file_browser
        install_view_button(browser)
        browser.compact_toolbar = CompactBrowserToolbar(browser, include_view_modes=False)
    from commonUtils.ui.workspaces.workspace_menus import use_tab_menu
    use_tab_menu(view)
    return view


def _new_browser_tab(workspace):
    active = workspace.active_view
    browser = getattr(active, 'file_browser', None)
    from features.rclone.remote.desktop.browser import RemoteLocation
    if isinstance(getattr(active, 'location', None), RemoteLocation):
        return workspace.add_view(replace(active.location,
            directory=active.provider.relative(browser.navigation.directory)))
    if getattr(active, 'item', None) is not None:
        return workspace.add_view(_PrivateBrowserLocation(active.item,
            browser.navigation.directory if browser else active.item.data))
    return workspace.add_view(browser.navigation.directory if browser else Path.home())


def _browser_container(workspace):
    workspace.index_status = WorkspaceIndexStatus(workspace)
    from .drop_targets import BrowserDropTargets
    BrowserDropTargets.register(workspace)


class _BrowserHost:
    """Shared feature installation and worker-safe shutdown for embedded/standalone hosts."""
    def _initialize_browser(self, parent, *, calculate_folder_sizes=True, filesystem_scope=False):
        self.closing = False
        self.filesystem_scope = filesystem_scope
        from features.reading.pdf.annotation.desktop.command import annotation_actions
        self.file_browser = _LogisticsFileBrowser(parent=parent, action_providers=(_bulk_rename_actions, annotation_actions),
                                       directory_handler=self._route_directory,
                                       directory_boundary=self._directory_boundary,
                                       calculate_folder_sizes=calculate_folder_sizes,
                                       sqlite_write_allowed=_sqlite_write_allowed,
                                       sqlite_readonly_paths=_sqlite_readonly_paths,
                                       index_settings_path=Path(__file__).resolve().parents[2]/'configFile.ini')
        if sys.platform == 'win32':
            from commonUtils.ui.file_browser.model import use_basic_file_icons
            use_basic_file_icons(self.file_browser.model)
        from ui_toolkit.qt.documents.markdown.window import activate_markdown
        from services.skins import media
        from ui_toolkit.qt.media_appearance import refresh_covers
        covers = self.file_browser.views.covers
        media.follow(covers, refresh_covers)
        refresh_covers(covers)
        self.file_browser.install_extension('markdown-reader', activation_handlers=(activate_markdown,))
        self.file_browser.model.fileRenamed.connect(self._relocate_renamed)
        self.extensions = []
        self._extensions_by_feature = {}
        self.file_browser.idle.connect(self._retry_close)
        from commonUtils.filesystem.index import directory_cache
        from services.directory_index import focus
        self._index_hint = object()
        self._index_database = directory_cache.database
        self.file_browser.views.directory_changed.connect(self._index_foreground)
        qt.QApplication.instance().focusChanged.connect(self._index_focus_changed)
        database, hint = self._index_database, self._index_hint
        self.destroyed.connect(lambda: focus(database, hint))

    def _index_foreground(self, path=None):
        from services.directory_index import focus
        browser = self.file_browser
        if not self.closing and self.isVisible() and not browser.network_location:
            focus(self._index_database, self._index_hint, (browser.navigation.directory,))

    def _index_focus_changed(self, previous, current):
        if current is not None and (current is self or self.isAncestorOf(current)):
            self._index_foreground()

    def hideEvent(self, event):
        from services.directory_index import focus
        if hasattr(self, '_index_hint'):
            focus(self._index_database, self._index_hint)
        super().hideEvent(event)

    def _relocate_renamed(self, parent, before, after):
        from commonUtils.runtime.resources.local import LocalFiles
        from desktop.documents.catalog import relocate
        try:
            relocate(LocalFiles(parent), before, after)
        except (OSError, ValueError, PermissionError):
            qt.QMessageBox.warning(self, 'Rename', 'Files changed; some saved references could not be updated.')

    def _directory_boundary(self, path):
        # Qt asks rowCount repeatedly while painting. Do not reread application
        # settings or resolve the same path for every query. Actual navigation
        # always uses the fresh resolver below.
        interval = int(time.monotonic())
        if getattr(self, '_boundary_interval', None) != interval:
            self._boundary_snapshot = _crypt_boundaries()
            self._boundary_interval = interval
            self._boundary_paths = {}
        if path not in self._boundary_paths:
            if len(self._boundary_paths) >= 1024:
                self._boundary_paths.clear()
            self._boundary_paths[path] = _crypt_location(path, boundaries=self._boundary_snapshot)[1]
        return self._boundary_paths[path]

    def _route_directory(self, path):
        item, managed = _crypt_location(path)
        if not managed:
            return False
        if self.closing or getattr(self, '_crypt_route_pending', False):
            return True
        self._crypt_route_pending = True
        def open_copy():
            try:
                if self.closing:
                    return
                if item is None:
                    raise ValueError('This encrypted copy has no valid credential mapping. Open a mapped copy or pull it again.')
                from features.rclone.localcrypt.desktop.views import ensure_session
                if not ensure_session(item.context, package=item.package, parent=self):
                    return
                from commonUtils.ui.workspaces.workspace import WorkspaceDock
                parent = self.parentWidget()
                while parent is not None and not isinstance(parent, WorkspaceDock):
                    parent = parent.parentWidget()
                if parent is not None:
                    workspace = parent.workspace
                    for dock in workspace.docks:
                        if getattr(dock.widget(), 'item', None) == item:
                            dock.show()
                            workspace.activate_tab(dock)
                            return
                    if workspace.add_view(item.data) is not None:
                        return
                host = self.parentWidget()
                while host is not None:
                    opener = getattr(host, 'open_browser_location', None)
                    if callable(opener):
                        opener(_PrivateBrowserLocation(item, item.data))
                        return
                    host = host.parentWidget()
                from features.rclone.localcrypt.desktop.views import open_browser
                open_browser(item, self)
            except Exception as error:
                qt.QMessageBox.warning(self, 'Cannot open encrypted copy', str(error))
            finally:
                self._crypt_route_pending = False
        qt.QTimer.singleShot(0, self, open_copy)
        return True

    def _open_location(self, path):
        path = Path(path).absolute()
        root = Path(path.anchor) if self.filesystem_scope else None
        self.file_browser.set_directory(path, navigation_root=root)
        selector = getattr(self, 'drive_selector', None)
        if selector is not None:
            with qt.QSignalBlocker(selector):
                selector.setCurrentIndex(selector.findData(str(root)))

    def _features_changed(self):
        self._sync_extensions()

    def _sync_extensions(self):
        if self.closing:
            return
        active = set()
        for registered in registry.get_browser_extensions():
            name = registered.feature_name
            active.add(name)
            if name not in self._extensions_by_feature:
                extension = registered.contribution.install(self)
                self.extensions.append(extension)
                self._extensions_by_feature[name] = extension
                extension.idle.connect(self._retry_close)
            binding = self._extensions_by_feature[name]
            if hasattr(binding, 'set_enabled'):
                binding.set_enabled(True)
            else:
                self.file_browser.set_extension_enabled(name, True)
        for name in self._extensions_by_feature.keys() - active:
            # Retain controllers so existing readers/editors/workers can finish.
            binding = self._extensions_by_feature[name]
            if hasattr(binding, 'set_enabled'):
                binding.set_enabled(False)
            else:
                self.file_browser.set_extension_enabled(name, False)
        if self.file_browser.navigation.library is not None:
            self.file_browser.refresh()

    def _retry_close(self):
        if self.closing and self.file_browser.sqlite_browser.can_retire:
            self.window().close()

    def close_revision(self):
        return tuple((id(editor), editor.staging_revision, editor.can_retire)
                     for editor in self.file_browser.sqlite_browser.windows)

    def preflight_close(self):
        from commonUtils.ui.document_host import CloseOutcome
        for editor in tuple(self.file_browser.sqlite_browser.windows):
            result = editor.preflight_close()
            if result is not CloseOutcome.ACCEPTED:
                self.can_retire = False
                return result
        return CloseOutcome.ACCEPTED

    def prepare_close(self):
        from commonUtils.ui.document_host import close_is_approved
        sqlite = self.file_browser.sqlite_browser
        if not sqlite.prepare_close(approved=close_is_approved(self)):
            self.closing = sqlite.closing
            self.can_retire = sqlite.can_retire
            return False
        self.closing = True
        from services.directory_index import focus
        focus(self._index_database, self._index_hint)
        ready = True
        for extension in self.extensions:
            if not extension.prepare_close():
                ready = False
        browser_busy = self.file_browser.stop()
        self.can_retire = ready and sqlite.can_retire
        return ready and not browser_busy

    def closeEvent(self, event):
        if self.prepare_close():
            event.accept()
        else:
            event.ignore()


class BrowserView(_BrowserHost, qt.QMainWindow):
    @property
    def close_in_background(self):
        # WorkspaceDock checks this before prepare_close(). Dirty editors must
        # remain attached and visible so Cancel is a real close veto.
        return self.file_browser.sqlite_browser.can_retire
    title_changed = qt.Signal(str)
    idle = qt.Signal()
    def __init__(self, parent=None, *, root_path=None, filesystem_scope=False, controls_only=False):
        super().__init__(parent)
        # Build controls under their final parent before starting directory
        # notifications and indexing. Reparenting a live tree repolishes every row.
        content = qt.QWidget(self)
        self.setCentralWidget(content)
        self._initialize_browser(content, filesystem_scope=filesystem_scope)
        self.file_browser.setObjectName('logisticsBrowser')
        self.file_browser.setStyleSheet('''
            QWidget#logisticsBrowser QTreeView::item,
            QWidget#logisticsBrowser QTreeView::item:hover,
            QWidget#logisticsBrowser QTreeView::item:selected { padding: 2px 4px; }
            QWidget#logisticsBrowser QHeaderView::section { padding: 2px 4px; }
            QWidget#logisticsBrowser QTabBar::tab { padding: 4px 16px; }
        ''')
        layout = qt.QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.drive_selector = None
        if filesystem_scope and sys.platform == 'win32':
            self.file_browser.navigation.breadcrumbs.enable_drive_menu(self._open_location)
        self.folder_sizes = qt.QCheckBox('Background indexing', self)
        self.folder_sizes.setToolTip('Pause or resume this tab’s indexing subscription. Cached search and sizes stay available; other tabs may continue indexing.')
        self.folder_sizes.setChecked(True)
        self.folder_sizes.toggled.connect(self.file_browser.set_folder_sizes_enabled)
        self.folder_sizes.hide()  # Legacy API; the browser toolbar now offers Pause/Resume.
        layout.addWidget(self.file_browser, 1)
        from .moves import BrowserMoves
        from .drop_targets import BrowserDropTargets
        BrowserDropTargets.instance()
        self.move_actions = BrowserMoves(self, layout)
        self.file_browser.move_actions = self.move_actions
        paste_key = qt.QKeySequence(qt.QKeySequence.StandardKey.Paste)
        for shortcut in self.file_browser.file_actions.shortcuts:
            if shortcut.key() == paste_key:
                shortcut.activated.disconnect()
                shortcut.activated.connect(lambda: self.file_browser._run(self.move_actions.paste))
        self.workspace_controls = self.file_browser.workspace_controls
        self.file_browser.views.directory_changed.connect(lambda path: self.title_changed.emit(self.view_title))
        self.file_browser.idle.connect(self.idle)
        self.file_browser.sqlite_browser.idle.connect(self.idle)
        from .header_commands import BrowserMenus
        self.header_menus = BrowserMenus(self)
        from desktop.browser.location_context import install_browser_location
        install_browser_location(self.file_browser)
        if not controls_only:
            self.open_initial_location(root_path or Path.home())

    def open_initial_location(self, root_path):
        initial = Path(root_path)
        if self.filesystem_scope and sys.platform == 'win32':
            drive = Path('C:/')
            if drive.is_dir() and initial.anchor.casefold() != drive.anchor.casefold():
                initial = drive
        self._sync_extensions()
        self._unsubscribe = registry.subscribe(self._features_changed)
        self.destroyed.connect(self._unsubscribe)
        self._open_location(initial)

    def workspace_tab_actions(self):
        from ui_toolkit.qt.documents.tab_paths import local_tab_actions, local_tab_path
        return local_tab_actions(lambda: local_tab_path(self.file_browser.navigation.directory), self)

    @property
    def view_title(self):
        path = self.file_browser.navigation.directory
        return (path.name or str(path)) if path else 'Files'

    def _retry_close(self):
        if self.closing and self.file_browser.sqlite_browser.can_retire:
            self.idle.emit()

    def prepare_close(self):
        if self.move_actions.stop():
            self.closing = True
            return False
        return super().prepare_close()


class _WorkspaceHost:
    def ensure_initial_view(self):
        return self.workspace.active_view

    @property
    def closing(self):
        return self.workspace.closing

    @property
    def file_browser(self):
        return self.ensure_initial_view().file_browser

    @property
    def extensions(self):
        return self.ensure_initial_view().extensions

    @property
    def _extensions_by_feature(self):
        return self.ensure_initial_view()._extensions_by_feature

    @property
    def folder_sizes(self):
        return self.ensure_initial_view().folder_sizes

    def prepare_close(self):
        return self.workspace.prepare_close()

    def closeEvent(self, event):
        if self.prepare_close():
            event.accept()
        else:
            event.ignore()


class FileBrowserPage(_WorkspaceHost, qt.QWidget):
    def __init__(self, parent=None, *, root_path=None, defer_initial=False):
        super().__init__(parent)
        self._prepared = None
        self._filesystem_scope = root_path is None
        self._default_path = root_path or Path.home()
        self._initial_pending = True
        self.workspace = Workspace(self._create_view, self,
            policy=BROWSER_POLICY, new_view=_new_browser_tab,
            setup_container=_browser_container)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.workspace)
        _browser_container(self.workspace)
        self.index_status = self.workspace.index_status
        if not defer_initial:
            self.ensure_initial_view()

    def prepare_controls(self):
        """Build only unbound widgets during a quiet visit to Home."""
        if (self._filesystem_scope and self._initial_pending and self._prepared is None
                and not self.workspace.all_docks and not self.workspace.closing):
            self._prepared = BrowserView(self, filesystem_scope=True, controls_only=True)

    def _create_view(self, path):
        scope = self._filesystem_scope and (path is None or not self.workspace.all_docks)
        prepared, self._prepared = self._prepared, None
        view = None
        try:
            view = _browser_view(root_path=path or self._default_path, filesystem_scope=scope,
                                 prepared=prepared if scope else None)
            return view
        finally:
            # A typed remote or protected location supplied its own view.
            if prepared is not None and prepared is not view:
                prepared.deleteLater()

    def ensure_initial_view(self):
        """Create the default view once, unless a feature already opened a location."""
        if self._initial_pending:
            if not self.workspace.all_docks:
                self.workspace.add_view(self._default_path)
            self._initial_pending = False
        return self.workspace.active_view

    def showEvent(self, event):
        self.ensure_initial_view()
        super().showEvent(event)


class FileBrowserWindow(_WorkspaceHost, qt.QMainWindow):
    def __init__(self, root_path, parent=None, *, allow_new_tabs=True):
        super().__init__(parent)
        self.setWindowFlag(qt.Qt.WindowType.Window, True)
        self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle('File Browser')
        self.resize(1200, 800)
        self.workspace_publish_menus = True
        self.workspace = Workspace(lambda path: _browser_view(root_path=path or root_path), self,
                                   allow_new_tabs=allow_new_tabs,
                                   policy=replace(BROWSER_POLICY, max_tabs=None if allow_new_tabs else 1),
                                   new_view=_new_browser_tab, setup_container=_browser_container)
        self.workspace.active_changed.connect(self._update_title)
        self.workspace_menu_document = lambda: self.workspace.active_view
        self.workspace.tabs_changed.connect(self._update_title)
        self.setCentralWidget(self.workspace)
        _browser_container(self.workspace)
        self.index_status = self.workspace.index_status
        view = self.workspace.add_view(root_path)
        if view.file_browser is not None and getattr(view.file_browser, 'persistent_index', True):
            view.folder_sizes.setChecked(True)

    def _update_title(self, *args):
        view = self.workspace.active_view
        title = view.view_title if view else ''
        private = title.startswith('🕵️ Private - ')
        self.setWindowTitle(('🕵️ Private - ' if private else '') + 'File Browser' +
                            (f': {title.removeprefix("🕵️ Private - ")}' if title else ''))


_windows = []


def open_file_browser(parent=None, *, allow_new_tabs=True):
    root_path = qt.QFileDialog.getExistingDirectory(parent, 'Open File Browser', str(Path.home()))
    if not root_path:
        return None
    window = FileBrowserWindow(root_path, parent, allow_new_tabs=allow_new_tabs)
    _windows.append(window)
    window.destroyed.connect(lambda: _windows.remove(window) if window in _windows else None)
    window.show()
    return window
