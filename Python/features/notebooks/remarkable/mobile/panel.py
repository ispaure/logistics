"""Window-owned reMarkable connection, UUID-based notebook browser and create-only send."""

import asyncio
from dataclasses import dataclass
import tarfile
from typing import Callable

import toga
from toga.style import Pack
from toga.style.pack import COLUMN, ROW
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.ui.native.forms import FittedLabel
from ..archive import safe_stem
from ..store import ROOT
from .tablet import SETTINGS_HINT, TabletSession, TabletSetupError, connect_saved

PAGE_SIZE = 40
# Unresolved sends survive reconnecting and reopening the tab in this process.
# Keyed by endpoint and pinned fingerprint; candidate bytes are not retained.
_pending_sends = {}


@dataclass(frozen=True)
class TabletPanelHost:
    """Application services the tablet panel uses; composed by the mobile app."""
    open_settings: Callable        # () shows Settings → reMarkable
    credential_store: Callable     # () -> the host's sealed store of saved tablets
    delete_source: Callable        # (provider, path, *, cancelled, expected) removes a moved file
    retiring_work: Callable        # async (work, cancel) runs one mutation to completion
    list_button: Callable          # (button) -> list-styled button
    icon_button: Callable          # (name, label, *, on_press=None) -> button
    file_menu: Callable            # (button, load_actions) installs the native file menu
    folder_row: Callable           # (row) -> row styled like a Workspaces folder
    folder_name: Callable          # (button) -> button styled as a folder name
    compact_icon: Callable         # (button, *, width) -> compact icon button
    row_height: int                # Workspaces folder row height
    download_outcome: Callable     # () -> the completed download result for the transfer list


