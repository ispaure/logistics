"""Disposable tablet records through Server tabs, destination picker and storage."""
import asyncio
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import tarfile
from threading import Event
from tempfile import TemporaryDirectory
import unittest

import toga
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from commonUtils.testing.stages import TestStage
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.runtime.resources.local import LocalFiles
from features.notebooks.remarkable.mobile.tablet import TabletSession, TabletSetupError, connect_saved
from features.notebooks.remarkable.mobile.tablet_credentials import SavedTablet, TabletSettings, open_sealed, seal, decode, encode
from features.notebooks.remarkable.mobile.panel import RetrieveNotebook
from mobile.app.composition.notebooks import download_outcome, new_tablet_panel
from features.rclone.localcrypt.mobile.resources import CryptFiles
from mobile_build.tests.support.app import mobile_app
from mobile_build.tests.support.localcrypt import CreationClient

TEST_STAGE = TestStage.REGRESSION
FOLDER, CHILD, BOOK, HIDDEN = [f'10000000-0000-4000-8000-{i:012d}' for i in range(4)]
PIN = 'SHA256:' + 'A' * 43


def archive(members):
    stream = BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as output:
        for name, data in members.items():
            header = tarfile.TarInfo(name)
            header.size = len(data)
            output.addfile(header, BytesIO(data))
    return base64.b64encode(stream.getvalue()).decode()


def metadata(title, parent, directory=False):
    return json.dumps(dict(type='CollectionType' if directory else 'DocumentType',
                           visibleName=title, parent=parent)).encode()


class Fixture(CreationClient):
    pin = PIN

    def __init__(self):
        self.calls = []
        self.inventory = {FOLDER+'.metadata': metadata('Folder', '', True),
                          CHILD+'.metadata': metadata('Folder', FOLDER, True),
                          BOOK+'.metadata': metadata('Notebook', CHILD),
                          HIDDEN+'.metadata': metadata('Private', 'trash')}
        self.members = {BOOK+'.metadata': self.inventory[BOOK+'.metadata'],
                        BOOK+'.content': b'{"fileType":"pdf"}', BOOK+'.pdf': b'%PDF-fixture',
                        BOOK+'/page.rm': bytes(range(256)), BOOK+'/image.png': b'\x89PNG\x00fixture'}

    def request(self, action, **args):
        if not action.startswith('remarkable_'):
            return super().request(action, **args)
        self.calls.append(action)
        if action == 'remarkable_probe':
            assert 'password' not in args
            return self.pin
        if args['expected'] != self.pin:
            raise ValueError('SSH host key changed.')
        if args['password'] != 'fixture':
            raise ValueError('Tablet SSH login failed.')
        if action == 'remarkable_list':
            return archive(self.inventory)
        assert action == 'remarkable_get' and args['id'] == BOOK
        data = base64.b64decode(archive(self.members))
        written = os.write(args['output_fd'], data)
        assert written == len(data)
        return written


class Store:
    def __init__(self, settings):
        self.settings = settings

    def load(self):
        return self.settings


def saved_tablets(*tablets):
    store = Store(TabletSettings('10.11.99.1', '22', tuple(tablets)))
    return patch('mobile.settings.remarkable_credentials.TabletCredentialStore.for_app', return_value=store)


VERIFIED = SavedTablet('Paper', 'fixture', PIN)


