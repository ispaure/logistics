"""A desktop library document tab: one pane with its editor, history, Links and lease."""

import sys

from commonUtils.ui import pyside as qt
from ...panels.desktop.connections import LibraryConnections
from ...core.library import NotesLibrary
from .presentation import DocumentPresentation


class NotesDocumentPane(LibraryConnections, DocumentPresentation, qt.QWidget):
    idle = qt.Signal()
    document_saved = qt.Signal()
    closed = qt.Signal()
    revoked = qt.Signal()

    def __init__(self, workspace, label):
        super().__init__()
        self.workspace = workspace
        self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(label)
        self.init_document()
        if sys.platform == 'darwin':
            # Option+Left/Right belongs to the focused Cocoa text editor.
            self.navigation.back_shortcut.setKey(qt.QKeySequence('Ctrl+['))
            self.navigation.forward_shortcut.setKey(qt.QKeySequence('Ctrl+]'))
        self.init_connections()
        self.split = qt.QSplitter()
        self.split.addWidget(self.document_stack)
        self.split.addWidget(self.links_panel)
        self.split.setStretchFactor(0, 1)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.controls_bar)
        layout.addWidget(self.tools_bar)
        layout.addWidget(self.split, 1)
        layout.addWidget(self.operation_footer)
        self.place_navigation()
        self.revoked.connect(self.retire)
        self.pending = ('initial',)
        provider, root = workspace.provider, workspace.library.root
        def acquire(report, cancelled):
            release = provider.acquire() if hasattr(provider, 'acquire') else lambda: None
            try:
                return provider, release, NotesLibrary(provider, root, connection_index=workspace.library.connection_index)
            except BaseException:
                release()
                raise
        self.progress.start(acquire, message='Opening Notes Library…')
        self.viewer.setEnabled(False)

    def set_navigation_enabled(self, enabled):
        # Navigation lives in the workspace; document interaction is gated by
        # its own progress and editor state.
        return

    def refresh_document_entries(self):
        return

    def new_note(self, *args):
        return self.workspace.new_note(*args)

    def show_sidebar(self, visible):
        return self.workspace.show_sidebar(visible)

    def parent_folder(self):
        if self.index >= 0:
            self.workspace.document_tabs.parent_folder(self)

    def reveal_folder(self, path, *, frame=False):
        return self.workspace.reveal_folder(path, frame=frame)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_connections()

    def completed(self, result, error):
        kind, *values = self.pending
        if self.closing or self.locked:
            if result is not None:
                if kind == 'initial':
                    result[1]()
                elif kind == 'note':
                    self.discard_note_result(result)
            self.close()
            self.idle.emit()
            return
        self.progress.hide()
        if kind == 'note' and self.progress.cancelled.is_set():
            if result is not None:
                self.discard_note_result(result)
            result, error = None, error or 'Opening cancelled.'
        self.viewer.setEnabled(self.storage.path is not None or (kind == 'note' and not error))
        if kind == 'save':
            self.complete_save(values, error)
            return
        if error:
            if kind == 'note':
                self.library.release_media(self.history[self.index] if self.index >= 0 else None)
            self.viewer.status.setText(error)
        elif kind == 'initial':
            self.provider, self.release, self.library = result
            from ui_toolkit.qt.documents.protection.private_views import protect_private_view
            protect_private_view(self, self.provider)
            self.check_provider()
        else:
            self.publish_note(values, result)
        self.idle.emit()

    def clear_content(self):
        self.setProperty('workspace_tab_tooltip', None)
        self.setProperty('workspace_tab_dirty', False)
        tabs = self.workspace.document_tabs
        if tabs is not None and self in tabs.documents:
            group = tabs.documents[self]['group']
            group.tabBar().refresh_tab_details(group.indexOf(self))
        self._after_document_save = None
        if self.library is not None:
            self.library.close()
        self.cancel_connections()
        self.clear_document()
        self.history.clear()
        self.index = -1
        self.positions.clear()
        self.folder_pages.clear()
        self.links_tree.clear()
        self.backlinks_tree.clear()

    def retire(self):
        self.locked = True
        self.progress.request_cancel()
        self.clear_content()
        self.setEnabled(False)
        if not self.progress.busy and not self.connections_progress.busy:
            self.close()

    def prepare_close(self):
        if not self.closing and not self.locked and self.document_saving:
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
        self.progress.request_cancel()
        self.cancel_connections()
        if self.text_document is not None:
            self.text_document.operation.request_cancel()
            self.text_document.search.close_panel()
        return (not self.progress.busy and not self.connections_progress.busy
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
        self.closed.emit()
