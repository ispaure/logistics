"""Bulk rename widget layout: folder bar and filters, folder tree and preview table, rules and action buttons."""

from commonUtils.ui import pyside as qt
from commonUtils.ui.settings.forms import settings_form
from commonUtils.ui.appearance.status_line import StatusLine
from commonUtils.ui.tasks.operation_progress import OperationProgress
from commonUtils.ui.file_browser.controls import navigation_button
from commonUtils.ui.file_browser.model import BasicFileIcons
from commonUtils.filesystem.rename import RenameRules
from .folder_tree import FolderTree
from .rules import RenameRuleControls
from .preview import RenamePreviewDelegate


class BulkRenameLayoutMixin:
    """Build ``BulkRenameWidget``'s retained controls and connect them to its actions."""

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
        scope_button.setText('Scope')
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
        self._folder_icon_provider = BasicFileIcons()
        self.folder_model.setIconProvider(self._folder_icon_provider)
        # Navigation must include hidden ancestors (e.g. macOS /private or
        # dot-directories) so a directly opened folder can always be revealed.
        # Candidate visibility is still controlled separately by the file filter.
        self.folder_model.setFilter(qt.QDir.Filter.Dirs | qt.QDir.Filter.AllDirs
                                    | qt.QDir.Filter.NoDotAndDotDot | qt.QDir.Filter.Hidden)
        self.folder_model.setOption(qt.QFileSystemModel.Option.DontUseCustomDirectoryIcons)
        # Keep a stable filesystem/drive tree. The file list's working directory
        # must never become the tree's view root, hiding that folder and its peers.
        self.folder_model.directoryLoaded.connect(self._folder_directory_loaded)
        self.folder_model.setRootPath(self._tree_anchor)
        self.folder_tree = FolderTree(self.folder_model)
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
        header.setResizeContentsPrecision(0)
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
        presets.setText('Rule presets')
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
