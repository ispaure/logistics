"""Creating, renaming and moving entries from the desktop Files tree."""

from pathlib import PurePosixPath
from commonUtils.ui import pyside as qt
from ...core.path_changes import PathChange, MutationResult


class EntryCommands:
    """New documents and folders, rename and move, with history and rows kept in step."""

    def selected_parent(self):
        tree = self.search_results if self.panel_tabs.currentWidget() is self.search_panel else self.tree
        item = tree.currentItem()
        if item is None:
            return self.library.root
        path, directory = item.data(0, qt.Qt.ItemDataRole.UserRole)
        parent = path if directory else str(PurePosixPath(path).parent)
        return '' if parent == '.' else parent

    def new_note(self, *args):
        menu = qt.QMenu(self)
        self.populate_new_document_menu(menu)
        if not menu.isEmpty():
            menu.exec(qt.QCursor.pos())
        menu.deleteLater()

    def populate_new_document_menu(self, menu):
        menu.clear()
        if not self.progress.busy and not self.locked and self.library is not None and self.library.supports('create'):
            self.add_document_types(menu, self.selected_parent())

    def add_document_types(self, menu, parent):
        """Add one action per creatable document type to a menu."""
        from commonUtils.ui.appearance.icons import painted_icon
        from feature_registry.application import registry
        from ...core.documents import document_labels
        from ...browser.desktop.icons import ActionArtwork

        labels = document_labels()
        # Notes Library's own types first, then those its sub-features add.
        for extension in ('rmdoc', 'md', 'canvas', 'bettercanvas', *[kind for kind in labels if kind not in
                                                                   ('rmdoc', 'md', 'canvas', 'bettercanvas')]):
            action = menu.addAction(painted_icon(ActionArtwork, 'format_' + extension), labels[extension])
            action.setEnabled(extension != 'rmdoc' or registry.is_feature_enabled('notebooks'))
            action.triggered.connect(lambda checked=False, ext=extension: self.new_entry(extension=ext, parent=parent))

    def add_create_actions(self, menu, *, parent):
        """New folder and New document › <type> for the selected location."""
        if self.library is None or not self.library.supports('create'):
            return
        from commonUtils.ui.appearance.icons import painted_icon
        from ...browser.desktop.icons import ActionArtwork, SeparatedSubmenuStyle

        style = SeparatedSubmenuStyle()
        style.setParent(menu)
        menu.setStyle(style)
        menu.addAction(painted_icon(ActionArtwork, 'folder_add'), 'New Folder…',
                       lambda: self.new_entry(folder=True, parent=parent))
        submenu = menu.addMenu(painted_icon(ActionArtwork, 'file_add'), 'New Document')
        submenu.setStyle(style)
        self.add_document_types(submenu, parent)

    def new_entry(self, *, folder=False, extension='md', parent=None):
        from feature_registry.application import registry
        if extension == 'rmdoc' and not registry.is_feature_enabled('notebooks'):
            self.viewer.status.setText('Enable Notebooks to create Remarkable Documents.')
            return
        if self.progress.busy or self.locked or self.library is None or not self.library.supports('create'):
            return
        from ...core.documents import document_labels
        parent = self.selected_parent() if parent is None else parent
        relative = PurePosixPath(parent or '.').relative_to(self.library.root or '.')
        location = relative.as_posix()
        if location == '.':
            location = PurePosixPath(self.library.root).name or 'Library'
        title = 'New folder' if folder else 'New ' + document_labels()[extension]
        name, accepted = qt.QInputDialog.getText(self, title, f'{"Folder" if folder else "File"} name in {location}')
        if not accepted:
            return
        def create(cancelled):
            if folder:
                return self.library.create_folder(name, parent, cancelled=cancelled)
            if extension == 'rmdoc':
                from features.notebooks.documents.notebook import DESKTOP_MAX_ARCHIVE
                return self.library.create(name, parent, extension=extension, notebook_max_bytes=DESKTOP_MAX_ARCHIVE,
                                           cancelled=cancelled)
            return self.library.create(name, parent, extension=extension, cancelled=cancelled)
        self.mutate(create, created=not folder)

    def import_files(self, folder, paths):
        """Copy external files into the indicated folder without leaving the editor."""
        from ...files.attachments import read_import, save_in_folder
        from ...files.drops import local_link
        from commonUtils.runtime.operations import OperationCancelled
        library = self.library

        def copy(cancelled):
            last = None
            for path in paths:
                try:
                    existing = local_link(library, path)
                    if existing and existing.rpartition('/')[0] == folder:
                        last = existing
                        continue
                    name, data = read_import(library, path, cancelled=cancelled)
                    last = save_in_folder(library, folder, name, data, cancelled=cancelled)
                except (OperationCancelled, OSError, ValueError) as error:
                    if last is None:
                        raise
                    return PathChange(destination=last, reference_errors=(f'Stopped at {path.name}. {error}',))
            return last

        self.mutate(copy, leave=False)

    def move_entry(self, source, destination):
        if self.library is None or not self.library.supports('rename'):
            return
        self.mutate(lambda cancelled: self.library.move_with_change(source, destination, cancelled=cancelled), source=source)

    def rename_tree_entry(self, source, name):
        if name == PurePosixPath(source).name:
            return
        from ...files.operations import renamed_path
        try:
            destination = renamed_path(source, name)
        except ValueError as error:
            self.viewer.status.setText(str(error))
            return
        self.move_entry(source, destination)

    def mutate(self, work, *, source=None, created=False, deleted=None, leave=True, reveal=True):
        if self.progress.busy or self.locked:
            return
        if leave and not self.can_leave_document():
            self.defer_after_save(lambda: self.mutate(work, source=source, created=created,
                                                     deleted=deleted, leave=leave, reveal=reveal))
            return
        folders = set(self.loaded)
        self.remember_position()
        self.cancel_aux()
        self.cancel_connections()
        self.pending = ('mutation', source, deleted, created, reveal)
        self.tree.setEnabled(False)
        self.note_controls.setEnabled(False)
        self.viewer.setEnabled(False)
        def run(report, cancelled):
            result = work(cancelled)
            change = result if isinstance(result, PathChange) else PathChange(source, result, deleted)
            destination = change.destination
            paths = {change.remap(path) for path in folders} | {self.library.root}
            parent = destination.rpartition('/')[0]
            while parent and parent not in paths:
                paths.add(parent)
                parent = parent.rpartition('/')[0]
            from commonUtils.runtime.operations import OperationCancelled
            rows, errors = [], []
            for path in sorted(paths, key=lambda path: (len(PurePosixPath(path).parts), path)):
                if deleted and (path == deleted or path.startswith(deleted + '/')):
                    continue
                try:
                    entries = self.library.folders(path, cancelled=cancelled)
                    pages = self.library.folder_pages(entries, cancelled=cancelled)
                    rows.append((path, (entries, pages)))
                except (OSError, ValueError, OperationCancelled) as error:
                    errors.append(str(error))
            # Once published, retain the new path even if refreshing is cancelled.
            return MutationResult(change, rows, errors, list(change.reference_errors))
        # The worker returns the authoritative destination, including an added .md.
        self.progress.start(run, message='Updating Notes Library…')
