"""Disposable tablet records through Server tabs, destination picker and storage."""
import asyncio
import base64
from io import BytesIO
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from commonUtils.testing.stages import TestStage
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.runtime.resources.local import LocalFiles
from features.notebooks.mobile.tablet import TabletSession
from mobile.remarkable_panel import RetrieveNotebook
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
        return archive(self.members)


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
            tablet.on_press()
            self.assertNotIn(app.folder_add_share_button, app.folder_source_actions.children)
            panel = owner.tablet_panel
            run = app.loop.run_until_complete
            with patch('mobile.remarkable_panel.choose', new=AsyncMock(return_value='cancel')):
                run(panel.connect())
            self.assertEqual(client.calls, ['remarkable_probe'])
            self.assertIsNone(panel.session)
            with patch('mobile.remarkable_panel.choose', new=AsyncMock(return_value='trust')):
                run(panel.connect())
                self.assertIn('login failed', panel.status.text)
                panel.password.value = 'fixture'
                run(panel.connect())
            self.assertEqual(client.calls.count('remarkable_probe'), 2)
            self.assertNotIn(HIDDEN, panel.snapshot.entries)
            panel.navigate(FOLDER)
            panel.navigate(CHILD)
            app.build_folder_picker(choices={})
            self.assertEqual(panel.folder, CHILD)
            self.assertIs(panel.view.parent, app.folder_list)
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
            with patch('mobile.editor_picker.prompt_confirm', new=AsyncMock(return_value=True)):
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
            run(panel.connect())
            self.assertIn('key changed', panel.status.text)
            self.assertIsNone(panel.snapshot)
            panel.disconnect()
            self.assertIsNone(panel.pin)
            self.assertEqual(panel.password.value, '')
            app.change_folder_source('Network shares')
            self.assertEqual(app.folder_server_group, 'Computer')
            self.assertIn(app.folder_add_share_button, app.folder_source_actions.children)

    def test_unavailable_and_empty_views(self):
        from mobile.remarkable_panel import TabletPanel
        with mobile_app() as app:
            app.cloud_client = None
            panel = TabletPanel(app)
            self.assertIn('unavailable', panel.view.children[0].text)
            client = app.cloud_client = Fixture()
            client.inventory.clear()
            panel.password.value = 'fixture'
            with patch('mobile.remarkable_panel.choose', new=AsyncMock(return_value='trust')):
                app.loop.run_until_complete(panel.connect())
            self.assertEqual(panel.view.children[-1].text, 'This folder is empty.')

    def test_copy_to_encrypted_provider_and_reject_locked_session_collision_and_invalid_archive(self):
        with TemporaryDirectory() as root:
            client = Fixture()
            session = TabletSession(client, ('synthetic.invalid','22'), PIN, 'fixture')
            action = RetrieveNotebook(session, BOOK, 'Notebook')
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
        from mobile.remarkable_panel import TabletPanel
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
            panel = TabletPanel(app)
            panel.password.value = 'fixture'

            async def interrupt():
                task = asyncio.create_task(panel.connect())
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                panel.disconnect()
                await asyncio.wait_for(task, 4)

            with patch('mobile.remarkable_panel.choose', new=AsyncMock(return_value='trust')):
                app.loop.run_until_complete(interrupt())
            self.assertTrue(ended.is_set())
            self.assertIsNone(panel.snapshot)
            self.assertIsNone(panel.pin)
            self.assertEqual(panel.status.text, 'Disconnected')

    def test_device_files_copy_checks_every_member_and_preserves_same_name_on_retry(self):
        from mobile.local_sources import PhoneFiles
        with mobile_app() as app:
            provider = PhoneFiles(app.private_root)
            provider.mkdir('Projects')
            client = Fixture()
            session = TabletSession(client, ('synthetic.invalid', '22'), PIN, 'fixture')
            action = RetrieveNotebook(session, BOOK, 'Notebook')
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
