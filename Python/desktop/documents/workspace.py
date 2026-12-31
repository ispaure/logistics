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
from weakref import WeakSet, ref
from commonUtils.ui import pyside as qt
from commonUtils.ui.document_host import (show_document, register_document_host, document_is_open, close_document,
                                          preflight_document_close, request_document_close, approved_close, CloseOutcome)
from shiboken6 import isValid
from commonUtils.ui.workspaces.tab_commands import CLOSE_TAB
from commonUtils.ui.workspaces.workspace import Workspace, WorkspaceDock
from commonUtils.ui.workspaces.workspace_policy import WorkspacePolicy


class DocumentPane(qt.QWidget):
    """Keep the original reader/editor as the authority for closing its document."""
    title_changed = qt.Signal(str)
    idle = qt.Signal()
    owns_dock_retirement = True

    def __init__(self, window, *, tab_menus=False):
        super().__init__()
        self.document = window
        from desktop.browser.location_context import document_title, location_catalog
        self.view_title = document_title(window, include_modified=False)
        self._recent_identity = None
        location_catalog().changed.connect(self.refresh_title)
        idle = getattr(window, 'idle', None)
        if idle is not None:
            idle.connect(self.document_ready)
            idle.connect(self.idle)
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
        if tab_menus:
            from commonUtils.ui.workspaces.workspace_menus import use_tab_menu
            use_tab_menu(window)
        window.show()

    def document_ready(self, *, reopened=False):
        """Presentation, asynchronous load and Save As can supply a new identity."""
        from desktop.browser.location_context import document_location
        from .catalog import remember
        path, provider = document_location(self.document)
        identity = (str(path), id(provider))
        if reopened:
            self._recent_identity = None
        if path and identity != self._recent_identity:
            try:
                remember(self.document)
            except (OSError, ValueError):
                pass  # An unavailable history store must not block a reader.
            else:
                self._recent_identity = identity
        self.refresh_title()

    def refresh_title(self):
        from desktop.browser.location_context import document_title
        previous = self._tab_state()
        self.view_title = document_title(self.document, include_modified=False)
        self.storage_location.refresh()
        self._publish_location()
        if self._tab_state() != previous:
            self.title_changed.emit(self.view_title)

    def _tab_state(self):
        return self.view_title, self.property('workspace_tab_tooltip'), self.property('workspace_tab_dirty')

    def _publish_location(self):
        from desktop.browser.location_context import document_location, document_modified, tab_location

        path, provider = document_location(self.document)
        text = self.storage_location.text
        identity = tab_location(path, provider) if path else ''
        self.setProperty('workspace_tab_tooltip', '\n'.join(filter(None, (identity, text))) or None)
        self.setProperty('workspace_tab_dirty', document_modified(self.document))
        self.setAccessibleDescription(('Storage location: ' + text) if text else '')

    def workspace_tab_actions(self):
        from desktop.browser.location_context import document_location
        from ui_toolkit.qt.documents.tab_paths import local_tab_actions, local_tab_path
        return local_tab_actions(lambda: local_tab_path(*document_location(self.document)), self)

    @property
    def needs_native_close_decision(self):
        from commonUtils.ui.document_host import needs_native_close_decision
        return needs_native_close_decision(self.document)

    def preflight_close(self):
        return preflight_document_close(self.document)

    def close_revision(self):
        revision = getattr(self.document, 'close_revision', None)
        return revision() if revision else None

    def cancel_close_decision(self):
        cancel = getattr(self.document, 'cancel_close_decision', None)
        if cancel:
            cancel()

    def finish_close_decision(self):
        finish = getattr(self.document, 'finish_close_decision', None)
        return finish() if finish else True

    def commit_close(self):
        with approved_close(self.document):
            result = request_document_close(self.document)
        record = self.page.records.get(self.document)
        if record is not None:
            record.pending = result is CloseOutcome.PENDING
            record.drained = result is CloseOutcome.ACCEPTED
            if result is CloseOutcome.ACCEPTED:
                self.page.document_close_finished(self.document, True)
        return result


class DocumentWorkspace(Workspace):
    def __init__(self, page):
        self.page = page
        super().__init__(lambda window: DocumentPane(window, tab_menus=page.tab_menus), page, dock_group=page,
                         policy=WorkspacePolicy(show_single_tab_in_detached=False,
                                                detached_title=page.detached_title),
                         new_view=page.new_document_chooser, setup_container=page.setup_workspace)
        self.close_action.setEnabled(False)  # Keep each reader/editor's own close shortcut.
        self.close_container_shortcut = page.detached_close_shortcut
        page.setup_workspace(self)


