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
        if self.progress.busy or self.locked or self.library is None or not self.library.supports('create'):
            return
        menu = qt.QMenu(self)
        self.add_document_types(menu)
        menu.exec(qt.QCursor.pos())

    def add_document_types(self, menu):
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
            action.triggered.connect(lambda checked=False, ext=extension: self.new_entry(extension=ext))

    def add_create_actions(self, menu):
        """New folder and New document › <type> for the selected location."""
        if self.library is None or not self.library.supports('create'):
            return
        from commonUtils.ui.appearance.icons import painted_icon
        from ...browser.desktop.icons import ActionArtwork, SeparatedSubmenuStyle

        style = SeparatedSubmenuStyle()
        style.setParent(menu)
        menu.setStyle(style)
        menu.addAction(painted_icon(ActionArtwork, 'folder_add'), 'New Folder…', lambda: self.new_entry(folder=True))
        submenu = menu.addMenu(painted_icon(ActionArtwork, 'file_add'), 'New Document')
        submenu.setStyle(style)
        self.add_document_types(submenu)

    def new_entry(self, *, folder=False, extension='md'):
        from feature_registry.application import registry
        if extension == 'rmdoc' and not registry.is_feature_enabled('notebooks'):
            self.viewer.status.setText('Enable Notebooks to create Remarkable Documents.')
            return
        if self.progress.busy or self.locked or self.library is None or not self.library.supports('create'):
            return
        from ...core.documents import document_labels
        title = 'New folder' if folder else 'New ' + document_labels()[extension]
        name, accepted = qt.QInputDialog.getText(self, title, 'Folder name' if folder else 'File name')
        if not accepted:
            return
        parent = self.selected_parent()
        if not folder:
            known = {path for path, item in self.items.items() if item.data(0, qt.Qt.ItemDataRole.UserRole)[1]}
            folders = sorted(set(self.loaded) | known | {self.library.root, parent})
            labels = ['./' if folder == self.library.root else str(PurePosixPath(folder).relative_to(self.library.root or '.')) + '/' for folder in folders]
            selected, accepted = qt.QInputDialog.getItem(self, 'Save inside Notes Library',
                'Library folder (choose or enter a relative path)', labels, folders.index(parent), True)
            if not accepted:
                return
            try:
                parent = (folders[labels.index(selected)] if selected in labels
                          else self.library.contained(str(PurePosixPath(self.library.root) / selected)))
            except ValueError as error:
                self.viewer.status.setText(str(error))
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

    def mutate(self, work, *, source=None, created=False, deleted=None, leave=True):
        if self.progress.busy or self.locked:
            return
        if leave and not self.can_leave_document():
            self.defer_after_save(lambda: self.mutate(work, source=source, created=created,
                                                     deleted=deleted, leave=leave))
            return
        folders = set(self.loaded)
        self.remember_position()
        self.cancel_aux()
        self.cancel_connections()
        self.pending = ('mutation', source, deleted, created)
        self.tree.setEnabled(False)
        self.note_controls.setEnabled(False)
        self.viewer.setEnabled(False)
        def run(report, cancelled):
            result = work(cancelled)
            change = result if isinstance(result, PathChange) else PathChange(source, result, deleted)
            destination = change.destination
            paths = {change.remap(path) for path in folders} | {self.library.root, str(PurePosixPath(destination).parent)}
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
