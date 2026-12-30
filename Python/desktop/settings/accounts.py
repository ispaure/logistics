"""Accounts & connections: credentials and saved endpoints in one Settings group."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from commonUtils.ui import pyside as qt
from commonUtils.ui.settings.forms import settings_form, NATURAL
from commonUtils.ui.appearance.typography import point_size, setting_size


def page_header(layout, title, description):
    heading = qt.QLabel(title)
    font = heading.font()
    font.setPointSizeF(point_size(setting_size(font) + 3.75))
    font.setBold(True)
    heading.setFont(font)
    heading.setSizePolicy(qt.QSizePolicy.Policy.Preferred, qt.QSizePolicy.Policy.Maximum)
    layout.addWidget(heading)
    text = qt.QLabel(description)
    text.setWordWrap(True)
    text.setSizePolicy(qt.QSizePolicy.Policy.Preferred, qt.QSizePolicy.Policy.Maximum)
    text.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
    layout.addWidget(text)
    layout.addSpacing(8)
    return heading


class CloudCredentialsPanel(qt.QWidget):
    """rclone credential packages, formerly a tab in the rclone feature settings."""

    idle = qt.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # RclonePage carries the page title and description.
        from features.rclone.desktop.page import RclonePage
        self.page = RclonePage(self)
        self._refresh_on_idle = False
        self.page.load_operation.completed.connect(self._operation_finished)
        layout.addWidget(self.page, 1)

    def refresh(self):
        operation = self.page.load_operation
        if operation.busy and operation.cancelled.is_set():
            # The feature was switched back on before the old scan stopped.
            self._refresh_on_idle = True
        else:
            self.page.refresh()

    def _operation_finished(self):
        if not self.page.load_operation.busy:
            if self._refresh_on_idle:
                self._refresh_on_idle = False
                self.page.refresh()
            else:
                self.idle.emit()

    def can_close(self):
        self._refresh_on_idle = False
        return self.page.can_close()


class ServersPanel(qt.QWidget):
    """Saved SMB server connections, shared with the Workspaces page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = qt.QVBoxLayout(self)
        page_header(layout, 'Servers',
                    'Mac, PC or NAS shares, shown under Workspaces. '
                    'Saved credentials are encrypted with your passphrase.')
        self.list = qt.QTreeWidget()
        self.list.setHeaderLabels(('Connection', 'Status'))
        self.list.setRootIsDecorated(False)
        self.list.setAccessibleName('Saved servers')
        self.list.header().setSectionResizeMode(0, qt.QHeaderView.ResizeMode.Stretch)
        self.list.itemSelectionChanged.connect(self._update_actions)
        self.list.itemActivated.connect(lambda *_: self._connect())
        layout.addWidget(self.list, 1)
        self.empty = qt.QLabel('No servers yet. Add one to browse its shares from Workspaces.')
        self.empty.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
        layout.addWidget(self.empty)
        # Takes the list's space while it is hidden, keeping the page top-aligned.
        self.filler = qt.QWidget()
        self.filler.setSizePolicy(qt.QSizePolicy.Policy.Preferred, qt.QSizePolicy.Policy.Expanding)
        layout.addWidget(self.filler, 1)
        buttons = qt.QHBoxLayout()
        self.add_button = qt.QPushButton('Add Server…')
        self.connect_button = qt.QPushButton('Connect…')
        self.lock_button = qt.QPushButton('Disconnect')
        self.forget_button = qt.QPushButton('Forget…')
        self.add_button.clicked.connect(lambda: self._connect(adding=True))
        self.connect_button.clicked.connect(self._connect)
        self.lock_button.clicked.connect(lambda: self._disconnect(forget=False))
        self.forget_button.clicked.connect(lambda: self._disconnect(forget=True))
        for button in (self.add_button, self.connect_button, self.lock_button):
            buttons.addWidget(button)
        buttons.addStretch()
        buttons.addWidget(self.forget_button)
        layout.addLayout(buttons)
        self.refresh()

    def _selected(self):
        item = self.list.currentItem()
        return item.data(0, qt.Qt.ItemDataRole.UserRole) if item is not None else None

    def refresh(self):
        from features.rclone.smb import desktop_servers as desktop_smb
        selected = getattr(self._selected(), 'name', None)
        self.list.clear()
        for record in desktop_smb.records():
            status = ('Connected' if record.connected else
                      'Not connected · credentials saved' if record.encrypted else 'Not connected')
            item = qt.QTreeWidgetItem([record.name, status])
            item.setData(0, qt.Qt.ItemDataRole.UserRole, record)
            self.list.addTopLevelItem(item)
            if record.name == selected:
                self.list.setCurrentItem(item)
        self.empty.setVisible(self.list.topLevelItemCount() == 0)
        self.list.setVisible(not self.empty.isVisible())
        self.filler.setVisible(self.empty.isVisible())
        self._update_actions()

    def _update_actions(self):
        record = self._selected()
        self.connect_button.setEnabled(record is not None and not record.connected)
        self.lock_button.setEnabled(record is not None and record.connected)
        self.forget_button.setEnabled(record is not None)

    def _connect(self, adding=False):
        record = None if adding else self._selected()
        if not adding and (record is None or record.connected):
            return
        from features.rclone.smb.desktop.connection import ServerConnectionDialog
        dialog = ServerConnectionDialog(self.window(), record)
        try:
            if dialog.exec() == qt.QDialog.DialogCode.Accepted:
                self._changed()
        finally:
            dialog.deleteLater()

    def _disconnect(self, *, forget):
        record = self._selected()
        if record is None:
            return
        from features.rclone.smb import desktop_servers as desktop_smb
        from features.rclone.composition.desktop_service import service
        from ui_toolkit.qt.documents.protection.private_views import prepare_credential_lock
        if forget:
            buttons = qt.QMessageBox.StandardButton
            answer = qt.QMessageBox.question(
                self, 'Forget server connection',
                f'Remove {record.name} and any saved credentials from this device?',
                buttons.Yes | buttons.Cancel, buttons.Cancel)
            if answer != buttons.Yes:
                return
        if not prepare_credential_lock([record.context]):
            qt.QMessageBox.information(self, 'Server connection',
                                       'Finish or cancel the active file operation, then try again.')
            return
        try:
            desktop_smb.forget(record) if forget else service.credentials.lock(record.context)
        except (OSError, ValueError) as error:
            qt.QMessageBox.warning(self, 'Server connection', str(error))
        self._changed()

    def _changed(self):
        self.refresh()
        from desktop.pages.workspaces.page import WorkspacesPage
        for window in qt.QApplication.topLevelWidgets():
            for page in window.findChildren(WorkspacesPage):
                page.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()