class TabletPanel:
    """Connect with Settings → reMarkable; this panel never asks for secrets."""

    def __init__(self, app, host):
        self.app, self.host = app, host
        self.view = toga.Box(style=Pack(direction=COLUMN))
        self.menus = []
        self.status = FittedLabel('Disconnected')
        self.session = self.snapshot = self.pin = self.pending = self.attempt = None
        self.needs_settings = False
        self.auto_connected = False
        self.sending = False
        self.folder, self.page = ROOT, 0
        self.render()

    def disconnect(self, widget=None, **kwargs):
        for session in (self.session, self.attempt):
            if session is not None:
                session.close()
        self.attempt = None
        self.session = self.pin = self.pending = self.snapshot = None
        self.folder, self.page = ROOT, 0
        self.status.text = 'Disconnected'
        self.render()

    def open_settings(self, widget=None, **kwargs):
        self.host.open_settings()

    def connect_automatically(self):
        """Connect once when the tab first opens and a tablet is saved."""
        if self.auto_connected or self.session is not None or self.pending is not None:
            return
        self.auto_connected = True
        self.auto_task = self.app.loop.create_task(self.connect())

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
        self.needs_settings = False
        try:
            previous = self.session
            if previous is not None:
                previous.close()
            self.session = self.snapshot = None
            self.status.text = 'Connecting to tablet…'
            self.render()
            settings = await asyncio.to_thread(self.host.credential_store().load)
            if not current():
                return
            def attempt(candidate):
                # Disconnect retires the probe or password attempt in flight.
                self.attempt = candidate
                if not current():
                    candidate.close()
            result = await asyncio.to_thread(connect_saved, client, settings, valid=current, on_session=attempt)
            if result is None or not current():
                if result is not None:
                    result[0].close()
                return
            session, snapshot, saved = result
            endpoint = session.endpoint
            if self.pin is None or self.pin[0] != endpoint or self.pin[1] != session.fingerprint:
                self.folder, self.page = ROOT, 0
            self.session, self.snapshot = session, snapshot
            self.pin = endpoint, session.fingerprint, saved.label
            if self.folder not in snapshot.children:
                self.folder, self.page = ROOT, 0
            self.status.text = 'Connected to ' + saved.label
        except TabletSetupError as error:
            if current():
                self.needs_settings = True
                self.status.text = str(error)
        except (OSError, ValueError, tarfile.TarError, OperationCancelled) as error:
            if current():
                unsupported = 'unsupported mobile operation' in str(error)
                self.needs_settings = not unsupported
                self.status.text = ('Tablet SSH is unavailable in this build.' if unsupported
                                    else (str(error) or 'The connection was interrupted.') + ' ' + SETTINGS_HINT)
        finally:
            if session is not None and (not current() or self.snapshot is None):
                session.close()
                if self.session is session:
                    self.session = None
            if self.pending is token:
                self.attempt = None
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
        controls = toga.Box(style=Pack(direction=ROW))
        if self.pending is None:
            controls.add(toga.Button('Reconnect' if self.pin else 'Connect', on_press=self.connect, style=Pack(flex=1)))
        if self.pin is not None or self.pending is not None:
            controls.add(toga.Button('Disconnect', on_press=self.disconnect, style=Pack(flex=1)))
        self.view.add(controls)
        if self.status.text:
            self.view.add(self.status)
        if self.needs_settings and self.pending is None:
            self.view.add(toga.Button('Open reMarkable settings', on_press=self.open_settings))
        if self.snapshot is None:
            return
        if self.folder != ROOT:
            self.view.add(toga.Button('Parent folder', on_press=self.up))
        entries = self.snapshot.entries
        self.view.add(FittedLabel(' / '.join(entries[key].title for key in self.snapshot.ancestry(self.folder))))
        self.add_send_button()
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

    def send_key(self):
        return None if self.session is None else (self.session.endpoint, self.session.fingerprint)

    def add_send_button(self):
        if _pending_sends.get(self.send_key()):
            self.view.add(toga.Button('Check Send Status', enabled=not self.sending, on_press=self.check_send))

    def send_valid(self, session, snapshot=None):
        return (self.app.active_host and self.session is session
                and (snapshot is None or self.snapshot is snapshot))

    async def transfer_notebooks(self, folders, folder, items, *, moving, cancel, valid, report):
        from services.mobile_prompts import Action, ChoicePrompt, Role, choose, confirm
        from ..batch import prepare_selection, transfer
        from .tablet import TabletSendRoute

        session, snapshot = folders.session, folders.snapshot
        key = self.send_key()
        if self.sending or _pending_sends.get(key):
            raise ValueError('Check the previous send in Workspaces → Server → reMarkable first.')
        destination = folders.destination(folder)

        def current():
            return valid() and self.send_valid(session, snapshot) and not session.retired.is_set()

        def progress(message):
            self.app.loop.call_soon_threadsafe(lambda: report(message) if current() else None)

        if not current():
            raise ValueError('The tablet connection changed. Browse the destination again.')
        self.sending = True
        try:
            selection = await asyncio.to_thread(prepare_selection, items, moving, snapshot, destination,
                                                lambda: not current(), progress)
            if not current():
                return False, 'The tablet connection changed. Select the folder again.'
            skipped = set()
            for conflict in selection.conflicts:
                prompt = ChoicePrompt(conflict.title, conflict.message, [
                    Action('keep', 'Keep both'), Action('skip', 'Skip'),
                    Action('cancel', 'Cancel transfer', Role.CANCEL)], valid=current)
                answer = await choose(self.app.main_window, prompt)
                if not current() or answer not in ('keep', 'skip'):
                    return False, 'Transfer cancelled.'
                if answer == 'skip':
                    skipped.add(conflict.identity)
            selection = selection.excluding(skipped)
            if not selection.books:
                return False, 'All files skipped. Nothing was sent.'
            title = 'Move to reMarkable?' if moving else 'Copy to reMarkable?'
            if not await confirm(self.app.main_window, title, selection.prompt, valid=current):
                return False, 'Transfer cancelled.'
            if not current() or key in _pending_sends:
                return False, 'The tablet connection changed. Select the folder again.'
            targets = _pending_sends[key] = selection.targets

            def execute(cancelled):
                return transfer(TabletSendRoute(session), selection, lambda: cancelled() or not current(),
                                progress, self.host.delete_source)

            result = await self.host.retiring_work(execute, cancel)
            self.accept_transfer(key, session, targets, result)
            return result.snapshot is not None, result.message
        finally:
            self.sending = False
            self.render()

    def accept_transfer(self, key, session, targets, result):
        if not result.pending and _pending_sends.get(key) is targets:
            del _pending_sends[key]
        if self.send_valid(session):
            self.status.text = result.message
            if result.snapshot is not None:
                self.snapshot = result.snapshot
                if self.folder not in self.snapshot.children:
                    self.folder, self.page = ROOT, 0

    async def check_send(self, widget=None, **kwargs):
        from ..batch import reconcile
        from .tablet import TabletSendRoute
        session, key = self.session, self.send_key()
        targets = _pending_sends.get(key)
        if self.sending or not targets:
            return
        self.sending = True
        self.status.text = 'Checking send status…'
        self.render()
        try:
            result = await asyncio.to_thread(reconcile, TabletSendRoute(session), targets)
            self.accept_transfer(key, session, targets, result)
        finally:
            self.sending = False
            self.render()

    def add_entry(self, entry):
        host = self.host

        def visible():
            return (self.app.active_host and self.snapshot is not None and entry.parent == self.folder
                    and self.snapshot.entries.get(entry.id) is entry)

        async def open_entry(widget=None, **kwargs):
            if not visible():
                return
            if entry.directory:
                self.navigate(entry.id)
            else:
                action = RetrieveNotebook(self.session, entry.id, entry.title, host.download_outcome)
                name = safe_stem(entry.title, False) + '.rmdoc'
                await self.app.editor_picker().show_destination(name, action)

        title = host.folder_name(host.list_button(toga.Button(entry.title, on_press=open_entry,
                                                               style=Pack(height=host.row_height, flex=1))))
        icon = host.icon_button('folder_hub' if entry.directory else 'books', entry.title, on_press=open_entry)
        row = toga.Box(children=[icon, title], style=Pack(direction=ROW))
        if not entry.directory:
            menu = host.icon_button('more', 'Notebook actions for ' + entry.title)
            host.compact_icon(menu, width=host.row_height)
            host.file_menu(menu, lambda: [('Retrieve…', open_entry)] if visible() else [])
            self.menus.append(menu.document_actions)
            row.add(menu)
        self.view.add(host.folder_row(row))


@dataclass(frozen=True)
class RetrieveNotebook:
    session: TabletSession
    identity: str
    name: str
    download_outcome: Callable     # () -> the completed download result
    kind = 'download'
    title = 'Retrieve notebook'
    primary = 'Retrieve here'
    directory = False

    def execute(self, client, destination, target, cancelled, progress):
        if client is not self.session.client:
            raise ValueError('Reconnect and select the notebook again.')
        self.session.retrieve(self.identity, destination, target, cancelled, progress)
        return self.download_outcome()

    async def complete(self, app, destination, target):
        def work(client, cancelled, progress):
            return self.execute(client, destination, target, cancelled, progress)
        return await app.run_mirror_work(work, 'download', source='reMarkable / ' + self.name,
                                         destination=' / '.join((getattr(destination, 'remote', '') or 'Local', target)))
