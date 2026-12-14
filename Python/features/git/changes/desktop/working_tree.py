"""Index/worktree separation, selection-driven staging, and a commit draft."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance import spacing
from ...desktop.chrome import status_icon
from ...repository.models import status_label


class CommitMessage(qt.QPlainTextEdit):
    column_guide = 0

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.column_guide:
            painter = qt.QPainter(self.viewport())
            painter.setPen(self.palette().color(qt.QPalette.ColorRole.Mid))
            x = round(self.document().documentMargin() + self.fontMetrics().horizontalAdvance('M') * self.column_guide - self.horizontalScrollBar().value())
            painter.drawLine(x, 0, x, self.viewport().height())


class FileList(qt.QTreeWidget):
    """Checkbox presses stage directly without starting a competing preview read."""
    def mousePressEvent(self, event):
        item=self.itemAt(event.position().toPoint())
        if item and event.button() == qt.Qt.MouseButton.LeftButton:
            indicator=self.style().pixelMetric(qt.QStyle.PixelMetric.PM_IndicatorWidth)
            if event.position().x() < self.visualItemRect(item).left()+indicator+10:
                with qt.QSignalBlocker(self): self.setCurrentItem(item)
                item.setCheckState(0,qt.Qt.CheckState.Unchecked if item.checkState(0) == qt.Qt.CheckState.Checked else qt.Qt.CheckState.Checked)
                event.accept()
                return
        super().mousePressEvent(event)


class ChangesPanel(qt.QWidget):
    change_selected = qt.Signal(object, bool)
    stage_requested = qt.Signal(object)
    unstage_requested = qt.Signal(object)
    discard_requested = qt.Signal(object)
    commit_requested = qt.Signal(str, bool)
    edit_requested = qt.Signal(str)
    resolve_requested = qt.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(*spacing.NO_MARGINS)
        layout.setSpacing(spacing.NONE)
        self.filter = qt.QLineEdit()
        self.filter.setPlaceholderText('Filter pending files by path')
        qt.connect_search(self.filter, self._filter, pass_text=True)
        layout.addWidget(self.filter)
        self.file_split = qt.QSplitter(qt.Qt.Orientation.Vertical)
        self.staged_files = self._file_list('Staged files', True)
        self.unstaged_files = self._file_list('Unstaged files', False)
        self.files = self.unstaged_files
        self.file_split.setSizes([320, 320])
        layout.addWidget(self.file_split, 1)
        self.composer = qt.QWidget()
        composer_layout = qt.QVBoxLayout(self.composer)
        composer_layout.setContentsMargins(*spacing.margins(spacing.NORMAL, spacing.TIGHT))
        composer_layout.setSpacing(spacing.TIGHT)
        self.message = CommitMessage()
        self.message.setPlaceholderText('Commit message\n\nOptional description')
        self.message.setAccessibleName('Commit message')
        self.message.setMaximumHeight(56)
        composer_layout.addWidget(self.message)
        row = qt.QHBoxLayout()
        self.amend = qt.QCheckBox('Amend last commit')
        self.push_immediately = qt.QCheckBox('Push changes immediately to origin')
        self.push_immediately.setEnabled(False)
        self.commit_button = qt.QPushButton('Commit')
        self.commit_button.setEnabled(False)
        self.commit_button.clicked.connect(lambda: self.commit_requested.emit(self.message.toPlainText(), self.amend.isChecked()))
        self.amend.toggled.connect(self.update_commit_button)
        row.addWidget(self.push_immediately)
        row.addWidget(self.amend)
        row.addStretch()
        row.addWidget(self.commit_button)
        composer_layout.addLayout(row)
        self.changes = []
        self.commit_operation = ''
        self.default_push = False
        self.stage_on_double_click = False

    def set_push_target(self, branch, available):
        label = 'Push changes immediately to origin/' + branch if available else 'Push changes immediately to origin'
        if self.push_immediately.text() != label or not available:
            self.push_immediately.setChecked(available and self.default_push)
        self.push_immediately.setText(label)
        self.push_immediately.setEnabled(available)
        self.push_immediately.setToolTip('Push this branch after a successful commit.' if available else
                                        'Requires an origin remote and an attached branch.')

    def _file_list(self, title, staged):
        host = qt.QWidget()
        layout = qt.QVBoxLayout(host)
        layout.setContentsMargins(*spacing.NO_MARGINS)
        layout.setSpacing(spacing.NONE)
        header = qt.QWidget()
        row = qt.QHBoxLayout(header)
        row.setContentsMargins(*spacing.margins(spacing.NORMAL, spacing.HAIRLINE))
        label = qt.QLabel(title); label.setObjectName('fileSection')
        row.addWidget(label,1)
        button = qt.QToolButton(); button.setText('Unstage all' if staged else 'Stage all')
        button.clicked.connect(self.unstage_all if staged else self.stage_all)
        row.addWidget(button); layout.addWidget(header)
        tree = FileList()
        tree.setHeaderHidden(True)
        tree.setRootIsDecorated(False)
        tree.setUniformRowHeights(True)
        tree.setIconSize(qt.QSize(16, 16))
        tree.setSelectionMode(qt.QAbstractItemView.SelectionMode.ExtendedSelection)
        tree.setAccessibleName(title)
        tree.currentItemChanged.connect(lambda item, previous: self._selected(tree,item))
        tree.itemChanged.connect(self._checked)
        tree.itemDoubleClicked.connect(self._edit)
        tree.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
        tree.customContextMenuRequested.connect(lambda point: self._menu(tree,point))
        layout.addWidget(tree,1)
        self.file_split.addWidget(host)
        return tree

    def set_changes(self, changes):
        key = None
        for tree in (self.staged_files,self.unstaged_files):
            current=tree.currentItem()
            if current:
                data=current.data(0,qt.Qt.ItemDataRole.UserRole)
                if data: key=(data[0].path,data[1])
        self.changes = changes
        self.update_commit_button()
        for tree, staged in ((self.staged_files,True),(self.unstaged_files,False)):
            with qt.QSignalBlocker(tree):
                tree.clear()
                for change in sorted(changes,key=lambda c: c.path.casefold()):
                    if not (change.staged if staged else change.unstaged): continue
                    status='!' if change.conflict else '?' if change.index == '?' else (change.index if staged else change.worktree)
                    display=f'{change.original_path} → {change.path}' if change.original_path else change.path
                    item=qt.QTreeWidgetItem([display])
                    item.setIcon(0, status_icon(status))
                    item.setData(0,qt.Qt.ItemDataRole.UserRole,(change,staged))
                    item.setToolTip(0,display + f' · Status: {status_label(status)} ({status})' + (' · submodule' if change.submodule != 'N...' else ''))
                    item.setFlags(item.flags() | qt.Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(0,qt.Qt.CheckState.Checked if staged else qt.Qt.CheckState.Unchecked)
                    tree.addTopLevelItem(item)
                    if (change.path,staged) == key: tree.setCurrentItem(item)
        self._filter(self.filter.text())

    def update_commit_button(self):
        amend = self.amend.isChecked()
        self.commit_button.setText('Amend Commit' if amend else 'Commit')
        self.commit_button.setEnabled(
            self.commit_operation not in ('rebase', 'cherry-pick', 'revert')
            and not any(change.conflict for change in self.changes)
            and (amend or any(change.staged for change in self.changes)))
        self.message.setPlaceholderText('Leave blank to keep the last commit message' if amend else
                                        'Commit message\n\nOptional description')

    def _filter(self, text):
        term = text.casefold()
        for tree in (self.staged_files,self.unstaged_files):
            for i in range(tree.topLevelItemCount()):
                item=tree.topLevelItem(i)
                item.setHidden(term not in item.text(0).casefold())
            current = tree.currentItem()
            if current is not None and current.isHidden():
                tree.setCurrentItem(None)

    def _selected(self, tree, item):
        data=item.data(0,qt.Qt.ItemDataRole.UserRole) if item else None
        other = self.unstaged_files if tree is self.staged_files else self.staged_files
        if data:
            with qt.QSignalBlocker(other): other.clearSelection(); other.setCurrentItem(None)
            self.change_selected.emit(*data)
        elif other.currentItem() is None:
            self.change_selected.emit(None, False)

    def _checked(self, item, column):
        data=item.data(0,qt.Qt.ItemDataRole.UserRole)
        if data:
            change,staged=data
            checked=item.checkState(0) == qt.Qt.CheckState.Checked
            if checked != staged:
                # The checkbox reflects Git's index, including when the user
                # cancels confirmation before a refresh can run.
                with qt.QSignalBlocker(item.treeWidget()):
                    item.setCheckState(0, qt.Qt.CheckState.Checked if staged else qt.Qt.CheckState.Unchecked)
                (self.unstage_requested if staged else self.stage_requested).emit(self.paths([change], staged=staged))

    def _edit(self, item, column=0):
        data=item.data(0,qt.Qt.ItemDataRole.UserRole) if item else None
        if data:
            if self.stage_on_double_click and not data[0].conflict:
                (self.unstage_requested if data[1] else self.stage_requested).emit(self.paths([data[0]], staged=data[1]))
                return
            (self.resolve_requested if data[0].conflict else self.edit_requested).emit(data[0].path)

    def _menu(self, tree, point):
        item=tree.itemAt(point)
        if item:
            tree.setCurrentItem(item)
            change, staged = item.data(0, qt.Qt.ItemDataRole.UserRole)
            menu=qt.QMenu(self)
            menu.addAction('Unstage file' if staged else 'Stage file',self.unstage_selected if staged else self.stage_selected)
            if not staged and self.can_discard(change):
                menu.addAction('Discard file edits…',self.discard_selected)
            if change.conflict:
                menu.addAction('Resolve conflict…', lambda: self.resolve_requested.emit(change.path))
            if change.worktree != 'D':
                menu.addAction('Open working file in editor', lambda: self.edit_requested.emit(change.path))
            menu.exec(tree.viewport().mapToGlobal(point))

    @staticmethod
    def paths(changes, *, staged=False):
        paths = []
        for change in changes:
            paths.append(change.path)
            if change.original_path and (change.index if staged else change.worktree) == 'R':
                paths.append(change.original_path)
        return list(dict.fromkeys(paths))

    @staticmethod
    def can_discard(change):
        return (change.unstaged and change.index != '?' and not change.conflict
                and change.worktree not in ('R', 'C') and change.submodule == 'N...')

    def selected(self, staged=None):
        values = [item.data(0, qt.Qt.ItemDataRole.UserRole) for tree in (self.staged_files,self.unstaged_files) for item in tree.selectedItems()]
        return [change for change, side in filter(None, values) if staged is None or side == staged]

    def stage_selected(self): self.stage_requested.emit(self.paths(self.selected(False)))
    def unstage_selected(self): self.unstage_requested.emit(self.paths(self.selected(True), staged=True))
    def unstage_all(self): self.unstage_requested.emit(self.paths([c for c in self.changes if c.staged], staged=True))
    def stage_all(self): self.stage_requested.emit(self.paths([c for c in self.changes if c.unstaged]))
    def discard_selected(self): self.discard_requested.emit(self.selected(False))


def build_file_status(workspace):
    workspace.change_split = qt.QSplitter(qt.Qt.Orientation.Horizontal)
    workspace.change_split.addWidget(workspace.changes)
    workspace.change_preview_host = qt.QWidget()
    workspace.change_preview_layout = qt.QVBoxLayout(workspace.change_preview_host)
    workspace.change_preview_layout.setContentsMargins(*spacing.NO_MARGINS)
    workspace.change_preview_layout.addWidget(workspace.preview)
    workspace.change_split.addWidget(workspace.change_preview_host)
    workspace.change_split.setSizes([350, 650])
    change_view = qt.QWidget()
    change_layout = qt.QVBoxLayout(change_view)
    change_layout.setContentsMargins(*spacing.NO_MARGINS)
    change_layout.setSpacing(spacing.NONE)
    change_layout.addWidget(workspace.change_split, 1)
    change_layout.addWidget(workspace.changes.composer)
    workspace.views.addTab(change_view, 'File status')
