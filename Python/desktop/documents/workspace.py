"""Retained readers/editors hosted in the main window, with optional detachment."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from dataclasses import dataclass, replace
import sys
from weakref import WeakSet
from commonUtils.ui import pyside as qt
from commonUtils.ui.document_host import show_document, register_document_host, document_is_open, close_document, request_document_close, CloseOutcome
from shiboken6 import isValid
from commonUtils.ui.workspaces.workspace import Workspace, WorkspaceDock
from commonUtils.ui.workspaces.workspace_policy import WorkspacePolicy


class DocumentPane(qt.QWidget):
    """Keep the original reader/editor as the authority for closing its document."""
    title_changed = qt.Signal(str)

    def __init__(self, window):
        super().__init__()
        self.document = window
        from desktop.browser.location_context import document_title, location_catalog
        self.view_title = document_title(window)
        location_catalog().changed.connect(self.refresh_title)
        idle = getattr(window, 'idle', None)
        if idle is not None:
            idle.connect(self.refresh_title)
        if getattr(window, 'document_editor_id', None) == 'text':
            self.setProperty('workspace_show_icon', True)
            self.setWindowIcon(window.windowIcon())
            window.windowIconChanged.connect(self.setWindowIcon)
        self.setMinimumSize(320, 220)
        layout = qt.QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        from desktop.browser.location_context import DocumentLocationRow
        # The storage identity is the tab's tooltip, not a row above the document.
        self.storage_location = DocumentLocationRow(window, self)
        self._publish_location()
        from .catalog import install_favourite_menu
        install_favourite_menu(window)
        self.workspace_controls = getattr(window, 'workspace_controls', None)
        if self.workspace_controls is None:
            self.workspace_controls_widget = qt.QWidget(self)
            self.workspace_controls = qt.QHBoxLayout(self.workspace_controls_widget)
            self.workspace_controls.setContentsMargins(4, 0, 4, 0)
            self.workspace_controls.addStretch()
            self.workspace_controls_widget.hide()
            if (sys.platform != 'darwin' and isinstance(window, qt.QMainWindow) and window.menuBar().actions()
                    and window.menuBar().cornerWidget() is None):
                window.menuBar().setCornerWidget(self.workspace_controls_widget)
            else:
                layout.addWidget(self.workspace_controls_widget)
        window.setAttribute(qt.Qt.WidgetAttribute.WA_QuitOnClose, False)
        window.setParent(self, qt.Qt.WindowType.Widget)
        layout.addWidget(window)
        window.show()

    def refresh_title(self):
        from desktop.browser.location_context import document_title
        self.view_title = document_title(self.document)
        self.storage_location.refresh()
        self._publish_location()
        try:
            from .catalog import remember
            remember(self.document)
        except (OSError, ValueError, PermissionError):
            pass  # Unsaved, locked or unreadable history must not block a reader.
        self.title_changed.emit(self.view_title)

    def _publish_location(self):
        text = self.storage_location.text
        # Without a document path, a hosted browser's own location still applies.
        self.setProperty('workspace_tab_tooltip', text or None)
        self.setAccessibleDescription(('Storage location: ' + text) if text else '')

    def prepare_close(self):
        close_document(self.document)
        # DocumentsPage retires the dock after the original close handler accepts
        # or hides the document. A veto or running worker retains its owner.
        return False


class DocumentWorkspace(Workspace):
    def __init__(self, page):
        self.page = page
        super().__init__(DocumentPane, page, dock_group=page,
                         policy=WorkspacePolicy(show_single_tab_in_detached=False,
                                                detached_title=page.detached_title),
                         new_view=page.new_document_chooser, setup_container=page.setup_workspace)
        self.close_action.setEnabled(False)  # Keep each reader/editor's own close shortcut.
        page.setup_workspace(self)


@dataclass
class DocumentRecord:
    container: DocumentPane | None = None
    dock: WorkspaceDock | None = None
    native_menu: bool | None = None
    detached: bool = False
    closed: bool = False
    close_event: object = None

    def __getitem__(self, name):
        # Existing workspace probes use record lookups.
        if name in self:
            return getattr(self, name)
        raise KeyError(name)

    def __contains__(self, name):
        return name in self.__dataclass_fields__ and name != 'close_event'


class DocumentsPage(qt.QWidget):
    detached_title = 'Documents: {title}'
    record_type = DocumentRecord
    changed = qt.Signal()
    idle = qt.Signal()

    def __init__(self, activate, parent=None):
        super().__init__(parent)
        self.activate = activate
        self.records = {}
        self._choosers = WeakSet()
        self._creation_workspace = None
        self.close_veto = False
        self.closing = False
        layout = qt.QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        self.workspace = DocumentWorkspace(self)
        layout.addWidget(self.workspace)
        from feature_registry.application import registry
        self._unsubscribe = registry.subscribe(self._features_changed)
        self.destroyed.connect(self._unsubscribe)

    @property
    def count(self):
        return sum(not record.closed and not getattr(window, '_document_chooser', False)
                   for window, record in self.records.items())

    @property
    def attached_count(self):
        return sum(not record.closed and not record.detached and not getattr(window, '_document_chooser', False)
                   for window, record in self.records.items())

    def document_entries(self):
        for dock in self.workspace.all_docks:
            window = dock.widget().document
            record = self.records[window]
            if not record.closed and not getattr(window, '_document_chooser', False):
                entries = getattr(window, 'document_entries', lambda: [(window.windowTitle(), None)])()
                for title, tab in entries:
                    if tab is None:
                        from desktop.browser.location_context import document_title
                        title = document_title(window, title)
                    yield window, title, tab, record.detached

    def present(self, window, *, detached=False, allow_new_tabs=True):
        destination = self._creation_workspace or self.workspace
        record = self.records.get(window)
        if self._creation_workspace is None and record and record.detached and not record.closed:
            dock = record.dock
            dock.window().showNormal() if dock.window().isMinimized() else dock.window().show()
            dock.raise_(); dock.workspace._activate(dock); dock.window().raise_(); dock.window().activateWindow()
            return
        if record is None:
            native_menu = window.menuBar().isNativeMenuBar() if isinstance(window, qt.QMainWindow) else None
            record = self.records[window] = self.record_type(native_menu=native_menu)
            window.installEventFilter(self)
            window.windowTitleChanged.connect(lambda title, view=window: self._title_changed(view, title))
            window.destroyed.connect(lambda obj=None, view=window: self._destroyed(view))
            for signal in (getattr(window, 'idle', None), getattr(window, 'closed', None)):
                if signal is not None:
                    signal.connect(self.idle)
            if isinstance(window, qt.QDialog):
                window.finished.connect(lambda result, view=window: self._dialog_finished(view))
        if detached and record.dock is None:
            from commonUtils.ui.workspaces.workspace_window import WorkspaceWindow
            main = self.workspace
            policy = replace(main.policy, max_tabs=None if allow_new_tabs else 1)
            container = WorkspaceWindow(main, policy=policy, allow_new_tabs=allow_new_tabs)
            main.detached_windows.append(container)
            container.destroyed.connect(lambda: main.detached_windows.remove(container)
                                        if container in main.detached_windows else None)
            destination = container.workspace
            container.show()
        record.closed = False
        record.detached = destination.is_detached
        if not destination.is_detached:
            self.activate()
        if record.dock is None:
            if record.native_menu is not None:
                window.menuBar().setNativeMenuBar(False)
                if sys.platform == "darwin":
                    window.menuBar().hide()
            pane = destination.add_view(window)
            pane.title_changed.connect(self.changed)
            dock = next(item for item in destination.docks if item.widget() is pane)
            record.container, record.dock = pane, dock
            dock.tab_header.installEventFilter(self.workspace)
            dock.topLevelChanged.connect(lambda floating, view=window: self._docking_changed(view, floating))
            dock.owner_changed.connect(lambda owner, view=window: self._owner_changed(view, owner))
        elif record.dock.workspace is not destination or record.dock.isFloating():
            destination.adopt(record.dock, force=True)
        record.dock.show(); record.dock.raise_()
        record.dock.workspace._activate(record.dock)
        window.show()
        from commonUtils.ui.workspaces.workspace_menus import sync_native_menus
        sync_native_menus(record.dock.window(), window)
        record.dock.widget().refresh_title()
        self.changed.emit()

    def _docking_changed(self, window, floating):
        record = self.records.get(window)
        if record is not None:
            record.detached = floating or record.dock.workspace.is_detached
            if not record.detached and not self.closing and not record.closed:
                self.activate()
            self.changed.emit()

    def _owner_changed(self, window, owner):
        record = self.records.get(window)
        if record is not None:
            record.detached = owner.is_detached
            self.changed.emit()

    def document_launchers(self):
        from ..shell.launch_catalog import document_launchers
        return document_launchers()

    def _features_changed(self):
        qt.QTimer.singleShot(0, self, self._refresh_choosers)

    def _refresh_choosers(self):
        launchers = self.document_launchers()
        for chooser in tuple(self._choosers):
            if isValid(chooser):
                chooser.set_document_launchers(launchers)

    def _make_chooser(self, workspace, window=None):
        from ..shell.landing import DocumentChooser
        chooser = DocumentChooser()
        chooser.document_requested.connect(lambda key, new: self._choose_document(workspace, window, key, new))
        chooser.set_document_launchers(self.document_launchers())
        self._choosers.add(chooser)
        return chooser

    def setup_workspace(self, workspace):
        # Keep the empty dock as the drag target while showing useful launch cards.
        old = workspace._drop_target.widget()
        workspace._drop_target.setWidget(self._make_chooser(workspace))
        if old is not None:
            old.deleteLater()

    def new_document_chooser(self, workspace):
        for window, record in self.records.items():
            dock = record.dock
            if getattr(window, '_document_chooser', False) and not record.closed and dock is not None and dock.workspace is workspace:
                with self.creation_scope(workspace):
                    self.present(window)
                return window
        window = qt.QMainWindow()
        window._document_chooser = True
        window.setWindowTitle('New / Open Document')
        window.setCentralWidget(self._make_chooser(workspace, window))
        with self.creation_scope(workspace):
            self.present(window)
        return window

    def _choose_document(self, workspace, chooser_window, key, new):
        launcher = self.document_launchers().get(key)
        if launcher is None:
            self._refresh_choosers()
            return
        callback = launcher.new_document if new else launcher.open_document
        if callback is None:
            return
        self.launch_document(workspace, callback)
        # A cancelled file picker leaves the chooser in place. Successful opens
        # activate their document in the same container before retiring this tab.
        view = workspace.active_view if isValid(workspace) else None
        if chooser_window is not None and view is not None and view.document is not chooser_window:
            close_document(chooser_window)

    def launch_document(self, workspace, callback):
        if self.closing or not isValid(workspace) or workspace._closing:
            return None
        with self.creation_scope(workspace):
            parent = workspace.window()
            # Dialogs belong to their originating window; shared editor services
            # outlive an emptied detached container and stay with this page.
            parent.document_service_owner = self
            return callback(parent)

    @contextmanager
    def creation_scope(self, origin):
        if isinstance(origin, Workspace):
            workspace = origin
        else:
            record = self.records.get(origin)
            dock = record.dock if record else None
            workspace = dock.workspace if dock is not None and isValid(dock) else self.workspace
        if not isValid(workspace) or workspace._closing:
            workspace = self.workspace
        previous = self._creation_workspace
        self._creation_workspace = workspace
        try:
            yield
        finally:
            self._creation_workspace = previous

    def _title_changed(self, window, title):
        record = self.records.get(window)
        if record and record.dock is not None:
            record.container.refresh_title()
        self.changed.emit()

    def _unembed(self, window):
        record = self.records.get(window)
        if record is None or record.dock is None:
            return
        dock = record.dock
        if isValid(window):
            # Closed readers stay as hidden children while workers retire. Restoring
            # a native window/menu here races Cocoa's pending menu destruction.
            window.hide()
            window.setParent(self, qt.Qt.WindowType.Widget)
        record.container = record.dock = None
        dock.hide()
        if dock in dock.workspace.docks:
            dock.workspace.remove_view(dock)
        dock.deleteLater()

    def detach_current(self):
        self.workspace.detach_active()

    def attach(self, window):
        self.records[window].detached = False
        self.present(window)

    def close_tab(self, index):
        attached = [dock for dock in self.workspace.docks if not dock.isFloating()]
        if 0 <= index < len(attached):
            attached[index].close()

    def document_close_finished(self, window, accepted):
        """A rejected close must not turn a subsequent docking hide into retirement."""
        record = self.records.get(window)
        if not accepted and record is not None:
            record.close_event = None

    def eventFilter(self, watched, event):
        record = self.records.get(watched)
        if record is not None:
            if event.type() == qt.QEvent.Type.Close:
                close_event = record.close_event = object()

                def expire_close_event():
                    if record.close_event is close_event:
                        record.close_event = None

                qt.QTimer.singleShot(0, self, expire_close_event)
            elif event.type() == qt.QEvent.Type.Hide and record.close_event is not None:
                self._accept_close(watched, record)
        return super().eventFilter(watched, event)

    def _accept_close(self, window, record):
        record.closed = True
        record.close_event = None
        qt.QTimer.singleShot(0, self, lambda: self._retire(window))

    def _retire(self, window):
        if not isValid(self) or not isValid(self.workspace):
            return
        record = self.records.get(window)
        if record is not None and record.closed:
            self._unembed(window)
            self.changed.emit()

    def _dialog_finished(self, window):
        record = self.records.get(window)
        if record is not None:
            self._accept_close(window, record)
            self.idle.emit()

    def _destroyed(self, window):
        record = self.records.get(window)
        if not isValid(self.workspace):
            self.records.pop(window, None)
            return
        if record:
            self._unembed(window)
            self.records.pop(window, None)
        self.changed.emit(); self.idle.emit()

    def prepare_close(self):
        ready = True
        self.close_veto = False
        for window in tuple(self.records):
            if not isValid(window):
                continue
            outcome = request_document_close(window)
            ready = ready and outcome is CloseOutcome.ACCEPTED
            self.close_veto |= outcome is CloseOutcome.VETOED
        return ready
