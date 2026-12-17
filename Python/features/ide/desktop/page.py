"""Project registration, retained tabs and application close participation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from shiboken6 import isValid
from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.status_line import StatusLine
from ui_toolkit.qt.prompts import confirm, show_error
from features.ide.projects.registrations import Project, ProjectStore
from commonUtils.ui.workspaces import workspace_checkpoint
from features.ide.projects.layout_checkpoint import opaque_id
from commonUtils.ui.workspaces.workspace import Workspace
from commonUtils.ui.workspaces.workspace_policy import WorkspacePolicy


class IDEPage(qt.QWidget):
    idle = qt.Signal()
    detached_restore_changed = qt.Signal(bool)

    def __init__(self, parent=None, *, store_path=None):
        super().__init__(parent)
        self.setProperty('navigation_position', 'workspace')
        self.setProperty('navigation_order', 19)
        self.store = ProjectStore(store_path)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._closing_approved = False
        self.workspace = Workspace(self._create_project, self, dock_group=self,
            policy=WorkspacePolicy(show_single_tab_in_detached=False, detached_title='IDE: {title}'),
            new_view=self.project_menu, setup_container=self.setup_container)
        self.setup_container(self.workspace)
        layout.addWidget(self.workspace, 1)
        self.workspace.set_empty_content('Open or reopen a project with +.')
        self.status = StatusLine(self.store.error or '')
        self.status.setWordWrap(True)
        self.status.setVisible(bool(self.store.error))
        layout.addWidget(self.status)
        self.timer = qt.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(800)
        self.timer.timeout.connect(self.persist)
        self._restoring_layout = True
        self._unopened = set()
        if self.store.topology is None:
            for identity in self.store.open_ids:
                self.open_project(self.store.projects[identity])
        else:
            projects = {opaque_id(identity): self.store.projects[identity] for identity in self.store.open_ids}
            def open_saved(destination, view_id, resource_id):
                view = self.open_project(projects[resource_id], destination)
                return self.dock_for(view) if view is not None else None
            self._unopened = workspace_checkpoint.restore(self.workspace, self.store.topology, open_saved,
                                                         detached=self.store.restore_detached)
        self._restoring_layout = False
        for dock in self.workspace.all_docks:
            if dock.widget().project.id == self.store.active_id:
                dock.workspace.activate_tab(dock)

    def setup_container(self, workspace):
        workspace.close_action.setEnabled(False)  # Ctrl+W closes the active file.
        workspace.close_container_shortcut = False  # The project owns Ctrl+Shift+W.
        if workspace.is_detached:
            workspace.window().installEventFilter(self)
        workspace.active_changed.connect(self.changed)
        workspace.tabs_changed.connect(self.changed)

    @property
    def views(self):
        return [dock.widget() for dock in self.workspace.all_docks]

    def dock_for(self, view):
        return next((dock for dock in self.workspace.all_docks if dock.widget() is view), None)

    def project_menu(self, workspace):
        """The shared "+" layout: Open, New, then registered projects."""
        from commonUtils.ui.workspaces.launch_menu import LaunchItem, LaunchMenuSpec, popup_launch_menu
        def recent():
            for project in reversed(list(self.store.projects.values())):  # Newest registration first.
                yield LaunchItem(project.name, lambda project=project: self.open_project(project, workspace),
                                 detail=str(project.root), available=project.root.is_dir())
        spec = LaunchMenuSpec('Project', open=lambda: self.register_project(workspace),
                              create=lambda: self.new_project(workspace), recent=recent,
                              recent_title='Projects', more=lambda: self.reopen(workspace))
        return popup_launch_menu(spec, workspace)

    def set_restore_detached(self, enabled):
        self.store.restore_detached = enabled
        self.detached_restore_changed.emit(enabled)
        self.changed()

    def eventFilter(self, watched, event):
        if event.type() in (qt.QEvent.Type.Move, qt.QEvent.Type.Resize) and watched.isVisible():
            self.changed()
        return super().eventFilter(watched, event)

    def changed(self, *args):
        self._closing_approved = False
        self.timer.start()

    def persist(self):
        if self._restoring_layout or self.workspace.transferring:
            return False
        self._unopened.difference_update(opaque_id(view.project.id) for view in self.views)
        if self._unopened:
            self.status.setText('Workspace preserved. Reopen the unavailable project to resume layout saving.')
            self.status.show()
            return False
        views = self.views
        self.store.open_ids = [view.project.id for view in views]
        focus = qt.QApplication.focusWidget()
        current = next((view for view in views if focus is not None and view.isAncestorOf(focus)), None)
        if current is None:
            window = qt.QApplication.activeWindow()
            current = next((w.workspace.active_view for w in self.workspace.detached_windows
                            if isValid(w) and w is window), None)
        if current is None and self.store.active_id in self.store.open_ids and not self.isVisible():
            current = next(view for view in views if view.project.id == self.store.active_id)
        current = current or self.workspace.active_view or next(iter(views), None)
        self.store.active_id = current.project.id if current else None
        for view in self.views:
            view.project.layout = view.state()
        try:
            def identify(view):
                key = opaque_id(view.project.id)
                return key, key
            self.store.topology = workspace_checkpoint.capture(self.workspace, identify)
            self.store.save()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            self.status.show()
            return False
        return True

    def open_project(self, project, destination=None):
        if destination is not None and (not isValid(destination) or destination.closing):
            return None
        for dock in self.workspace.all_docks:
            if dock.widget().project.id == project.id:
                if destination is not None and dock.workspace is not destination:
                    if not destination.adopt(dock):
                        return None
                dock.workspace.activate_tab(dock)
                dock.window().raise_()
                return dock.widget()
        view = (destination or self.workspace).add_view(project)
        if view is not None:
            self.dock_for(view).installEventFilter(self)
        return view

    def open_registered_file(self, path):
        """Open in the most specific registered root, including closed projects."""
        from pathlib import Path
        path = Path(path).expanduser().resolve()
        matches = [project for project in self.store.projects.values()
                   if path.is_relative_to(project.root)]
        if not matches:
            return False
        project = max(matches, key=lambda project: len(project.root.parts))
        view = self.open_project(project)
        if view is None:
            return False
        view.open_path(path)
        return True

    def _create_project(self, project):
        from features.ide.desktop.workspace import ProjectWorkspace
        view = ProjectWorkspace(project, self)
        view.host_page = self
        view.changed.connect(self.changed)
        view.idle.connect(self.idle)
        view.install_project_menu(self)
        self.changed()
        return view

    def edit_project(self, project, parent=None):
        from features.ide.projects.desktop.settings import ProjectSettings

        dialog = ProjectSettings(project, parent or self)
        try:
            if dialog.exec() != qt.QDialog.DialogCode.Accepted:
                return False
            dialog.apply_to(project)
            return True
        finally:
            dialog.deleteLater()

    def register_project(self, destination=None):
        from pathlib import Path
        root = qt.QFileDialog.getExistingDirectory(destination.window() if destination else self, 'Register existing project directory')
        if not root:
            return
        for project in self.store.projects.values():
            if project.root == Path(root).resolve():
                self.open_project(project, destination)
                return
        project = Project(Path(root).name, root)
        if self.edit_project(project, destination.window() if destination else self):
            self.store.projects[project.id] = project
            self.open_project(project, destination)

    def new_project(self, destination=None):
        """Create an empty project folder, then register it like an existing one."""
        from pathlib import Path
        parent = destination.window() if destination else self
        location = qt.QFileDialog.getExistingDirectory(parent, 'Choose where to create the project')
        if not location:
            return None
        name, ok = qt.QInputDialog.getText(parent, 'New project', 'Project folder name:')
        name = name.strip()
        if not ok or not name:
            return None
        root = Path(location) / name
        if name.startswith('.') or Path(name).name != name:
            show_error(parent, 'New project', 'Choose a folder name without slashes or a leading dot.')
            return None
        try:
            root.mkdir()
        except OSError as error:
            show_error(parent, 'New project', f'Could not create {root}: {error}')
            return None
        project = Project(name, str(root))
        if not self.edit_project(project, parent):
            try:
                root.rmdir()  # Only the empty folder this call created.
            except OSError:
                pass
            return None
        self.store.projects[project.id] = project
        return self.open_project(project, destination)

    def reopen(self, destination=None):
        projects = list(self.store.projects.values())
        labels = [f'{p.name} — {p.root} [{p.id[:8]}]' for p in projects]
        value, ok = qt.QInputDialog.getItem(destination.window() if destination else self, 'Reopen project', 'Registered projects', labels, 0, False)
        if ok and value in labels:
            self.open_project(projects[labels.index(value)], destination)

    def settings(self, view=None):
        view = view or self.workspace.active_view
        if view and self.edit_project(view.project, view.window()):
            view.reset_root()
            view.title_changed.emit(view.project.name)
            self.changed()

    def close_project(self, view=None):
        view = view or self.workspace.active_view
        dock = self.dock_for(view)
        if dock is None:
            return False
        return dock.close()

    def remove_registration(self, view=None):
        view = view or self.workspace.active_view
        if view and confirm(self, 'Remove registration?',
                f'Remove {view.project.name} from IDE? No project files will be deleted.'):
            identity = view.project.id
            if self.close_project(view):
                del self.store.projects[identity]
                self.persist()

    def can_close(self):
        from commonUtils.ui.document_host import CloseOutcome
        self._closing_approved = self.workspace.preflight_close() is CloseOutcome.ACCEPTED
        return self._closing_approved

    def prepare_close(self):
        if not self._closing_approved and not self.can_close():
            return False
        self.timer.stop()
        self.persist()
        return self.workspace.prepare_close()
