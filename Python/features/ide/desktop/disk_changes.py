"""IDE workspace disk tracking: watching open files and reloading or flagging external changes."""

from pathlib import Path

from commonUtils.ui import pyside as qt
from features.ide.documents.desktop.buffers import read_disk_version
from features.ide.documents.desktop.autosave import pause_autosave


def _read_disk_change(snapshot):
    try:
        return read_disk_version(snapshot), ''
    except FileNotFoundError:
        return None, 'The file was removed or renamed on disk.'
    except (OSError, ValueError) as error:
        return None, str(error)


class DiskChangesMixin:
    """External change handling for ``ProjectWorkspace``."""

    def sync_disk_watches(self):
        """Watch open files and their closest available parent for recreation."""
        parents = {}
        for path in self.documents:
            parent = path.parent
            while parent != parent.parent and not parent.is_dir():
                parent = parent.parent
            parents[path] = parent
        self.disk_parents = parents
        desired = {str(parent) for parent in parents.values()}
        desired.update(str(path) for path in self.documents if path.is_file())
        watching = set(self.watch.files()) | set(self.watch.directories())
        if watching - desired:
            self.watch.removePaths(sorted(watching - desired))
        if desired - watching:
            self.watch.addPaths(sorted(desired - watching))

    def application_state_changed(self, state):
        if state == qt.Qt.ApplicationState.ApplicationActive:
            for path in self.documents:
                self.external_change(path)

    def external_directory_change(self, directory):
        directory = Path(directory)
        for path, parent in self.disk_parents.items():
            if directory == parent:
                self.external_change(path)

    def external_change(self, path):
        path = Path(path)
        if path in self.documents and not self.closing:
            self.browser.git_status.invalidate()
            self.disk_pending.add(path)
            # Bound the delay under sustained writes to a watched directory.
            if not self.disk_timer.isActive():
                self.disk_timer.start()

    def check_external_changes(self):
        paths, self.disk_pending = self.disk_pending, set()
        self.sync_disk_watches()
        for path in paths:
            doc = self.documents.get(path)
            if doc is not None and not doc.buffer.autosave.busy:
                buffer, snapshot = doc.buffer, doc.snapshot
                self.run(lambda snapshot=snapshot: _read_disk_change(snapshot),
                         lambda result, buffer=buffer, snapshot=snapshot: self.apply_disk_change(buffer, snapshot, result))

    def apply_disk_change(self, buffer, snapshot, result):
        path = snapshot.path
        doc = self.documents.get(path)
        if doc is None or doc.buffer is not buffer or buffer.autosave.busy:
            return
        if buffer.snapshot is not snapshot:
            self.external_change(path)
            return
        replacement, error = result
        if error:
            buffer.external_notice = f'{path.name}: {error} Use Save As to keep the open text.'
        elif replacement is snapshot:
            buffer.external_notice = ''
        elif buffer.text.isModified():
            buffer.external_notice = f'{path.name} changed on disk. Save to review your options.'
        else:
            buffer.reload(replacement)
            buffer.autosave.reset()
            buffer.external_notice = ''
            self.status.setText(f'Reloaded {path.name} after an external change.')
        self.refresh_autosave_notice()

    @pause_autosave
    def reload_current(self):
        doc = self.current
        if not doc:
            return
        if doc.buffer.autosave.busy:
            self.error('Autosave is finishing. Please retry Reload when it completes.')
            return
        doc.buffer.autosave.timer.stop()
        if doc.document().isModified() and qt.QMessageBox.question(self, 'Reload?', 'Discard unsaved buffer and reload?',
                qt.QMessageBox.StandardButton.Discard | qt.QMessageBox.StandardButton.Cancel,
                qt.QMessageBox.StandardButton.Cancel) != qt.QMessageBox.StandardButton.Discard:
            return
        return self.reload_document(doc)

    def reload_document(self, doc):
        try:
            doc.reload()
        except (OSError, ValueError) as error:
            self.error(error)
            return False
        doc.buffer.external_notice = ''
        doc.buffer.autosave.reset()
        self.external_change(str(doc.path))
        return True
