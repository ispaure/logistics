"""Retained, dockable Git repository panes using the shared workspace."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.ui import pyside as qt
from commonUtils.ui.workspaces.launch_menu import popup_launch_menu
from commonUtils.ui.workspaces.workspace import Workspace
from commonUtils.ui.workspaces.workspace_policy import WorkspacePolicy
from ..config.preferences import Preferences
from .repository_view import RepositoryView


class GitPage(qt.QWidget):
    idle = qt.Signal()
    feature_settings_requested = qt.Signal(str)

    def __init__(self, parent=None, *, preferences_path=None):
        super().__init__(parent)
        self.setProperty('navigation_position', 'workspace')
        self.setProperty('navigation_order', 20)
        self.preferences = Preferences(preferences_path)
        self.working_file_opener = None
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.workspace = Workspace(self._create_view, self, dock_group=self, new_view=self._repository_menu,
            policy=WorkspacePolicy(show_single_tab_in_detached=False, detached_title='Git: {title}'))
        layout.addWidget(self.workspace)
        self.workspace.add_view((self.preferences.last_repository or None) if self.preferences.options['restore_windows'] else None)

    def _repository_menu(self, workspace):
        view = workspace.active_view
        if view is None and workspace.docks:
            view = workspace.docks[0].widget()
        if view is None:
            view = workspace.add_view()
        if view is not None and not view.busy and not view.closing:
            return popup_launch_menu(self.launch_menu(view), workspace)

    def launch_menu(self, view):
        """The shared "+" layout: Open, Init, Clone, then remembered repositories."""
        from commonUtils.ui.workspaces.launch_menu import LaunchItem, LaunchMenuSpec
        def recent():
            for entry in view.preferences.repositories:
                path = Path(entry['path']).expanduser()
                yield LaunchItem(path.name or str(path), lambda path=path: view.open_repository(path),
                                 detail=str(path), pinned=bool(entry['pinned']), available=path.is_dir())
        actions = [('Manage bookmarks…', view.manage_repositories)]
        if hasattr(view, 'application_settings_dialog'):
            actions.append(('Git preferences', view.application_settings_dialog))
        return LaunchMenuSpec('Repository', open=view.open_dialog, create=view.init_dialog,
                              create_title='Init Repository…', clone=view.clone_dialog, recent=recent,
                              more=view.manage_repositories, actions=actions)

    def _create_view(self, path):
        view = RepositoryView(preferences=self.preferences, restore_last=False)
        view.working_file_opener = lambda path: bool(self.working_file_opener and self.working_file_opener(path))
        def open_from_view(path):
            dock = self._dock(view)
            if dock is not None:
                return self.open_repository(path, dock.workspace)
        view.repository_opener = open_from_view
        view.menu_controls.menus['File'].addSeparator()
        view.menu_controls.add('File', 'Close Repository Tab', lambda: self.close_view(view))
        from ui_toolkit.qt.documents.tab_paths import local_tab_actions, local_tab_path
        view.workspace_tab_actions = lambda: local_tab_actions(lambda: local_tab_path(view.path), view)
        view.idle.connect(self.idle)
        view.feature_settings_requested.connect(self.feature_settings_requested)
        if path is not None:
            view.open_repository(path)
        return view

    def _dock(self, view):
        return next((dock for dock in self.workspace.all_docks if dock.widget() is view), None)

    def close_view(self, view):
        dock = self._dock(view)
        return dock.close() if dock is not None else False

    def open_repository(self, path, destination=None):
        path = Path(path).expanduser().resolve()
        destination = destination or self.workspace
        for dock in destination.docks:
            view = dock.widget()
            if view.path == path or view.requested_path == path:
                dock.show()
                destination.activate_tab(dock)
                if view.path is None and not view.busy:
                    view.open_repository(path)
                return view
        current = destination.active_view
        if current is not None and current.path is None and not current.busy and not current.requested_path:
            current.open_repository(path)
            return current
        return destination.add_view(path)

    def can_close(self):
        from commonUtils.ui.document_host import CloseOutcome
        return self.workspace.preflight_close() is CloseOutcome.ACCEPTED

    def prepare_close(self):
        return self.workspace.prepare_close()
