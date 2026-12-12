"""Saved data & caches: review and delete what Logistics keeps, per location."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import sqlite3

from commonUtils.filesystem import format_size
from commonUtils.ui import pyside as qt
from services import location_data

INTRO = ('Logistics saves library graphs, a file index and reading history so locations open faster. '
         'Deleting them never changes your files. Locked locations can be cleared without their password.')

CHOICES = (('graphs', 'Saved graph'), ('positions', 'Reading positions'), ('bookmarks', 'Bookmarks'),
           ('recent', 'Recent files'), ('favourites', 'Favourites'), ('indexes', 'File name index'))
SESSION, OLDER = 'session-lists', 'older'


def indexed_folders(database=None):
    """Folders with a saved file index, read without taking the writer lock."""
    from commonUtils.filesystem.index import directory_index_path
    path = Path(database) if database is not None else directory_index_path()
    if not path.is_file():
        return []
    try:
        connection = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=2)
        try:
            rows = connection.execute('SELECT DISTINCT root FROM roots ORDER BY root').fetchall()
        finally:
            connection.close()
    except sqlite3.Error:
        return []
    return [row[0] for row in rows]


def delete_index(folder=None, database=None):
    """Delete one folder's saved index, or every folder's when folder is None."""
    from services.directory_index import cache_for
    with cache_for(database) as cache:
        cache.clear(folder)


class DeleteChoices(qt.QDialog):
    """Choose which kinds of saved data to delete for the selected locations."""

    def __init__(self, parent, items):
        super().__init__(parent)
        self.setWindowTitle('Delete saved data')
        layout = qt.QVBoxLayout(self)
        names = ', '.join(item.label for item in items[:3]) + ('…' if len(items) > 3 else '')
        label = qt.QLabel(f'Delete from {names}:')
        label.setWordWrap(True)
        layout.addWidget(label)
        self.boxes = {}
        for key, title in CHOICES:
            if any(getattr(item, key) for item in items):
                box = qt.QCheckBox(title)
                # Bookmarks and favourites are your own choices: kept unless ticked.
                box.setChecked(key not in ('bookmarks', 'favourites'))
                box.toggled.connect(self._update)
                self.boxes[key] = box
                layout.addWidget(box)
        layout.addWidget(qt.QLabel('Your files are not changed.'))
        buttons = qt.QDialogButtonBox(qt.QDialogButtonBox.StandardButton.Cancel)
        self.delete = buttons.addButton('Delete', qt.QDialogButtonBox.ButtonRole.DestructiveRole)
        self.delete.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update()

    def _update(self):
        self.delete.setEnabled(any(box.isChecked() for box in self.boxes.values()))

    def chosen(self):
        return {key: key in self.boxes and self.boxes[key].isChecked() for key, _ in CHOICES}


class SavedDataPanel(qt.QWidget):
    def __init__(self, parent=None, *, root=None, database=None, history_root=None):
        super().__init__(parent)
        self.root = Path(root) if root is not None else location_data.default_root()
        self.database = database
        self.history_root = history_root
        self.items = {}
        # Earlier-version data follows Workspaces → Show Legacy.
        from .workspaces import workspace_visibility
        workspace_visibility().changed.connect(self.refresh)
        layout = qt.QVBoxLayout(self)
        title = qt.QLabel('Saved data & caches')
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)
        intro = qt.QLabel(INTRO)
        intro.setWordWrap(True)
        layout.addWidget(intro)

        layout.addWidget(self._heading('By location'))
        self.locations = qt.QTreeWidget()
        self.locations.setHeaderLabels(['Location', 'Saved'])
        self.locations.setSelectionMode(qt.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.locations.itemSelectionChanged.connect(self._selection)
        layout.addWidget(self.locations, 2)
        row = qt.QHBoxLayout()
        self.delete_selected = qt.QPushButton('Delete selected…')
        self.delete_selected.clicked.connect(self.delete_selected_locations)
        self.delete_all_graphs = qt.QPushButton('Delete all graphs…')
        self.delete_all_graphs.clicked.connect(self.delete_every_graph)
        row.addWidget(self.delete_selected)
        row.addWidget(self.delete_all_graphs)
        row.addStretch()
        layout.addLayout(row)

        layout.addWidget(self._heading('File index'))
        self.index = qt.QListWidget()
        self.index.setSelectionMode(qt.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.index.itemSelectionChanged.connect(self._selection)
        layout.addWidget(self.index, 1)
        row = qt.QHBoxLayout()
        self.delete_folders = qt.QPushButton('Delete selected…')
        self.delete_folders.clicked.connect(self.delete_selected_index)
        self.delete_all_index = qt.QPushButton('Delete entire index…')
        self.delete_all_index.clicked.connect(self.delete_every_index)
        row.addWidget(self.delete_folders)
        row.addWidget(self.delete_all_index)
        row.addStretch()
        layout.addLayout(row)

        layout.addWidget(self._heading('Reading history for every location'))
        from .reader_history import ReaderHistoryPanel
        self.history = ReaderHistoryPanel(self)
        self.history.layout().setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.history)

        layout.addSpacing(12)
        everything = qt.QPushButton('Delete all saved data…')
        everything.clicked.connect(self.delete_everything)
        layout.addWidget(everything, 0, qt.Qt.AlignmentFlag.AlignLeft)
        self.status = qt.QLabel('')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.refresh()

    @staticmethod
    def _heading(text):
        label = qt.QLabel(text)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        label.setContentsMargins(0, 10, 0, 0)
        return label

    def _history_root(self):
        if self.history_root is not None:
            return Path(self.history_root)
        from commonUtils.filesystem.storage import cache_directory
        return cache_directory(create=False)

    def _add(self, groups, kind, label, detail, key):
        group = groups.get(kind)
        if group is None:
            title = location_data.KIND_TITLES.get(kind, kind)
            group = groups[kind] = qt.QTreeWidgetItem([title, ''])
            group.setFlags(group.flags() & ~qt.Qt.ItemFlag.ItemIsSelectable)
            self.locations.addTopLevelItem(group)
        item = qt.QTreeWidgetItem([label, detail])
        item.setData(0, qt.Qt.ItemDataRole.UserRole, key)
        group.addChild(item)
        return item

    def refresh(self):
        self.locations.clear()
        self.items = {}
        groups = {}
        history_root = self._history_root()
        try:
            saved = location_data.summary(self.root, history_root, mobile=False)
        except (OSError, ValueError):
            saved = []
        from .workspaces import workspace_visibility
        legacy = workspace_visibility().show_legacy
        for number, item in enumerate(saved):
            if not legacy and item.label.casefold().startswith('legacy'):
                continue
            detail = location_data.describe(item)
            if item.graph_bytes:
                detail += f' ({format_size(item.graph_bytes, binary_units=True)})'
            self.items[number] = item
            self._add(groups, item.kind, item.label, detail, number)
        sealed = location_data.session_list_files(history_root, mobile=False)
        if sealed:
            self._add(groups, location_data.OTHER, 'Session-only recent and favourites',
                      f'{len(sealed)} encrypted list(s)', SESSION)
        # Plain history from earlier versions is sorted at launch. Encrypted
        # history and index parts stay unsorted until their documents or
        # connections are opened again; they can still be deleted.
        history, index = location_data.unsorted(self.root, history_root) if legacy else ([], [])
        if history or index:
            self._add(groups, location_data.OTHER, 'From earlier versions',
                      location_data.describe_unsorted(history, index), OLDER)
        self.locations.expandAll()
        self.locations.resizeColumnToContents(0)
        if not groups:
            empty = qt.QTreeWidgetItem(['No saved data', ''])
            empty.setFlags(qt.Qt.ItemFlag.NoItemFlags)
            self.locations.addTopLevelItem(empty)
        self.index.clear()
        folders = indexed_folders(self.database)
        for folder in folders:
            item = qt.QListWidgetItem(folder)
            item.setData(qt.Qt.ItemDataRole.UserRole, folder)
            self.index.addItem(item)
        if not folders:
            empty = qt.QListWidgetItem('No indexed folders')
            empty.setFlags(qt.Qt.ItemFlag.NoItemFlags)
            self.index.addItem(empty)
        self.delete_all_graphs.setEnabled(any(item.graphs for item in saved))
        self.delete_all_index.setEnabled(bool(folders))
        self._selection()

    def _selected(self):
        keys = [item.data(0, qt.Qt.ItemDataRole.UserRole) for item in self.locations.selectedItems()]
        return [key for key in keys if key is not None]

    def _selected_folders(self):
        return [item.data(qt.Qt.ItemDataRole.UserRole) for item in self.index.selectedItems()
                if item.data(qt.Qt.ItemDataRole.UserRole)]

    def _selection(self):
        self.delete_selected.setEnabled(bool(self._selected()))
        self.delete_folders.setEnabled(bool(self._selected_folders()))

    def _confirm(self, title, detail):
        return qt.QMessageBox.question(self, title, detail) == qt.QMessageBox.StandardButton.Yes

    def _choose(self, items):
        dialog = DeleteChoices(self, items)
        return dialog.chosen() if dialog.exec() == qt.QDialog.DialogCode.Accepted else None

    def _run(self, work, done):
        try:
            work()
        except (OSError, ValueError, RuntimeError) as error:
            self.status.setText(f'Some saved data could not be deleted: {error}')
        else:
            self.status.setText(done)
        self.refresh()

    def delete_selected_locations(self):
        keys = self._selected()
        if not keys:
            return
        history_root = self._history_root()
        items = [self.items[key] for key in keys if isinstance(key, int)]
        work = []
        if items:
            chosen = self._choose(items)
            if chosen is None:
                return
            work += [lambda item=item: location_data.delete_saved(self.root, history_root, item, mobile=False,
                                                                   **chosen) for item in items]
        extra = [key for key in keys if not isinstance(key, int)]
        if extra and not self._confirm(
                'Delete saved data?',
                'Delete the selected encrypted lists or data from earlier versions? '
                'No password is needed and your files are kept.'):
            return
        if SESSION in extra:
            work.append(lambda: location_data.delete_session_lists(history_root, mobile=False))
        if OLDER in extra:
            work.append(lambda: location_data.delete_unsorted(self.root, history_root))
        self._run(lambda: [step() for step in work], 'Saved data deleted.')

    def delete_every_graph(self):
        if self._confirm('Delete all saved graphs?',
                         'Every library graph is rebuilt the next time you open it.'):
            self._run(lambda: location_data.delete_all_graphs(self.root), 'All saved graphs deleted.')

    def delete_selected_index(self):
        folders = self._selected_folders()
        if not folders or not self._confirm(
                'Delete saved index?',
                f'Delete the saved index for {len(folders)} folder(s)? '
                'Search and folder sizes rebuild when the folder is next indexed.'):
            return
        self._run(lambda: [delete_index(folder, self.database) for folder in folders], 'Saved index deleted.')

    def delete_every_index(self):
        if self._confirm('Delete the entire file index?',
                         'Search and folder sizes rebuild as folders are indexed again.'):
            self._run(lambda: delete_index(None, self.database), 'File index deleted.')

    def delete_everything(self):
        if not self._confirm(
                'Delete all saved data?',
                'Delete every saved graph, the file index, saved reading positions and recent files? '
                'Your files, settings, bookmarks, favourites and credentials are kept.'):
            return
        from services.documents.history_controls import clear_recent_files, clear_saved_positions

        def work():
            location_data.delete_all_graphs(self.root)
            delete_index(None, self.database)
            clear_saved_positions(self._history_root())
            clear_recent_files(self._history_root())
        self._run(work, 'All saved data deleted.')

    def can_close(self):
        return True
