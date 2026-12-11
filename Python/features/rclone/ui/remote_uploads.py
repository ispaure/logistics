"""Drop-to-upload for remote tabs, with an explicit whole-item Replace choice."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from commonUtils.runtime.operations import OperationCancelled, check_cancelled
from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress


def replace_choice(parent, folder_name, conflicts, total):
    """Ask once for every name clash. Returns 'replace', 'skip' or None (cancel)."""
    folders = [name for name, directory in conflicts if directory]
    box = qt.QMessageBox(parent)
    box.setIcon(qt.QMessageBox.Icon.Warning)
    box.setWindowTitle('Replace existing items?')
    count = len(conflicts)
    box.setText(f'{count} dropped item{"s" if count != 1 else ""} already exist'
                f'{"s" if count == 1 else ""} in “{folder_name}”.')
    details = []
    if folders:
        details.append('Replacing a folder deletes the existing folder and everything inside it, '
                       'then uploads the dropped folder in its place. The two folders are not merged.')
    if len(folders) < count:
        details.append('Replacing a file overwrites the existing file.')
    box.setInformativeText('\n\n'.join(details))
    box.setDetailedText('\n'.join(name + ('/' if directory else '') for name, directory in conflicts))
    replace = box.addButton('Replace', qt.QMessageBox.ButtonRole.DestructiveRole)
    skip = box.addButton('Skip Existing', qt.QMessageBox.ButtonRole.AcceptRole) if count < total else None
    cancel = box.addButton(qt.QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(cancel)
    box.exec()
    clicked = box.clickedButton()
    return 'replace' if clicked is replace else 'skip' if skip is not None and clicked is skip else None


class UploadResult:
    def __init__(self, completed, issues, cancelled=False, failed=False):
        self.completed, self.issues, self.cancelled, self.failed = tuple(completed), tuple(issues), cancelled, failed


class RemoteUploads(qt.QObject):
    """The remote tab's drop destination. Uploads copy; local sources stay in place."""
    upload_only = True

    def __init__(self, host, layout):
        super().__init__(host)
        self.host = host
        self.browser = host.file_browser
        self.provider = host.provider
        self.operation = OperationProgress(host)
        self.operation.message.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.operation.completed.connect(self._finished)
        layout.addWidget(self.operation)
        self._request = None
        self._release = None

    @property
    def busy(self):
        return self.operation.busy or self._request is not None

    def stop(self):
        self.operation.request_cancel()
        return self.operation.busy

    def available(self):
        host = self.host
        export = getattr(host, 'browser_export', None)
        opening = getattr(host, 'operation', None)
        return (not host.closing and host.isEnabled() and self.browser.isEnabled() and not self.busy
                and not self.browser.busy and not (export and export.operation.busy)
                and not (opening and opening.busy))

    def handoff(self, message):
        if message and not self.busy and not self.host.closing:
            self.operation.bar.hide()
            self.operation.cancel_button.hide()
            self.operation.message.setText(message)
            self.operation.show()

    def selected_sources(self):
        return ()  # Remote items leave through Download or Prepare Selected Items to Drag.

    def start(self, sources, directory=None, *, native=False, copy=False, **_options):
        if not sources or not self.available():
            return False
        if any(getattr(item.provider, 'private', False) or getattr(item.provider, 'remote_storage', False)
               for item in sources):
            return False  # Only ordinary local files and folders upload.
        paths = tuple(dict.fromkeys(Path(item.physical) for item in sources))
        provider = self.provider
        folder = provider.relative(directory if directory is not None else self.browser.navigation.directory)
        self._release = provider.acquire()
        self._request = paths, folder, native
        names = {path.name for path in paths}
        def inspect(report, cancelled):
            with provider.operation(cancelled):
                rows = provider.list(folder, cancelled=cancelled)
            return 'conflicts', tuple((row['name'], row['directory']) for row in rows if row['name'] in names)
        self.operation.bar.show()
        self.operation.cancel_button.show()
        self.operation.start(inspect, message='Checking the destination…')
        return True

    def _upload(self, paths, folder, replace):
        provider = self.provider
        def run(report, cancelled):
            completed, issues = [], []
            for index, path in enumerate(paths):
                report(index, len(paths), f'Uploading {path.name} ({index + 1}/{len(paths)})')
                try:
                    check_cancelled(cancelled)
                    with provider.operation(cancelled):
                        completed.append((path, provider.upload(path, folder, replace=path.name in replace,
                                                                cancelled=cancelled)))
                except OperationCancelled:
                    return UploadResult(completed, issues, True, bool(issues))
                except FileExistsError:
                    issues.append(f'{path.name}: An item with this name appeared in the destination. It was kept.')
                except (OSError, ValueError, TimeoutError) as error:
                    issues.append(f'{path.name}: {error}')
            report(len(paths), len(paths), 'Upload finished')
            return UploadResult(completed, issues, False, bool(issues))
        return run

    def _finished(self, result, error):
        request = self._request
        if request is None:
            return
        paths, folder, native = request
        if (not error and isinstance(result, tuple) and result and result[0] == 'conflicts'
                and not self.host.closing and not self.operation.cancelled.is_set()):
            conflicts = result[1]
            replace = ()
            if conflicts:
                name = Path(folder).name or self.host.view_title
                choice = replace_choice(self.host, name, conflicts, len(paths))
                if choice is None or self.host.closing:
                    return self._done('Upload cancelled. Nothing was changed.')
                if choice == 'skip':
                    clashing = {name for name, _ in conflicts}
                    paths = tuple(path for path in paths if path.name not in clashing)
                else:
                    replace = {name for name, _ in conflicts}
            if not paths:
                return self._done('Nothing to upload.')
            self.operation.start(self._upload(paths, folder, replace), message='Uploading…')
            if native:
                from desktop.browser_transfer_view import present_browser_transfer
                present_browser_transfer(self.operation, 'Upload files', provider=self.provider)
            return
        if isinstance(result, UploadResult):
            message = '\n'.join(result.issues) or (f'Uploaded {len(result.completed)} item(s).'
                                                   if not result.cancelled else 'Upload cancelled.')
        else:
            message = error or 'Upload cancelled.'
        self._done(message)
        if not self.host.closing and not self.browser.busy:
            self.browser.refresh()

    def _done(self, message):
        release, self._release, self._request = self._release, None, None
        if release is not None:
            release()
        if self.host.closing:
            self.host.idle.emit()
            return
        self.operation.bar.hide()
        self.operation.cancel_button.hide()
        self.operation.message.setText(message)
        self.operation.message.setWordWrap(True)
        self.operation.show()