@dataclass
class DocumentRecord:
    container: DocumentPane | None = None
    dock: WorkspaceDock | None = None
    native_menu: bool | None = None
    detached: bool = False
    closed: bool = False
    close_event: object = None
    pending: bool = False
    drained: bool = False
    retirement: object = None

    def __getitem__(self, name):
        # Existing workspace probes use record lookups.
        if name in self:
            return getattr(self, name)
        raise KeyError(name)

    def __contains__(self, name):
        return name in self.__dataclass_fields__ and name != 'close_event'


class _DocumentOrigin:
    """Resolve the live dock on use, including after a modal or worker returns."""

    def __init__(self, owner):
        self.owner = ref(owner) if owner is not None else lambda: None

    def workspace(self, page):
        owner = self.owner()
        if owner is None or not isValid(owner) or not isValid(page) or page.closing:
            return None
        if isinstance(owner, WorkspaceDock):
            record = page.records.get(getattr(owner.widget(), "document", None))
            if record is None or record.closed or record.dock is not owner or owner not in owner.workspace.docks:
                return None
            owner = owner.workspace
        if isinstance(owner, Workspace) and not owner.closing:
            return owner


def _document_placement(destination, record, *, closing, has_origin, detached):
    if destination is None or destination.closing or closing:
        return 'blocked'
    dock = record.dock if record is not None else None
    if not has_origin and dock is not None and dock.is_detached and not record.closed:
        return 'activate-detached'
    if dock is not None:
        return 'reuse'
    if detached:
        return 'new-detached'
    limit = destination.policy.max_tabs
    return 'blocked' if limit is not None and len(destination.docks) >= limit else 'new-tab'


