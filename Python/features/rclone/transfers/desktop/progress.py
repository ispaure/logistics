"""Desktop rclone progress presentation over commonUtils process windows."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from functools import partial

from features.rclone.credentials import application_session as session


def open_download_progress(provider, path, destination, *, published=lambda destination: None,
                           resume_key=None, from_zero=False, approved=None):
    """Present a staged download using the same progress view as a Pull."""
    from threading import Event

    from commonUtils.runtime.operations import OperationCancelled
    from commonUtils.ui import pyside as qt
    from commonUtils.ui.tasks.operations import ProgressOperation
    from commonUtils.ui.tasks.process_progress import ProcessProgressWindow, present_process_window
    from commonUtils.ui.tasks.process_runner import ProcessResult, ProcessUpdate
    from commonUtils.ui.tasks.process_transfer_progress import TransferProgressPresentation
    from services.operation_status import OperationStatus
    from features.rclone.transfers.progress import RcloneProgressParser
    from features.rclone.transfers.remote_download import download_remote_item

    from ..playback import TransferFiles
    from .playback import TransferFileControls
    files = TransferFiles(provider.check)

    class DownloadPresentation(TransferProgressPresentation):
        def progress(self, update):
            if update.state == 'verifying':
                self.window.bar.setFormat('Verifying: %p%' if update.total else 'Verifying…')
                self.window.bar.setToolTip('Checking the saved bytes before publication.')
            elif update.state == 'retrying':
                self.window.bar.setFormat('Waiting to reconnect · %p%' if update.total else 'Waiting to reconnect…')
                self.window.bar.setToolTip('The verified download remains saved while the connection retries.')
            else:
                super().progress(update)

        def status(self, state, attempt):
            if state == 'stopping':
                self.window.cancel_button.setEnabled(False)
                self.window.bar.setRange(0, 0)
                self.window.bar.setFormat('Stopping…')
            else:
                super().status(state, attempt)

        def completed(self, state):
            super().completed(state)
            self.window.cancel_button.setEnabled(True)

    class DownloadRunner(qt.QObject):
        output = qt.Signal(str)
        status = qt.Signal(str, int, str)
        progress = qt.Signal(object)
        reported = qt.Signal(object)
        completed = qt.Signal(object)

        def __init__(self, release):
            super().__init__()
            self.release = release
            self.busy = False
            self.cancelled = Event()
            self.attempt = 1
            self.restart_offered = False
            self.checkpoint = None
            self.parser = RcloneProgressParser()
            self.reported.connect(self.publish)
            self.worker = ProgressOperation(self)
            self.worker.thread.finished.connect(self.finish, qt.Qt.ConnectionType.QueuedConnection)

        def start(self):
            self.busy = True
            self.worker.callback = self.download
            self.status.emit('running', 1, 'Preparing download…')
            self.worker.start()

        def download(self):
            from features.rclone.transfers.download_recovery import RestartRequired
            try:
                return download_remote_item(provider, path, destination,
                    cancelled=self.cancelled.is_set, progress=self.report, verify_progress=self.verifying,
                    listing=files, resume_key=resume_key, from_zero=from_zero, approved=approved,
                    retry_progress=self.retrying)
            except RestartRequired as error:
                self.restart_offered = True
                self.checkpoint = error.checkpoint
                raise
            except OperationCancelled:
                return None
            finally:
                files.stop()
                self.release()

        def report(self, stats):
            if not self.cancelled.is_set():
                self.reported.emit(self.parser.parse_record({'stats': stats}))

        def verifying(self, done, total):
            status = OperationStatus('verify', done, total)
            if not self.cancelled.is_set():
                self.reported.emit(ProcessUpdate(done, total if status.measured else 0,
                                                 'Verifying the destination…', 'verifying', 1))

        def retrying(self, done, total, _retry, delay):
            if not self.cancelled.is_set():
                self.attempt += 1
                message = f'Connection interrupted. Retrying in {delay}s from {done:,} verified bytes.'
                self.output.emit(message + '\n')
                self.reported.emit(ProcessUpdate(done, total or 0, message, 'retrying', self.attempt))

        @qt.Slot(object)
        def publish(self, update):
            if not self.busy or self.cancelled.is_set():
                return
            self.progress.emit(update)
            self.status.emit(update.state, self.attempt, update.message)

        def cancel(self):
            if self.busy and not self.cancelled.is_set():
                self.cancelled.set()
                self.status.emit('stopping', self.attempt, 'Cancelling safely…')

        @qt.Slot()
        def finish(self):
            self.worker.thread.wait()
            self.worker.callback = None
            self.busy = False
            error = self.worker.error or ''
            if self.worker.result is not None:
                result = ProcessResult('succeeded', 0, self.attempt)
                message = 'Downloaded successfully.'
                published(destination)
            elif error:
                result = ProcessResult('failed', None, self.attempt, error)
                self.output.emit(error)
                message = error
            else:
                result = ProcessResult('cancelled', None, self.attempt)
                message = 'Cancelled.'
            self.status.emit(result.state, self.attempt, message)
            self.completed.emit(result)

    release = provider.acquire()
    try:
        window = ProcessProgressWindow('Pull · Download locally', runner=DownloadRunner(release),
            context={'operation': 'Pull', 'source': provider.storage_label, 'destination': str(destination),
                     'notify_transfer': True},
            presentation=DownloadPresentation)
        window.destroyed.connect(provider.acquire())
        window.transfer_files = TransferFileControls(window, files)
        def offer_restart(result):
            if window.runner.restart_offered:
                button = qt.QPushButton('Download from byte zero')
                def restart():
                    try:
                        provider.check()
                        open_download_progress(provider, path, destination, published=published, from_zero=True,
                                               approved=window.runner.checkpoint)
                        window.close()
                    except (OSError, ValueError) as error:
                        window.details.setText(str(error))
                button.clicked.connect(restart)
                window.layout().addWidget(button)
        window.runner.completed.connect(offer_restart)
        from ui_toolkit.qt.documents.protection.private_views import protect_private_view
        protect_private_view(window, provider)
        present_process_window(window)
        window.runner.start()
    except BaseException:
        release()
        raise
    return window


def open_transfer_progress(arguments, *, source, destination, dry_run,
                           credential_path, revoked, cancelled, session_bound,
                           environment=None, playback_config=None):
    """Launch the existing process window and bind rclone presentation/lifetime."""
    from commonUtils.ui.tasks.process_progress import open_process
    from features.rclone.transfers.progress import RcloneProgressParser

    observer = None
    if playback_config is not None:
        from pathlib import Path
        from features.rclone.composition.desktop_service import open_remote
        from features.rclone.remote.access import DesktopRemoteLocation
        from ..desktop_playback import DesktopCopyFiles
        from ..playback import TransferFiles
        remote, _, folder = source.partition(':')
        try:
            provider = open_remote(DesktopRemoteLocation(playback_config, remote), binary=arguments[0])
        except (OSError, ValueError):
            provider = None
        if provider is not None:
            release = provider.acquire()
            files = TransferFiles(provider.check)
            observer = DesktopCopyFiles(files, provider, folder.strip('/'), Path(destination).resolve())
            arguments = [arguments[0], '--log-level', 'INFO', *arguments[1:]]
    window = open_process('rclone sync (dry run)' if dry_run else 'rclone sync',
        arguments[0], arguments[1:], parser=RcloneProgressParser(observer.record if observer else None),
        context={'operation': 'Sync (dry run)' if dry_run else 'Sync',
                 'source': source, 'destination': destination, 'dry_run': dry_run,
                 'notify_transfer': not dry_run, 'transfer_revoked': revoked},
        presentation=transfer_presentation(dry_run=dry_run, show_removals=True),
        **({'environment': environment} if environment is not None else {}))
    if observer is not None:
        from threading import Thread
        from .playback import TransferFileControls
        from ui_toolkit.qt.documents.protection.private_views import protect_private_view
        protect_private_view(window, provider)
        window.transfer_files = TransferFileControls(window, files)
        window.destroyed.connect(release)
        worker_release = provider.acquire()
        def finish(*_):
            def retire():
                try:
                    observer.drain()
                    files.stop()
                finally:
                    worker_release()
            Thread(target=retire, name='Logistics copy receipt retirement').start()
        window.runner.completed.connect(finish)
    watch_transfer(window, credential_path, revoked, cancelled, session_bound=session_bound)
    return window


def watch_transfer(window, config_path, revoked, cancelled, *, session_bound):
    """Keep the captured access/cancellation binding alive with the GUI process."""
    from commonUtils.ui import pyside as qt

    class Guard(qt.QObject):
        stop = qt.Signal()

        def invalidate(self):
            self.stop.emit()

        def release(self, *_):
            self.timer.stop()
            self.unsubscribe()

        def poll(self):
            if revoked() or cancelled():
                self.timer.stop()
                self.invalidate()

    guard = Guard(window)
    guard.stop.connect(window.runner.cancel, qt.Qt.ConnectionType.QueuedConnection)
    guard.unsubscribe = session.on_forget(config_path, guard.invalidate) if session_bound else lambda: None
    guard.timer = qt.QTimer(guard)
    guard.timer.timeout.connect(guard.poll)
    guard.timer.start(100)
    window.runner.completed.connect(guard.release)
    window.destroyed.connect(guard.release)
    window._session_guard = guard
    # A reload between launch and subscription must not attach old work to new keys.
    guard.poll()
    if not window.busy:
        guard.release()


def removal_rows(dry_run):
    titles = ('Planned file deletions', 'Planned folder removals') if dry_run else (
        'File deletion attempts', 'Folder removal attempts')
    return tuple(zip(('deleted', 'deleted_dirs'), titles))


def transfer_presentation(*, dry_run, show_removals=False):
    from commonUtils.ui.tasks.process_transfer_progress import TransferProgressPresentation

    return partial(TransferProgressPresentation,
                   bytes_title='Planned / total' if dry_run else 'Transferred / total',
                   progress_format='Planned: %p%' if dry_run else None,
                   count_rows=removal_rows(dry_run) if show_removals else ())


def add_removal_statistics(window, *, dry_run):
    """Add removal counters to an existing transfer window."""
    window.presentation.add_count_rows(removal_rows(dry_run))
