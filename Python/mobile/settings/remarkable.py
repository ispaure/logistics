"""Settings → reMarkable: tablet address, SSH port and saved root passwords.

Workspaces → Server → reMarkable connects with these values only. A
root password is offered to a tablet only after its SSH host key was verified
here, so a different device on the same address never receives it.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from dataclasses import replace

import toga
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN

from commonUtils.ui.native.password_input import PasswordInput
from .forms import (SettingsLabel, page, page_button, ConnectionSettingsPage, connection_group, connection_field,
                    connection_note, connection_heading, connection_disclosure, credential_package_row,
                    field_with_reset, resettable)

PASSWORD_HELP = ('The root password is on the tablet under Settings → Help → Copyrights and licenses '
                 '(General → About on newer tablets).')


def remarkable(app):
    box = page('reMarkable')
    box.add(page_button('Tablets & passwords', on_press=lambda widget=None, **kw: show_tablets(app),
                        style=Pack(height=BUTTON_HEIGHT)),
            SettingsLabel('Tablet address, SSH port and root passwords used by Workspaces → Server → reMarkable.'))
    return box


def _store(app):
    from mobile.settings.remarkable_credentials import TabletCredentialStore
    return TabletCredentialStore.for_app(app)


def _client(app):
    if getattr(app, 'cloud_client', None) is None and hasattr(app, 'prepare_cloud'):
        app.prepare_cloud()
    return getattr(app, 'cloud_client', None)


def _status(tablet):
    if tablet.fingerprint:
        return 'Verified · ' + tablet.fingerprint[:19] + '…'
    return 'Not verified — connect the tablet and tap Verify & save'


def _disconnect_workspace(app):
    folder = app.__dict__.get('_folder_controller')
    panel = getattr(folder, 'tablet_panel', None) if folder is not None else None
    if panel is not None:
        panel.disconnect()
        panel.auto_connected = False


class TabletSettingsPage:
    """The list page; rebuilt from the encrypted store whenever it opens."""

    def __init__(self, app):
        self.app = app
        self.settings = None
        self.host = toga.TextInput(placeholder='10.11.99.1', style=Pack(height=BUTTON_HEIGHT))
        self.port = toga.TextInput(placeholder='22', style=Pack(height=BUTTON_HEIGHT))
        self.rows = toga.Box(style=Pack(direction=COLUMN))
        self.status = connection_note('')
        save = toga.Button('Save address and port', on_press=self.save_endpoint, style=Pack(height=BUTTON_HEIGHT))
        # ↶ shows for a field the person saved, even at its USB default, and
        # not for one that follows the default. Typing marks a field edited;
        # values the page shows itself do not.
        from features.notebooks.remarkable.mobile.tablet_credentials import DEFAULT_HOST, DEFAULT_PORT
        self.resets = []
        self._edited, self._showing = set(), False
        for field, name, default, title in ((self.host, 'host', DEFAULT_HOST, 'tablet address'),
                                            (self.port, 'port', DEFAULT_PORT, 'SSH port')):
            field.on_change = lambda widget=None, name=name, **kw: self._field_edited(name)
            resettable(app, field, title=title, store=self, status=self.status,
                       is_set=lambda name=name: self.settings is not None and name in self.settings.chosen,
                       reset=lambda name=name, default=default: app.loop.create_task(self.use_default(name, default)))
            self.resets.append(field._preference_reset)
        add = toga.Button('Add tablet…', on_press=lambda widget=None, **kw: self.show_tablet(None), style=Pack(height=BUTTON_HEIGHT))
        test = toga.Button('Test connection', on_press=self.test, style=Pack(height=BUTTON_HEIGHT))
        forget = toga.Button('Forget all saved tablets', on_press=self.forget_all, style=Pack(height=BUTTON_HEIGHT))
        troubleshooting, _ = connection_disclosure('Advanced & troubleshooting', [
            connection_group([test]),
            connection_note('Shows the tablet’s SSH fingerprint and matching saved tablet. Sends no password.'),
            connection_heading('Removal'), connection_group([forget]),
            connection_note('Deletes the address, port and every saved root password from this device.')])
        self.view = ConnectionSettingsPage(app, 'reMarkable', 'Connect to a tablet over USB or Wi-Fi with SSH.', [
            connection_heading('CONNECTION'),
            connection_group([connection_field('Tablet address', field_with_reset(self.host)),
                              connection_field('SSH port', field_with_reset(self.port))]),
            connection_note('USB: 10.11.99.1, port 22. Wi-Fi: the address on the tablet’s Copyrights and licenses screen.'),
            connection_group([save]),
            connection_heading('SAVED TABLETS'), self.rows, add,
            connection_note('Save each tablet you use. Only the verified tablet receives its password.'),
            troubleshooting, self.status])

    async def load(self):
        try:
            self.settings = await asyncio.to_thread(_store(self.app).load)
        except (OSError, ValueError) as error:
            from features.notebooks.remarkable.mobile.tablet_credentials import TabletSettings
            self.settings = None
            self.status.text = str(error) or 'Saved tablet settings are unavailable. Unlock the device and try again.'
            self.render(TabletSettings())
            return
        self._show_values(host=self.settings.host, port=self.settings.port)
        self._edited.clear()
        self.render(self.settings)
        self.refresh_resets()

    def _field_edited(self, name):
        if not self._showing:
            self._edited.add(name)

    def _show_values(self, **values):
        """Put stored values in the fields without counting them as the person's edits."""
        self._showing = True
        try:
            for name, value in values.items():
                getattr(self, name).value = value
        finally:
            self._showing = False

    def refresh_resets(self):
        for binding in self.resets:
            binding.refresh()

    def render(self, settings):
        for child in list(self.rows.children):
            self.rows.remove(child)
        rows = []
        for tablet in settings.tablets:
            def open_tablet(widget=None, label=tablet.label, **kwargs):
                self.show_tablet(label)
            rows.append(credential_package_row(tablet.label, _status(tablet), open_tablet, icon='compose'))
        self.rows.add(connection_group(rows) if rows else
                      connection_note('No tablets saved yet. Add one to connect without typing a password.'))
        self.view.reflow()

    async def _save(self, settings, message):
        try:
            settings.validate()
            await asyncio.to_thread(_store(self.app).save, settings)
        except (OSError, ValueError) as error:
            self.status.text = str(error) or 'Could not save tablet settings.'
            return False
        self.settings = settings
        _disconnect_workspace(self.app)
        self.status.text = message
        self.render(settings)
        self.refresh_resets()
        return True

    async def save_endpoint(self, widget=None, **kwargs):
        if self.settings is None:
            return
        values = dict(host=self.host.value.strip(), port=self.port.value.strip())
        # A field counts as saved by the person once they typed in it or its
        # value changed; the other keeps following its default.
        saved = {name for name, value in values.items()
                 if name in self._edited or value != getattr(self.settings, name)}
        if await self._save(replace(self.settings, **values, chosen=self.settings.chosen | saved),
                            'Address and port saved.'):
            self._edited.clear()

    async def use_default(self, name, default):
        """↶ for the address or port: follow the USB default again, keeping the other value."""
        if self.settings is None:
            return
        self._show_values(**{name: default})
        self._edited.discard(name)
        await self._save(replace(self.settings, **{name: default}, chosen=self.settings.chosen - {name}),
                         'Address set to the USB default.' if name == 'host' else 'Port set to the USB default.')

    async def test(self, widget=None, **kwargs):
        from features.notebooks.remarkable.mobile.tablet import TabletSession, tablet_endpoint
        client = _client(self.app)
        if client is None or self.settings is None:
            self.status.text = 'Tablet SSH is unavailable in this build.'
            return
        if (self.host.value.strip(), self.port.value.strip()) != (self.settings.host, self.settings.port):
            self.status.text = 'Save the address and port first; Test and Verify use the saved values.'
            return
        self.status.text = 'Testing connection…'
        session = None
        try:
            endpoint = tablet_endpoint(self.settings.host, self.settings.port)
            session = TabletSession(client, endpoint, '', '')
            fingerprint = await asyncio.to_thread(session.probe)
        except (OSError, ValueError) as error:
            self.status.text = 'Could not reach the tablet: ' + str(error)
            return
        finally:
            if session is not None:
                session.close()
        matches = [item.label for item in self.settings.candidates(fingerprint)]
        self.status.text = (f'Reached {endpoint[0]} (port {endpoint[1]}). Fingerprint {fingerprint}. '
                            + ('Matches ' + ', '.join(matches) + '.' if matches else
                               'No verified tablet matches it; open the tablet and tap Verify & save.'))

    async def forget_all(self, widget=None, **kwargs):
        from services.mobile_prompts import confirm
        if not await confirm(self.app.main_window, 'Forget all saved tablets?',
                             'Delete the tablet address, SSH port and every saved root password from this device?',
                             destructive_label='Forget all'):
            return
        try:
            await asyncio.to_thread(_store(self.app).forget)
        except (OSError, ValueError) as error:
            self.status.text = str(error) or 'Could not forget saved tablets.'
            return
        _disconnect_workspace(self.app)
        await self.load()
        self.status.text = 'Saved tablets forgotten.'

    def show_tablet(self, label):
        if self.settings is None:
            return
        TabletPage(self, label).show()


