"""Desktop Debug browser for downloading and sending native notebooks."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress
from ..archive import safe_stem
from ..download import MAX_ENTRIES, DownloadBatch, DownloadOutcome, plan_download
from ..send import (QualifiedSendRoute, SendDestination, SendResult, SendTarget, prepare_file,
                              reconcile_send, send_notebook)
from ..ssh import DEFAULT_HOST, DEFAULT_PORT, TABLET_USER, UUID, export_document, list_snapshot
from ..store import TabletSnapshot
from ..transfer import PreparedUpload
from .browser import TabletBrowser
from .paste import TabletPaste
from .download import DownloadDetails
from .upload import FolderUpload

TITLE = 'reMarkable notebook transfers'
SEND_UNAVAILABLE = 'Send is unavailable until a supported transfer route passes tablet qualification.'

@dataclass
class PendingSend:
    route: QualifiedSendRoute
    target: SendTarget
    busy: bool = False


# Keep unresolved IDs across browser windows without retaining candidate bytes.
_pending_sends: dict[tuple[str, int], PendingSend] = {}


class RetrievalDialog(qt.QDialog):
    def __init__(self, parent=None, *, qualified_send_route=None, qualified_upload_route=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.resize(820, 560)
        self.connected_endpoint = None
        self.prompting = False
        self.connection_generation = 0
        self.restore_browse = None
        self.paste = TabletPaste(self) if qualified_send_route is None else None
        self.qualified_send_route = qualified_send_route
        self.preparing_send = None
        self.active_send = None
        self.download_batch = None
        self.download_endpoint = None
        self.download_outcome = None
        self.active_download = False
        layout = qt.QVBoxLayout(self)
        hint = qt.QLabel('Connect over USB or Wi-Fi and keep the tablet awake. OpenSSH handles any password prompt.')
        hint.setWordWrap(True)
        layout.addWidget(hint)

        connection = qt.QHBoxLayout()
        from ...config.settings import remarkable_endpoint
        saved_host, saved_port = remarkable_endpoint()
        self.host = qt.QLineEdit(saved_host)
        address_label = qt.QLabel('&Address')
        address_label.setBuddy(self.host)
        self.port = qt.QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(saved_port)
        port_label = qt.QLabel('&Port')
        port_label.setBuddy(self.port)
        self.connect_button = qt.QPushButton('Connect')
        self.connect_button.clicked.connect(self.connect_tablet)
        self.host.returnPressed.connect(self.connect_tablet)
        self.host.textChanged.connect(self.update_actions)
        self.port.valueChanged.connect(self.update_actions)
        connection.addWidget(address_label)
        connection.addWidget(self.host, 1)
        connection.addWidget(port_label)
        connection.addWidget(self.port)
        connection.addWidget(qt.QLabel(f'Username: {TABLET_USER}'))
        connection.addWidget(self.connect_button)
        layout.addLayout(connection)

        self.browser_layout = qt.QVBoxLayout()
        layout.addLayout(self.browser_layout, 1)
        self.browser = None
        self.install_snapshot(TabletSnapshot.from_metadata({}))
        self.progress = OperationProgress(self)
        self.progress.message.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.progress.completed.connect(self.completed)
        layout.addWidget(self.progress)

        self.send_status = qt.QLabel()
        self.send_status.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.send_status.setWordWrap(True)
        layout.addWidget(self.send_status)
        self.upload = FolderUpload(self, layout, qualified_upload_route)
        buttons = qt.QDialogButtonBox(qt.QDialogButtonBox.StandardButton.Close)
        self.save_button = buttons.addButton('Retrieve…', qt.QDialogButtonBox.ButtonRole.ActionRole)
        self.save_button.clicked.connect(self.choose_destination)
        self.download_button = buttons.addButton('Download selected…', qt.QDialogButtonBox.ButtonRole.ActionRole)
        self.download_button.clicked.connect(self.choose_download_folder)
        self.retry_button = buttons.addButton('Retry unfinished', qt.QDialogButtonBox.ButtonRole.ActionRole)
        self.retry_button.clicked.connect(self.start_download)
        self.results_button = buttons.addButton('Download results', qt.QDialogButtonBox.ButtonRole.ActionRole)
        self.results_button.clicked.connect(self.show_download_results)
        self.send_button = buttons.addButton('Send to tablet…', qt.QDialogButtonBox.ButtonRole.ActionRole)
        self.send_button.clicked.connect(self.paste.start if self.paste else self.choose_send_file)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.close_button = buttons.button(qt.QDialogButtonBox.StandardButton.Close)
        self.update_actions()

    def embed(self):
        """Show the tablet browser inside a page (Workspaces › Server › reMarkable)."""
        self.setWindowFlags(qt.Qt.WindowType.Widget)
        self.close_button.hide()
        return self

    def stop_embedded(self):
        """Cancel tablet work before the hosting page closes; True if work had to stop."""
        if self.progress.busy:
            self.progress.request_cancel()
            return True
        return bool(self.browser.stop())

    def update_actions(self, *_):
        idle = not self.progress.busy and not self.prompting
        connected = (self.host.text().strip(), self.port.value()) == self.connected_endpoint
        self.host.setEnabled(idle)
        self.port.setEnabled(idle)
        self.connect_button.setEnabled(idle and bool(self.host.text().strip()))
        self.browser.setEnabled(idle and connected)
        selected = self.browser.selected_identities()
        document = self.browser.snapshot.entries.get(selected[0]) if len(selected) == 1 else None
        self.save_button.setEnabled(idle and connected and document is not None and not document.directory)
        self.download_button.setEnabled(idle and connected and 0 < len(selected) <= MAX_ENTRIES
                                        and all(UUID.fullmatch(key) for key in selected))
        self.download_button.setToolTip(f'Select up to {MAX_ENTRIES} folders and notebooks.'
                                        if len(selected) > MAX_ENTRIES else '')
        # The batch state belongs to the worker until the operation retires.
        unfinished = not self.progress.busy and self.download_batch is not None and bool(self.download_batch.remaining)
        self.retry_button.setVisible(unfinished)
        self.retry_button.setEnabled(unfinished and idle and connected
                                     and self.download_endpoint == self.connected_endpoint)
        self.results_button.setVisible(self.download_outcome is not None)
        self.results_button.setEnabled(idle and self.download_outcome is not None)
        route = self.send_route()
        destination = SendDestination.from_snapshot(self.browser.snapshot, self.browser.directory)
        self.upload.update(idle, connected, destination)
        if self.paste:
            self.paste.update(idle and connected, destination)
            return
        pending = _pending_sends.get(self.connected_endpoint) if route is not None else None
        self.send_button.setText('Check Send Status' if pending else 'Send to tablet…')
        if pending is not None:
            can_send = pending.route is route and not pending.busy
            status = f'A send to {pending.target.destination.label} is awaiting verification.'
            if pending.route is not route:
                status += ' Reconnect using the original transfer route.'
        else:
            can_send = route is not None and destination is not None
            status = SEND_UNAVAILABLE if route is None else ''
            if route is not None and destination is None:
                status = 'Open My files or a tablet folder to send a notebook.'
        self.send_button.setEnabled(idle and connected and can_send)
        if connected and destination is not None:
            status = f'Send destination · {destination.label}\n{status}'.rstrip()
        self.send_status.setText(status)
        self.send_button.setToolTip(status)

    def send_route(self):
        endpoint = (self.host.text().strip(), self.port.value())
        if endpoint == self.connected_endpoint and self.qualified_send_route is not None:
            return self.qualified_send_route(endpoint)
        return None

    def remember_browse(self):
        return (self.browser.snapshot.ancestry(self.browser.directory), self.browser.selected(),
                self.browser.search.text(), self.browser.view_selector.currentIndex())

    def connect_tablet(self):
        host = self.host.text().strip()
        port = self.port.value()
        if self.progress.busy or self.prompting or not host:
            return
        self.restore_browse = None
        if self.connected_endpoint == (host, port):
            self.restore_browse = self.remember_browse()
        self.connected_endpoint = None
        self.connection_generation += 1
        generation = self.connection_generation
        self.progress.start(lambda _report, cancelled: (generation, (host, port), list_snapshot(host, cancelled, port=port)),
                            message='Connecting and reading the tablet’s folders…')
        self.update_actions()

    def install_snapshot(self, snapshot):
        if self.browser is not None:
            if self.browser.stop():
                raise RuntimeError('Wait for tablet browser operations to retire.')
            self.browser_layout.removeWidget(self.browser)
            self.browser.hide()
            self.browser.deleteLater()
        self.browser = TabletBrowser(snapshot, self)
        self.browser_layout.addWidget(self.browser)
        if self.paste:
            self.paste.attach(self.browser)
        if self.restore_browse is not None:
            ancestry, selected, query, view = self.restore_browse
            self.restore_browse = None
            directory = next(key for key in reversed(ancestry) if key in snapshot.children)
            self.browser.navigate(directory)
            self.browser.search.setText(query)
            self.browser.view_selector.setCurrentIndex(view)
            if selected in snapshot.entries and directory in snapshot.ancestry(selected):
                index = self.browser.model.browse_index(selected)
                if index.isValid():
                    self.browser.views.select_source(index)
        self.browser.selection_changed.connect(self.update_actions)
        self.browser.directory_changed.connect(self.update_actions)
        self.browser.retrieve.connect(self.choose_destination)
        self.browser.refresh_requested.connect(self.connect_tablet)

    def choose_destination(self, *_):
        if not self.save_button.isEnabled():
            return
        snapshot = self.browser.snapshot
        identity = self.browser.selected()
        document = snapshot.entries[identity]
        name = safe_stem(document.title, directory=False)
        downloads = qt.QStandardPaths.writableLocation(qt.QStandardPaths.StandardLocation.DownloadLocation)
        host, port = self.connected_endpoint
        from .destination import choose_destination
        self.prompting = True
        self.update_actions()
        try:
            choice = choose_destination(self, Path(downloads) / f'{name}.rmdoc')
        except (OSError, ValueError) as error:
            qt.QMessageBox.warning(self, 'Retrieve notebook', str(error))
            return
        finally:
            self.prompting = False
            self.update_actions()
        if (choice is None or self.browser.snapshot is not snapshot
                or (self.host.text().strip(), self.port.value()) != (host, port)):
            return
        destination, revision = choice
        self.progress.start(lambda report, cancelled: export_document(
            host, identity, destination, port=port, expected_revision=revision, report=report, cancelled=cancelled),
            message='Connecting to retrieve notebook…')
        self.update_actions()

    def choose_download_folder(self):
        if not self.download_button.isEnabled():
            return
        endpoint = self.connected_endpoint
        snapshot = self.browser.snapshot
        selected = self.browser.selected_identities()
        downloads = qt.QStandardPaths.writableLocation(qt.QStandardPaths.StandardLocation.DownloadLocation)
        self.prompting = True
        self.update_actions()
        try:
            folder = qt.QFileDialog.getExistingDirectory(self, 'Choose a download folder', downloads)
            if not folder:
                return
            batch = DownloadBatch(plan_download(snapshot, selected, folder))
            details = DownloadDetails(self, batch, replaces_pending=self.download_batch is not None
                                      and bool(self.download_batch.remaining))
            try:
                if details.exec() != qt.QDialog.DialogCode.Accepted:
                    return
            finally:
                details.deleteLater()
        except (OSError, RuntimeError, ValueError) as error:
            qt.QMessageBox.warning(self, 'Download selected', str(error))
            return
        finally:
            self.prompting = False
            self.update_actions()
        if (self.browser.snapshot is snapshot
                and endpoint == self.connected_endpoint == (self.host.text().strip(), self.port.value())):
            self.download_endpoint = endpoint
            self.download_batch = batch
            self.download_outcome = None
            self.start_download()

    def start_download(self):
        batch = self.download_batch
        endpoint = self.download_endpoint
        if (self.progress.busy or self.prompting or batch is None or not batch.remaining
                or endpoint != self.connected_endpoint or endpoint != (self.host.text().strip(), self.port.value())):
            return
        snapshot = self.browser.snapshot
        self.active_download = True
        self.progress.start(lambda report, cancelled: batch.run(
            endpoint, snapshot, report=report, cancelled=cancelled), message='Preparing to download…')
        self.update_actions()

    def show_download_results(self):
        if not self.results_button.isEnabled():
            return
        details = DownloadDetails(self, self.download_batch, outcome=self.download_outcome)
        try:
            details.exec()
        finally:
            details.deleteLater()

    def choose_send_file(self, *_):
        if not self.send_button.isEnabled():
            return
        endpoint = self.connected_endpoint
        route = self.send_route()
        if route is None:
            return
        pending = _pending_sends.get(endpoint)
        if pending is not None:
            if route is pending.route and not pending.busy:
                self.start_send(endpoint, pending)
            return
        snapshot = self.browser.snapshot
        destination = SendDestination.from_snapshot(snapshot, self.browser.directory)
        if destination is None:
            return
        self.prompting = True
        self.update_actions()
        try:
            path, _ = qt.QFileDialog.getOpenFileName(self, 'Choose a notebook to send', '',
                                                      'reMarkable notebook (*.rmdoc)')
        finally:
            self.prompting = False
            self.update_actions()
        if not path or not self.same_send_destination(endpoint, snapshot, destination):
            return
        self.preparing_send = endpoint, route, snapshot, destination
        self.progress.start(lambda _report, cancelled: prepare_file(Path(path), cancelled=cancelled),
                            message='Checking the selected RMDOC…')
        self.update_actions()

    def same_send_destination(self, endpoint, snapshot, destination):
        return (endpoint == self.connected_endpoint == (self.host.text().strip(), self.port.value())
                and self.browser.snapshot is snapshot and self.browser.directory == destination.identity)

    def confirm_send(self, candidate, endpoint, route, snapshot, destination):
        if (not self.same_send_destination(endpoint, snapshot, destination)
                or self.send_route() is not route or endpoint in _pending_sends):
            self.progress.message.setText('The tablet connection or destination changed. Choose the file again.')
            return
        title = candidate.title
        collision = any(snapshot.entries[key].title.casefold() == title.casefold()
                        for key in snapshot.children[destination.identity])
        dialog = qt.QMessageBox(self)
        dialog.setWindowTitle('Send notebook to tablet')
        dialog.setTextFormat(qt.Qt.TextFormat.PlainText)
        dialog.setText(f'Send “{title}” to {destination.label}?')
        if collision:
            dialog.setInformativeText('An item in this folder already has this name.')
        send = dialog.addButton('Keep both' if collision else 'Send', qt.QMessageBox.ButtonRole.AcceptRole)
        cancel = dialog.addButton(qt.QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(cancel if collision else send)
        self.prompting = True
        self.update_actions()
        try:
            dialog.exec()
            accepted = dialog.clickedButton() is send
        finally:
            dialog.deleteLater()
            self.prompting = False
            self.update_actions()
        if not accepted:
            self.progress.message.setText('Send cancelled.')
            return
        if (not self.same_send_destination(endpoint, snapshot, destination)
                or self.send_route() is not route or endpoint in _pending_sends):
            self.progress.message.setText('The tablet connection or destination changed. Choose the file again.')
            return
        target = SendTarget(str(uuid4()), destination, title)
        pending = PendingSend(route, target)
        _pending_sends[endpoint] = pending
        self.start_send(endpoint, pending, candidate=candidate, keep_both=collision)

    def start_send(self, endpoint, pending, *, candidate=None, keep_both=False):
        host, port = endpoint
        route, target = pending.route, pending.target

        def read_snapshot(cancelled):
            return list_snapshot(host, cancelled, port=port)

        def work(report, cancelled):
            if candidate is None:
                return reconcile_send(route, target, read_snapshot, report=report, cancelled=cancelled)
            return send_notebook(route, target, candidate, read_snapshot, keep_both=keep_both,
                                 report=report, cancelled=cancelled)

        pending.busy = True
        self.active_send = endpoint, pending
        message = 'Checking send status…' if candidate is None else 'Sending notebook to the tablet…'
        self.progress.start(work, message=message)
        self.update_actions()

    def completed(self, result, error):
        if self.paste and self.paste.completed(result, error):
            self.update_actions()
            return
        if self.upload.completed(result, error):
            self.update_actions()
            return
        preparation, self.preparing_send = self.preparing_send, None
        submission, self.active_send = self.active_send, None
        if self.active_download:
            self.active_download = False
            self.download_outcome = result if isinstance(result, DownloadOutcome) else DownloadOutcome(error=error)
            batch = self.download_batch
            summary = f'{len(batch.completed)} entries complete · {len(batch.remaining)} unfinished'
            if self.download_outcome.cancelled:
                summary = f'Download cancelled. {summary}'
            elif self.download_outcome.error:
                summary = f'Download interrupted. {summary}. {self.download_outcome.error}'
            self.progress.message.setText(summary)
            total = len(batch.completed) + len(batch.remaining)
            self.progress.bar.setValue(1000 * len(batch.completed) // max(total, 1))
        elif submission is not None:
            endpoint, pending = submission
            pending.busy = False
            target = pending.target
            if isinstance(result, SendResult):
                if not result.pending:
                    _pending_sends.pop(endpoint)
                if result.snapshot is not None and endpoint == self.connected_endpoint:
                    self.restore_browse = (result.snapshot.ancestry(target.destination.identity),
                                           target.identity, '', self.browser.view_selector.currentIndex())
                    self.install_snapshot(result.snapshot)
                self.progress.message.setText(result.message)
            else:
                self.progress.message.setText(f'Send status is uncertain. Check Send Status to continue. {error}')
        elif self.progress.cancelled.is_set() and not isinstance(result, Path):
            self.progress.message.setText('Cancelled.')
        elif isinstance(result, PreparedUpload):
            self.confirm_send(result, *preparation)
        elif not error and isinstance(result, tuple):
            generation, endpoint, snapshot = result
            if generation != self.connection_generation or endpoint != (self.host.text().strip(), self.port.value()):
                self.update_actions()
                return
            self.install_snapshot(snapshot)
            self.connected_endpoint = endpoint
            count = sum(not entry.directory for entry in snapshot.entries.values())
            self.progress.message.setText(f'Found {count} documents.')
        elif not error and isinstance(result, Path):
            self.progress.message.setText(f'Saved {result}')
        self.update_actions()

    def reject(self):
        if self.prompting:
            return
        if self.progress.busy:
            self.progress.request_cancel()
            return
        if not self.browser.stop():
            super().reject()

    def closeEvent(self, event):
        if self.prompting:
            event.ignore()
            return
        if self.progress.busy:
            self.progress.request_cancel()
            event.ignore()
            return
        if self.browser.stop():
            event.ignore()
        else:
            super().closeEvent(event)