class RemarkableWorkspaceTests(unittest.TestCase):
    def test_server_tabs_connect_rebuild_retrieve_and_reveal_computer(self):
        with mobile_app() as app:
            app.show_cloud(present=False)
            client = app.cloud_client = Fixture()
            app.show_folder_picker()
            app.change_folder_source('Network shares')
            owner = app.folder_controller()
            computer, tablet = owner.folder_server_tabs.children
            self.assertEqual([computer.text, tablet.text], ['Computer', 'reMarkable'])
            self.assertIn(app.folder_add_share_button, app.folder_source_actions.children)
            run = app.loop.run_until_complete
            with saved_tablets(SavedTablet('Paper', 'fixture')):
                tablet.on_press()
                panel = owner.tablet_panel
                run(panel.auto_task)
            self.assertNotIn(app.folder_add_share_button, app.folder_source_actions.children)
            # An unverified password is never offered to the host.
            self.assertEqual(client.calls, ['remarkable_probe'])
            self.assertIsNone(panel.session)
            self.assertIn('Settings → reMarkable', panel.status.text)
            self.assertIn('Open reMarkable settings', [getattr(c, 'text', '') for c in panel.view.children])
            self.assertFalse(any(isinstance(c, toga.TextInput) for c in panel.view.children))
            with saved_tablets(SavedTablet('Old', 'wrong', PIN), SavedTablet('Paper', 'fixture', PIN)):
                run(panel.connect())
            self.assertEqual(client.calls.count('remarkable_probe'), 2)
            self.assertEqual(client.calls.count('remarkable_list'), 2)
            self.assertEqual(panel.status.text, 'Connected to Paper')
            self.assertNotIn(HIDDEN, panel.snapshot.entries)
            panel.navigate(FOLDER)
            panel.navigate(CHILD)
            app.build_folder_picker(choices={})
            self.assertEqual(panel.folder, CHILD)
            self.assertIs(panel.view.parent, app.folder_list)
            with saved_tablets(VERIFIED):
                run(panel.connect())
            self.assertEqual(panel.folder, CHILD)
            actions = panel.menus[0].load_actions()
            self.assertEqual([a[0] for a in actions], ['Retrieve…'])
            run(actions[0][1]())
            picker = app.editor_picker()
            self.assertEqual(picker.operation.filename, 'Notebook.rmdoc')
            self.assertEqual(picker.operation.destination_action.identity, BOOK)
            # Use the actual picker, transfer worker and app-local destination.
            picker.save_as_storage.value = 'Local'
            run(picker.refresh_editor_browser())
            with patch('mobile.documents.pickers.editor_picker.destination_actions.prompt_confirm', new=AsyncMock(return_value=True)):
                run(picker.confirm_editor_file())
            self.assertEqual(client.calls[-1], 'remarkable_get')
            copies = list(Path(app.private_root).rglob('Notebook.rmdoc'))
            self.assertEqual(len(copies), 1, getattr(app, 'transfer_message', ''))
            metrics = app.transfer_controller().state.metrics
            self.assertEqual((metrics['files'], metrics['total_files']), (1, 1))
            self.assertEqual((metrics['done'], metrics['total']), (copies[0].stat().st_size,) * 2)
            with ZipFile(copies[0]) as saved:
                self.assertEqual({n:saved.read(n) for n in saved.namelist()}, client.members)
            client.pin = 'SHA256:' + 'B' * 43
            with saved_tablets(VERIFIED):
                run(panel.connect())
            self.assertIn('does not match any verified tablet', panel.status.text)
            self.assertIsNone(panel.snapshot)
            self.assertNotIn('remarkable_list', client.calls[-1:])
            panel.disconnect()
            self.assertIsNone(panel.pin)
            app.change_folder_source('Network shares')
            self.assertEqual(app.folder_server_group, 'Computer')
            self.assertIn(app.folder_add_share_button, app.folder_source_actions.children)

    def test_unavailable_and_empty_views(self):
        with mobile_app() as app:
            app.cloud_client = None
            panel = new_tablet_panel(app)
            self.assertIn('unavailable', panel.view.children[0].text)
            client = app.cloud_client = Fixture()
            client.inventory.clear()
            with saved_tablets(VERIFIED):
                app.loop.run_until_complete(panel.connect())
            self.assertEqual(panel.view.children[-1].text, 'This folder is empty.')

    def test_copy_to_encrypted_provider_and_reject_locked_session_collision_and_invalid_archive(self):
        with TemporaryDirectory() as root:
            client = Fixture()
            session = TabletSession(client, ('synthetic.invalid','22'), PIN, 'fixture')
            action = RetrieveNotebook(session, BOOK, 'Notebook', download_outcome)
            provider = CryptFiles(Path(root)/'encrypted', client, 'Secret')
            def retrieve(destination, target='copy.rmdoc'):
                return action.execute(client, destination, target, lambda: False, lambda **_: None)
            retrieve(provider)
            with provider.open('copy.rmdoc') as stream, ZipFile(BytesIO(stream.read())) as saved:
                self.assertEqual({n:saved.read(n) for n in saved.namelist()}, client.members)
            encoded = next(p for p in provider.root.rglob('*') if p.is_file())
            self.assertTrue(encoded.read_bytes().startswith(b'cipher:'))
            with self.assertRaises((OSError, ValueError)):
                retrieve(provider)
            client.generation += 1
            with self.assertRaises((OSError, ValueError)):
                retrieve(provider, 'locked.rmdoc')
            self.assertEqual(len(list(provider.root.iterdir())), 1)
            ordinary = LocalFiles(root)
            client.members.pop(BOOK+'.pdf')
            with self.assertRaises((ValueError, KeyError)):
                retrieve(ordinary)
            self.assertFalse((Path(root)/'copy.rmdoc').exists())
            session.close()
            with self.assertRaises(OperationCancelled):
                retrieve(ordinary)
            self.assertNotIn('fixture', repr(session))

    def test_disconnect_while_loading_retires_only_this_read_and_discards_late_reply(self):
        import os
        import select
        from threading import Event
        with mobile_app() as app:
            started = Event()
            ended = Event()

            class PausedFixture(Fixture):
                def request(self, action, **values):
                    if action == 'remarkable_list':
                        started.set()
                        readable, _, _ = select.select([values['fd']], [], [], 4)
                        if readable and os.read(values['fd'], 1) == b'':
                            ended.set()
                    return super().request(action, **values)

            app.cloud_client = PausedFixture()
            panel = new_tablet_panel(app)

            async def interrupt():
                task = asyncio.create_task(panel.connect())
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                panel.disconnect()
                await asyncio.wait_for(task, 4)

            with saved_tablets(VERIFIED):
                app.loop.run_until_complete(interrupt())
            self.assertTrue(ended.is_set())
            self.assertIsNone(panel.snapshot)
            self.assertIsNone(panel.pin)
            self.assertEqual(panel.status.text, 'Disconnected')

    def test_device_files_copy_checks_every_member_and_preserves_same_name_on_retry(self):
        from mobile.files.local_sources import PhoneFiles
        with mobile_app() as app:
            provider = PhoneFiles(app.private_root)
            provider.mkdir('Projects')
            client = Fixture()
            session = TabletSession(client, ('synthetic.invalid', '22'), PIN, 'fixture')
            action = RetrieveNotebook(session, BOOK, 'Notebook', download_outcome)
            target = 'Projects/copied.rmdoc'
            def perform():
                return action.execute(client, provider, target, lambda: False, lambda **_: None)
            perform()
            with provider.open(target) as stream:
                original = stream.read()
            with ZipFile(BytesIO(original)) as saved:
                self.assertEqual({name:saved.read(name) for name in saved.namelist()}, client.members)
            with self.assertRaises(FileExistsError):
                perform()
            with provider.open(target) as stream:
                self.assertEqual(stream.read(), original)


