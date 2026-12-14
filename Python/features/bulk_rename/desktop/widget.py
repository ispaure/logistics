"""Browsable rename previews; all scanning/planning/disk work uses a shared worker."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
import json
import re
import stat
from commonUtils.ui import pyside as qt
from commonUtils.ui.settings.forms import settings_form
from commonUtils.ui.appearance.status_line import StatusLine
from commonUtils.ui.tasks.operation_progress import OperationProgress
from commonUtils.ui.file_browser.controls import navigation_button
from commonUtils.filesystem import format_size
from commonUtils.filesystem.rename import (
    RenamePlan, RenameResult, RenameRules, apply_renames, plan_renames, undo_renames,
)
from commonUtils.filesystem.traversal import natural_path_key, scan_directory
from .rules import RenameRuleControls
from .preview import RenamePreviewDelegate, set_rename_preview


class _FolderIconProvider(qt.QFileIconProvider):
    """Avoid MIME/content inspection of unrelated files in ancestor folders."""

    def type(self, info):
        return 'Folder' if info.isDir() else 'File'

    def icon(self, value):
        if isinstance(value, qt.QFileInfo):
            value = self.IconType.Folder if value.isDir() else self.IconType.File
        return super().icon(value)


class _FolderTree(qt.QTreeView):
    """Preserve a visible selection across deferred model layout changes."""

    def __init__(self, model):
        super().__init__()
        self.setModel(model)
        self.setHorizontalScrollMode(qt.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._was_visible = False
        self._layout_timer = qt.QTimer(self)
        self._layout_timer.setSingleShot(True)
        self._layout_timer.timeout.connect(self._restore_visibility)
        model.layoutAboutToBeChanged.connect(self._remember_visibility)
        model.rowsAboutToBeInserted.connect(self._remember_visibility)
        model.layoutChanged.connect(self._layout_changed)
        model.rowsInserted.connect(self._layout_changed)

    def scrollTo(self, index, hint=qt.QAbstractItemView.ScrollHint.EnsureVisible):
        super().scrollTo(index, hint)
        rectangle = self.visualRect(index)
        if (not rectangle.isEmpty()
                and (rectangle.left() >= self.viewport().width() or rectangle.right() < 0)):
            # QTreeView can align the column instead of the indented label.
            # Preserve the requested row's visibility after deferred layouts too.
            scrollbar = self.horizontalScrollBar()
            scrollbar.setValue(scrollbar.value() + rectangle.left() - self.indentation())

    def _remember_visibility(self, *_):
        if not self.isVisible():
            return
        rectangle = self.visualRect(self.currentIndex())
        self._was_visible |= not rectangle.isEmpty() and self.viewport().rect().intersects(rectangle)

    def _layout_changed(self, *_):
        if self._was_visible:
            self._layout_timer.start(0)

    def _restore_visibility(self):
        self._was_visible = False
        if not self.isVisible():
            return
        self.doItemsLayout()
        index = self.currentIndex()
        # Preserve selection visibility across queued sorting/insertion, without
        # reopening collapsed branches or following a user who scrolled away.
        if not self.visualRect(index).isEmpty():
            self.scrollTo(index, qt.QAbstractItemView.ScrollHint.EnsureVisible)

    def hideEvent(self, event):
        self._layout_timer.stop()
        self._was_visible = False
        super().hideEvent(event)


@dataclass
class _RenameWork:
    phase: str = ''
    generation: int = 0
    plan_generation: int = -1
    plan: RenamePlan | None = None
    receipt: RenameResult | None = None
    pending_preview: bool = False
    pending_inputs: tuple[Path | str | None, tuple[Path, ...]] | None = None

    def queue_inputs(self, directory, paths):
        self.pending_inputs = (directory, paths)
        self.pending_preview = False
        self.invalidate_plan()

    def take_inputs(self):
        inputs, self.pending_inputs = self.pending_inputs, None
        self.receipt = None
        return inputs

    def invalidate_plan(self):
        self.plan = None
        self.generation += 1

    def admit_plan(self, generation, plan):
        if generation != self.generation:
            return False
        self.plan, self.plan_generation = plan, generation
        return True

    def can_apply(self):
        return bool(self.plan and self.plan.valid and self.plan.changes and
                    self.plan_generation == self.generation)

    def finish(self):
        phase, self.phase = self.phase, ''
        return phase


class BulkRenameWidget(qt.QWidget):
    """Embed a folder browser or supply explicit paths. Only selected rows are renamed."""
    renamed = qt.Signal(object)
    preview_ready = qt.Signal(object)
    idle = qt.Signal()

    def __init__(self, directory=None, parent=None, *, paths=()):
        super().__init__(parent)
        paths = tuple(Path(path).absolute() for path in paths)
        self.directory = Path(directory or (paths[0].parent if paths else Path.home())).absolute()
        self._work = _RenameWork()
        self._items = {}
        self._closing = False
        self._folder_reveal_pending = None
        self._loaded_tree_directories = set()
        self._tree_anchor = self.directory.anchor
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(3)
        self._build_folder_controls(layout)
        self._build_browser_area(layout)
        self._build_action_area(layout)
        self.preview_timer = qt.QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(180)
        self.preview_timer.timeout.connect(self._preview)
        self._update_actions()
        if paths:
            qt.QTimer.singleShot(0, lambda: self._load_paths(paths) if self._work.generation == 0 else None)
        else:
            qt.QTimer.singleShot(0, lambda: self.load_directory(self.directory) if self._work.generation == 0 else None)

    @property
    def plan(self):
        return self._work.plan

    @property
    def receipt(self):
        return self._work.receipt

    def _build_folder_controls(self, layout):
        self.path_edit = qt.QLineEdit(str(self.directory))
        self.path_edit.setAccessibleName('Bulk rename folder')
        self.path_edit.returnPressed.connect(lambda: self.load_directory(self.path_edit.text()))
        self.browse_button = qt.QPushButton('Browse…')
        self.browse_button.clicked.connect(self._browse)
        self.refresh_button = qt.QPushButton('Refresh')
        self.refresh_button.clicked.connect(lambda: self.load_directory(self.directory))
        address = qt.QHBoxLayout()
        self.up_button = navigation_button(self, 'Parent folder', qt.QStyle.StandardPixmap.SP_ArrowUp)
        self.up_button.clicked.connect(lambda: self.load_directory(self.directory.parent))
        address.addWidget(self.up_button)
        address.addWidget(qt.QLabel('Folder'))
        address.addWidget(self.path_edit, 1)
        address.addWidget(self.browse_button)
        address.addWidget(self.refresh_button)
        layout.addLayout(address)
        filters = qt.QHBoxLayout()
        self.mask = qt.QLineEdit('*')
        self.mask.setMaximumWidth(200)
        self.mask.setAccessibleName('Filename filter')
        filters.addWidget(qt.QLabel('Filter'))
        filters.addWidget(self.mask)
        self.filter_regex = qt.QCheckBox('Regex')
        self.filter_case = qt.QCheckBox('Match case')
        self.include_files = qt.QCheckBox('Files')
        self.include_files.setChecked(True)
        self.include_folders = qt.QCheckBox('Folders')
        self.include_hidden = qt.QCheckBox('Hidden')
        self.recursive = qt.QCheckBox('Subfolders')
        self.depth = qt.QSpinBox()
        self.depth.setRange(0, 1000)
        self.depth.setSpecialValueText('All levels')
        self.depth.setToolTip('Zero scans all levels; one includes immediate subfolders')
        filters.addWidget(self.filter_regex)
        filters.addWidget(self.filter_case)
        scope_button = qt.QToolButton()
        scope_button.setText('Scope…')
        scope_button.setPopupMode(qt.QToolButton.ToolButtonPopupMode.InstantPopup)
        scope_menu = qt.QMenu(scope_button)
        scope_widget = qt.QWidget(scope_menu)
        scope_layout = settings_form(scope_widget)
        for control in (self.include_files, self.include_folders, self.include_hidden, self.recursive):
            scope_layout.addRow(control)
        scope_layout.addRow('Depth', self.depth)
        scope_action = qt.QWidgetAction(scope_menu)
        scope_action.setDefaultWidget(scope_widget)
        scope_menu.addAction(scope_action)
        scope_button.setMenu(scope_menu)
        filters.addWidget(scope_button)
        self.filter_button = qt.QPushButton('Apply filter')
        self.filter_button.clicked.connect(lambda: self.load_directory(self.directory))
        filters.addWidget(self.filter_button)
        filters.addStretch()
        layout.addLayout(filters)

    def _build_browser_area(self, layout):
        splitter = qt.QSplitter()
        self.folder_model = qt.QFileSystemModel(self)
        self._folder_icon_provider = _FolderIconProvider()
        self.folder_model.setIconProvider(self._folder_icon_provider)
        # Navigation must include hidden ancestors (e.g. macOS /private or
        # dot-directories) so a directly opened folder can always be revealed.
        # Candidate visibility is still controlled separately by the file filter.
        self.folder_model.setFilter(qt.QDir.Filter.AllDirs | qt.QDir.Filter.NoDotAndDotDot | qt.QDir.Filter.Hidden)
        # Keep a stable filesystem/drive tree. The file list's working directory
        # must never become the tree's view root, hiding that folder and its peers.
        self.folder_model.directoryLoaded.connect(self._folder_directory_loaded)
        self.folder_model.setRootPath(self._tree_anchor)
        self.folder_tree = _FolderTree(self.folder_model)
        self.folder_tree.setUniformRowHeights(True)
        self.folder_tree.setAccessibleName('Folders')
        self.folder_tree.setHeaderHidden(True)
        self.folder_tree.header().setStretchLastSection(True)
        self.folder_tree.setColumnWidth(0, 240)
        self._folder_reveal_timer = qt.QTimer(self)
        self._folder_reveal_timer.setSingleShot(True)
        self._folder_reveal_timer.timeout.connect(self._reveal_current_folder)
        for column in range(1, self.folder_model.columnCount()):
            self.folder_tree.hideColumn(column)
        self.folder_tree.clicked.connect(lambda index: self.load_directory(self.folder_model.filePath(index)))
        self.table = qt.QTreeWidget()
        self.table.setHeaderLabels(['Name', 'New name', 'Folder', 'Size', 'Modified', 'Status'])
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setSelectionMode(qt.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAccessibleName('Original and preview filenames; selected rows will be renamed')
        self.table.setItemDelegateForColumn(1, RenamePreviewDelegate(self.table))
        self.table.itemSelectionChanged.connect(self.request_preview)
        self.table.itemDoubleClicked.connect(self._enter_folder)
        header = self.table.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(max(100, self.fontMetrics().horizontalAdvance('M') * 10))
        for column in (0, 1):
            header.setSectionResizeMode(column, qt.QHeaderView.ResizeMode.Stretch)
        for column in (3, 4):
            header.setSectionResizeMode(column, qt.QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(2, 130)
        self.table.setColumnWidth(5, 110)
        splitter.addWidget(self.folder_tree)
        splitter.addWidget(self.table)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([220, 1000])
        # The folder tree opens at a steady, font-scaled width, not a share of
        # the window, and keeps any width the person drags.
        from ui_toolkit.qt.pane_widths import fit_side
        self.folder_width = fit_side(
            splitter, 0,
            lambda: max(self.folder_tree.minimumSizeHint().width(),
                        self.folder_tree.fontMetrics().horizontalAdvance('M') * 16),
            'bulk_rename.folders')
        self.content_splitter = qt.QSplitter(qt.Qt.Orientation.Vertical)
        self.content_splitter.setChildrenCollapsible(False)
        browser_area = qt.QWidget()
        browser_layout = qt.QVBoxLayout(browser_area)
        browser_layout.setContentsMargins(0, 0, 0, 0)
        browser_layout.setSpacing(3)
        browser_layout.addWidget(splitter, 1)
        self.content_splitter.addWidget(browser_area)
        splitter.setMinimumHeight(120)
        layout.addWidget(self.content_splitter, 1)
        selection = qt.QHBoxLayout()
        self.select_all_button = qt.QPushButton('Select all')
        self.select_all_button.clicked.connect(self.table.selectAll)
        self.select_none_button = qt.QPushButton('Select none')
        self.select_none_button.clicked.connect(self.table.clearSelection)
        selection.addWidget(self.select_all_button)
        selection.addWidget(self.select_none_button)
        self.selection_label = qt.QLabel()
        selection.addWidget(self.selection_label)
        selection.addStretch()
        self.rules_toggle = qt.QToolButton()
        self.rules_toggle.setText('Rules')
        self.rules_toggle.setCheckable(True)
        self.rules_toggle.setChecked(True)
        self.rules_toggle.setToolTip('Show filename rules; rules combine in numbered order, positions start at 0')
        selection.addWidget(self.rules_toggle)
        browser_layout.addLayout(selection)
        self.controls = RenameRuleControls()
        self.controls.changed.connect(self.request_preview)
        scroll = qt.resizable_scroll_area()
        scroll.setWidget(self.controls)
        scroll.setMinimumHeight(100)
        self.content_splitter.addWidget(scroll)
        self.content_splitter.setStretchFactor(0, 1)
        self.content_splitter.setStretchFactor(1, 1)
        self.content_splitter.setSizes([360, 440])
        self.rules_toggle.toggled.connect(scroll.setVisible)

    def _build_action_area(self, layout):
        self.progress = OperationProgress(self)
        self.progress.completed.connect(self._finished)
        layout.addWidget(self.progress)
        self.status = StatusLine('Choose files and configure rules to see the live preview.')
        self.status.setWordWrap(True)
        self.status.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(qt.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        self._build_rule_and_preview_controls()
        presets = self._build_presets_menu()
        self.action_area = qt.QWidget(self)
        actions = qt.QHBoxLayout(self.action_area)
        actions.setContentsMargins(0, 4, 0, 0)
        actions.setSpacing(8)
        actions.addWidget(presets, 0, qt.Qt.AlignmentFlag.AlignTop)
        actions.addStretch()
        secondary_group = qt.QWidget(self.action_area)
        secondary_group.setSizePolicy(qt.QSizePolicy.Policy.Fixed, qt.QSizePolicy.Policy.Preferred)
        secondary = qt.QVBoxLayout(secondary_group)
        secondary.setContentsMargins(0, 0, 0, 0)
        secondary.setSpacing(3)
        for button in (self.preview_button, self.reset_button, self.undo_button):
            button.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Fixed)
            secondary.addWidget(button)
        actions.addWidget(secondary_group)
        self.rename_button.setSizePolicy(qt.QSizePolicy.Policy.Preferred, qt.QSizePolicy.Policy.Expanding)
        self.rename_button.setMinimumWidth(self.rename_button.sizeHint().width() + 20)
        self.rename_button.setToolTip('Apply the reviewed filename changes to selected items')
        actions.addWidget(self.rename_button)
        layout.addWidget(self.action_area)

    def _build_rule_and_preview_controls(self):
        """Create retained rule/preview/apply controls before laying out their groups."""
        self.load_preset_button = qt.QPushButton('Load rules…')
        self.load_preset_button.clicked.connect(self.load_preset)
        self.save_preset_button = qt.QPushButton('Save rules…')
        self.save_preset_button.clicked.connect(self.save_preset)
        self.reset_button = qt.QPushButton('Reset rules')
        self.reset_button.clicked.connect(lambda: self.controls.set_rules(RenameRules()))
        self.preview_button = qt.QPushButton('Preview')
        # Reserve the wider label so offering cancellation cannot move nearby buttons.
        preview_width = self.preview_button.sizeHint().width()
        self.preview_button.setText('Cancel preview')
        self.preview_button.setMinimumWidth(max(preview_width, self.preview_button.sizeHint().width()))
        self.preview_button.setText('Preview')
        self.preview_button.clicked.connect(self._preview_clicked)
        self.undo_button = qt.QPushButton('Undo last rename')
        self.undo_button.clicked.connect(self.undo)
        self.rename_button = qt.QPushButton('Rename selected')
        self.rename_button.clicked.connect(self.apply)

    def _build_presets_menu(self):
        """Keep preset menu actions tied to their existing button readiness state."""
        presets = qt.QToolButton()
        self.presets_button = presets
        presets.setText('Rule presets…')
        presets.setPopupMode(qt.QToolButton.ToolButtonPopupMode.InstantPopup)
        presets_menu = qt.QMenu(presets)
        for button in (self.load_preset_button, self.save_preset_button):
            button.setParent(self)
            button.hide()
            action = presets_menu.addAction(button.text(), button.click)
            button._menu_action = action
        presets.setMenu(presets_menu)
        presets_menu.aboutToShow.connect(lambda: [button._menu_action.setEnabled(button.isEnabled())
            for button in (self.load_preset_button, self.save_preset_button)])
        return presets

    def set_inputs(self, directory=None, *, paths=()):
        """Replace the candidates while retaining all rule/filter controls.

        Latest request wins. Disk writes finish before the view is replaced.
        """
        paths = tuple(Path(path).absolute() for path in paths)
        self._work.queue_inputs(directory, paths)
        self.preview_timer.stop()
        self.rename_button.setEnabled(False)
        if self.progress.busy:
            if self._work.phase in ('scan', 'preview'):
                self.progress.request_cancel()
            return
        self._replace_inputs()

    def _replace_inputs(self):
        directory, paths = self._work.take_inputs()
        self.table.clear(); self._items = {}
        if paths:
            self.directory = paths[0].parent
            self.path_edit.setText(str(self.directory))
            self._load_paths(paths)
        else:
            self.load_directory(directory or self.directory)

    def prepare_close(self):
        self._work.pending_preview = False
        self._work.pending_inputs = None
        self.preview_timer.stop()
        return self.can_close()

    def selected_paths(self):
        return tuple(item.data(0, qt.Qt.ItemDataRole.UserRole) for item in self.table.selectedItems())

    def _browse(self):
        path = qt.QFileDialog.getExistingDirectory(self, 'Choose folder', str(self.directory))
        if path:
            self.load_directory(path)

    def _enter_folder(self, item, column):
        path = item.data(0, qt.Qt.ItemDataRole.UserRole)
        if self._items[path][2]:
            self.load_directory(path)

    def _folder_directory_loaded(self, path):
        self._loaded_tree_directories.add(Path(path))
        pending = self._folder_reveal_pending
        # Qt populates directories asynchronously. Retry only loads on the
        # requested branch, and leave user-expanded/collapsed branches alone.
        if pending is not None and Path(path) in (pending, *pending.parents):
            # Let Qt apply its queued directory sorting/layout before scrolling.
            self._folder_reveal_timer.start(0)

    def _reveal_current_folder(self):
        path = self._folder_reveal_pending
        if path is None:
            return
        branch = (*reversed(path.parents), path)
        # A leaf index may not exist until its parent has been fetched. Load
        # and expand from the filesystem root down, so retrying a missing leaf
        # cannot leave its ancestors permanently unloaded.
        for folder in branch:
            index = self.folder_model.index(str(folder))
            if not index.isValid():
                self._folder_reveal_timer.start(50)
                return
            # Empty folders need an explicit load even when Qt will not expand
            # them. Expansion alone does not guarantee directoryLoaded.
            if self.folder_model.canFetchMore(index):
                self.folder_model.fetchMore(index)
            self.folder_tree.expand(index)
        depth = len(branch)
        # A deep branch can indent beyond a narrow sidebar column, giving its
        # row a zero-width visual rect and preventing scrollTo from revealing it.
        width = depth * self.folder_tree.indentation() + self.folder_tree.fontMetrics().horizontalAdvance(path.name) + 48
        if self.folder_tree.columnWidth(0) < width:
            self.folder_tree.setColumnWidth(0, width)
        self.folder_tree.setCurrentIndex(index)
        self.folder_tree.doItemsLayout()
        self.folder_tree.scrollTo(index, qt.QAbstractItemView.ScrollHint.PositionAtCenter)
        # An index can exist before its parents' rows have arrived. Keep the
        # pending reveal until the selected folder is actually in the view.
        rectangle = self.folder_tree.visualRect(index)
        # Some already-populated ancestors never emit directoryLoaded for this
        # model. Require stable visible geometry instead of waiting forever for
        # every ancestor notification, then respect manual tree scrolling.
        geometry = (path, rectangle.getRect(), self.folder_tree.verticalScrollBar().maximum())
        settled = geometry == getattr(self, '_folder_reveal_geometry', None)
        self._folder_reveal_geometry = geometry
        if settled and not rectangle.isEmpty() and self.folder_tree.viewport().rect().intersects(rectangle):
            self._folder_reveal_pending = None
            self._folder_reveal_geometry = None
        else:
            # Directory notifications can precede queued row insertion/layout.
            # Keep retrying the active request until its row has settled.
            self._folder_reveal_timer.start(50)

    def _scan_options(self):
        return dict(mask=self.mask.text(), files=self.include_files.isChecked(),
                    folders=self.include_folders.isChecked(), hidden=self.include_hidden.isChecked(),
                    recursive=self.recursive.isChecked(), max_depth=self.depth.value(),
                    regex=self.filter_regex.isChecked(), match_case=self.filter_case.isChecked())

    def load_directory(self, path):
        if self.progress.busy:
            return False
        directory = Path(path).absolute()
        options = self._scan_options()
        def work(report, cancelled):
            paths = scan_directory(directory, cancelled=cancelled, **options)
            return directory.resolve(), self._scan_items(paths, cancelled)
        self._start('scan', work, 'Scanning folder…')
        return True

    @staticmethod
    def _scan_items(paths, cancelled):
        items = []
        for path in paths:
            if cancelled():
                from commonUtils.filesystem.rename import RenameCancelled
                raise RenameCancelled('Folder scan cancelled')
            path = path.parent.resolve() / path.name
            info = path.lstat()
            items.append((path, info.st_size, info.st_mtime, stat.S_ISDIR(info.st_mode)))
        return items

    def _load_paths(self, paths):
        self._start('scan', lambda report, cancelled: (self.directory.resolve(), self._scan_items(paths, cancelled)),
                    'Loading selected paths…')

    def _fill(self, items):
        blocker = qt.QSignalBlocker(self.table)
        self.table.setUpdatesEnabled(False)
        self.table.clear()
        self._items = {}
        for path, size, modified, folder in sorted(items, key=lambda item: natural_path_key(item[0])):
            self._items[path] = (size, modified, folder)
            item = qt.QTreeWidgetItem([path.name, '', str(path.parent),
                                      '' if folder else format_size(size),
                                      datetime.fromtimestamp(modified).strftime('%Y-%m-%d %H:%M'), ''])
            item.setData(0, qt.Qt.ItemDataRole.UserRole, path)
            item.setToolTip(0, str(path))
            set_rename_preview(item, path.name)
            item.setIcon(0, self.style().standardIcon(qt.QStyle.StandardPixmap.SP_DirIcon if folder
                                                    else qt.QStyle.StandardPixmap.SP_FileIcon))
            self.table.addTopLevelItem(item)
            item.setSelected(True)
        self.table.setUpdatesEnabled(True)
        del blocker
        self._work.invalidate_plan()
        self.selection_label.setText(f'{len(items)} items selected')

    def request_preview(self):
        self._work.generation += 1
        self.rename_button.setEnabled(False)
        self.preview_timer.start()

    def _preview_clicked(self):
        if self.progress.busy and self._work.phase == 'preview':
            self.preview_timer.stop()
            self._work.pending_preview = False
            self.progress.request_cancel()
        else:
            self.request_preview()

    def _preview(self):
        if self.progress.busy:
            self._work.pending_preview = True
            return
        generation, paths, rules = self._work.generation, self.selected_paths(), self.controls.rules()
        self.selection_label.setText(f'{len(paths)} of {self.table.topLevelItemCount()} selected')
        self._start('preview', lambda report, cancelled: (generation, plan_renames(paths, rules, cancelled=cancelled)),
                    'Updating rename preview…')

    def _show_plan(self, generation, plan):
        if not self._work.admit_plan(generation, plan):
            return
        entries = {entry.source: entry for entry in plan.entries}
        vertical = self.table.verticalScrollBar().value()
        horizontal = self.table.horizontalScrollBar().value()
        self.table.setUpdatesEnabled(False)
        blocker = qt.QSignalBlocker(self.table)
        try:
            self._project_plan_rows(entries)
        finally:
            del blocker
            self.table.setUpdatesEnabled(True)
            self.table.verticalScrollBar().setValue(vertical)
            self.table.horizontalScrollBar().setValue(horizontal)
        errors = sum(bool(entry.error) for entry in plan.entries)
        self.status.setText(f'{len(plan.entries)} selected · {len(plan.changes)} changes · {errors} errors. '
                            + ('Fix all errors before renaming.' if errors else 'No disk changes until Rename selected.'))
        self.preview_ready.emit(plan)

    def _project_plan_rows(self, entries):
        """Project admitted names/errors while the caller holds update/selection guards."""
        for index in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(index)
            entry = entries.get(item.data(0, qt.Qt.ItemDataRole.UserRole))
            set_rename_preview(item, entry.target.name if entry else item.text(0))
            status = entry.error if entry and entry.error else 'Ready' if entry and entry.changed else 'Unchanged' if entry else 'Not selected'
            item.setText(5, status)
            color = qt.QColor('#bb2525') if entry and entry.error else self.palette().color(
                qt.QPalette.ColorRole.Link if entry and entry.changed else qt.QPalette.ColorRole.Text)
            item.setForeground(1, color)
            item.setForeground(5, color)
            item.setToolTip(5, status)

    def _start(self, state, work, message):
        self.preview_timer.stop()
        self._work.phase = state
        if state == 'scan':
            self._work.plan = None
        self.progress.start(work, message=message, cancel_message='Cancelling; restoring original names if needed…',
                            show_progress=state != 'preview')
        self._update_actions()

    def _update_actions(self):
        busy = self.progress.busy
        editing = not busy or self._work.phase == 'preview'
        self.controls.setEnabled(editing)
        self.table.setEnabled(editing)
        self.select_all_button.setEnabled(editing)
        self.select_none_button.setEnabled(editing)
        for widget in (self.folder_tree, self.path_edit, self.browse_button, self.refresh_button,
                       self.filter_button, self.load_preset_button, self.save_preset_button,
                       self.reset_button):
            widget.setEnabled(not busy)
        previewing = busy and self._work.phase == 'preview'
        self.preview_button.setText('Cancel preview' if previewing else 'Preview')
        self.preview_button.setEnabled(not busy or (previewing and not self.progress.cancelled.is_set()))
        self.up_button.setEnabled(not busy and self.directory.parent != self.directory)
        self.rename_button.setEnabled(not busy and self._work.can_apply())
        self.undo_button.setEnabled(bool(not busy and self._work.receipt and self._work.receipt.entries))

    def _finished(self, result, error):
        state = self._work.finish()
        self.progress.hide()
        if state == 'scan':
            self._complete_scan(result, error)
        elif state == 'preview':
            self._complete_preview(result, error)
        else:
            self._complete_batch(result, error, applying=state == 'rename')

        # Replacing inputs starts another scan; do not publish idle between them.
        if self._work.pending_inputs is not None and not self._closing:
            self._replace_inputs()
            return
        if self._work.pending_preview:
            self._work.pending_preview = False
            self.preview_timer.start()
        self._update_actions()
        self.idle.emit()
        if self._closing:
            self.close()

    def _complete_scan(self, result, error):
        if self.progress.cancelled.is_set():
            error = 'Folder scan cancelled'
        if error:
            self.status.setText(error)
            return
        self.directory, items = result
        self.path_edit.setText(str(self.directory))
        self._fill(items)
        if self.directory.anchor != self._tree_anchor:
            self._tree_anchor = self.directory.anchor
            self.folder_model.setRootPath(self._tree_anchor)
        self._folder_reveal_pending = self.directory
        self._folder_reveal_timer.start(0)
        self.request_preview()

    def _complete_preview(self, result, error):
        if self.progress.cancelled.is_set():
            error = 'Preview cancelled'
        if error:
            self.status.setText(error)
            self._work.plan = None
            return
        self._show_plan(*result)

    def _complete_batch(self, result, error, *, applying):
        # A worker exception is separate from a batch result that reports rollback.
        if error:
            self.status.setText(error)
            if applying:
                self._work.plan = None
            return
        if not result.success:
            self._work.plan = None
            if result.recovery:
                paths = '\n'.join(f'{current} → {original}: {problem}'
                                  for current, original, problem in result.recovery)
                message = f'{result.error}\nManual recovery required:\n{paths}'
                self._work.receipt = None
            else:
                message = f'{result.error} Batch rolled back.'
            self.renamed.emit(result)
            self.status.setText(message)
            return

        mapping = {entry.source: entry.target for entry in result.entries}
        self._fill([(mapping.get(path, path), *details) for path, details in self._items.items()])
        self._work.receipt = result if applying else None
        self.renamed.emit(result)
        verb = 'renamed' if applying else 'restored'
        self.status.setText(f'{len(result.entries)} items {verb}. '
                            'Rules retained; change a rule or click Preview to prepare another batch.')

    def apply(self):
        if self.progress.busy or not self._work.can_apply():
            return False
        plan = self._work.plan
        self._start('rename', lambda report, cancelled: apply_renames(plan, report=report, cancelled=cancelled),
                    'Renaming selected items…')
        return True

    def undo(self):
        if self.progress.busy or not self._work.receipt:
            return False
        receipt = self._work.receipt
        self._start('undo', lambda report, cancelled: undo_renames(receipt, report=report, cancelled=cancelled),
                    'Restoring original names…')
        return True

    def save_preset(self):
        path, _ = qt.QFileDialog.getSaveFileName(self, 'Save rename rules', '', 'JSON rules (*.json)')
        if not path:
            return False
        try:
            data = json.dumps(asdict(self.controls.rules()), ensure_ascii=False, indent=2).encode('utf-8')
            file = qt.QSaveFile(path)
            if not file.open(qt.QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(file.errorString())
            if file.write(data) != len(data) or not file.commit():
                raise OSError(file.errorString())
            return True
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return False

    def load_preset(self):
        if self.progress.busy:
            return False
        path, _ = qt.QFileDialog.getOpenFileName(self, 'Load rename rules', '', 'JSON rules (*.json)')
        if not path:
            return False
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8'))
            self.controls.set_rules(RenameRules(**data))
            return True
        except (OSError, ValueError, TypeError, re.error, OverflowError) as error:
            self.status.setText(f'Could not load rules: {error}')
            return False

    def can_close(self):
        if self.progress.busy:
            self.progress.request_cancel()
            return False
        return True

    def closeEvent(self, event):
        if self.can_close():
            self.preview_timer.stop()
            self._folder_reveal_timer.stop()
            self._folder_reveal_pending = None
            super().closeEvent(event)
        else:
            self._closing = True
            event.ignore()
