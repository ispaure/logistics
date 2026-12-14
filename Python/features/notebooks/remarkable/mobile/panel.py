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
        from features.notebooks.remarkable.send import SendDestination
        pending = _pending_sends.get(self.send_key())
        if pending is not None:
            self.view.add(toga.Button('Check Send Status…', enabled=not self.sending, on_press=self.check_send))
        elif SendDestination.from_snapshot(self.snapshot, self.folder) is not None:
            self.view.add(toga.Button('Sending…' if self.sending else 'Send notebook here…',
                                      enabled=not self.sending, on_press=self.choose_send))

    def send_valid(self, session, snapshot=None):
        return (self.app.active_host and self.session is session
                and (snapshot is None or self.snapshot is snapshot))

    def send_origin(self):
        """The connected session and current folder a send will publish into."""
        from features.notebooks.remarkable.send import SendDestination
        session, snapshot, folder = self.session, self.snapshot, self.folder
        if self.sending or session is None or snapshot is None or _pending_sends.get(self.send_key()):
            return None
        destination = SendDestination.from_snapshot(snapshot, folder)
        return None if destination is None else (session, snapshot, folder, destination)

    async def choose_send(self, widget=None, **kwargs):
        """Pick an .rmdoc with the system picker and send it into this folder."""
        from commonUtils.runtime.streams import read_up_to
        from commonUtils.ui.native.documents import pick_document
        from features.notebooks.remarkable.mobile.tablet import ARCHIVE_LIMIT
        origin = self.send_origin()
        if origin is None:
            return
        self.sending = True
        self.render()
        try:
            picked = await pick_document(self.app, title='Choose a notebook to send')
            if picked is None or not self.app.active_host:
                return
            adapter, reference = picked

            def read(cancelled):
                with adapter.open(reference) as (name, stream):
                    if not name.lower().endswith('.rmdoc'):
                        raise ValueError('Choose one .rmdoc file.')
                    return read_up_to(stream, ARCHIVE_LIMIT + 1, cancelled=cancelled)
            await self.send_document(read, origin)
        finally:
            self.sending = False
            self.render()

    async def move_notebook(self, folders, folder, item, *, cancel, valid, report):
        from services.documents.storage import document_operation

        session, snapshot = folders.session, folders.snapshot
        if self.sending or _pending_sends.get(self.send_key()):
            raise ValueError('Check the previous send in Workspaces → Server → reMarkable first.')
        if not self.send_valid(session, snapshot):
            raise ValueError('The tablet connection changed. Browse the destination again.')
        destination = folders.destination(folder)
        self.sending = True
        try:
            selected = await asyncio.to_thread(item.validate)
            sent = await self.send_document(lambda cancelled: read_item(item, cancelled),
                                            (session, snapshot, destination.identity, destination),
                                            move_valid=valid)
            if sent is None:
                return False, self.status.text
            target, receipt = sent
            report('Verifying the notebook on the tablet…')

            def remove_source(cancelled):
                def stopped():
                    return cancelled() or session.retired.is_set() or not valid()
                session.verify_moved_notebook(target, receipt, stopped)
                with document_operation(item.provider, stopped):
                    self.host.delete_source(item.provider, item.path, cancelled=stopped, expected={'': selected})

            await self.host.retiring_work(remove_source, cancel)
            return True, f'Moved “{target.title}” to {destination.label}.'
        finally:
            self.sending = False
            self.render()

    async def send_document(self, read, origin, *, move_valid=None):
        """Check, confirm and publish one RMDOC read by ``read(cancelled)``."""
        from uuid import uuid4
        from features.notebooks.remarkable.mobile.tablet import ARCHIVE_LIMIT, TabletSendRoute
        from features.notebooks.remarkable.send import SendTarget
        from features.notebooks.remarkable.transfer import prepare_upload
        from services.mobile_prompts import confirm
        session, snapshot, folder, destination = origin
        moving = move_valid is not None
        def cancelled():
            return not self.app.active_host or (moving and not move_valid())
        def valid():
            return not cancelled() and self.send_valid(session, snapshot)
        try:
            def prepare():
                data = read(cancelled)
                if len(data) > ARCHIVE_LIMIT:
                    raise ValueError('The notebook exceeds the 128 MiB send limit.')
                return prepare_upload(data, cancelled=cancelled)
            self.status.text = 'Checking the selected notebook…'
            self.render()
            candidate = await asyncio.to_thread(prepare)
            if moving and not valid():
                raise ValueError('The tablet connection or folder changed. Browse the destination again.')
            if not self.send_valid(session, snapshot):
                # Android pauses the app for the system picker, and pausing
                # ends the tablet session. Reconnect to the same tablet with
                # the saved settings and return to the same, unchanged folder.
                session, snapshot = await self.resume_send_session(session, folder, destination)
                if session is None:
                    return
            elif not moving and self.folder != folder:
                self.status.text = 'The tablet folder changed. Choose the file again.'
                return
            title = candidate.title
            collision = any(snapshot.entries[key].title.casefold() == title.casefold()
                            for key in snapshot.children[folder])
            verb = 'Move' if moving else 'Send'
            body = f'{verb} “{title}” to {destination.label}?'
            if collision:
                body += '\n\nAn item in this folder already has this name. Both tablet items will be kept.'
            if moving:
                body += '\n\nThe local file will be removed once the tablet’s copy has been verified.'
            body += ('\n\nThe tablet’s interface restarts briefly to show the new notebook. '
                     'Close any open notebook on the tablet first.')
            if not await confirm(self.app.main_window, f'{verb} notebook to tablet', body,
                                 destructive_label='Keep both' if collision else None,
                                 valid=valid):
                self.status.text = f'{verb} cancelled.'
                return
            if not valid() or _pending_sends.get(self.send_key()):
                self.status.text = 'The tablet connection or folder changed. Choose the file again.'
                return
            target = SendTarget(str(uuid4()), destination, title)
            key = self.send_key()
            _pending_sends[key] = target
            result = await self.run_send(session, key, TabletSendRoute(session), target, candidate, collision,
                                         cancelled=cancelled)
            if result is not None and result.snapshot is not None:
                return target, candidate.receipt
        except (OSError, ValueError, tarfile.TarError, OperationCancelled) as error:
            if self.send_valid(session) or self.session is None:
                self.status.text = str(error) or 'The notebook could not be prepared.'

    async def resume_send_session(self, previous, folder, destination):
        from features.notebooks.remarkable.send import SendDestination
        if self.session is None and self.pending is None and self.app.active_host:
            await self.connect()
        session, snapshot = self.session, self.snapshot
        if (session is None or snapshot is None or session.endpoint != previous.endpoint
                or session.fingerprint != previous.fingerprint):
            if self.session is not None or not self.status.text.strip():
                self.status.text = 'Reconnect to the same tablet, then choose the file again.'
            return None, None
        if SendDestination.from_snapshot(snapshot, folder) != destination:
            self.status.text = 'The tablet folder changed. Choose the file again.'
            return None, None
        self.folder, self.page = folder, 0
        return session, snapshot

    async def check_send(self, widget=None, **kwargs):
        from features.notebooks.remarkable.mobile.tablet import TabletSendRoute
        session, key = self.session, self.send_key()
        target = _pending_sends.get(key)
        if self.sending or target is None:
            return
        self.sending = True
        self.render()
        try:
            await self.run_send(session, key, TabletSendRoute(session), target, None, False)
        finally:
            self.sending = False
            self.render()

    async def run_send(self, session, key, route, target, candidate, keep_both, *, cancelled=lambda: False):
        from features.notebooks.remarkable.send import reconcile_send, send_notebook

        def report(done, total, message):
            def show():
                if self.send_valid(session):
                    self.status.text = message
            self.app.loop.call_soon_threadsafe(show)

        def read_snapshot(cancelled):
            return session.snapshot()

        def work():
            def stopped():
                return session.retired.is_set() or cancelled()
            if candidate is None:
                return reconcile_send(route, target, read_snapshot, report=report, cancelled=stopped)
            return send_notebook(route, target, candidate, read_snapshot, keep_both=keep_both,
                                 report=report, cancelled=stopped)
        self.status.text = 'Sending notebook to the tablet…' if candidate is not None else 'Checking send status…'
        self.render()
        result = await asyncio.to_thread(work)
        if not result.pending and _pending_sends.get(key) is target:
            del _pending_sends[key]
        if not self.send_valid(session):
            return
        self.status.text = result.message
        if result.snapshot is not None:
            self.snapshot = result.snapshot
            if self.folder not in self.snapshot.children:
                self.folder, self.page = ROOT, 0
        return result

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


def read_item(item, cancelled):
    """Read one provider file into memory, rejecting changes during the read."""
    from commonUtils.runtime.streams import read_up_to
    from features.notebooks.remarkable.mobile.tablet import ARCHIVE_LIMIT
    from services.documents.storage import document_display_name, document_operation
    with document_operation(item.provider, cancelled):
        before = item.validate()
        if not document_display_name(item.provider, item.path).lower().endswith('.rmdoc'):
            raise ValueError('Only .rmdoc notebooks can be sent to the tablet.')
        with item.provider.open(item.path) as source:
            data = read_up_to(source, ARCHIVE_LIMIT + 1, cancelled=cancelled)
        after = item.validate()
        # Encrypted providers report stored (ciphertext) sizes; compare revisions.
        if before.get('revision') != after.get('revision'):
            raise ValueError('The notebook changed while it was being read. Try again.')
    return data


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