class TabletCredentialTests(unittest.TestCase):
    def test_sealed_settings_round_trip_and_fail_closed(self):
        key = bytes(range(32))
        settings = TabletSettings('192.168.1.20', '2222', (VERIFIED, SavedTablet('Move', 'other')))
        sealed = seal(key, encode(settings))
        self.assertNotIn(b'fixture', sealed)
        self.assertEqual(decode(open_sealed(key, sealed)), settings)
        record = json.loads(sealed)
        data = bytearray(base64.b64decode(record['data']))
        data[0] ^= 1
        record['data'] = base64.b64encode(bytes(data)).decode()
        with self.assertRaisesRegex(ValueError, 'integrity'):
            open_sealed(key, json.dumps(record).encode())
        with self.assertRaisesRegex(ValueError, 'integrity'):
            open_sealed(bytes(32), sealed)
        with self.assertRaisesRegex(ValueError, 'different name'):
            settings.with_tablet(SavedTablet('paper', 'x'))
        self.assertNotIn('fixture', repr(settings))

    def test_saved_connection_fields_read_from_files_with_and_without_the_record(self):
        def written(**values):
            return json.dumps(dict(values, tablets=[])).encode()
        # Files from before the record kept only host and port: a value other
        # than the USB default can only have been saved by the person.
        self.assertEqual(decode(written(host='10.11.99.1', port='22')).chosen, frozenset())
        self.assertEqual(decode(written(host='192.168.1.20', port='22')).chosen, frozenset({'host'}))
        self.assertEqual(decode(written(host='10.11.99.1', port='2222')).chosen, frozenset({'port'}))
        # The record keeps a saved default, and an untouched custom value is impossible to write.
        chosen = TabletSettings('10.11.99.1', '22', (), frozenset({'host'}))
        record = json.loads(encode(chosen))
        self.assertEqual((record['host'], record['port'], record['tablets']), ('10.11.99.1', '22', []))
        self.assertEqual(decode(encode(chosen)), chosen)
        self.assertEqual(decode(written(host='10.11.99.1', port='22', chosen=[])).chosen, frozenset())
        with self.assertRaisesRegex(ValueError, 'unreadable'):
            decode(written(host='10.11.99.1', port='22', chosen=['password']))

    def test_connect_saved_uses_only_verified_passwords_in_order(self):
        client = Fixture()
        with self.assertRaisesRegex(TabletSetupError, 'No tablet root passwords'):
            connect_saved(client, TabletSettings())
        with self.assertRaisesRegex(TabletSetupError, 'port'):
            connect_saved(client, TabletSettings('10.11.99.1', '0', (VERIFIED,)))
        settings = TabletSettings('10.11.99.1', '22', (SavedTablet('A', 'wrong', PIN), SavedTablet('B', 'bad', PIN)))
        with self.assertRaisesRegex(TabletSetupError, 'rejected the saved root passwords'):
            connect_saved(client, settings)
        self.assertEqual(client.calls, ['remarkable_probe', 'remarkable_list', 'remarkable_list'])
        session, snapshot, tablet = connect_saved(client, settings.with_tablet(VERIFIED))
        self.assertEqual((tablet.label, session.fingerprint), ('Paper', PIN))
        self.assertIn(BOOK, snapshot.entries)
        session.close()


