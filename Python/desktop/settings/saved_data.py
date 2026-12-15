"""Cache & history: review and delete what Logistics keeps, per location.

Like the mobile page, locations are listed first (this computer, each synced
share, each connection) and choosing one shows what it keeps. The neural view cache
and indexed folders are named for the folder they belong to, so the page is
never one long list of paths.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass, field
import os
from pathlib import Path
import sqlite3

from shiboken6 import isValid

from commonUtils.filesystem import format_size
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.ui import pyside as qt
from services import location_data
from services.folders import legacy as legacy_rule
from services.location_cache import LocationCache
from services.location_cache import file_index
from services.location_cache.file_index import FileIndex, THIS_COMPUTER, name_of, place_of

INTRO = ('What Logistics keeps for each location: a cache to open things faster (neural views, the file '
         'index) and your reading history. Deleting it never changes your files or libraries and needs no '
         'password.')

OLDER = 'older'
GROUP_TITLES = {location_data.LOCAL: 'On this computer', location_data.LOCALCRYPT: 'LocalCrypt',
                location_data.OTHER: 'Other locations'}
UNKNOWN_NEURAL_VIEW = 'Library from an earlier version'
_workers = set()
_ROLE = qt.Qt.ItemDataRole.UserRole


@dataclass
class Place:
    """One location as the page shows it, with every saved item that belongs to it."""
    key: object
    kind: str
    title: str
    subtitle: str = ''
    items: list = field(default_factory=list)      # location_data.Saved rows for this place
    graphs: list = field(default_factory=list)     # (Saved, name, path or None)
    folders: list = field(default_factory=list)    # (indexed folder path, plain name)
    extra: str = ''                                # session lists / earlier versions

    def count(self, key):
        if key == 'graphs':
            return len(self.graphs) + sum(item.graphs for item in self.items)
        if key == FileIndex.key:
            return len(self.folders)
        return sum(item.count(key) for item in self.items)

    def size(self):
        return sum(item.size for item in self.items) + sum(item.size for item, _, _ in self.graphs)


def _neural_view_only(item):
    """A desktop Neural view is saved by its folder path; history lives in This device."""
    return (item.kind == location_data.LOCAL and item.label != location_data.DEVICE_LABEL
            and item.graph_folders and not (item.positions or item.bookmarks or item.recent
                                            or item.favourites or item.extra))


def places(saved, folders, *, shares=None, unsorted=None, legacy=False):
    """Group summary rows into locations: this computer, synced shares, connections."""
    shares = file_index.synced_root() if shares is None else shares
    found = {}

    def place(kind, label):
        key = (kind, label)
        if key not in found:
            if key == (location_data.LOCAL, location_data.DEVICE_LABEL):
                found[key] = Place(key, kind, THIS_COMPUTER, 'Files on this computer')
            elif kind == location_data.LOCAL:
                found[key] = Place(key, kind, label, 'Synced folder')
            else:
                found[key] = Place(key, kind, label, 'LocalCrypt connection' if kind == location_data.LOCALCRYPT
                                   else 'Connection')
        return found[key]

    for item in saved:
        if _neural_view_only(item):
            path = item.label if os.path.isabs(item.label) else None
            target = place(*place_of(path, shares)) if path else place(location_data.LOCAL, location_data.DEVICE_LABEL)
            target.graphs.append((item, name_of(path, shares) if path else UNKNOWN_NEURAL_VIEW, path))
            continue
        place(item.kind, item.label).items.append(item)
    for root in folders:
        place(*place_of(root, shares)).folders.append((root, name_of(root, shares)))
    # Show Legacy decides per location; everything saved inside one follows it.
    order = {kind: index for index, kind in enumerate(location_data.KINDS)}
    result = sorted((value for value in found.values() if legacy_rule.visible(legacy, label=value.key[1])),
                    key=lambda value: (order[value.kind], value.title != THIS_COMPUTER, value.title.casefold()))
    for value in result:
        value.graphs.sort(key=lambda graph: graph[1].casefold())
        value.folders.sort(key=lambda folder: (folder[1] != 'Entire disk', folder[1] != 'Home folder',
                                               folder[1].casefold()))
    history, index = unsorted or ([], [])
    if history or index:
        result.append(Place(OLDER, location_data.OTHER, 'From earlier versions',
                            extra=location_data.describe_unsorted(history, index)))
    return [value for value in result if value.extra or any(
        value.count(key) for key in ('graphs', FileIndex.key, *location_data._BUILT_IN))
        or any(item.extra for item in value.items)]


class SavedDataPanel(qt.QWidget):
    def __init__(self, parent=None, *, root=None, database=None, history_root=None):
        super().__init__(parent)
        self.root = Path(root) if root is not None else location_data.default_root()
        self.database = database
        self.history_root = history_root
        self.places = []
        # Earlier-version data follows Workspaces → Show Legacy.
        from .workspaces import workspace_visibility
        workspace_visibility().changed.connect(self.refresh)
        layout = qt.QVBoxLayout(self)
        title = qt.QLabel('Cache & history')
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)
        intro = qt.QLabel(INTRO)
        intro.setWordWrap(True)
        layout.addWidget(intro)

        splitter = qt.QSplitter(qt.Qt.Orientation.Horizontal)
        self.locations = qt.QTreeWidget()
        self.locations.setHeaderHidden(True)
        self.locations.setSelectionMode(qt.QAbstractItemView.SelectionMode.SingleSelection)
        self.locations.itemSelectionChanged.connect(self._show_selected)
        splitter.addWidget(self.locations)
        detail = qt.QWidget()
        detail_layout = qt.QVBoxLayout(detail)
        detail_layout.setContentsMargins(8, 0, 0, 0)
        self.detail_title = qt.QLabel('')
        font = self.detail_title.font()
        font.setBold(True)
        self.detail_title.setFont(font)
        detail_layout.addWidget(self.detail_title)
        self.detail_note = qt.QLabel('Choose a location to see what it keeps.')
        self.detail_note.setWordWrap(True)
        detail_layout.addWidget(self.detail_note)
        self.detail = qt.QTreeWidget()
        self.detail.setHeaderHidden(True)
        self.detail.setColumnCount(2)
        self.detail.itemChanged.connect(self._checked)
        detail_layout.addWidget(self.detail, 1)
        self.delete_button = qt.QPushButton('Delete…')
        self.delete_button.clicked.connect(self.delete_checked)
        detail_layout.addWidget(self.delete_button, 0, qt.Qt.AlignmentFlag.AlignLeft)
        detail_layout.addWidget(qt.QLabel('Your files and libraries are not changed.'))
        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 2)

        layout.addWidget(self._heading('All locations'))
        row = qt.QHBoxLayout()
        self.delete_all_neural_views = qt.QPushButton('Delete neural view cache…')
        self.delete_all_neural_views.clicked.connect(self.delete_every_neural_view)
        self.delete_all_index = qt.QPushButton('Delete entire file index…')
        self.delete_all_index.clicked.connect(self.delete_every_index)
        everything = qt.QPushButton('Delete all cache and history…')
        everything.clicked.connect(self.delete_everything)
        for button in (self.delete_all_neural_views, self.delete_all_index, everything):
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        from .reader_history import ReaderHistoryPanel
        self.history = ReaderHistoryPanel(self)
        self.history.layout().setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.history)
        self.status = qt.QLabel('')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._show_place(None)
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

    def cache(self):
        return LocationCache(self.root, self._history_root(), mobile=False, database=self.database)

    # --- Counting --------------------------------------------------------------------------------------------------

    def refresh(self):
        """Count every store on a worker thread; the list fills in when it is done."""
        from commonUtils.ui.tasks.operations import ResultWorker
        from .workspaces import workspace_visibility
        legacy = workspace_visibility().show_legacy
        cache = self.cache()
        selected = self._selected_place()
        selected = selected.key if selected is not None else None

        def gather():
            store = cache.store(FileIndex.key)
            return places(cache.summary(fresh=True), store.folders(cache) if store is not None else [],
                          unsorted=cache.unsorted() if legacy else ([], []), legacy=legacy)
        self._generation = getattr(self, '_generation', 0) + 1
        generation = self._generation
        if not self.places:
            self.locations.clear()
            counting = qt.QTreeWidgetItem(['Counting…'])
            counting.setFlags(qt.Qt.ItemFlag.NoItemFlags)
            self.locations.addTopLevelItem(counting)
        worker = ResultWorker(gather)
        _workers.add(worker)  # Kept until done, even if this page closes first.

        def done():
            worker.wait()  # Fully stopped before it may be collected.
            _workers.discard(worker)
            if not isValid(self) or generation != self._generation:
                return
            if worker.error:
                self.status.setText(f'Could not count what is kept: {worker.error}')
            self._show_places(worker.result or [], selected)
        # Queued: done runs on the UI thread, where the worker object lives.
        worker.finished.connect(done, qt.Qt.ConnectionType.QueuedConnection)
        worker.start()
        self._worker = worker

    def wait_for_counts(self, timeout=10000):
        """Block until every count has stopped and the latest is shown (tests and closing).

        Earlier counts still running keep files such as the index open, which
        Windows will not let anything delete.
        """
        workers = set(_workers)
        worker = getattr(self, '_worker', None)
        if worker is not None:
            workers.add(worker)
        for worker in workers:
            worker.wait(timeout)
        if workers:
            qt.QCoreApplication.sendPostedEvents()
            qt.QCoreApplication.processEvents()

    def describe(self, place):
        """Plain words for what a location keeps: '2 neural views, 3 indexed folders'."""
        if place.extra:
            return place.extra
        cache = self.cache()
        parts = []
        for store in cache.stores():
            count = place.count(store.key)
            if count:
                parts.append('1 neural view' if store.key == 'graphs' and count == 1
                             else f'{count:,} neural views' if store.key == 'graphs' else store.describe(count))
        size = place.size()
        return ', '.join(parts) + (f' ({format_size(size, binary_units=True)})' if size else '')

    def _show_places(self, found, selected=None):
        self.locations.blockSignals(True)
        self.locations.clear()
        self.places = found
        groups = {}
        chosen = None
        for index, place in enumerate(found):
            group = groups.get(place.kind)
            if group is None:
                group = groups[place.kind] = qt.QTreeWidgetItem([GROUP_TITLES.get(place.kind, place.kind)])
                group.setFlags(qt.Qt.ItemFlag.ItemIsEnabled)
                font = group.font(0)
                font.setBold(True)
                group.setFont(0, font)
                self.locations.addTopLevelItem(group)
            row = qt.QTreeWidgetItem([place.title])
            row.setToolTip(0, self.describe(place))
            row.setData(0, _ROLE, index)
            group.addChild(row)
            if place.key == selected:
                chosen = row
        if not found:
            empty = qt.QTreeWidgetItem(['Nothing kept'])
            empty.setFlags(qt.Qt.ItemFlag.NoItemFlags)
            self.locations.addTopLevelItem(empty)
        self.locations.expandAll()
        self.locations.blockSignals(False)
        if chosen is None and found:
            chosen = self.locations.topLevelItem(0).child(0)
        if chosen is not None:
            chosen.setSelected(True)
            self.locations.setCurrentItem(chosen)
        self._show_selected()
        self.delete_all_neural_views.setEnabled(any(place.count('graphs') for place in found))
        self.delete_all_index.setEnabled(any(place.count(FileIndex.key) for place in found))

    # --- One location ----------------------------------------------------------------------------------------------

    def _selected_place(self):
        items = self.locations.selectedItems()
        index = items[0].data(0, _ROLE) if items else None
        return self.places[index] if isinstance(index, int) and index < len(self.places) else None

    def select_place(self, title):
        """Select a location by its title (tests and keyboard users)."""
        self.wait_for_counts()
        for index in range(self.locations.topLevelItemCount()):
            group = self.locations.topLevelItem(index)
            for child in range(group.childCount()):
                if group.child(child).text(0) == title:
                    self.locations.clearSelection()
                    group.child(child).setSelected(True)
                    return self._selected_place()
        return None

    def _show_selected(self):
        self._show_place(self._selected_place())

    def _row(self, parent, text, detail, data, checked):
        row = qt.QTreeWidgetItem([text, detail])
        row.setData(0, _ROLE, data)
        row.setFlags(row.flags() | qt.Qt.ItemFlag.ItemIsUserCheckable)
        row.setCheckState(0, qt.Qt.CheckState.Checked if checked else qt.Qt.CheckState.Unchecked)
        if parent is None:
            self.detail.addTopLevelItem(row)
        else:
            parent.addChild(row)
        return row

    def _show_place(self, place):
        self.detail.blockSignals(True)
        self.detail.clear()
        if place is None:
            self.detail_title.setText('')
            self.detail_note.setText('Choose a location to see what it keeps.')
        else:
            self.detail_title.setText(place.title)
            self.detail_note.setText(' · '.join(text for text in (place.subtitle, self.describe(place)) if text))
            if place.extra:
                self._row(None, place.title, place.extra, ('all', None), True)
            for store in self.cache().stores():
                count = place.count(store.key)
                if not count:
                    continue
                # Nothing starts ticked: a whole-disk index takes hours to rebuild.
                checked = False
                if store.key == 'graphs':
                    parent = self._row(None, 'Neural view cache', f'{count:,}', ('store', 'graphs'), checked)
                    for item, name, path in place.graphs:
                        child = self._row(parent, name, format_size(item.size, binary_units=True),
                                          ('graph', item), checked)
                        child.setToolTip(0, path or 'Its folder is named again the next time the library opens.')
                    parent.setFlags(parent.flags() | qt.Qt.ItemFlag.ItemIsAutoTristate)
                    parent.setExpanded(len(place.graphs) <= 12)
                elif store.key == FileIndex.key:
                    # The whole-disk and home indexes take hours to rebuild:
                    # they are listed apart and only "Delete entire file index" removes them.
                    kept = [name for root, name in place.folders if file_index.protected(root)]
                    folders = [(root, name) for root, name in place.folders if not file_index.protected(root)]
                    if folders:
                        parent = self._row(None, 'File index',
                                           f'{len(folders):,} folder' + ('' if len(folders) == 1 else 's'),
                                           ('store', FileIndex.key), checked)
                        for root, name in folders:
                            child = self._row(parent, name, '', ('folder', root), checked)
                            child.setToolTip(0, root)
                        parent.setFlags(parent.flags() | qt.Qt.ItemFlag.ItemIsAutoTristate)
                        parent.setExpanded(len(folders) <= 12)
                    if kept:
                        row = qt.QTreeWidgetItem(['Kept file index', ', '.join(kept)])
                        row.setFlags(qt.Qt.ItemFlag.ItemIsEnabled)
                        row.setToolTip(0, 'Delete entire file index removes these.')
                        self.detail.addTopLevelItem(row)
                else:
                    self._row(None, store.title, f'{count:,}', ('store', store.key), checked)
            self.detail.resizeColumnToContents(0)
        self.detail.blockSignals(False)
        self._checked()

    def _checked(self, *args):
        self.delete_button.setEnabled(bool(self._chosen()))

    def _chosen(self):
        """(store keys, graph items, folders, whole-place) ticked in the detail list."""
        keys, graphs, folders, whole = set(), [], [], False
        for index in range(self.detail.topLevelItemCount()):
            row = self.detail.topLevelItem(index)
            if row.data(0, _ROLE) is None:
                continue  # The kept file index: listed, never deleted here.
            kind, value = row.data(0, _ROLE)
            if kind == 'all':
                whole = whole or row.checkState(0) == qt.Qt.CheckState.Checked
                continue
            if row.childCount():
                for child in range(row.childCount()):
                    item = row.child(child)
                    if item.checkState(0) == qt.Qt.CheckState.Checked:
                        (graphs if item.data(0, _ROLE)[0] == 'graph' else folders).append(item.data(0, _ROLE)[1])
            elif row.checkState(0) == qt.Qt.CheckState.Checked:
                keys.add(value)
        return (keys, graphs, folders, whole) if (keys or graphs or folders or whole) else None

    def delete_checked(self):
        place, chosen = self._selected_place(), self._chosen()
        if place is None or chosen is None:
            return
        keys, graphs, folders, whole = chosen
        parts = []
        for index in range(self.detail.topLevelItemCount()):
            row = self.detail.topLevelItem(index)
            if row.data(0, _ROLE) is None or row.checkState(0) == qt.Qt.CheckState.Unchecked:
                continue
            ticked = [row.child(child) for child in range(row.childCount())
                      if row.child(child).checkState(0) == qt.Qt.CheckState.Checked]
            if len(ticked) == 1:
                parts.append(f'{row.text(0).lower()} of {ticked[0].text(0)}')
            elif ticked:
                parts.append(f'{row.text(0).lower()} of {len(ticked)} '
                             + ('folders' if row.data(0, _ROLE)[1] == FileIndex.key else 'libraries'))
            else:
                parts.append(row.text(0).lower())
        if not self._confirm('Delete these entries?',
                             f'Delete {", ".join(parts)} for {place.title}? Only these entries are deleted: your '
                             'files and libraries stay, and no password is needed.'):
            return
        cache, history_root = self.cache(), self._history_root()

        def work():
            if place.key == OLDER and whole:
                location_data.delete_unsorted(self.root, history_root)
            for item in place.items:
                if keys:
                    cache.delete(item, keys)
            for item in graphs:
                cache.delete(item, {'graphs'})
            if folders:
                cache.store(FileIndex.key).delete_folders(cache, folders)
        self._run(work, 'Entries deleted. Your files and libraries are unchanged.')

    # --- Every location ---------------------------------------------------------------------------------------------

    def _confirm(self, title, detail):
        return qt.QMessageBox.question(self, title, detail) == qt.QMessageBox.StandardButton.Yes

    def _run(self, work, done):
        try:
            work()
        except (OSError, ValueError, RuntimeError, sqlite3.Error, OperationCancelled) as error:
            self.status.setText(f'Some entries could not be deleted: {error}')
        else:
            self.status.setText(done)
        self.refresh()

    def delete_every_neural_view(self):
        if self._confirm('Delete the neural view cache?',
                         'Each neural view is drawn again the next time its library opens. Your notes are not '
                         'changed.'):
            self._run(lambda: self.cache().delete_all({'graphs'}), 'Neural view cache deleted.')

    def _run_in_background(self, work, done, label):
        """Run a long delete off the UI thread behind a busy dialog; nothing to cancel half-way."""
        from commonUtils.ui.tasks.operations import ResultWorker
        dialog = qt.QProgressDialog(label, '', 0, 0, self)
        dialog.setCancelButton(None)
        dialog.setWindowTitle('Cache & history')
        dialog.setWindowModality(qt.Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(400)  # A quick delete never flashes a dialog.
        worker = ResultWorker(work)
        _workers.add(worker)  # Kept until done, even if this page closes first.

        def finished():
            worker.wait()
            _workers.discard(worker)
            dialog.close()
            dialog.deleteLater()
            if not isValid(self):
                return
            self.status.setText(f'Some entries could not be deleted: {worker.error}' if worker.error else done)
            self.refresh()
        worker.finished.connect(finished, qt.Qt.ConnectionType.QueuedConnection)
        worker.start()

    def delete_every_index(self):
        if self._confirm('Delete the entire file index?',
                         'Search and folder sizes rebuild as folders are indexed again.'):
            self._run_in_background(lambda: self.cache().delete_all({FileIndex.key}), 'File index deleted.',
                                    'Deleting the file index…')

    def delete_everything(self):
        if not self._confirm(
                'Delete all cache and history?',
                'Delete the whole cache (neural views, the file index), saved reading positions and recent '
                'files? Your files, libraries, settings, bookmarks, favourites and credentials are kept.'):
            return
        from services.documents.history_controls import clear_recent_files, clear_saved_positions

        def work():
            self.cache().delete_all({'graphs', FileIndex.key})
            clear_saved_positions(self._history_root())
            clear_recent_files(self._history_root())
        self._run_in_background(work, 'Cache and history deleted.', 'Deleting cache and history…')

    def can_close(self):
        return True

    def closeEvent(self, event):
        # Let a running count finish, so its thread is never torn down mid-read.
        self.wait_for_counts()
        super().closeEvent(event)
