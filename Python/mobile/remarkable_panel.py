"""Window-owned reMarkable connection and UUID-based notebook browser."""

import asyncio
from dataclasses import dataclass
import tarfile

import toga
from toga.style import Pack
from toga.style.pack import COLUMN, ROW
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.ui.native.forms import FittedLabel
from services.mobile_prompts import Action, ChoicePrompt, Role, choose
from features.notebooks.remarkable_archive import safe_stem
from features.notebooks.remarkable_store import ROOT
from features.notebooks.mobile.tablet import TabletSession, tablet_endpoint

PAGE_SIZE = 40


class TabletPanel:
    def __init__(self, app):
        self.app = app
        self.view = toga.Box(style=Pack(direction=COLUMN))
        self.menus = []
        self.host = toga.TextInput(value='10.11.99.1', placeholder='Tablet address')
        self.port = toga.TextInput(value='22', placeholder='SSH port')
        self.password = toga.PasswordInput(placeholder='Tablet root password')
        self.status = FittedLabel('Disconnected')
        self.session = self.snapshot = self.pin = self.pending = None
        self.folder, self.page = ROOT, 0
        self.render()

    def disconnect(self, widget=None, **kwargs):
        if self.session is not None:
            self.session.close()
        self.session = self.pin = self.pending = self.snapshot = None
        self.folder, self.page = ROOT, 0
        self.password.value = ''
        self.status.text = 'Disconnected'
        self.render()

    async def connect(self, widget=None, **kwargs):
        if self.pending is not None:
            return
        client = self.app.cloud_client
        if client is None:
            self.render()
            return
        token = self.pending = object()
        origin = self.app.navigation_generation

        def current():
            return (self.pending is token and self.app.active_host and self.app.cloud_client is client
                    and self.app.navigation_generation == origin)
        session = None
        try:
            endpoint = tablet_endpoint(self.host.value, self.port.value)
            previous = self.session
            password = previous.password if previous is not None else self.password.value
            self.password.value = ''
            self.status.text = 'Checking tablet identity…'
            self.snapshot = None
            if previous is not None:
                previous.close()
            session = self.session = TabletSession(client, endpoint, '', password)
            self.render()
            if self.pin is None or self.pin[0] != endpoint:
                self.pin = None
                self.folder, self.page = ROOT, 0
                fingerprint = await asyncio.to_thread(session.probe)
                if not current():
                    return
                prompt = ChoicePrompt('Trust this tablet for this session?',
                    f'Compare the SSH fingerprint for {endpoint[0]} (port {endpoint[1]}) with a trusted copy.\n\n{fingerprint}',
                    [Action('trust', 'Trust once'), Action('cancel', 'Cancel', Role.CANCEL)],
                    preferred='cancel', valid=current)
                if await choose(self.app.main_window, prompt) != 'trust' or not current():
                    if current():
                        self.status.text = 'Connection cancelled'
                    return
                self.pin = endpoint, fingerprint
            session.fingerprint = self.pin[1]
            self.status.text = 'Loading My files…'
            snapshot = await asyncio.to_thread(session.snapshot)
            if current():
                self.snapshot = snapshot
                if self.folder not in snapshot.children:
                    self.folder, self.page = ROOT, 0
                self.status.text = ''
        except (OSError, ValueError, tarfile.TarError, OperationCancelled) as error:
            if current():
                self.status.text = ('Tablet SSH is unavailable in this build.' if 'unsupported mobile operation' in str(error)
                                    else str(error) or 'The connection was interrupted.')
        finally:
            if session is not None and (not current() or self.snapshot is None):
                session.close()
                if self.session is session:
                    self.session = None
            if self.pending is token:
                if not current():
                    self.status.text = 'Disconnected'
                self.pending = None
                self.render()

    def navigate(self, identity):
        self.folder, self.page = identity, 0
        self.render()

    def up(self, widget=None, **kwargs):
        if self.snapshot is not None and self.folder != ROOT:
            self.navigate(self.snapshot.entries[self.folder].parent)

    def render(self):
        for menu in self.menus:
            menu.dispose()
        self.menus.clear()
        self.view.clear()
        if not self.app.feature_enabled('notebooks') or self.app.cloud_client is None:
            self.view.add(FittedLabel('Tablet SSH is unavailable in this build.' if self.app.cloud_client is None
                                      else 'Enable Notebooks in Settings to browse a tablet.'))
            return
        if self.snapshot is None and self.pending is None:
            self.view.add(toga.Label('Tablet address'), self.host, toga.Label('SSH port'), self.port,
                          toga.Label('Root password'), self.password)
        controls = toga.Box(style=Pack(direction=ROW))
        if self.pending is None:
            controls.add(toga.Button('Reconnect' if self.pin else 'Connect', on_press=self.connect, style=Pack(flex=1)))
        if self.pin is not None or self.pending is not None:
            controls.add(toga.Button('Disconnect', on_press=self.disconnect, style=Pack(flex=1)))
        self.view.add(controls)
        if self.status.text:
            self.view.add(self.status)
        if self.snapshot is None:
            return
        if self.folder != ROOT:
            self.view.add(toga.Button('Parent folder', on_press=self.up))
        entries = self.snapshot.entries
        self.view.add(FittedLabel(' / '.join(entries[key].title for key in self.snapshot.ancestry(self.folder))))
        keys = self.snapshot.children[self.folder]
        if not keys:
            self.view.add(FittedLabel('This folder is empty.'))
            return
        self.page = min(self.page, (len(keys) - 1) // PAGE_SIZE)
        for identity in keys[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]:
            entry = entries[identity]
            self.add_entry(entry)
        if len(keys) > PAGE_SIZE:
            def turn(delta):
                self.page += delta
                self.render()
            self.view.add(toga.Box(children=[
                toga.Button('Previous', enabled=self.page > 0, on_press=lambda w: turn(-1), style=Pack(flex=1)),
                toga.Button('Next', enabled=(self.page + 1) * PAGE_SIZE < len(keys),
                            on_press=lambda w: turn(1), style=Pack(flex=1))], style=Pack(direction=ROW)))

    def add_entry(self, entry):
        from .appearance import list_button
        from .control_icons import icon_button
        from .file_items import native_menu
        from .folder_hub_style import compact_icon, folder_name, folder_row, ROW_HEIGHT

        def visible():
            return (self.app.active_host and self.snapshot is not None and entry.parent == self.folder
                    and self.snapshot.entries.get(entry.id) is entry)

        async def open_entry(widget=None, **kwargs):
            if not visible():
                return
            if entry.directory:
                self.navigate(entry.id)
            else:
                action = RetrieveNotebook(self.session, entry.id, entry.title)
                name = safe_stem(entry.title, False) + '.rmdoc'
                await self.app.editor_picker().show_destination(name, action)

        title = folder_name(list_button(toga.Button(entry.title, on_press=open_entry,
                                                     style=Pack(height=ROW_HEIGHT, flex=1))))
        icon = icon_button('folder_hub' if entry.directory else 'books', entry.title, on_press=open_entry)
        row = toga.Box(children=[icon, title], style=Pack(direction=ROW))
        if not entry.directory:
            menu = icon_button('more', 'Notebook actions for ' + entry.title)
            compact_icon(menu, width=ROW_HEIGHT)
            native_menu(self.app, menu, lambda: [('Retrieve…', open_entry)] if visible() else [])
            self.menus.append(menu.document_actions)
            row.add(menu)
        self.view.add(folder_row(row))


@dataclass(frozen=True)
class RetrieveNotebook:
    session: TabletSession
    identity: str
    name: str
    kind = 'download'
    title = 'Retrieve notebook'
    primary = 'Retrieve here'
    directory = False

    def execute(self, client, destination, target, cancelled, progress):
        from features.rclone.transfers.mobile.models import TransferOutcome
        if client is not self.session.client:
            raise ValueError('Reconnect and select the notebook again.')
        self.session.retrieve(self.identity, destination, target, cancelled, progress)
        return TransferOutcome('download', status='complete')

    async def complete(self, app, destination, target):
        def work(client, cancelled, progress):
            return self.execute(client, destination, target, cancelled, progress)
        return await app.run_mirror_work(work, 'download', source='reMarkable / ' + self.name,
                                         destination=' / '.join((getattr(destination, 'remote', '') or 'Local', target)))
