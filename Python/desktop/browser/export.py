"""Save readable local copies of remote or LocalCrypt items, then show them in the file manager."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from commonUtils.filesystem.local_access import check_local_path
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress

from .moves import MoveSource, copy_selection
from .transfer_view import present_browser_transfer


class BrowserExport(qt.QObject):
    def __init__(self, host, layout, menu):
        super().__init__(host)
        self.host = host
        self.operation = OperationProgress(host)
        self.operation.message.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.operation.completed.connect(self._finish)
        self.release = None
        layout.addWidget(self.operation)
        browser = host.file_browser
        browser.actions += (('Save a Copy To…', lambda row: True, self.prepare_file),)
        self.action = menu.addAction('Save Selected Items To…', lambda: self.prepare())
        menu.aboutToShow.connect(self.update_action)
        host._private_view_guard.revoked.connect(self.operation.request_cancel)

    def available(self):
        browser = self.host.file_browser
        moves = getattr(self.host, 'move_actions', None)
        opening = getattr(self.host, 'open_operation', None) or getattr(self.host, 'operation', None)
        return (not self.host.closing and self.host.isEnabled() and browser.isEnabled() and not browser.busy
                and not self.operation.busy and not (moves and moves.busy) and not (opening and opening.busy))

    def update_action(self):
        self.action.setEnabled(self.available() and bool(self.host.file_browser.selected_rows()))

    def prepare(self, sources=None):
        if not self.available():
            return
        provider = self.host.provider
        if sources is None:
            sources = tuple(MoveSource(provider, row['path'], row.get('revision'), row.get('directory'), row.get('size'))
                            for row in self.host.file_browser.selected_rows())
        if not sources:
            return
        folder = qt.QFileDialog.getExistingDirectory(self.host, 'Save Copies To')
        if not folder or not self.available():
            return
        title = 'Save copies'
        confirm = qt.QMessageBox.question(self.host, title,
            'Save readable copies in the chosen folder? They stay there after you lock the source.',
            qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.Cancel,
            qt.QMessageBox.StandardButton.Cancel)
        if confirm != qt.QMessageBox.StandardButton.Yes or not self.available():
            return
        try:
            directory = Path(folder)
            check_local_path(directory)
            destination = LocalFiles(directory)
            self.release = provider.acquire()
        except (OSError, ValueError) as error:
            qt.QMessageBox.warning(self.host, title, str(error))
            return
        self.operation.start(lambda report, cancelled: copy_selection(
            sources, destination, '', report=report, cancelled=cancelled), message='Saving copies…')
        window = present_browser_transfer(self.operation, title, provider=provider)
        window.runner.completed.connect(lambda _result: self._offer_reveal(window),
                                        qt.Qt.ConnectionType.SingleShotConnection)

    def prepare_file(self, path):
        if not self.available():
            return
        provider = self.host.provider
        from services.documents.storage import FileItem
        relative = provider.relative(path)
        try:
            remote = getattr(provider, 'remote_storage', False)
            entry = None
            if remote:
                entry = next((row for row in self.host.file_browser.selected_rows() if row['path'] == relative), None)
            if entry is None:
                entry = provider.entry(relative)
            if not remote and not entry.get('directory'):
                entry = FileItem(provider, relative).validate()
        except (OSError, ValueError) as error:
            qt.QMessageBox.warning(self.host, 'Save copies', str(error))
            return
        self.prepare((MoveSource(provider, relative, entry.get('revision'), entry.get('directory'), entry.get('size')),))

    def _finish(self, result, error):
        if self.release is not None:
            self.release()
            self.release = None
        self.prepared = tuple(path for _, path in result.completed) if result is not None else ()
        if not self.host.closing:
            if error or result is not None and result.issues:
                self.operation.message.setText(error or '\n'.join(result.issues))
        self.host.idle.emit()

    def _offer_reveal(self, window):
        if not self.prepared or window.closing or window._private_view_guard.locked:
            return
        from commonUtils.ui import desktop_actions
        first = self.prepared[0]
        count = len(self.prepared)
        status = qt.QLabel(f'Saved {count} item{"s" if count != 1 else ""} to {first.parent}.')
        status.setWordWrap(True)
        status.setTextFormat(qt.Qt.TextFormat.PlainText)
        reveal = qt.QPushButton(desktop_actions.reveal_label())
        def show():
            try:
                desktop_actions.reveal(first)
            except (OSError, RuntimeError) as error:
                status.setText(str(error))
        reveal.clicked.connect(show)
        layout = window.layout()
        layout.insertWidget(layout.count() - 1, status)
        layout.insertWidget(layout.count() - 1, reveal, 0, qt.Qt.AlignmentFlag.AlignLeft)

    def stop(self):
        self.operation.request_cancel()
        return self.operation.busy