from features.notebooks.config.settings import CONFIG as REMARKABLE_CONFIG, remarkable_endpoint


class RemarkablePanel(qt.QWidget):
    """Default tablet address for retrieving notebooks and sending documents."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = qt.QVBoxLayout(self)
        page_header(layout, 'reMarkable',
                    'USB: 10.11.99.1. Wi-Fi: the address under the tablet’s Settings › Help › Copyrights and licenses. '
                    'No password is stored here.')
        form = settings_form(fields=NATURAL)
        self.address = qt.QLineEdit()
        self.address.setMinimumWidth(260)
        self.address.setAccessibleName('Tablet address')
        self.port = qt.QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setAccessibleName('SSH port')
        from commonUtils.ui.settings.forms import reset_button
        self.resets = []
        for title, control, key in (('Tablet address', self.address, 'address'), ('SSH port', self.port, 'port')):
            row = qt.QHBoxLayout()
            row.addWidget(control)
            reset = reset_button(title, stored=lambda key=key: self._stored(key),
                                 reset=lambda key=key: self.use_default(key))
            row.addWidget(reset)
            form.addRow(title, row)
            self.resets.append(reset)
        layout.addLayout(form)
        buttons = qt.QHBoxLayout()
        self.save_button = qt.QPushButton('Save')
        self.save_button.clicked.connect(self.save)
        buttons.addWidget(self.save_button)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.status = qt.QLabel()
        self.status.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
        layout.addWidget(self.status)
        layout.addStretch()
        self.address.textChanged.connect(self._dirty)
        self.port.valueChanged.connect(self._dirty)
        self.refresh()

    def refresh(self):
        address, port = remarkable_endpoint()
        with qt.QSignalBlocker(self.address), qt.QSignalBlocker(self.port):
            self.address.setText(address)
            self.port.setValue(port)
        self.save_button.setEnabled(False)
        for reset in getattr(self, 'resets', ()):
            reset.refresh()

    @staticmethod
    def _stored(key):
        from feature_registry.settings import settings_store
        try:
            return ('reMarkable', key) in settings_store(REMARKABLE_CONFIG).overrides()
        except (OSError, ValueError, UnicodeError):
            return False

    def _dirty(self):
        self.save_button.setEnabled(True)
        self.status.clear()

    def _store(self, changes):
        from feature_registry.settings import settings_store
        try:
            settings_store(REMARKABLE_CONFIG).save(changes, scope='personal')
        except (OSError, ValueError) as error:
            self.status.setText(f'Could not save: {error}')
            return False
        return True

    def save(self):
        import re
        address = self.address.text().strip()
        # The same host rule the SSH connection applies.
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.:-]{0,252}', address):
            self.status.setText('Enter the tablet IP address or an SSH host name.')
            return
        if self._store({('reMarkable', 'address'): address, ('reMarkable', 'port'): str(self.port.value())}):
            self.refresh()
            self.status.setText('Saved. New reMarkable connections start from this address.')

    def use_default(self, key):
        """↶ beside the address or port: remove that saved value so the USB default applies."""
        if self._store({('reMarkable', key): None}):
            self.refresh()
            self.status.setText('Using the USB address.' if key == 'address' else 'Using the USB port.')

    def can_close(self):
        return True
