"""Paste local files into the currently open reMarkable folder."""

from contextlib import ExitStack

from commonUtils.runtime.operations import OperationCancelled
from commonUtils.ui import pyside as qt
from commonUtils.ui.file_browser.file_actions import clipboard_files, prune_cut_clipboard
from services.documents.mutations import delete_document_tree
from services.documents.storage import FileItem, local_document_provider
from ..batch import Outcome, Selection, prepare_selection, reconcile, transfer
from ..send import SendDestination
from .ssh_batch import open_route

# Retain only target UUIDs and destination metadata when the acknowledgement is lost.
_pending = {}


class TabletPaste:
    def __init__(self, dialog):
        self.dialog = dialog
        self.active = self.review = None
        self.clipboard = None

    def attach(self, browser):
        paste = qt.QAction('Paste', browser.views)
        paste.setShortcut(qt.QKeySequence.StandardKey.Paste)
        paste.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        paste.triggered.connect(self.start)
        browser.views.addAction(paste)

    def update(self, ready, destination):
        dialog = self.dialog
        pending = _pending.get(dialog.connected_endpoint)
        dialog.send_button.setText('Check Send Status' if pending else 'Paste')
        dialog.send_button.setEnabled(ready and bool(pending or destination))
        if pending:
            hint = 'Check the previous transfer before pasting again.'
        elif destination:
            hint = (f'Paste into {destination.label} · Copy or cut .rmdoc files, then paste here. '
                    'Cut removes originals after verification.')
        else:
            hint = 'Open My files or a tablet folder to paste notebooks.'
        dialog.send_status.setText(hint)
        dialog.send_button.setToolTip(hint)

    def start(self, *_):
        dialog = self.dialog
        if not dialog.send_button.isEnabled() or dialog.prompting or dialog.progress.busy:
            return
        endpoint = dialog.connected_endpoint
        if endpoint is None or endpoint != (dialog.host.text().strip(), dialog.port.value()):
            return
        pending = _pending.get(endpoint)
        if pending:
            self.submit(endpoint, pending)
            return
        snapshot = dialog.browser.snapshot
        destination = SendDestination.from_snapshot(snapshot, dialog.browser.directory)
        if destination is None:
            return
        request = clipboard_files()
        paths, moving, _ = request
        mime = qt.QApplication.clipboard().mimeData()
        sources = getattr(mime, 'sources', ()) if mime and mime.hasFormat('application/x-logistics-private-move') else ()
        if not paths and not sources:
            qt.QMessageBox.information(dialog, 'Paste notebooks',
                'Copy or cut one or more .rmdoc files, then paste into the open tablet folder.')
            return
        self.clipboard = mime if sources else request
        self.review = endpoint, snapshot, destination

        def check(report, cancelled):
            if sources:
                items = tuple(FileItem(s.provider, s.path, s.revision) for s in sources)
            else:
                items = tuple(FileItem(local_document_provider(path.parent), path.name) for path in paths)
            return prepare_selection(items, bool(sources) or moving, snapshot, destination, cancelled,
                                     lambda text: report(0, 0, text))
        dialog.progress.start(check, message='Checking selected notebooks…')
        dialog.update_actions()

    def confirm(self, plan):
        modal = qt.QMessageBox(self.dialog)
        modal.setWindowTitle('Transfer notebooks')
        modal.setTextFormat(qt.Qt.TextFormat.PlainText)
        modal.setText(plan.prompt)
        label = 'Keep both' if plan.collisions else 'Move' if plan.moving else 'Copy'
        accept = modal.addButton(label, qt.QMessageBox.ButtonRole.AcceptRole)
        modal.setDefaultButton(modal.addButton(qt.QMessageBox.StandardButton.Cancel))
        self.dialog.prompting = True
        self.dialog.update_actions()
        try:
            modal.exec()
            return modal.clickedButton() is accept
        finally:
            self.dialog.prompting = False
            modal.deleteLater()

    def submit(self, endpoint, targets, plan=None):
        self.active = endpoint, targets
        _pending[endpoint] = targets

        def run(report, cancelled):
            with ExitStack() as stack:
                try:
                    route = stack.enter_context(open_route(endpoint, cancelled))
                except (OSError, ValueError, OperationCancelled) as error:
                    return Outcome(str(error) or 'Connection cancelled.', pending=plan is None)
                if plan is None:
                    return reconcile(route, targets)
                return transfer(route, plan, cancelled, lambda text: report(0, 0, text), delete_document_tree)
        self.dialog.progress.start(run, message='Connecting to the tablet…')
        self.dialog.update_actions()

    def completed(self, result, error):
        dialog = self.dialog
        if self.review is not None:
            endpoint, snapshot, destination = self.review
            self.review = None
            if (isinstance(result, Selection) and not dialog.progress.cancelled.is_set()
                    and dialog.same_send_destination(endpoint, snapshot, destination)
                    and self.confirm(result) and dialog.same_send_destination(endpoint, snapshot, destination)
                    and endpoint not in _pending):
                self.submit(endpoint, result.targets, result)
            else:
                self.clipboard = None
                dialog.progress.message.setText(error or 'Transfer cancelled.')
            return True
        if not self.active:
            return False
        endpoint, targets = self.active
        self.active = None
        request, self.clipboard = self.clipboard, None
        if not isinstance(result, Outcome):
            dialog.progress.message.setText((error or 'Transfer interrupted.') + ' Check Send Status before retrying.')
            return True
        if not result.pending and _pending.get(endpoint) is targets:
            del _pending[endpoint]
        if result.removed and isinstance(request, tuple):
            paths = [item.provider.root.resolve() / item.path for item in result.removed]
            prune_cut_clipboard(paths, expected=request)
        elif result.removed and request is qt.QApplication.clipboard().mimeData():
            qt.QApplication.clipboard().clear()
        if result.snapshot is not None and dialog.connected_endpoint == endpoint:
            target = targets[0]
            dialog.restore_browse = (result.snapshot.ancestry(target.destination.identity),
                                     target.identity, '', dialog.browser.view_selector.currentIndex())
            dialog.install_snapshot(result.snapshot)
        dialog.progress.message.setText(result.message)
        return True
