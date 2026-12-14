"""SMB connection form, secret consumption and asynchronous connection workflow."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from dataclasses import dataclass, field
from typing import Any, Protocol
import toga
from services.mobile_sizes import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN
from commonUtils.ui.native.password_input import PasswordInput
from ...mobile.messages import import_hint


@dataclass
class SMBFormState:
    # Unbuilt controls intentionally raise AttributeError, preserving lazy creation.
    smb_account: Any = field(init=False, repr=False)
    smb_advanced_toggle: Any = field(init=False, repr=False)
    smb_connect: Any = field(init=False, repr=False)
    smb_domain: Any = field(init=False, repr=False)
    smb_guest: Any = field(init=False, repr=False)
    smb_help_toggle: Any = field(init=False, repr=False)
    smb_host: Any = field(init=False, repr=False)
    smb_name: Any = field(init=False, repr=False)
    smb_password: Any = field(init=False, repr=False)
    smb_port: Any = field(init=False, repr=False)
    smb_remember: Any = field(init=False, repr=False)
    smb_signin: Any = field(init=False, repr=False)
    smb_status: Any = field(init=False, repr=False)
    smb_user: Any = field(init=False, repr=False)
    smb_view: Any = field(init=False, repr=False)


class ConnectionHost(Protocol):
    cloud_busy: bool
    cloud_client: Any
    rclone_ui: Any
    active_host: bool
    cloud_remote: Any
    cloud_location: Any
    cloud_path: str
    cloud_open_remote: str | None
    cloud_rows: dict
    cloud_entries: Any
    cloud_package: Any

    def show_cloud(self, *, present: bool = True) -> None: ...
    def show_view(self, view: Any, **kwargs: Any) -> None: ...
    def set_cloud_busy(self, busy: bool) -> None: ...
    def set_loaded_remote_names(self, names: list[str]) -> None: ...
    def visible_remote_names(self, names: list[str]) -> list[str]: ...
    def remember_loaded_packages(self, package: str, names: list[str], *, session_only: bool) -> None: ...
    def loaded_package_label(self) -> str: ...
    async def _load_crypt_remote_names(self) -> None: ...
    async def browse_cloud(self) -> None: ...


class SMBConnection:
    def __init__(self, cloud: ConnectionHost, form: SMBFormState):
        self.cloud, self.form = cloud, form

    def show_smb_connection(self, widget=None, **kwargs):
        cloud, form = self.cloud, self.form
        cloud.show_cloud(present=False)
        if cloud.cloud_busy:
            return
        if not hasattr(form, 'smb_view'):
            form.smb_name = toga.TextInput(placeholder='Connection name (e.g. Home Mac)', style=Pack(height=BUTTON_HEIGHT))
            form.smb_host = toga.TextInput(placeholder='Server IP or hostname (e.g. 192.168.1.10)', style=Pack(height=BUTTON_HEIGHT))
            form.smb_user = toga.TextInput(placeholder='Your server account', style=Pack(height=BUTTON_HEIGHT))
            form.smb_password = PasswordInput(placeholder='Share password', style=Pack(height=BUTTON_HEIGHT))
            form.smb_domain = toga.TextInput(value='WORKGROUP', style=Pack(height=BUTTON_HEIGHT))
            form.smb_port = toga.TextInput(value='445', style=Pack(height=BUTTON_HEIGHT))
            form.smb_remember = toga.Switch('Save credentials on this device', value=True, style=Pack(height=BUTTON_HEIGHT))
            ui = cloud.rclone_ui
            form.smb_status = ui.settings.note('')
            form.smb_guest = toga.Switch('Connect as guest', value=False, on_change=self.change_smb_guest, style=Pack(height=BUTTON_HEIGHT))
            form.smb_account = toga.Box(children=[ui.settings.field('Username', form.smb_user),
                ui.settings.field('Password', form.smb_password)], style=Pack(direction=COLUMN))
            form.smb_signin = ui.settings.group([form.smb_guest, form.smb_account])
            advanced, form.smb_advanced_toggle = ui.settings.disclosure('Advanced options', [
                ui.settings.group([ui.settings.field('Domain', form.smb_domain), ui.settings.field('Port', form.smb_port)])])
            help_box, form.smb_help_toggle = ui.settings.disclosure('Need help connecting?', [
                ui.settings.note('Use the same network or VPN. On a Mac, enable File Sharing, turn on SMB, and allow your account. Use a hostname or IP without smb:// or a share path.')])
            form.smb_connect = toga.Button('Connect & browse shares', on_press=self.connect_smb, style=Pack(height=BUTTON_HEIGHT))
            form.smb_view = ui.settings.page('SMB shares', 'Connect to a Mac, PC, or NAS on your network.', [
                ui.settings.heading('NEW CONNECTION'),
                ui.settings.group([ui.settings.field('Connection name', form.smb_name), ui.settings.field('Server address', form.smb_host)]),
                ui.settings.note('Use a hostname or IP address. Choose a share after connecting.'),
                ui.settings.heading('SIGN IN'), form.smb_signin, advanced,
                ui.settings.group([form.smb_remember]), ui.settings.note('Turn off to connect for this session only.'),
                form.smb_connect, help_box, form.smb_status])
        form.smb_connect.enabled = cloud.cloud_client is not None
        cloud.show_view(form.smb_view, destination='settings', route='smb-connection', title='SMB shares')

    def change_smb_guest(self, widget=None, **kwargs):
        cloud, form = self.cloud, self.form
        form.smb_password.value = ''
        if form.smb_guest.value:
            if form.smb_account.parent is not None:
                form.smb_signin.remove(form.smb_account)
        elif form.smb_account.parent is None:
            form.smb_signin.add(form.smb_account)
        if hasattr(form, 'smb_view'):
            form.smb_view.reflow()

    async def connect_smb(self, widget=None, **kwargs):
        cloud, form = self.cloud, self.form
        if cloud.cloud_busy or cloud.cloud_client is None:
            return
        name, host, user, domain, port = (control.value.strip() for control in
            (form.smb_name, form.smb_host, form.smb_user, form.smb_domain, form.smb_port))
        password = form.smb_password.value
        form.smb_password.value = ''
        if form.smb_guest.value:
            user, password = 'guest', ''
        if not name or not host or not user:
            form.smb_status.text = 'Enter a connection name, server address, and username, or choose guest access.'
            return
        remember = form.smb_remember.value
        cloud.set_cloud_busy(True)
        form.smb_connect.enabled = False
        form.smb_status.text = 'Adding connection…'
        try:
            from ...mobile.service import native_service
            from ...credentials.mobile.loading import NativeSMBLoad, run_credentials
            client, origin = cloud.cloud_client, cloud.navigation_generation
            current = lambda: cloud.active_host and cloud.cloud_client is client and cloud.navigation_generation == origin
            result = await run_credentials(native_service(client).credentials.load,
                NativeSMBLoad(name, host, user, domain, port or '445', remember), password, valid=current)
            names = list(result.remotes)
            if not current():
                return
            visible_remotes = cloud.rclone_ui.visible_remotes
            cloud.set_loaded_remote_names(cloud.visible_remote_names(names))
            await cloud._load_crypt_remote_names()
            if not current():
                return
            cloud.cloud_remote.value = name
            cloud.cloud_location.value = cloud.cloud_path = ''
            cloud.cloud_open_remote = None
            cloud.cloud_rows = {}
            cloud.cloud_entries.items = []
            cloud.remember_loaded_packages(cloud.cloud_client.package_name, names, session_only=not remember)
            cloud.cloud_package.text = cloud.loaded_package_label()
            form.smb_status.text = 'Connection added. Browse a share and choose Pull… for an offline folder.'
            settings = getattr(cloud, 'smb_settings', None)
            if settings is not None:
                settings.refresh()
        except Exception as error:
            form.smb_status.text = import_hint('Could not add connection: ' + str(error)[:180])
            return
        finally:
            cloud.set_cloud_busy(False)
            form.smb_connect.enabled = True
        cloud.show_cloud()
        await cloud.browse_cloud()



SMB_PACKAGES = ('Network shares', 'Session network shares')


def smb_share_rows(cloud):
    """Return (name, status) for loaded, session-only and saved-but-locked SMB shares."""
    import json
    rows = {}
    for item in getattr(getattr(cloud, 'cloud_client', None), 'package_records', ()):
        if item['package_name'] in SMB_PACKAGES:
            for remote in item['remotes']:
                rows[remote] = 'Persistent save' if item.get('saved') else 'Session-Only'
    saved = json.loads(cloud.preferences.reload()['remote_packages'])
    loaded = set(cloud.loaded_remote_names())
    for item in [*saved, *getattr(cloud, 'session_credential_packages', ())]:
        if item['zip'] in SMB_PACKAGES:
            for remote in item['remotes']:
                rows.setdefault(remote, 'Session-Only' if item['zip'] != 'Network shares'
                                else 'Persistent save' if remote in loaded else 'Locked')
    return sorted(rows.items(), key=lambda row: row[0].casefold())


class SMBSettings:
    """Settings → SMB shares: list, browse, remove and troubleshoot connections."""

    def __init__(self, cloud):
        self.cloud = cloud
        self.list_view = self.list_box = self.status = None

    def show_connections(self, widget=None, **kwargs):
        cloud = self.cloud
        cloud.show_cloud(present=False)
        ui = cloud.rclone_ui
        if self.list_view is None:
            self.list_box = toga.Box(style=Pack(direction=COLUMN))
            self.status = ui.settings.note('')
            add = toga.Button('Add SMB connection…', on_press=cloud.show_smb_connection, style=Pack(height=BUTTON_HEIGHT))
            lock = toga.Button('Lock credential session', on_press=self._lock, style=Pack(height=BUTTON_HEIGHT))
            reload = toga.Button('Reload saved connections', on_press=self._reload, style=Pack(height=BUTTON_HEIGHT))
            probe = toga.Button('Check rclone engine', on_press=self._probe, style=Pack(height=BUTTON_HEIGHT))
            forget = toga.Button('Forget all SMB connections', on_press=self.forget_all, style=Pack(height=BUTTON_HEIGHT))
            troubleshooting, _ = ui.settings.disclosure('Advanced & troubleshooting', [
                ui.settings.group([reload, probe]),
                ui.settings.note('Reload re-reads connections saved on this device. Check confirms the '
                                 'embedded engine works without contacting a server.'),
                ui.settings.heading('Connection removal'), ui.settings.group([forget]),
                ui.settings.note('Removes every SMB connection and its saved password from this device. '
                                 'Files on servers and local folders are kept.')])
            self.list_view = ui.settings.page('SMB connections', '', [
                self.list_box, add,
                ui.settings.note('Connect to a Mac, PC or NAS on your network.'),
                ui.settings.heading('SESSION'), ui.settings.group([lock]),
                ui.settings.note('Lock to stop access until you unlock again. This also locks rclone connections.'),
                troubleshooting, self.status])
        self.refresh()
        cloud.show_view(self.list_view, destination='settings', route='smb-connections', title='SMB connections')

    def refresh(self):
        if self.list_box is None:
            return
        cloud, ui = self.cloud, self.cloud.rclone_ui
        for child in list(self.list_box.children):
            self.list_box.remove(child)
        try:
            rows = smb_share_rows(cloud)
        except (OSError, ValueError):
            self.list_box.add(ui.settings.note('SMB connections are unavailable. Unlock the device and try again.'))
            return
        buttons = []
        for name, status in rows:
            def open_share(widget=None, selected=name, **kwargs):
                if not cloud.cloud_busy:
                    self.show_share(selected)
            button = ui.settings.package_row(name, status, open_share)
            button.enabled = not cloud.cloud_busy
            buttons.append(button)
        self.list_box.add(ui.settings.group(buttons) if buttons else
                          ui.settings.note('No SMB connections yet. Add one to browse a shared folder.'))
        if hasattr(self.list_view, 'reflow'):
            self.list_view.reflow()

    def show_share(self, name):
        cloud, ui = self.cloud, self.cloud.rclone_ui
        status = dict(smb_share_rows(cloud)).get(name)
        if status is None:
            self.show_connections()
            return
        feedback = ui.settings.note('')

        async def browse(widget=None, **kwargs):
            if cloud.cloud_busy:
                return
            if name not in cloud.loaded_remote_names():
                await cloud.restore_cloud()
            if name not in cloud.loaded_remote_names():
                feedback.text = 'This connection is locked. Unlock saved credentials, then try again.'
                return
            cloud.cloud_remote.value = name
            cloud.cloud_location.value = ''
            if await cloud.browse_cloud():
                cloud.show_cloud()

        async def remove(widget=None, **kwargs):
            if await self.remove([name]):
                cloud.routes.back()
                self.refresh()
            else:
                feedback.text = self.status.text

        view = ui.settings.page(name, '', [
            ui.settings.note(status), ui.settings.group([toga.Button('Browse shares', on_press=browse, style=Pack(height=BUTTON_HEIGHT))]),
            ui.settings.heading('Connection removal'),
            ui.settings.group([toga.Button('Remove this connection', on_press=remove, style=Pack(height=BUTTON_HEIGHT))]),
            ui.settings.note('Removes this connection and its saved password from this device. '
                             'To change the address or password, remove it and add it again.'),
            feedback])
        cloud.show_view(view, destination='settings', route='smb-share', title=name)

    async def forget_all(self, widget=None, **kwargs):
        names = [name for name, _ in smb_share_rows(self.cloud)]
        if not names:
            self.status.text = 'There are no SMB connections to forget.'
            return
        await self.remove(names, everything=True)
        self.refresh()

    async def remove(self, names, *, everything=False):
        from services.mobile_prompts import confirm
        cloud = self.cloud
        if cloud.cloud_busy or cloud.cloud_client is None:
            return False
        title = 'Forget all SMB connections?' if everything else f'Remove {names[0]}?'
        warning = ('Remove ' + ('every SMB connection' if everything else 'this SMB connection') +
                   ' and its saved password from this device? Files on the server and local folders are kept.')
        if not await confirm(cloud.main_window, title, warning):
            return False
        client = cloud.cloud_client
        if not cloud.clear_private_reader():
            return False
        cloud.set_cloud_busy(True)
        try:
            for name in names:
                await asyncio.to_thread(client.remove_smb, name)
            self._forget_associations(set(names))
            cloud.set_loaded_remote_names(cloud.loaded_remote_names())
            if cloud.selected_cloud_remote() in names:
                cloud.cloud_rows = {}
                cloud.cloud_entries.items = []
                cloud.cloud_open_remote = None
                cloud.cloud_location.value = cloud.cloud_path = ''
            cloud.app.folder_controller().discovery.invalidate()
            if hasattr(cloud.app, 'folder_list'):
                cloud.app.update_folder_list(cloud.app.folder_choices())
            self.status.text = ('All SMB connections were forgotten.' if everything
                                else names[0] + ' was removed.')
            return True
        except Exception as error:
            from features.rclone.credentials.diagnostics import report_failure
            report_failure('remove SMB connection', error)
            self.status.text = import_hint('Could not remove the connection: ' + str(error)[:180])
            return False
        finally:
            cloud.set_cloud_busy(False)

    def _forget_associations(self, names):
        import json
        cloud = self.cloud

        def prune(items):
            result = []
            for item in items:
                if item['zip'] in SMB_PACKAGES:
                    item = dict(item, remotes=[name for name in item['remotes'] if name not in names])
                    if not item['remotes']:
                        continue
                result.append(item)
            return result
        saved = json.loads(cloud.preferences.reload()['remote_packages'])
        pruned = prune(saved)
        if pruned != saved:
            cloud.preferences.save(remote_packages=json.dumps(pruned))
        cloud.session_credential_packages = prune(getattr(cloud, 'session_credential_packages', ()))

    async def _lock(self, widget=None, **kwargs):
        await self.cloud.lock_cloud()
        self.status.text = self.cloud.cloud_status.value
        self.refresh()

    async def _reload(self, widget=None, **kwargs):
        await self.cloud.restore_cloud()
        self.status.text = self.cloud.cloud_status.value
        self.refresh()

    async def _probe(self, widget=None, **kwargs):
        await self.cloud.probe_cloud()
        self.status.text = self.cloud.cloud_status.value
