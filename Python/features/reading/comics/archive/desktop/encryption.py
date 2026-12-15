"""Assess on opening, then encrypt a fixed selection with configured passwords."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress
from features.reading.comics.archive.encryption import plan_encryption, execute_encryption


class EncryptComicsDialog(qt.QDialog):
    def __init__(self, targets, parent=None):
        super().__init__(parent)
        self.targets = tuple(targets)
        self.busy = False
        self.plan = None
        self.completed = False
        self.encrypting = False
        self._on_completed = None
        self.setWindowTitle('Encrypt unencrypted comics')
        layout = qt.QVBoxLayout(self)
        description = qt.QLabel('Encrypt unencrypted CBZ files in the selection, including nested folders. '
                               'Existing encrypted comics are skipped. Names and file contents are preserved. '
                               'Each comic requires a password configured in remoteConfig.ini.')
        description.setWordWrap(True)
        layout.addWidget(description)
        self.message = qt.QLabel()
        self.message.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        # The shared operation footer shows the live step, progress and Cancel.
        self.progress = OperationProgress(self)
        self.progress.completed.connect(self._operation_completed)
        self.progress_bar = self.progress.bar
        self.cancel_button = self.progress.cancel_button
        layout.addWidget(self.progress)
        self.start_button = qt.QPushButton('Encrypt comics')
        self.start_button.setEnabled(False)
        self.start_button.clicked.connect(self._start)
        layout.addWidget(self.start_button)
        self.resize(600, 260)
        qt.QTimer.singleShot(0, self._assess)

    def _run(self, work, completed, message):
        """Run work(report, cancelled) in the shared footer; completed(result, error) follows."""
        self.busy = True
        self.start_button.setEnabled(False)
        self._on_completed = completed
        self.progress.start(work, message=message, cancel_text='Cancel after current comic',
                            cancel_message='Cancellation requested. Finishing and verifying the current comic…')
        self.cancel_button.setEnabled(self.encrypting)

    def _operation_completed(self, result, error):
        completed, self._on_completed = self._on_completed, None
        if completed is not None:
            completed(result, error)
        self.busy = False
        self.encrypting = False
        self.progress.hide()
        if not self.completed:
            self.start_button.setText('Encrypt comics' if self.plan is not None else 'Check selected comics')
            self.start_button.setEnabled(True)

    def _assess(self):
        if self.busy or self.completed or self.plan is not None:
            return
        self.message.clear()
        self._run(lambda report, cancelled: plan_encryption(self.targets), self._planned, 'Checking selected comics…')

    def _start(self):
        if self.busy or self.completed:
            return
        if self.plan is None:
            self._assess()
        else:
            if self.plan.missing:
                self.message.setText('Cannot continue: one or more comics have no password configured in remoteConfig.ini.')
                return
            plan = self.plan
            self.plan = None
            self.message.clear()
            self.encrypting = True

            def work(report, cancelled):
                def progress(completed, total, path):
                    report(completed, max(1, total), f'Encrypting and verifying {path}' if path
                           else f'{completed} / {total} comics completed')
                return execute_encryption(plan, progress=progress, cancelled=cancelled)
            self._run(work, self._completed, 'Encrypting and verifying comics…')

    def _cancel(self):
        if self.busy and self.encrypting:
            self.progress.request_cancel()

    def _planned(self, plan, error):
        if error:
            self.message.setText(f'Cannot scan selection: {error}')
            return
        self.plan = plan
        self.message.setText(f'{len(plan.passwords)} comics to encrypt; {len(plan.skipped)} already encrypted; '
                             f'{len(plan.failed)} failures.'
                             + (' Cannot continue: one or more comics have no password configured in remoteConfig.ini.'
                                if plan.missing else ''))

    def _completed(self, result, error):
        if error:
            self.message.setText(f'Encryption failed: {error}')
            return
        prefix = 'Cancelled. ' if result['cancelled'] else ''
        self.message.setText(prefix + f"Encrypted: {len(result['encrypted'])}; skipped: {len(result['skipped'])}; failed: {len(result['failed'])}; not processed: {len(result['remaining'])}."
                             + ''.join(f'\n{path}: {message}' for path, message in result['failed'].items()))
        self.completed = True
        self.start_button.setText('Cancelled' if result['cancelled'] else 'Completed')

    def reject(self):
        if self.busy:
            self._cancel()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.busy:
            self._cancel()
            event.ignore()
        else:
            super().closeEvent(event)
