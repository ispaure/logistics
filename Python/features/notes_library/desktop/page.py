"""Dedicated library sessions using the desktop's retained workspace lifecycle."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from shiboken6 import isValid
from commonUtils.ui import pyside as qt
from ui_toolkit.qt.prompts import show_error
from commonUtils.ui.document_host import register_document_host
from desktop.documents.workspace import DocumentsPage


def library_identity(provider, root):
    root = provider.relative(root)
    if not getattr(provider, 'private', False):
        return 'local', str((provider.root / root).resolve())
    connection = getattr(provider, 'connection', None)
    return ('private', str(provider.root), getattr(provider, 'storage_id', None),
            getattr(provider, 'storage_namespace', ''),
            str(getattr(connection, 'package', '')), str(getattr(connection, 'context', '')),
            getattr(connection, 'remote', ''), root)


class NotesLibraryPage(DocumentsPage):
    detached_close_shortcut = False  # The library owns Ctrl+Shift+W.
    detached_title = 'Notes Library: {title}'
    retain_when_disabled = True

    def __init__(self, parent=None):
        super().__init__(lambda: None, parent)
        self.setAccessibleName('Notes Library')
        self.setProperty('navigation_position', 'notes_library')
        self.setProperty('navigation_key', 'feature:notes_library:notes_library.workspace')
        register_document_host(self, destination='notes_library')

    def _make_chooser(self, workspace, window=None):
        from .landing import NotesLibraryLanding
        from feature_registry.application import registry
        panel = NotesLibraryLanding(lambda: self.choose_library(workspace),
                                    lambda row: self.open_recent_library(workspace, row),
                                    lambda path: self.open_folder(workspace, path),
                                    new_library=lambda: self.new_library(workspace))
        panel.set_enabled(registry.is_feature_enabled('notes_library'))
        self._choosers.add(panel)
        return panel

    def _refresh_choosers(self):
        from feature_registry.application import registry
        for panel in tuple(self._choosers):
            if isValid(panel):
                panel.set_enabled(registry.is_feature_enabled('notes_library'))

    def open_recent_library(self, workspace, row):
        """Reopen a recent library at the note last read in it."""
        from feature_registry.application import registry
        if not registry.is_feature_enabled('notes_library') or self.closing:
            return None
        from desktop.documents.catalog import reopen
        return self.launch_document(workspace, lambda parent: reopen(row, parent))

    def open_folder(self, workspace, path):
        """Open a local folder dropped on the start view."""
        from feature_registry.application import registry
        if not registry.is_feature_enabled('notes_library') or self.closing:
            return None
        from services.documents.storage import local_document_provider
        path = Path(path)
        try:
            with self.creation_scope(workspace):
                return self.open_library(lambda: local_document_provider(path), path.name or 'Notes Library')
        except (OSError, ValueError, PermissionError) as error:
            show_error(self, 'Open Library', str(error))

    def new_document_chooser(self, workspace):
        """The shared "+" layout: Open, New, then recent libraries."""
        from feature_registry.application import registry
        if not registry.is_feature_enabled('notes_library') or self.closing:
            return None
        from commonUtils.ui.workspaces.launch_menu import popup_launch_menu
        return popup_launch_menu(self.launch_menu(workspace), workspace)

    def launch_menu(self, workspace):
        from commonUtils.ui.workspaces.launch_menu import LaunchItem, LaunchMenuSpec
        from .landing import recent_libraries, library_name
        def recent():
            for row in recent_libraries():
                root = row['opener']['root']
                local = row['source'].get('type') == 'local'
                yield LaunchItem(library_name(row), lambda row=row: self.open_recent_library(workspace, row),
                                 detail=root if local else f'{row["source"].get("remote", "Encrypted copy")} · {root}')
        return LaunchMenuSpec('Library', open=lambda: self.choose_library(workspace),
                              create=lambda: self.new_library(workspace), recent=recent)

    def new_library(self, workspace):
        """Create a library folder marked with .noteslibrary, as the mobile app does, then open it."""
        from feature_registry.application import registry
        if not registry.is_feature_enabled('notes_library') or self.closing:
            return None
        if not isValid(workspace) or workspace.closing:
            return None
        window = workspace.window()
        location = qt.QFileDialog.getExistingDirectory(window, 'Choose where to create the library')
        if not location:
            return None
        name, ok = qt.QInputDialog.getText(window, 'New Notes Library', 'Library folder name:')
        if not ok or not name.strip():
            return None
        from services.documents.storage import local_document_provider
        from features.notes_library.core.discovery import create_library
        try:
            folder = create_library(local_document_provider(Path(location)), '', name)
        except (OSError, ValueError, PermissionError) as error:
            show_error(window, 'New Notes Library', str(error))
            return None
        return self.open_folder(workspace, Path(location) / folder)

    def choose_library(self, workspace):
        from feature_registry.application import registry
        if not registry.is_feature_enabled('notes_library') or self.closing:
            return None
        return self.launch_document(workspace, self._choose_library_resource)

    def _choose_library_resource(self, parent):
        from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
        choice = choose_editor_resource(parent, 'folder')
        if choice is None:
            return None
        try:
            provider, root = choice.provider, choice.path
            label = Path(root).name or provider.root.name or 'Notes Library'
            return self.open_library(lambda: provider, label, root=root)
        except (OSError, ValueError, PermissionError) as error:
            show_error(parent, 'Open Library', str(error))
        finally:
            choice.close()

    def open_library(self, factory, label, *, root='', remote=False):
        from ..browser.desktop.tabs import TabbedNotesLibrary
        from features.notes_library.core.discovery import local_library
        from feature_registry.application import registry
        if self.closing or not registry.is_feature_enabled('notes_library'):
            raise ValueError('Enable Notes Library to open a library.')
        from commonUtils.ui.resources.picker import ResourceTaskDialog
        from commonUtils.runtime.operations import check_cancelled
        origin = self._creation_workspace
        destination = origin.workspace(self) if origin is not None else self.workspace
        if destination is None:
            return None
        loading = ResourceTaskDialog(destination.window(), 'Opening Notes Library')
        prepared = []
        def prepare(report, cancelled):
            provider = factory()
            release = provider.acquire() if hasattr(provider, 'acquire') else lambda: None
            try:
                check_cancelled(cancelled)
                if remote or not local_library(provider):
                    raise ValueError('Notes Library requires a local copy. Download or sync this folder first.')
                return provider, library_identity(provider, root), release
            except BaseException:
                release()
                raise
        def completed(result, error):
            if loading.operation.cancelled.is_set() or self.closing:
                if result is not None:
                    result[2]()
            elif error:
                prepared.append(ValueError(error))
            elif result is not None:
                prepared.append(result)
            loading.accept()
        loading.operation.completed.connect(completed)
        loading.operation.completed.connect(lambda *_: self.idle.emit())
        loading.operation.start(prepare, message='Opening library storage…')
        try:
            loading.exec()
        finally:
            loading.deleteLater()
        if not prepared:
            return None
        if isinstance(prepared[0], Exception):
            raise prepared[0]
        provider, identity, lease = prepared[0]
        if self.closing or not registry.is_feature_enabled('notes_library'):
            lease()
            raise ValueError('Notes Library is closing or disabled. Reopen it after closing finishes.')
        if origin is not None and origin.workspace(self) is None:
            lease()
            return None
        for window, record in tuple(self.records.items()):
            if (isValid(window) and not record['closed'] and not window.locked and not window.closing
                    and getattr(window, 'library_session_identity', None) == identity):
                if window.library is None and not window.progress.busy:
                    # Failed initial loads hold no draft. Retry with the fresh provider.
                    from commonUtils.ui.document_host import close_document
                    close_document(window)
                    continue
                lease()
                return window if self.present(window) else None
        # Hold the prepared provider until the library's asynchronous acquisition.
        def release():
            nonlocal lease
            callback, lease = lease, lambda: None
            callback()
        try:
            window = TabbedNotesLibrary(lambda: provider, label, remote=remote, root=root)
            window.library_session_identity = identity
            def acquired():
                if not window.progress.busy:
                    window.idle.disconnect(acquired)
                    release()
            window.idle.connect(acquired)
            window.destroyed.connect(release)
            if self.present(window):
                return window
            release()
            window.close()
            return None
        except BaseException:
            release()
            raise
