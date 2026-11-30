"""Desktop preview, progress and in-session retry for tablet folder uploads."""

from dataclasses import dataclass
from pathlib import Path

from commonUtils.ui import pyside as qt

from ..remarkable_send import SendDestination
from ..remarkable_upload import ConflictChoice, QualifiedFolderRoute, UploadBatch, UploadOutcome, plan_upload
from ..remarkable_upload_source import scan_upload

UNAVAILABLE = 'Publishing requires a tablet route qualified for folder creation and batch uploads.'


class UploadDetails(qt.QDialog):
    def __init__(self, parent, source, snapshot, destination, *, available=False, batch=None):
        super().__init__(parent)
        self.setWindowTitle('Upload folder preview' if batch is None else 'Upload results')
        self.resize(760, 460)
        layout = qt.QVBoxLayout(self)
        self.summary = qt.QLabel()
        self.summary.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.tree = qt.QTreeWidget()
        self.tree.setHeaderLabels(('Local folder and files', 'Tablet name', 'Outcome' if batch else 'Planned action'))
        self.tree.header().setSectionResizeMode(0, qt.QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.tree)
        self.choices = qt.QComboBox()
        self.choices.setAccessibleName('Name conflicts')
        self.choices.addItem('Choose how to handle name conflicts…', None)
        for choice in ConflictChoice:
            self.choices.addItem(choice.value, choice)
        layout.addWidget(self.choices)
        buttons = qt.QDialogButtonBox(qt.QDialogButtonBox.StandardButton.Close if batch
                                     else qt.QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        self.submit = None
        if batch is None:
            self.submit = buttons.addButton('Upload', qt.QDialogButtonBox.ButtonRole.AcceptRole)
            self.submit.clicked.connect(self.accept)
        layout.addWidget(buttons)

        def display():
            choice = self.choices.currentData()
            self.batch = batch or UploadBatch(plan_upload(source, snapshot, destination, choice or ConflictChoice.SKIP))
            items = self.batch.plan.items
            included = self.batch.included
            folders = sum(item.source.directory for item in included)
            skipped = len(items) - len(included)
            found = sum(bool(item.source.digest) for item in items)
            summary = (f'Tablet destination · {destination.label}\n{found} valid notebooks found · '
                       f'{len(included) - folders} notebooks and {folders} folders in plan · {skipped} skipped')
            self.summary.setToolTip(f'Tablet folder UUID · {destination.identity}' if destination.identity else 'My files')
            conflicts = any(item.conflict for item in items)
            self.choices.setVisible(batch is None and conflicts)
            if self.submit is not None:
                self.submit.setEnabled(available and bool(included) and (not conflicts or choice is not None))
                if not available:
                    summary += '\n' + UNAVAILABLE
            elif batch is not None:
                summary += f' · {batch.verified_count} verified'
            self.summary.setText(summary)
            self.tree.clear()
            rows = {}
            for item in items:
                target = item.target
                status = self.batch.status(item) if batch else item.action
                if batch is None and item.conflict and target is not None:
                    status += ' · name conflict'
                title = target.title if target else item.source.title if not item.source.issue else ''
                row = qt.QTreeWidgetItem((item.source.relative.name, title, status))
                row.setToolTip(0, item.source.relative.as_posix())
                if target is not None:
                    row.setToolTip(1, f'{target.destination.label} / {target.title}\n{target.identity}')
                row.setToolTip(2, status)
                parent_row = rows.get(item.source.relative.parent)
                if parent_row is None:
                    self.tree.addTopLevelItem(row)
                else:
                    parent_row.addChild(row)
                rows[item.source.relative] = row
            self.tree.expandAll()
        self.choices.currentIndexChanged.connect(display)
        display()


@dataclass
class UploadSession:
    route: QualifiedFolderRoute
    batch: UploadBatch
    busy: bool = False


# Retry state spans browser windows in this process. Only bounded metadata and hashes survive.
_pending_uploads: dict[tuple[str, int], UploadSession] = {}


class FolderUpload:
    def __init__(self, dialog, layout, route_for):
        self.dialog = dialog
        self.route_for = route_for
        self.preparing = None
        self.active = None
        self.last = None
        row = qt.QHBoxLayout()
        self.choose = qt.QPushButton('Upload folder…')
        self.choose.clicked.connect(self.pick)
        self.retry = qt.QPushButton('Retry folder upload')
        self.retry.clicked.connect(self.resume)
        self.results = qt.QPushButton('Upload results…')
        self.results.clicked.connect(self.show_results)
        for button in (self.choose, self.retry, self.results):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)

    def route(self):
        endpoint = self.dialog.connected_endpoint
        return self.route_for(endpoint) if self.route_for is not None and endpoint is not None else None

    def update(self, idle, connected, destination):
        endpoint = self.dialog.connected_endpoint
        session = _pending_uploads.get(endpoint)
        route = self.route()
        self.choose.setEnabled(idle and connected and destination is not None and session is None)
        self.choose.setToolTip('Preview local notebooks and folders.' if route else UNAVAILABLE)
        self.retry.setVisible(session is not None)
        self.retry.setEnabled(idle and connected and session is not None and not session.busy
                              and session.route is route)
        if session:
            tip = ('Continue the confirmed upload to ' + session.batch.plan.destination.label
                   if session.route is route else 'Reconnect using the original tablet and qualified upload route.')
            self.retry.setToolTip(tip)
        last = self.last is not None and self.last[0] == endpoint and self.last[1].route is route
        self.results.setVisible(session is not None or last)
        self.results.setEnabled(idle and connected and (not session.busy and session.route is route if session else last))

    def pick(self):
        dialog = self.dialog
        endpoint = dialog.connected_endpoint
        if not self.choose.isEnabled() or endpoint in _pending_uploads:
            return
        snapshot = dialog.browser.snapshot
        destination = SendDestination.from_snapshot(snapshot, dialog.browser.directory)
        context = endpoint, snapshot, destination, self.route(), dialog.connection_generation
        dialog.prompting = True
        dialog.update_actions()
        try:
            path = qt.QFileDialog.getExistingDirectory(dialog, 'Choose a local notebook folder', '',
                                                        qt.QFileDialog.Option.DontResolveSymlinks)
        finally:
            dialog.prompting = False
            dialog.update_actions()
        if path and self.matches(context):
            self.preparing = context
            dialog.progress.start(lambda report, cancelled: scan_upload(Path(path), report=report, cancelled=cancelled),
                                  message='Checking the notebook folder…')
            dialog.update_actions()

    def matches(self, context):
        endpoint, snapshot, destination, route, generation = context
        return (generation == self.dialog.connection_generation and endpoint not in _pending_uploads
                and destination is not None and self.dialog.same_send_destination(endpoint, snapshot, destination)
                and self.route() is route)

    def confirm(self, source, context):
        dialog = self.dialog
        if not self.matches(context):
            dialog.progress.message.setText('The connection or destination changed. Preview the folder again.')
            return
        endpoint, snapshot, destination, route, _generation = context
        dialog.prompting = True
        dialog.update_actions()
        try:
            details = UploadDetails(dialog, source, snapshot, destination, available=route is not None)
            try:
                accepted = details.exec() == qt.QDialog.DialogCode.Accepted and details.submit.isEnabled()
                batch = details.batch
            finally:
                details.deleteLater()
        finally:
            dialog.prompting = False
            dialog.update_actions()
        if not accepted or route is None:
            dialog.progress.message.setText('Folder preview closed.')
            return
        if not self.matches(context):
            dialog.progress.message.setText('The connection or destination changed. Preview the folder again.')
            return
        _pending_uploads[endpoint] = UploadSession(route, batch)
        self.resume()

    def resume(self):
        dialog = self.dialog
        endpoint = dialog.connected_endpoint
        session = _pending_uploads.get(endpoint)
        if (dialog.progress.busy or dialog.prompting or session is None or session.busy
                or endpoint != (dialog.host.text().strip(), dialog.port.value()) or self.route() is not session.route):
            return
        self.active = endpoint, session, dialog.connection_generation
        session.busy = True
        dialog.progress.start(lambda report, cancelled: session.batch.run(session.route, report=report,
                                                                         cancelled=cancelled),
                              message='Checking the upload against the tablet…')
        dialog.update_actions()

    def completed(self, result, error):
        dialog = self.dialog
        if self.preparing is not None:
            context, self.preparing = self.preparing, None
            if result is not None and not error and not dialog.progress.cancelled.is_set():
                self.confirm(result, context)
            return True
        if self.active is None:
            return False
        (endpoint, session, generation), self.active = self.active, None
        session.busy = False
        batch = session.batch
        if not batch.unfinished:
            _pending_uploads.pop(endpoint)
        self.last = endpoint, session
        outcome = result if isinstance(result, UploadOutcome) else UploadOutcome(error or 'Upload interrupted.')
        if (generation == dialog.connection_generation and dialog.connected_endpoint == endpoint
                and endpoint == (dialog.host.text().strip(), dialog.port.value()) and self.route() is session.route):
            if outcome.snapshot is not None:
                dialog.restore_browse = dialog.remember_browse()
                dialog.install_snapshot(outcome.snapshot)
            total = len(batch.included)
            count = batch.verified_count
            dialog.progress.message.setText(f'{outcome.message} {count} of {total} verified.')
            dialog.progress.bar.setValue(1000 * count // max(1, total))
        return True

    def show_results(self):
        dialog = self.dialog
        endpoint = dialog.connected_endpoint
        session = _pending_uploads.get(endpoint)
        if session is None and self.last and self.last[0] == endpoint:
            session = self.last[1]
        if not self.results.isEnabled() or not session or session.busy or session.route is not self.route():
            return
        plan = session.batch.plan
        details = UploadDetails(dialog, plan.source, None, plan.destination, batch=session.batch)
        # Let the user retire a settled, partial plan. Uncertain submissions keep their UUID.
        discard = None
        if session.batch.unfinished and session.batch.pending is None:
            discard = qt.QPushButton('End this upload and keep verified items', details)
            details.layout().addWidget(discard)
            discard.clicked.connect(details.accept)
        try:
            if (details.exec() == qt.QDialog.DialogCode.Accepted and discard is not None
                    and _pending_uploads.get(endpoint) is session and not session.busy and session.batch.pending is None):
                del _pending_uploads[endpoint]
                self.last = endpoint, session
        finally:
            details.deleteLater()
            dialog.update_actions()