class DocumentsPage(qt.QWidget):
    tab_menus = True
    detached_close_shortcut = True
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
        origin = self._creation_workspace
        destination = origin.workspace(self) if origin else self.workspace
        record = self.records.get(window)
        placement = _document_placement(destination, record, closing=self.closing,
                                        has_origin=origin is not None, detached=detached)
        if placement == 'blocked':
            return False
        if placement == 'activate-detached':
            dock = record.dock
            container = dock.window()
            container.showNormal() if container.isMinimized() else container.show()
            dock.workspace.activate_tab(dock)
            container.raise_()
            container.activateWindow()
            return True
        if placement == 'reuse' and (record.dock.workspace is not destination or record.dock.isFloating()):
            if not destination.adopt(record.dock, force=True):
                return False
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
        if placement == 'new-detached':
            from commonUtils.ui.workspaces.workspace_window import WorkspaceWindow
            main = self.workspace
            policy = replace(main.policy, max_tabs=None if allow_new_tabs else 1)
            container = WorkspaceWindow(main, policy=policy, allow_new_tabs=allow_new_tabs)
            main.detached_windows.append(container)
            container.destroyed.connect(lambda: main.detached_windows.remove(container)
                                        if container in main.detached_windows else None)
            destination = container.workspace
            container.show()
        reopened = record.closed and record.dock is not None
        if reopened:
            record.dock.reopen()
        record.retirement = None
        record.closed = record.pending = record.drained = False
        record.detached = destination.is_detached
        if not destination.is_detached:
            self.activate()
        if record.dock is None:
            if record.native_menu is not None:
                window.menuBar().setNativeMenuBar(False)
                if sys.platform == "darwin":
                    window.menuBar().hide()
            pane = destination.add_view(window)
            if pane is None:
                record.closed = True
                destination._cleanup_empty_container()
                return False
            pane.page = self
            pane.title_changed.connect(self.changed)
            dock = next(item for item in destination.docks if item.widget() is pane)
            record.container, record.dock = pane, dock
            dock.tab_header.installEventFilter(self.workspace)
            dock.topLevelChanged.connect(lambda floating, view=window: self._docking_changed(view, floating))
            dock.owner_changed.connect(lambda owner, view=window: self._owner_changed(view, owner))
        record.dock.show()
        record.dock.workspace.activate_tab(record.dock)
        window.show()
        from commonUtils.ui.workspaces.workspace_menus import sync_native_menus
        sync_native_menus(record.dock.window(), window)
        record.dock.widget().document_ready(reopened=reopened)
        self.changed.emit()
        owner = origin.owner() if origin is not None else None
        if isinstance(owner, WorkspaceDock) and isValid(owner) and owner.workspace is destination:
            chooser = owner.widget().document
            if chooser is not window and getattr(chooser, '_document_chooser', False):
                origin.owner = ref(record.dock)
                close_document(chooser)
        return True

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
        origin = window if window is not None else workspace
        chooser.document_requested.connect(lambda key, new: self._choose_document(origin, key, new))
        chooser.set_document_launchers(self.document_launchers())
        self._choosers.add(chooser)
        return chooser

    def setup_workspace(self, workspace):
        # Keep the empty dock as the drag target while showing useful launch cards.
        workspace.set_empty_content(self._make_chooser(workspace))

    def new_document_chooser(self, workspace):
        def show_chooser(window):
            with self.creation_scope(workspace):
                if self.present(window):
                    window.centralWidget().setFocus(qt.Qt.FocusReason.ShortcutFocusReason)
                    return window
            return None

        for window, record in self.records.items():
            dock = record.dock
            if getattr(window, '_document_chooser', False) and not record.closed and dock is not None and dock.workspace is workspace:
                return show_chooser(window)
        window = qt.QMainWindow()
        window._document_chooser = True
        window.setWindowTitle('New / Open Document')
        chooser = self._make_chooser(workspace, window)
        chooser.setFocusPolicy(qt.Qt.FocusPolicy.StrongFocus)
        window.setCentralWidget(chooser)
        close = window.addAction(CLOSE_TAB, lambda: close_document(window))
        close.setShortcut(qt.QKeySequence(qt.QKeySequence.StandardKey.Close))
        close.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        visible = show_chooser(window)
        if visible is None:
            window.deleteLater()
        return visible

    def _choose_document(self, origin, key, new):
        launcher = self.document_launchers().get(key)
        if launcher is None:
            self._refresh_choosers()
            return
        callback = launcher.new_document if new else launcher.open_document
        if callback is None:
            return
        return self.launch_document(origin, callback)

    def launch_document(self, origin, callback):
        with self.creation_scope(origin) as available:
            if not available:
                return None
            workspace = self._creation_workspace.workspace(self)
            parent = workspace.window()
            parent.document_service_owner = self
            return callback(parent)

    def creation_scope(self, origin):
        # Capture at submission. A moved chooser/document follows its dock,
        # and a closed one cannot designate a new host for a late completion.
        if isinstance(origin, Workspace):
            token = _DocumentOrigin(origin)
        elif origin in self.records:
            token = _DocumentOrigin(self.records[origin].dock)
        elif origin is not None and (not isValid(origin) or getattr(origin, "_document_chooser", False)):
            token = _DocumentOrigin(None)
        elif self._creation_workspace is not None:
            token = self._creation_workspace
        else:
            owner = getattr(origin, 'workspace', None)
            token = _DocumentOrigin(owner if isinstance(owner, Workspace) else self.workspace)
        return self._use_origin(token)

    @contextmanager
    def _use_origin(self, token):
        previous = self._creation_workspace
        self._creation_workspace = token
        try:
            yield token.workspace(self) is not None
        finally:
            self._creation_workspace = previous

    def _title_changed(self, window, title):
        record = self.records.get(window)
        if record and record.dock is not None:
            record.container.document_ready()
        else:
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
        with self.creation_scope(self.workspace):
            return self.present(window)

    def close_tab(self, index):
        attached = [dock for dock in self.workspace.docks if not dock.isFloating()]
        if 0 <= index < len(attached):
            attached[index].close()

    def document_idle(self, window):
        record = self.records.get(window)
        if record is not None and record.container is not None:
            record.container.idle.emit()
            self.idle.emit()

    def document_close_finished(self, window, accepted):
        """A rejected close must not turn a subsequent docking hide into retirement."""
        record = self.records.get(window)
        if record is not None:
            record.close_event = None
            if accepted:
                record.drained = True
                record.pending = False
                self._accept_close(window, record)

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
                if record.dock is not None and not record.dock.workspace.transferring:
                    self._accept_close(watched, record)
        return super().eventFilter(watched, event)

    def _accept_close(self, window, record):
        record.closed = True
        record.close_event = None
        if not record.pending and record.dock is not None:
            # The generation changes on reopen or on another accepted close.
            generation = record.retirement = object()
            qt.QTimer.singleShot(0, self, lambda: self._retire(window, generation))

    def _retire(self, window, generation):
        if not isValid(self) or not isValid(self.workspace):
            return
        record = self.records.get(window)
        if record is not None and record.closed and not record.pending and record.retirement is generation:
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
        result = self.workspace.request_window_close(shutdown=True)
        self.close_veto = result is CloseOutcome.VETOED
        ready = result is CloseOutcome.ACCEPTED
        # A reader may hide its tab as it cancels work. The page retains that
        # reader after removing its dock and includes it in application shutdown.
        for window, record in tuple(self.records.items()):
            if (record.closed and not record.drained and record.dock is None and isValid(window)
                    and (hasattr(window, 'request_close') or hasattr(window, 'prepare_close'))):
                result = request_document_close(window)
                record.pending = result is CloseOutcome.PENDING
                record.drained = result is CloseOutcome.ACCEPTED
                ready &= result is CloseOutcome.ACCEPTED
                self.close_veto |= result is CloseOutcome.VETOED
        return ready
