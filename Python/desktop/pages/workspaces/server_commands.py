"""Qt connection commands for server entries in Workspaces."""

from pathlib import Path

from commonUtils.ui import pyside


class ServerCommands:
    def __init__(self, parent, changed):
        self.parent = parent
        self.changed = changed

    @staticmethod
    def record_for(entry):
        from features.rclone.smb.desktop_servers import record_for
        if entry is not None and entry.remote_source == 'rclone' and entry.remote_context is not None:
            return record_for(Path(entry.remote_context))
        return None

    def add_actions(self, menu, record):
        if record.connected:
            menu.addAction('Disconnect', lambda: self.disconnect(record))
        else:
            menu.addAction('Reconnect…', lambda: self.connect(record))
        menu.addAction('Forget connection…', lambda: self.disconnect(record, forget=True))

    def connect(self, record=None):
        from features.rclone.smb.desktop.connection import ServerConnectionDialog
        dialog = ServerConnectionDialog(self.parent, record)
        if dialog.exec() == pyside.QDialog.DialogCode.Accepted:
            from services.folders.managed_folders import FolderEntry
            entry = FolderEntry(dialog.record.name, remote_name=dialog.record.name,
                                remote_source='rclone', remote_context=dialog.record.context)
            self.changed(entry)
        dialog.deleteLater()

    def disconnect(self, record, *, forget=False):
        from features.rclone.smb import desktop_servers as desktop_smb
        from features.rclone.composition.desktop_service import service
        from ui_toolkit.qt.documents.protection.private_views import prepare_credential_lock
        if forget:
            buttons = pyside.QMessageBox.StandardButton
            answer = pyside.QMessageBox.question(self.parent, 'Forget server connection',
                'Remove this server connection and any saved credentials from this device?',
                buttons.Yes | buttons.Cancel, buttons.Cancel)
            if answer != buttons.Yes:
                return
        if not prepare_credential_lock([record.context]):
            pyside.QMessageBox.information(self.parent, 'Disconnect from server',
                'Finish or cancel the active file operation, then try again.')
            return
        try:
            if forget:
                desktop_smb.forget(record)
            else:
                service.credentials.lock(record.context)
        except (OSError, ValueError) as error:
            pyside.QMessageBox.warning(self.parent, 'Server connection', str(error))
        else:
            self.changed()