class TabletSettingsPageTests(unittest.TestCase):
    def test_verify_saves_fingerprint_and_wrong_password_saves_nothing(self):
        from mobile.settings.remarkable import TabletPage, TabletSettingsPage

        class MemoryStore(Store):
            def save(self, settings):
                self.settings = settings
                return settings

        with mobile_app() as app:
            app.cloud_client = client = Fixture()
            store = MemoryStore(TabletSettings())
            run = app.loop.run_until_complete
            with patch('mobile.settings.remarkable._store', return_value=store):
                owner = TabletSettingsPage(app)
                run(owner.load())
                self.assertEqual((owner.host.value, owner.port.value), ('10.11.99.1', '22'))
                page = TabletPage(owner, None)
                page.name.value, page.password.value = 'Paper', 'wrong'
                with patch('services.mobile_prompts.choose', new=AsyncMock(return_value='trust')):
                    run(page.verify())
                self.assertIn('rejected', page.status.text)
                self.assertEqual(store.settings.tablets, ())
                page.password.value = 'fixture'
                with patch('services.mobile_prompts.choose', new=AsyncMock(return_value='trust')):
                    run(page.verify())
                self.assertEqual(store.settings.tablets, (VERIFIED,))
                self.assertEqual(page.password.value, '')
                owner.port.value = '2222'
                run(owner.save_endpoint())
                self.assertEqual(store.settings.port, '2222')
                self.assertEqual(store.settings.tablets, (VERIFIED,))
                self.assertNotIn('remarkable_list', client.calls[:1])

    def test_address_and_port_reset_shows_only_for_a_saved_field(self):
        from mobile.settings.remarkable import TabletSettingsPage

        class MemoryStore(Store):
            def save(self, settings):
                self.settings = settings
                return settings

        def shown(owner):
            return [field._preference_reset.button.style.visibility == 'visible' for field in (owner.host, owner.port)]

        def press_reset(field):
            pending = []
            with patch.object(app.loop, 'create_task', side_effect=pending.append):
                field._preference_reset.button.on_press()
            run(*pending)

        with mobile_app() as app:
            store = MemoryStore(TabletSettings())
            run = app.loop.run_until_complete
            with patch('mobile.settings.remarkable._store', return_value=store):
                owner = TabletSettingsPage(app)
                run(owner.load())
                self.assertEqual(shown(owner), [False, False], 'untouched fields follow the USB default')
                # The person types the default address and saves: it is their choice now.
                owner.host.value = '10.11.99.1'
                run(owner.save_endpoint())
                self.assertEqual(store.settings.chosen, frozenset({'host'}))
                self.assertEqual(shown(owner), [True, False])
                press_reset(owner.host)
                self.assertEqual((store.settings.host, store.settings.chosen), ('10.11.99.1', frozenset()))
                self.assertEqual(shown(owner), [False, False], 'reset follows the default again')
                owner.port.value = '2222'
                run(owner.save_endpoint())
                self.assertEqual((store.settings.port, store.settings.chosen), ('2222', frozenset({'port'})))
                self.assertEqual(shown(owner), [False, True])
                press_reset(owner.port)
                self.assertEqual((store.settings.port, owner.port.value, store.settings.chosen), ('22', '22', frozenset()))
                self.assertEqual(shown(owner), [False, False])
            # A file written before the record: a custom port reads as saved, the default address does not.
            with patch('mobile.settings.remarkable._store',
                       return_value=MemoryStore(decode(json.dumps(dict(host='10.11.99.1', port='2222', tablets=[])).encode()))):
                owner = TabletSettingsPage(app)
                run(owner.load())
                self.assertEqual(shown(owner), [False, True])


class SendFixture(Fixture):
    """Applies remarkable_send like the tablet job: create-only, guarded folder."""

    def __init__(self):
        super().__init__()
        self.sent, self.send_error, self.status_value, self.staged = [], None, None, {}

    def request(self, action, **args):
        if action == 'remarkable_send':
            self.calls.append(action)
            assert args['expected'] == self.pin and args['password'] == 'fixture'
            if self.send_error is not None:
                raise self.send_error
            group = args['data'].split()
            assert group[0] == args['id'] and set(group) == set(self.staged)
            for identity in group:
                members = self.staged.pop(identity)
                self.sent.append(members)
                self.inventory[identity + '.metadata'] = members[identity + '.metadata']
            return 'published'
        if action == 'remarkable_stage':
            self.calls.append(action)
            assert args['expected'] == self.pin and args['password'] == 'fixture'
            with os.fdopen(os.dup(args['input_fd']), 'rb') as source:
                raw = source.read()
            with tarfile.open(fileobj=BytesIO(raw)) as payload:
                members = {m.name: payload.extractfile(m).read() for m in payload.getmembers()}
            identity = args['id']
            assert all(name.split('/', 1)[0].split('.', 1)[0] == identity for name in members)
            assert identity + '.metadata' not in self.inventory
            self.staged[identity] = members
            return 'staged'
        if action == 'remarkable_send_status':
            self.calls.append(action)
            if self.status_value is not None:
                return self.status_value
            self.staged.clear()
            return 'present' if args['id'] + '.metadata' in self.inventory else 'absent'
        if action == 'remarkable_get' and args['id'] != BOOK:
            self.calls.append(action)
            identity = args['id']
            sent = next(members for members in self.sent if identity + '.metadata' in members)
            members = {name: data for name, data in sent.items() if name != identity + '.sendcomplete'}
            with os.fdopen(os.dup(args['output_fd']), 'wb') as output:
                return output.write(base64.b64decode(archive(members)))
        return super().request(action, **args)