class TabletPage:
    """Add or edit one saved tablet; Verify & save records its SSH identity."""

    def __init__(self, owner, label):
        self.owner, self.app = owner, owner.app
        self.saved = next((item for item in owner.settings.tablets if item.label == label), None)
        self.name = toga.TextInput(value=label or '', placeholder='e.g. My reMarkable', style=Pack(height=BUTTON_HEIGHT))
        self.password = PasswordInput(placeholder='Saved — leave blank to keep' if self.saved else 'Root password',
                                      style=Pack(height=BUTTON_HEIGHT))
        self.status = connection_note(_status(self.saved) if self.saved else '')
        verify = toga.Button('Verify & save', on_press=self.verify, style=Pack(height=BUTTON_HEIGHT))
        save = toga.Button('Save without verifying', on_press=self.save, style=Pack(height=BUTTON_HEIGHT))
        children = [
            connection_group([connection_field('Name', self.name), connection_field('Root password', self.password)]),
            connection_note(PASSWORD_HELP), connection_group([verify, save]),
            connection_note('Verify & save checks the tablet’s fingerprint and password. '
                            'Workspaces uses only verified tablets.'),
            self.status]
        if self.saved is not None:
            remove = toga.Button('Remove this tablet', on_press=self.remove, style=Pack(height=BUTTON_HEIGHT))
            children[3:3] = [connection_heading('Removal'), connection_group([remove])]
        self.view = ConnectionSettingsPage(self.app, label or 'Add tablet', '', children)

    def show(self):
        self.app.show_view(self.view, destination='settings', route='remarkable-tablet',
                           title=self.saved.label if self.saved else 'Add tablet')

    def entry(self, fingerprint=None):
        from features.notebooks.remarkable.mobile.tablet_credentials import SavedTablet
        password = self.password.value or (self.saved.password if self.saved else '')
        if fingerprint is None:
            # A changed password must be proven again before it is offered automatically.
            keep = self.saved is not None and not self.password.value
            fingerprint = self.saved.fingerprint if keep else ''
        return SavedTablet(self.name.value.strip(), password, fingerprint)

    async def _store(self, tablet, message):
        settings = self.owner.settings.with_tablet(tablet, previous=self.saved.label if self.saved else None)
        if await self.owner._save(settings, message):
            self.password.value = ''
            self.app.routes.back()
            return True
        self.status.text = self.owner.status.text
        return False

    async def save(self, widget=None, **kwargs):
        try:
            tablet = self.entry()
            await self._store(tablet, tablet.label + ' saved.' + ('' if tablet.fingerprint else
                              ' Verify it while connected before Workspaces can use it.'))
        except ValueError as error:
            self.status.text = str(error)

    async def verify(self, widget=None, **kwargs):
        from features.notebooks.remarkable.mobile.tablet import TabletSession, login_failed, tablet_endpoint
        from services.mobile_prompts import Action, ChoicePrompt, Role, choose
        client = _client(self.app)
        if client is None:
            self.status.text = 'Tablet SSH is unavailable in this build.'
            return
        session = None
        try:
            tablet = self.entry('')
            replace(self.owner.settings, tablets=(tablet,)).validate()
            endpoint = tablet_endpoint(self.owner.settings.host, self.owner.settings.port)
            self.status.text = f'Checking tablet identity at {endpoint[0]} (port {endpoint[1]})…'
            probe = TabletSession(client, endpoint, '', '')
            try:
                fingerprint = await asyncio.to_thread(probe.probe)
            finally:
                probe.close()
            if not (self.saved is not None and self.saved.fingerprint == fingerprint):
                prompt = ChoicePrompt('Trust this tablet?',
                    f'Compare the SSH fingerprint for {endpoint[0]} (port {endpoint[1]}) with a trusted copy.\n\n'
                    f'{fingerprint}',
                    [Action('trust', 'Trust'), Action('cancel', 'Cancel', Role.CANCEL)], preferred='cancel')
                if await choose(self.app.main_window, prompt) != 'trust':
                    self.status.text = 'Verification cancelled. Nothing was saved.'
                    return
            self.status.text = 'Checking the root password…'
            session = TabletSession(client, endpoint, fingerprint, tablet.password)
            await asyncio.to_thread(session.snapshot)
        except (OSError, ValueError) as error:
            self.status.text = ('The tablet rejected this root password. ' + PASSWORD_HELP if login_failed(error)
                                else 'Could not verify the tablet: ' + str(error) +
                                ' Check the address and port in reMarkable settings.')
            return
        finally:
            if session is not None:
                session.close()
        await self._store(replace(tablet, fingerprint=fingerprint), tablet.label + ' verified and saved.')

    async def remove(self, widget=None, **kwargs):
        from services.mobile_prompts import confirm
        if not await confirm(self.app.main_window, f'Remove {self.saved.label}?',
                             'Delete this tablet and its saved root password from this device?',
                             destructive_label='Remove'):
            return
        if await self.owner._save(self.owner.settings.without(self.saved.label), self.saved.label + ' removed.'):
            self.app.routes.back()


def show_tablets(app):
    """Open the tablet list from Settings or from the Workspaces reMarkable tab."""
    if not app.require_feature('notebooks'):
        return
    owner = app.__dict__.get('_remarkable_settings')
    if owner is None:
        owner = app.__dict__['_remarkable_settings'] = TabletSettingsPage(app)
    if getattr(owner, 'opening', None) is not None and not owner.opening.done():
        return
    generation = app.navigation_generation

    async def open_page():
        owner.status.text = ''
        await owner.load()
        if app.active_host and generation == app.navigation_generation:
            app.show_view(owner.view, destination='settings', route='remarkable-settings', title='reMarkable')

    owner.opening = app.loop.create_task(open_page())
