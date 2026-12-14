"""Desktop preview and results for a read-only batch download."""

from commonUtils.ui import pyside as qt


class DownloadDetails(qt.QDialog):
    def __init__(self, parent, batch, *, outcome=None, replaces_pending=False):
        super().__init__(parent)
        self.setWindowTitle('Download selected' if outcome is None else 'Download results')
        self.resize(760, 440)
        self.batch = batch
        self.outcome = outcome
        layout = qt.QVBoxLayout(self)
        self.summary = qt.QLabel()
        self.summary.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.paths = qt.QTreeWidget()
        self.paths.setHeaderLabels(('Relative path', 'Tablet name', 'Status'))
        self.paths.setRootIsDecorated(False)
        self.paths.setUniformRowHeights(True)
        self.paths.header().setSectionResizeMode(0, qt.QHeaderView.ResizeMode.Stretch)
        self.paths.header().setSectionResizeMode(2, qt.QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.paths, 1)
        buttons = qt.QDialogButtonBox(qt.QDialogButtonBox.StandardButton.Close if outcome is not None
                                     else qt.QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        self.conflicts = qt.QComboBox()
        if outcome is None:
            if any(entry.conflict for entry in batch.plan.entries):
                self.conflicts.setAccessibleName('Existing destination items')
                self.conflicts.addItems(('Keep both (use a numbered name)', 'Skip conflicting files and folders'))
                self.conflicts.currentIndexChanged.connect(self.update_preview)
                layout.addWidget(self.conflicts)
            if replaces_pending:
                label = qt.QLabel('Starting a new download drops the previous list of unfinished entries.')
                label.setWordWrap(True)
                layout.addWidget(label)
            self.download = buttons.addButton('Start new download' if replaces_pending else 'Download',
                                              qt.QDialogButtonBox.ButtonRole.AcceptRole)
            self.download.clicked.connect(self.accept)
        layout.addWidget(buttons)
        self.update_preview()

    def update_preview(self, *_):
        batch = self.batch
        entries = batch.plan.entries
        if self.outcome is None:
            batch.skip_existing = self.conflicts.currentIndex() == 1
            included = batch.remaining
            notebooks = sum(not item.directory for item in included)
            folders = len(included) - notebooks
            summary = f'Notebooks {notebooks} · Folders {folders}\n{batch.plan.destination}'
            self.download.setEnabled(bool(included))
        else:
            status = 'Cancelled' if self.outcome.cancelled else self.outcome.error
            unfinished = {entry.identity for entry in batch.remaining}
            summary = f'{len(batch.completed)} complete · {len(unfinished)} unfinished\n{batch.plan.destination}'
            if status:
                summary += f'\n{status}'
            entries = sorted(entries, key=lambda entry: entry.identity not in unfinished)
        self.summary.setText(summary)
        self.paths.clear()
        for entry in entries:
            path = entry.relative.as_posix() + ('/' if entry.directory else '')
            if batch.skips(entry):
                status = 'Skipped' if self.outcome is not None else 'Will skip'
            elif self.outcome is not None:
                status = 'Complete' if entry.identity in batch.completed else 'Unfinished'
            else:
                status = 'Name adjusted' if entry.adjusted else ''
            row = qt.QTreeWidgetItem((path, entry.title, status))
            row.setToolTip(0, path)
            self.paths.addTopLevelItem(row)