class TabletSendTests(unittest.TestCase):
    def connected(self, app, client):
        from features.notebooks.remarkable.mobile.panel import _pending_sends
        _pending_sends.clear()
        self.addCleanup(_pending_sends.clear)
        app.cloud_client = client
        panel = new_tablet_panel(app)
        with saved_tablets(VERIFIED):
            app.loop.run_until_complete(panel.connect())
        panel.navigate(FOLDER)
        return panel

    def send(self, app, panel, data, *, approve=True, name='Synthetic.rmdoc', decision='keep'):
        from services.documents.storage import FileItem
        from features.notebooks.remarkable.mobile.tablet import TabletMoveFolders
        with (TemporaryDirectory() as root, patch('services.mobile_prompts.confirm',
                new=AsyncMock(return_value=approve)), patch('services.mobile_prompts.choose',
                new=AsyncMock(return_value=decision)) as choose):
            (Path(root) / name).write_bytes(data)
            provider = LocalFiles(Path(root))
            item = FileItem(provider, name, provider.entry(name)['revision'])
            folders = TabletMoveFolders(panel.session, panel.snapshot)
            _, notice = app.loop.run_until_complete(panel.transfer_notebooks(
                folders, panel.folder, (item,), moving=False, valid=lambda: True, cancel=Event(),
                report=lambda text: None))
            panel.status.text = notice
        return choose

    def buttons(self, panel):
        return [getattr(child, 'text', '') for child in panel.view.children]

    def test_send_publishes_fresh_copy_and_keeps_both_on_name_collision(self):
        from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture as upload_fixture
        book = upload_fixture()
        source = book.to_bytes()
        with mobile_app() as app:
            client = SendFixture()
            panel = self.connected(app, client)
            self.assertNotIn('Send notebook here…', self.buttons(panel))
            self.send(app, panel, source).assert_not_awaited()
            self.assertEqual(len(client.sent), 1)
            sent = client.sent[0]
            identity = next(name for name in sent if name.endswith('.metadata'))[:-len('.metadata')]
            self.assertNotEqual(identity, book.id)
            self.assertFalse(any(book.id in name for name in sent))
            self.assertEqual(list(sent)[-1], identity + '.sendcomplete')
            record = json.loads(sent[identity + '.metadata'])
            self.assertEqual((record['visibleName'], record['parent']), ('Synthetic upload', FOLDER))
            self.assertEqual(panel.status.text, 'Copied “Synthetic upload” to My files / Folder.')
            self.assertIn(identity, panel.snapshot.children[FOLDER])
            # Same name in this folder: confirmation offers Keep both, and a second ID.
            choose = self.send(app, panel, source)
            prompt = choose.await_args.args[1]
            self.assertIn('Synthetic.rmdoc', prompt.message)
            self.assertIn('My files / Folder already contains a notebook named “Synthetic upload”', prompt.message)
            self.assertEqual([action.label for action in prompt.actions], ['Keep both', 'Skip', 'Cancel transfer'])
            self.assertEqual(len(client.sent), 2)
            self.assertEqual(len([k for k in panel.snapshot.children[FOLDER]
                                  if panel.snapshot.entries[k].title == 'Synthetic upload']), 2)
            calls = len(client.calls)
            self.send(app, panel, source, decision='skip')
            self.assertIn('All files skipped', panel.status.text)
            self.send(app, panel, source, decision=None)
            self.assertEqual(panel.status.text, 'Transfer cancelled.')
            self.assertEqual(len(client.calls), calls)
            # Declining and non-RMDOC files send nothing.
            self.send(app, panel, source, approve=False)
            self.assertEqual(panel.status.text, 'Transfer cancelled.')
            with self.assertRaisesRegex(ValueError, 'only .rmdoc'):
                self.send(app, panel, source, name='notes.pdf')
            self.assertEqual(len(client.sent), 2)

    def test_move_to_nested_tablet_folder_verifies_localcrypt_notebook_before_removing_it(self):
        from mobile.files.item_commands import row_actions
        from mobile.files.operations import FileOperationRequest
        from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture as upload_fixture
        source = upload_fixture().to_bytes()
        with TemporaryDirectory() as root, mobile_app() as app:
            client = SendFixture()
            app.cloud_client = client
            provider = CryptFiles(Path(root) / 'encrypted', client, 'Secret')
            provider.create_file('Synthetic.rmdoc', BytesIO(source))
            stored = [p.read_bytes() for p in provider.root.rglob('*') if p.is_file()]
            self.assertTrue(all(data.startswith(b'cipher:') for data in stored))
            row = dict(provider.entry('Synthetic.rmdoc'), path='Synthetic.rmdoc', name='Synthetic.rmdoc')
            actions = dict(row_actions(app, provider, row))
            self.assertNotIn('Send to reMarkable…', actions)
            request = FileOperationRequest('move', provider, row['path'], expected_revision=row['revision'])
            picker = app.editor_picker()
            run = app.loop.run_until_complete
            with saved_tablets(VERIFIED), patch('services.mobile_prompts.confirm', new=AsyncMock()) as confirm:
                run(picker.show_move_destination(request, start_folder=''))
                self.assertIn('reMarkable', picker.editor_storage_roots)
                self.assertTrue(run(picker.browser_editor_location(('reMarkable', ''))))
                self.assertEqual(next(iter(picker.editor_picker_rows.values()))['path'], FOLDER)
                self.assertTrue(run(picker.browser_editor_location(('reMarkable', FOLDER))))
                self.assertEqual(next(iter(picker.editor_picker_rows.values()))['path'], FOLDER + '/' + CHILD)
                self.assertTrue(run(picker.browser_editor_location(('reMarkable', FOLDER + '/' + CHILD))))
                self.assertTrue(picker.picker_primary.enabled)
                self.assertFalse(picker.picker_new_folder.enabled)
                confirm.return_value = False
                run(picker.complete_destination())
                self.assertFalse(client.sent)
                self.assertEqual(provider.entry(row['path'])['revision'], row['revision'])
                confirm.return_value = True
                run(picker.complete_destination())
                self.assertIn('My files / Folder / Folder?', confirm.await_args.args[2])
            self.assertEqual(len(client.sent), 1)
            self.assertIn('remarkable_get', client.calls)
            with self.assertRaises(FileNotFoundError):
                provider.entry(row['path'])

    def test_unreachable_tablet_location_explains_then_retries_or_reverts(self):
        from mobile.files.operations import FileOperationRequest
        from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture as upload_fixture
        source = upload_fixture().to_bytes()

        class Sequence:
            def __init__(self, *tablets):
                self.settings = [TabletSettings('10.11.99.1', '22', (tablet,)) for tablet in tablets]

            def load(self):
                return self.settings.pop(0) if len(self.settings) > 1 else self.settings[0]

        unverified = SavedTablet('Paper', 'fixture')
        with TemporaryDirectory() as root, mobile_app() as app:
            client = SendFixture()
            app.cloud_client = client
            provider = CryptFiles(Path(root) / 'encrypted', client, 'Secret')
            provider.create_file('Synthetic.rmdoc', BytesIO(source))
            row = provider.entry('Synthetic.rmdoc')
            request = FileOperationRequest('move', provider, 'Synthetic.rmdoc', expected_revision=row['revision'])
            picker = app.editor_picker()
            run = app.loop.run_until_complete
            run(picker.show_move_destination(request, start_folder=''))
            previous = picker.editor_picker_location
            self.assertIsNotNone(previous)
            self.assertNotEqual(previous[0], 'reMarkable')
            # Cancel: the popup carries the access check's reason, then the
            # selector returns to the location that is still listed.
            with (saved_tablets(unverified),
                  patch('mobile.documents.pickers.editor_picker.folder_browsing.prompt_retry', new=AsyncMock(return_value=False)) as prompt):
                picker.save_as_storage.value = 'reMarkable'
                run(picker._storage_refresh)
            prompt.assert_awaited_once()
            title, reason = prompt.await_args.args[1:3]
            self.assertEqual(title, 'reMarkable unavailable')
            self.assertIn('Settings → reMarkable', reason)
            self.assertEqual((picker.save_as_storage.value, picker.picker_folder.value), previous)
            self.assertEqual(picker.editor_picker_location, previous)
            self.assertFalse(picker.cloud_busy)
            # Retry: the access check runs again and lists the tablet.
            store = Sequence(unverified, VERIFIED)
            with (patch('mobile.settings.remarkable_credentials.TabletCredentialStore.for_app', return_value=store),
                  patch('mobile.documents.pickers.editor_picker.folder_browsing.prompt_retry', new=AsyncMock(return_value=True)) as prompt):
                picker.save_as_storage.value = 'reMarkable'
                run(picker._storage_refresh)
            prompt.assert_awaited_once()
            self.assertEqual(picker.editor_picker_location, ('reMarkable', ''))
            self.assertEqual(next(iter(picker.editor_picker_rows.values()))['path'], FOLDER)

    def test_copy_and_move_selections_publish_once_and_verify_every_notebook(self):
        from mobile.files.operations import FileSelectionMove
        from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture

        for moving in (False, True):
            with self.subTest(moving=moving), TemporaryDirectory() as root, mobile_app() as app:
                app.cloud_client = client = SendFixture()
                provider = LocalFiles(Path(root))
                names = ('A.rmdoc', 'B.RMDOC')
                for name in names:
                    (Path(root) / name).write_bytes(fixture().to_bytes())
                entries = tuple((name, provider.entry(name)['revision']) for name in names)
                action = (FileSelectionMove if moving else FileSelectionMove.copy_to)(provider, entries)
                picker = app.editor_picker()
                run = app.loop.run_until_complete
                with (saved_tablets(VERIFIED), patch('services.mobile_prompts.confirm',
                        new=AsyncMock(return_value=True)) as confirm,
                        patch('services.mobile_prompts.choose', new=AsyncMock(return_value='keep')) as choose):
                    run(picker.show_move_destination(action, start_folder=''))
                    self.assertIn('reMarkable', picker.editor_storage_roots)
                    self.assertTrue(run(picker.browser_editor_location(('reMarkable', FOLDER))))
                    self.assertTrue(picker.picker_primary.enabled)
                    run(picker.complete_destination())
                    self.assertEqual(confirm.await_count, 1)
                    choose.assert_awaited_once()
                    prompt = choose.await_args.args[1]
                    self.assertIn('B.RMDOC', prompt.message)
                    self.assertIn('“A.rmdoc” in this selection', prompt.message)
                    self.assertIn('File 2 of 2', prompt.title)
                self.assertEqual(client.calls.count('remarkable_stage'), 2)
                self.assertEqual(client.calls.count('remarkable_send'), 1)
                self.assertEqual(client.calls.count('remarkable_get'), 2)
                self.assertEqual(len(client.sent), 2)
                for name in names:
                    self.assertEqual((Path(root) / name).exists(), not moving)

    def test_mixed_decisions_move_only_the_approved_file_and_cancel_before_staging(self):
        from mobile.files.operations import FileSelectionMove
        from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture

        for last in ('keep', 'cancel'):
            with self.subTest(last=last), TemporaryDirectory() as root, mobile_app() as app:
                app.cloud_client = client = SendFixture()
                client.inventory[BOOK + '.metadata'] = metadata('SYNTHETIC UPLOAD', FOLDER)
                provider = LocalFiles(Path(root))
                names = ('Leave.rmdoc', 'Send.rmdoc')
                for name in names:
                    (Path(root) / name).write_bytes(fixture().to_bytes())
                action = FileSelectionMove(provider, tuple((name, provider.entry(name)['revision']) for name in names))
                picker = app.editor_picker()
                run = app.loop.run_until_complete
                with (saved_tablets(VERIFIED), patch('services.mobile_prompts.confirm', new=AsyncMock(return_value=True)) as confirm,
                      patch('services.mobile_prompts.choose', new=AsyncMock(side_effect=['skip', last])) as choose):
                    run(picker.show_move_destination(action, start_folder=''))
                    self.assertTrue(run(picker.browser_editor_location(('reMarkable', FOLDER))))
                    run(picker.complete_destination())
                self.assertEqual(choose.await_count, 2)
                for name, call in zip(names, choose.await_args_list):
                    self.assertIn(name, call.args[1].message)
                    self.assertIn('SYNTHETIC UPLOAD', call.args[1].message)
                self.assertTrue((Path(root) / names[0]).exists())
                self.assertEqual((Path(root) / names[1]).exists(), last == 'cancel')
                self.assertEqual(client.calls.count('remarkable_stage'), int(last == 'keep'))
                self.assertEqual(client.calls.count('remarkable_send'), int(last == 'keep'))
                if last == 'keep':
                    self.assertIn('Skipped 1', confirm.await_args.args[2])
                else:
                    confirm.assert_not_awaited()

    def test_failed_second_readback_keeps_both_originals(self):
        from mobile.files.operations import FileSelectionMove
        from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture

        class DamagedSecondCopy(SendFixture):
            def request(self, action, **args):
                if action == 'remarkable_get' and self.calls.count(action) == 1:
                    self.sent[1][args['id'] + '.content'] = b'changed'
                return super().request(action, **args)

        with TemporaryDirectory() as root, mobile_app() as app:
            app.cloud_client = client = DamagedSecondCopy()
            provider = LocalFiles(Path(root))
            originals = {name: fixture().to_bytes() for name in ('One.rmdoc', 'Two.rmdoc')}
            for name, data in originals.items():
                (Path(root) / name).write_bytes(data)
            action = FileSelectionMove(provider, tuple((name, provider.entry(name)['revision']) for name in originals))
            picker = app.editor_picker()
            run = app.loop.run_until_complete
            with (saved_tablets(VERIFIED), patch('services.mobile_prompts.confirm', new=AsyncMock(return_value=True)),
                  patch('services.mobile_prompts.choose', new=AsyncMock(return_value='keep'))):
                run(picker.show_move_destination(action, start_folder=''))
                self.assertTrue(run(picker.browser_editor_location(('reMarkable', FOLDER))))
                run(picker.complete_destination())
            self.assertEqual(client.calls.count('remarkable_get'), 2)
            self.assertEqual(client.calls.count('remarkable_send'), 1)
            for name, data in originals.items():
                self.assertEqual((Path(root) / name).read_bytes(), data)

    def test_unsupported_files_still_offer_tablet_and_return_to_previous_location(self):
        from mobile.files.operations import FileSelectionMove
        with TemporaryDirectory() as root, mobile_app() as app:
            app.cloud_client = client = SendFixture()
            provider = LocalFiles(Path(root))
            picker = app.editor_picker()
            run = app.loop.run_until_complete
            for kind in (FileSelectionMove, FileSelectionMove.copy_to):
                action = kind(provider, (('A.rmdoc', None), ('B.txt', None)))
                run(picker.show_move_destination(action, start_folder=''))
                self.assertIn('reMarkable', picker.editor_storage_roots)
                previous = picker.editor_picker_location
                picker.save_as_storage.value = 'reMarkable'
                run(picker._storage_refresh)
                self.assertIn('only .rmdoc', picker.save_as_status.value)
                self.assertEqual((picker.save_as_storage.value, picker.picker_folder.value), previous)
                self.assertNotIn('remarkable_stage', client.calls)

    def test_send_streams_notebooks_beyond_the_old_16_mib_limit(self):
        from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture as upload_fixture
        book = upload_fixture()
        book.members[book.id + '/opaque/large.bin'] = os.urandom(20 * 1024 * 1024)
        source = book.to_bytes()
        self.assertGreater(len(source), 16 * 1024 * 1024)
        with mobile_app() as app:
            client = SendFixture()
            panel = self.connected(app, client)
            self.send(app, panel, source)
            self.assertEqual(len(client.sent), 1)
            large = next(data for name, data in client.sent[0].items() if name.endswith('/opaque/large.bin'))
            self.assertEqual(large, book.members[book.id + '/opaque/large.bin'])

    def test_refusal_is_settled_and_interruption_requires_status_check(self):
        from features.notebooks.remarkable.mobile.panel import _pending_sends
        from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture as upload_fixture
        source = upload_fixture().to_bytes()
        with mobile_app() as app:
            client = SendFixture()
            panel = self.connected(app, client)
            client.send_error = ValueError('The tablet interface restarted less than three minutes ago.')
            self.send(app, panel, source)
            self.assertIn('Send stopped.', panel.status.text)
            self.assertIn('three minutes', panel.status.text)
            self.assertFalse(_pending_sends)
            # A lost reply while the tablet job runs stays pending; Send is replaced.
            client.send_error, client.status_value = OSError('connection dropped'), 'busy'
            self.send(app, panel, source)
            self.assertIn('Check Send Status', panel.status.text)
            self.assertEqual(len(_pending_sends), 1)
            self.assertIn('Check Send Status', self.buttons(panel))
            self.assertNotIn('Send notebook here…', self.buttons(panel))
            sends = client.calls.count('remarkable_send')
            client.status_value = 'absent'
            app.loop.run_until_complete(panel.check_send())
            self.assertEqual(client.calls.count('remarkable_send'), sends)  # never resubmitted
            self.assertEqual(panel.status.text, 'No notebook was published. You can send again.')
            self.assertFalse(_pending_sends)
            self.assertNotIn('Send notebook here…', self.buttons(panel))

    def test_send_payload_rejects_reused_id_and_oversize(self):
        from features.notebooks.remarkable.mobile import tablet
        from features.notebooks.remarkable.send import SendDestination, SendTarget
        from features.notebooks.remarkable.store import TabletSnapshot
        from features.notebooks.remarkable.transfer import prepare_upload
        from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture as upload_fixture
        candidate = prepare_upload(upload_fixture().to_bytes())
        destination = SendDestination.from_snapshot(TabletSnapshot.from_metadata({}), '')
        with self.assertRaises(ValueError):
            tablet.send_payload(candidate, SendTarget(candidate.receipt.document_id, destination, 'x'), BytesIO())
        with patch.object(tablet, 'STREAM_LIMIT', 64), self.assertRaises(ValueError):
            tablet.send_payload(candidate, SendTarget(FOLDER, destination, 'x'), BytesIO())
        from dataclasses import replace
        reserved = BytesIO(candidate.archive)
        with ZipFile(reserved, 'a') as output:
            output.writestr(candidate.receipt.document_id + '.sendcomplete', b'')
        with self.assertRaisesRegex(ValueError, 'reserved'):
            tablet.send_payload(replace(candidate, archive=reserved.getvalue()), SendTarget(FOLDER, destination, 'x'), BytesIO())
        # Member paths that escape the tablet stage are refused before sending.
        unsafe = BytesIO()
        with ZipFile(BytesIO(candidate.archive)) as source, ZipFile(unsafe, 'w') as output:
            for info in source.infolist():
                output.writestr(info, source.read(info))
            output.writestr(candidate.receipt.document_id + '/../../escape', b'x')
        with self.assertRaisesRegex(ValueError, 'unsafe'):
            tablet.send_payload(replace(candidate, archive=unsafe.getvalue()), SendTarget(FOLDER, destination, 'x'), BytesIO())

    def test_server_tab_offers_only_the_tablet_without_rclone(self):
        with mobile_app() as app:
            app.set_feature_enabled('notebooks', True, refresh=False)
            app.set_feature_enabled('rclone', False)
            app.loop.run_until_complete(asyncio.sleep(0))
            app.show_folder_picker(initialize=False)
            owner = app.folder_controller()
            self.assertIn('Network shares', owner.folder_source_buttons)
            self.assertNotIn('rclone', owner.folder_source_buttons)
            app.change_folder_source('Network shares')
            self.assertEqual(owner.folder_source, 'Network shares')
            self.assertEqual([c.text for c in owner.folder_server_tabs.children], ['reMarkable'])
            self.assertEqual(owner.folder_server_group, 'reMarkable')
