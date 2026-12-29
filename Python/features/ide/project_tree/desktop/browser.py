"""Project tree wrapper around the shared lazy filesystem model."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from functools import lru_cache
from itertools import chain
from pathlib import Path
import os
import sys
from subprocess import SubprocessError
from commonUtils.ui import pyside as qt
from commonUtils.ui import desktop_actions
from commonUtils.ui.entry_views import configure_file_tree
from commonUtils.ui.file_browser.index_watcher import create_macos_watcher
from commonUtils.ui.file_browser.model import BrowserFileSystemModel, ByteSortModel, use_basic_file_icons
from commonUtils.filesystem.transfers import validate_name
from features.ide.projects.registrations import ProjectFolderRoles, is_excluded
from features.ide.projects.desktop.structure import excluded_row_color, folder_icon, path_color


class ProjectTree(qt.QTreeView):
    """Paint BackgroundRole across the whole row, beneath branches and items.

    The application stylesheet styles ``QAbstractItemView::item``, which makes
    Qt ignore the model's BackgroundRole for excluded rows.
    """

    def drawRow(self, painter, option, index):
        brush = index.siblingAtColumn(0).data(qt.Qt.ItemDataRole.BackgroundRole)
        if brush is not None and not self.selectionModel().isSelected(index):
            painter.fillRect(qt.QRect(0, option.rect.top(), self.viewport().width(),
                                      option.rect.height()), brush)
        super().drawRow(painter, option, index)


class ProjectFilter(ByteSortModel):
    def __init__(self, project, filesystem, parent):
        super().__init__(filesystem, parent)
        self.project = project
        self.browser = parent
        self.query = ''
        self.git_changes = {}
        self.unsaved_paths = set()
        self._path = lru_cache(maxsize=4096)(Path)
        self.update_folder_roles()

    def update_folder_roles(self):
        self.folder_roles = ProjectFolderRoles(self.project.root, self.project.source_paths,
                                               self.project.excluded_paths, self.project.excluded_patterns)
        self._marked_folder = lru_cache(maxsize=2048)(self.folder_roles.marked)
        self._folder_status = lru_cache(maxsize=2048)(self.folder_roles.status)
        self._relative = lru_cache(maxsize=4096)(self._project_relative)

    def _project_relative(self, path):
        try:
            return path.relative_to(self.folder_roles.root)
        except ValueError:
            return None

    data_roles = frozenset({qt.Qt.ItemDataRole.ForegroundRole, qt.Qt.ItemDataRole.ToolTipRole,
                            qt.Qt.ItemDataRole.DecorationRole, qt.Qt.ItemDataRole.BackgroundRole})

    def data(self, index, role=qt.Qt.ItemDataRole.DisplayRole):
        if index.isValid() and index.column() == 0 and role in (
                qt.Qt.ItemDataRole.ForegroundRole, qt.Qt.ItemDataRole.ToolTipRole,
                qt.Qt.ItemDataRole.DecorationRole, qt.Qt.ItemDataRole.BackgroundRole):
            model = self.sourceModel()
            source = self.mapToSource(index)
            path = self._path(model.filePath(source))
            is_dir = model.isDir(source)
            if role != qt.Qt.ItemDataRole.ToolTipRole:
                # Folders never take Git colors. Every folder uses the Notes
                # Library artwork; a marked source tints only its own icon, and
                # exclusions tint the icon and name at every depth on a
                # highlighted row.
                marked = self._marked_folder(path) if is_dir else ''
                if marked == 'Excluded' or (is_dir and role == qt.Qt.ItemDataRole.DecorationRole):
                    palette = self.browser.tree.palette()
                    background = excluded_row_color(palette) if marked == 'Excluded' else None
                    if role == qt.Qt.ItemDataRole.DecorationRole:
                        return folder_icon(marked, palette, background)
                    if role == qt.Qt.ItemDataRole.BackgroundRole:
                        return qt.QBrush(background)
                    return path_color(marked, palette, background)
                if is_dir or role != qt.Qt.ItemDataRole.ForegroundRole:
                    return super().data(index, role)
            folder_status = self._folder_status(path) if is_dir else ''
            status = self.git_changes.get(path)
            if status is None:
                # Git reports ignored directories once, without enumerating
                # their contents. Only that status inherits down the tree.
                for parent in path.parents:
                    if not parent.is_relative_to(self.folder_roles.root):
                        break
                    if self.git_changes.get(parent, (None,))[0] == 'ignored':
                        status = self.git_changes[parent]
                        break
            if path in self.unsaved_paths:
                status = (status[0], status[1] + '; unsaved changes') if status else ('modify', 'Unsaved changes')
            if status:
                if role == qt.Qt.ItemDataRole.ForegroundRole:
                    from features.ide.project_tree.desktop.git_status import COLORS
                    return qt.QBrush(qt.QColor(COLORS[status[0]]))
                prefix = 'Git: ' if status[0] == 'ignored' or path in self.git_changes else ''
                return '\n'.join(part for part in (str(path), folder_status, prefix + status[1]) if part)
            if folder_status:
                return f'{path}\n{folder_status}'
        return super().data(index, role)

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and index.column() == 0:
            path = self._path(self.sourceModel().filePath(self.mapToSource(index)))
            relative = self._relative(path)
            if relative is not None and relative.parts and not self.browser.rename_blocked(path):
                return flags | qt.Qt.ItemFlag.ItemIsEditable
        return flags & ~qt.Qt.ItemFlag.ItemIsEditable

    def setData(self, index, value, role=qt.Qt.ItemDataRole.EditRole):
        if role != qt.Qt.ItemDataRole.EditRole:
            return super().setData(index, value, role)
        browser = self.browser
        path = browser.path(index)
        if path == self.project.root or not path.is_relative_to(self.project.root) or browser.rename_blocked(path):
            browser.rename_error(path)
            return False
        source = self.mapToSource(index)
        try:
            target = path.with_name(value)
        except ValueError:
            target = None  # The shared filename validator supplies the error.
        occupied = set(getattr(browser.workspace, 'documents', {})) | set(getattr(browser.workspace, 'pending_opens', {}))
        if target is not None and target != path and any(p.is_relative_to(target) and not p.is_relative_to(path) for p in occupied):
            browser.workspace.error('The new name is already open in the IDE. Close that file first.')
            return False
        browser.model.setReadOnly(False)
        try:
            renamed = browser.model.setData(source, value, role)
        finally:
            browser.model.setReadOnly(True)
        return renamed

    def filterAcceptsRow(self, row, parent):
        model = self.sourceModel()
        index = model.index(row, 0, parent)
        path = self._path(model.filePath(index))
        rules = self.folder_roles
        relative = self._relative(path)
        if relative is None:
            return True
        if not relative.parts:
            return True
        hidden = model.fileInfo(index).isHidden()
        if model.isDir(index):
            return not hidden or self._folder_status(path) == 'Excluded'
        return (not hidden and self.query.casefold() in path.name.casefold()
                and not is_excluded(relative, rules.exclusions, rules.patterns))


class ProjectBrowser(qt.QWidget):
    opened = qt.Signal(object)
    changed = qt.Signal()

    def __init__(self, project, workspace):
        super().__init__(workspace)
        self.project, self.workspace = project, workspace
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 2, 0)
        layout.setSpacing(2)
        self.filter = qt.QLineEdit()
        self.filter.setPlaceholderText('Filter visible filenames…')
        layout.addWidget(self.filter)
        self.model = BrowserFileSystemModel(self)
        self.model.setReadOnly(True)
        if sys.platform == 'win32':
            use_basic_file_icons(self.model)
        else:
            self.model.setOption(qt.QFileSystemModel.Option.DontUseCustomDirectoryIcons)
        # Excluded folders can have hidden names, such as .git or .venv.
        self.model.setFilter(self.model.filter() | qt.QDir.Filter.Hidden)
        self.proxy = ProjectFilter(project, self.model, self)
        self.proxy.sort(0, qt.Qt.SortOrder.AscendingOrder)
        self.tree = ProjectTree()
        configure_file_tree(self.tree)
        from commonUtils.ui.appearance.styling import bind_font
        bind_font(self.tree, 'browser')
        self.tree.setModel(self.proxy)
        from commonUtils.ui.file_browser.editing import FilenameDelegate
        self.tree.setItemDelegate(FilenameDelegate(self.tree))
        self.tree.setEditTriggers(qt.QAbstractItemView.EditTrigger.SelectedClicked
                                  | qt.QAbstractItemView.EditTrigger.EditKeyPressed)
        self.rename_keys = []
        for key in (('F2', 'Return') if sys.platform == 'darwin' else ('F2',)):
            shortcut = qt.QShortcut(qt.QKeySequence(key), self.tree)
            shortcut.setContext(qt.Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(lambda: self.rename(self.path()))
            self.rename_keys.append(shortcut)
        self.model.edit_failed.connect(getattr(workspace, 'error', lambda message: None))
        for column in (1, 2, 3):
            self.tree.hideColumn(column)
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.menu)
        self.tree.doubleClicked.connect(self.activate)
        self.expanded_paths = set()
        self.pending_expansion = set()
        self.pending_selection = None
        self.folder_watch = create_macos_watcher(self)
        if self.folder_watch is not None:
            self.changed_folders = set()
            self.folder_timer = qt.QTimer(self)
            self.folder_timer.setSingleShot(True)
            self.folder_timer.setInterval(80)
            self.folder_timer.timeout.connect(self.refresh_watched_folders)
            self.folder_watch.directoryChanged.connect(self.folder_changed)
        self.model.fileRenamed.connect(self.renamed)
        self.tree.selectionModel().currentChanged.connect(self.selection_changed)
        self.tree.expanded.connect(self.expanded)
        self.tree.collapsed.connect(self.collapsed)
        self.model.directoryLoaded.connect(self.restore_expansion)
        layout.addWidget(self.tree)
        qt.connect_search(self.filter, self.filter_changed, pass_text=True)
        self.reset_root(refresh_roles=False)
        from features.ide.project_tree.desktop.git_status import ProjectGitStatus
        self.git_status = ProjectGitStatus(self)

    def reset_root(self, *, refresh_roles=True):
        if refresh_roles:
            self.proxy.update_folder_roles()
        root = self.proxy.folder_roles.root
        self.model.setRootPath(str(root))
        self.proxy.invalidateFilter()
        index = self.proxy.mapFromSource(self.model.index(str(root)))
        if self.tree.rootIndex() != index:
            self.tree.setRootIndex(index)
        self.tree.setEnabled(root.is_dir())
        self.tree.viewport().update()
        self.sync_folder_watches()
        if hasattr(self, 'git_status'):
            self.git_status.refresh()

    def refresh_unsaved(self):
        documents = getattr(self.workspace, 'documents', {})
        self.proxy.unsaved_paths = {path for path, doc in documents.items() if doc.document().isModified()}
        self.tree.viewport().update()

    def showEvent(self, event):
        super().showEvent(event)
        self.git_status.refresh()

    def renamed(self, directory, old_name, new_name):
        old, new = Path(directory) / old_name, Path(directory) / new_name
        retarget = getattr(self.workspace, 'retarget_documents', None)
        if callable(retarget):
            retarget(old, new)
        def updated(value):
            path = Path(value)
            return str(new / path.relative_to(old)) if path.is_relative_to(old) else value
        self.expanded_paths = {updated(path) for path in self.expanded_paths}
        self.pending_expansion = {updated(path) for path in self.pending_expansion}
        if self.pending_selection:
            self.pending_selection = updated(self.pending_selection)
        self.proxy.invalidateFilter()
        self.tree.viewport().update()
        self.sync_folder_watches()
        self.git_status.refresh()
        self.changed.emit()

    def filter_changed(self, value):
        self.proxy.query = value
        self.proxy.invalidateFilter()
        self.changed.emit()

    def path(self, index=None):
        index = index if index is not None else self.tree.currentIndex()
        return Path(self.model.filePath(self.proxy.mapToSource(index))) if index.isValid() else self.project.root

    def activate(self, index):
        path = self.path(index)
        if path.is_file():
            self.opened.emit(path)

    def locate(self, path):
        self.filter.clear()
        index = self.proxy.mapFromSource(self.model.index(str(path)))
        parent = index.parent()
        while parent.isValid():
            self.tree.expand(parent)
            parent = parent.parent()
        self.tree.setCurrentIndex(index)
        self.tree.scrollTo(index)

    def menu(self, position):
        menu = self.build_menu(position)
        menu.exec(self.tree.viewport().mapToGlobal(position))
        menu.deleteLater()

    def build_menu(self, position):
        from commonUtils.ui.menus import menu_group
        index = self.tree.indexAt(position)
        path = self.path(index)
        item = index.isValid() and path != self.project.root
        menu = qt.QMenu(self)
        with menu_group(menu):
            if item and path.is_file():
                menu.addAction('Open', lambda: self.opened.emit(path))
        with menu_group(menu):
            # New entries go inside a folder, or beside a file.
            menu.addAction('New File…', lambda: self.create(path, False))
            menu.addAction('New Folder…', lambda: self.create(path, True))
        with menu_group(menu):
            menu.addAction('Copy Path', lambda: self.copy_path(path))
            if item:
                menu.addAction('Copy Relative Path', lambda: self.copy_path(path, relative=True))
        if item:
            with menu_group(menu):
                menu.addAction('Rename', lambda: self.rename(path))
        with menu_group(menu):
            menu.addAction(desktop_actions.reveal_label(), lambda: self.reveal(path))
            if not item:
                menu.addAction('Refresh', self.reset_root)
        if item:
            with menu_group(menu):
                menu.addAction('Delete…', lambda: self.delete(path))
        return menu

    def copy_path(self, path, *, relative=False):
        text = path.relative_to(self.project.root).as_posix() if relative else str(path)
        qt.QApplication.clipboard().setText(text)

    def create(self, path, folder):
        name, ok = qt.QInputDialog.getText(self, 'Create folder' if folder else 'Create file', 'Name')
        if not ok:
            return
        try:
            validate_name(name)
            target = (path if path.is_dir() else path.parent) / name
            if folder:
                target.mkdir()
            else:
                with target.open('xb'):
                    pass
                self.opened.emit(target)
        except (OSError, ValueError) as error:
            self.workspace.error(error)
        else:
            self.git_status.invalidate()

    def affected(self, path, paths=None):
        if paths is None:
            paths = set(getattr(self.workspace, 'documents', {})) | set(getattr(self.workspace, 'pending_opens', {}))
        if not paths:
            return []
        # Paint asks once per visible row; resolve each path once per event turn.
        resolved = self.__dict__.setdefault('_resolved_this_turn', {})
        if not resolved:
            qt.QTimer.singleShot(0, self, resolved.clear)
        if path not in resolved:
            resolved[path] = path.resolve()
        target = resolved[path]
        # A string prefix matches Path.parents (normcase keeps Windows rules).
        prefix = os.path.normcase(str(target)).rstrip(os.sep) + os.sep
        return [p for p in paths if p == target or os.path.normcase(str(p)).startswith(prefix)]

    def reveal(self, path):
        try:
            desktop_actions.reveal(path)
        except (OSError, RuntimeError, SubprocessError) as error:
            self.workspace.error(error)

    def rename(self, path):
        if path == self.project.root:
            return
        if self.rename_blocked(path):
            self.rename_error(path)
            return
        def edit():
            if self.rename_blocked(path):
                self.rename_error(path)
                return
            if not (path.exists() or path.is_symlink()):
                return
            self.locate(path)
            self.tree.setFocus()
            self.tree.edit(self.tree.currentIndex())
        qt.QTimer.singleShot(0, self, edit)

    def rename_error(self, path):
        self.workspace.error(self.rename_block_reason(path) or 'The project root cannot be renamed here.')

    def rename_blocked(self, path):
        return bool(self.rename_block_reason(path))

    def rename_block_reason(self, path):
        pending = getattr(self.workspace, 'pending_opens', {})
        documents = getattr(self.workspace, 'documents', {})
        if self.affected(path, pending):
            return 'Wait for affected files to finish opening, then retry rename.'
        autosaving = [p for p, document in documents.items()
                      if getattr(getattr(getattr(document, 'buffer', None), 'autosave', None), 'busy', False)]
        if self.affected(path, autosaving):
            return 'Wait for affected autosaves to finish, then retry rename.'
        page = getattr(self.workspace, 'host_page', None)
        for other in getattr(page, 'views', ()):
            if other is self.workspace:
                continue
            if other.project.root.is_relative_to(path) or any(
                    p.is_relative_to(path) for p in chain(other.documents, other.pending_opens)):
                return 'Close the affected files or project in the other IDE project before renaming.'
        return ''

    def delete(self, path):
        if path == self.project.root:
            return
        if self.affected(path):
            self.workspace.error('Close the affected files before deleting this file or folder.')
            return
        if qt.QMessageBox.question(self, 'Delete permanently?', f'{path}\nOnly files and empty folders can be deleted here.',
                qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.Cancel,
                qt.QMessageBox.StandardButton.Cancel) != qt.QMessageBox.StandardButton.Yes:
            return
        try:
            # The confirmation dialog runs an event loop: a queued open may have
            # completed while it was displayed.
            if self.affected(path):
                self.workspace.error('Close the affected files before deleting this file or folder.')
                return
            if path.is_dir() and not path.is_symlink():
                path.rmdir()
            else:
                path.unlink()
        except OSError as error:
            self.workspace.error(error)
        else:
            self.git_status.invalidate()

    def sync_folder_watches(self):
        if self.folder_watch is None:
            return
        root = self.project.root
        desired = {path for path in self.expanded_paths if Path(path) != root
                   and Path(path).is_relative_to(root) and Path(path).is_dir()}
        existing = set(self.folder_watch.directories())
        if existing - desired:
            self.folder_watch.removePaths(sorted(existing - desired))
        if desired - existing:
            self.folder_watch.addPaths(sorted(desired - existing))

    def folder_changed(self, path):
        self.changed_folders.add(path)
        self.git_status.invalidate()
        if not self.folder_timer.isActive():
            self.folder_timer.start()

    def refresh_watched_folders(self):
        paths, self.changed_folders = self.changed_folders, set()
        root = self.model.rootPath()
        # Use the lazy model's existing nodes and re-list only the affected
        # expanded folders. Qt's macOS notifications can leave their rows stale.
        with qt.QSignalBlocker(self.model):
            for path in sorted(paths & self.expanded_paths):
                if Path(path).is_dir() and Path(path).is_relative_to(root):
                    self.model.setRootPath(path)
                    self.model.setRootPath(root)
                    self.model.setRootPath(path)
            self.model.setRootPath(root)
        self.sync_folder_watches()

    def expanded(self, index):
        self.expanded_paths.add(str(self.path(index)))
        self.sync_folder_watches()
        self.changed.emit()

    def collapsed(self, index):
        self.expanded_paths.discard(str(self.path(index)))
        self.pending_expansion.discard(str(self.path(index)))
        self.sync_folder_watches()
        self.changed.emit()

    def selection_changed(self, current, previous):
        if current.isValid():
            self.pending_selection = None
        self.changed.emit()

    def restore_expansion(self, *args):
        for path in list(self.pending_expansion):
            index = self.proxy.mapFromSource(self.model.index(path))
            if index.isValid():
                self.tree.expand(index)
                self.pending_expansion.discard(path)
        if self.pending_selection:
            index = self.proxy.mapFromSource(self.model.index(self.pending_selection))
            if index.isValid():
                self.tree.setCurrentIndex(index)
                self.pending_selection = None

    def state(self):
        return {'expanded': sorted(self.expanded_paths | self.pending_expansion), 'filter': self.filter.text(),
                'selected': self.pending_selection or str(self.path())}

    def restore(self, state):
        if not isinstance(state, dict):
            return
        self.filter.setText(state.get('filter', '') if isinstance(state.get('filter', ''), str) else '')
        expanded = state.get('expanded', [])
        if isinstance(expanded, list):
            self.pending_expansion = {p for p in expanded[:1000] if isinstance(p, str)}
            self.restore_expansion()
        selected = state.get('selected')
        if isinstance(selected, str):
            self.pending_selection = selected
            self.restore_expansion()
