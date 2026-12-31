"""Selected downloads preserve siblings, capture destination and never remove sources."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from commonUtils.runtime.resources.local import LocalFiles
from features.rclone.remote.mobile.downloads import RemoteDownload
from features.rclone.remote.mobile.browser_view import CloudUI
from mobile_build.tests.support.app import create_app

TEST_STAGE = TestStage.REGRESSION


class RemoteDownloadTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.destination = LocalFiles(Path(self.folder))
        self.client = NS(generation=3)
        self.opened = NS(client=self.client, remote='Cloud', generation=3, identity='a'*64,
                         check=Mock(), close=Mock())
        self.source = NS(client=self.client, remote='Cloud', generation=3, private=True,
                         reopen=Mock(return_value=self.opened))

    def transfer(self, job, client, **kwargs):
        kwargs['check'](client, job, kwargs['cancelled'])
        root = kwargs['local_path']()
        (root/'note.txt').write_bytes(b'only selected contents')
        self.arguments = job, kwargs
        return 1

    def test_file_pull_publishes_only_selected_file_and_keeps_siblings(self):
        (Path(self.folder)/'keep.txt').write_text('keep')
        request = RemoteDownload(self.source, 'nested/note.txt', False)
        with patch('features.rclone.remote.mobile.downloads.sync_copy', side_effect=self.transfer):
            outcome = request.execute(self.client, self.destination, 'renamed.txt', lambda:False, Mock())
        self.assertEqual(outcome.operation, 'download')
        self.assertEqual((Path(self.folder)/'renamed.txt').read_bytes(), b'only selected contents')
        self.assertEqual((Path(self.folder)/'keep.txt').read_text(), 'keep')
        self.assertEqual(sorted(p.name for p in Path(self.folder).iterdir()), ['keep.txt','renamed.txt'])
        job,options = self.arguments
        self.assertEqual(job['prefix'], 'nested/note.txt')
        self.assertFalse(options['download']['directory'])
        self.assertFalse(options['push'])
        self.opened.close.assert_called_once()

    def test_external_destination_rejects_stale_and_read_only_grants_before_transfer(self):
        from mobile.files.external import ExternalFiles, Volume
        request = RemoteDownload(self.source, 'note.txt', False)
        with patch('features.rclone.remote.mobile.downloads.sync_copy', side_effect=self.transfer) as transfer:
            disk = ExternalFiles(Volume('USB', Path(self.folder), read_only=True), 'Card')
            with self.assertRaises(PermissionError):
                request.execute(self.client, disk, 'note.txt', lambda: False, Mock())
            disk = ExternalFiles(Volume('USB', Path(self.folder)), 'Card')
            disk.disconnect()
            with self.assertRaisesRegex(OSError, 'Reconnect'):
                request.execute(self.client, disk, 'note.txt', lambda: False, Mock())
            transfer.assert_not_called()
            disk = ExternalFiles(Volume('USB', Path(self.folder)), 'Card')
            request.execute(self.client, disk, 'note.txt', lambda: False, Mock())
            self.assertEqual((disk.root / 'note.txt').read_bytes(), b'only selected contents')

    def test_folder_pull_keeps_selected_scope_and_unlocked_crypt_destination(self):
        destination = LocalFiles(Path(self.folder))
        destination.private = True
        destination.remote, destination.identity = 'OtherCrypt', 'b'*64
        destination._access = NS(check=Mock())
        request = RemoteDownload(self.source, 'nested/folder', True)
        with patch('features.rclone.remote.mobile.downloads.sync_copy', side_effect=self.transfer):
            request.execute(self.client, destination, 'folder', lambda:False, Mock())
        self.assertEqual((Path(self.folder)/'folder/note.txt').read_bytes(), b'only selected contents')
        values=self.arguments[1]['download']
        self.assertEqual(values,dict(download=True,directory=True,destination_remote='OtherCrypt',destination_identity='b'*64))
        self.assertEqual(self.arguments[0]['prefix'],'nested/folder')
        destination._access.check.assert_called()

    def test_existing_item_changed_credentials_and_cancellation_do_not_overwrite(self):
        request = RemoteDownload(self.source, 'note.txt', False)
        (Path(self.folder)/'note.txt').write_text('keep')
        with patch('features.rclone.remote.mobile.downloads.sync_copy') as transfer:
            with self.assertRaises(ValueError):
                request.execute(self.client,self.destination,'note.txt',lambda:False,Mock())
            transfer.assert_not_called()
            self.client.generation=4
            with self.assertRaises(ValueError):
                request.execute(self.client,self.destination,'other.txt',lambda:False,Mock())
            transfer.assert_not_called()
        self.assertEqual((Path(self.folder)/'note.txt').read_text(),'keep')
        self.client.generation=3
        with self.assertRaises(Exception):
            request.execute(self.client,self.destination,'cancelled.txt',lambda:True,Mock())
        self.assertEqual([p.name for p in Path(self.folder).iterdir()],['note.txt'])

    def test_failed_native_pull_cleans_only_its_owned_staging(self):
        (Path(self.folder)/'keep.txt').write_text('keep')
        def fail(job,client,**kwargs):
            (kwargs['local_path']()/'partial.txt').write_text('partial')
            raise OSError('offline')
        with patch('features.rclone.remote.mobile.downloads.sync_copy',side_effect=fail):
            with self.assertRaises(OSError):
                RemoteDownload(self.source,'folder',True).execute(self.client,self.destination,'new',lambda:False,Mock())
        self.assertEqual([p.name for p in Path(self.folder).iterdir()],['keep.txt'])
        self.opened.close.assert_called_once()


class RemoteDownloadPickerTests(unittest.TestCase):
    def test_download_publication_refreshes_retained_parent_without_navigation(self):
        from features.rclone.transfers.mobile.models import TransferOutcome
        from mobile_build.tests.support.readers import RemoteClient
        from services.documents.collection_drive import collection_path

        app = create_app(self)
        app.show_cloud(present=False)
        app.cloud_client = RemoteClient()
        root = collection_path(app.private_root)
        parent = root / 'Destination'
        parent.mkdir(parents=True)
        (parent / 'keep.txt').write_text('retained')
        (root / 'Unopened').mkdir()
        (root / 'Unrelated').mkdir()

        async def exercise():
            drawer = app.adaptive.browser('home')
            self.assertTrue(await drawer.show_main_browser('Local files', folder='Unrelated'))
            unrelated = drawer.browser.folder_tree
            self.assertTrue(await app.show_files(location=('Local files', parent.name)))
            browser = app.file_browser
            await browser.select(browser.entries[0])
            selected, location = browser.selected, browser.location
            history = list(browser.history.locations)
            app.show_cloud()
            picker = app.editor_picker()
            for name, directory in (('copied.txt', False), ('copied folder', True)):
                request = RemoteDownload(NS(remote='Fixture'), name, directory)
                await picker.show_destination(name, request)
                await picker.browser_editor_location(('Local', parent.name))
                self.assertEqual(picker.editor_picker_location, ('Local', parent.name))
                picker.save_as_name.value = name

                def execute(request, client, destination, target, cancelled, progress, **kwargs):
                    if request.directory:
                        (destination.root / target).mkdir()
                    else:
                        (destination.root / target).write_text('downloaded')
                    return TransferOutcome('download')

                with patch.object(RemoteDownload, 'execute', autospec=True, side_effect=execute), \
                        patch.object(app.main_window, 'dialog', new=AsyncMock(return_value=True)):
                    self.assertTrue(await picker.complete_destination(),
                                    (app.cloud_status.value, picker.save_as_status.value))
                self.assertEqual(app.routes.screens['files'][-1][0], 'transfer-detail')
                self.assertEqual(browser.location, location)
                self.assertEqual(browser.history.locations, history)
                self.assertEqual(browser.selected, selected)
                self.assertIn(name, [entry.label for entry in browser.entries])
                self.assertIs(drawer.browser.folder_tree, unrelated)
                app.routes.back()
            (root / 'Unopened' / 'new.txt').write_text('fresh on first visit')
            self.assertTrue(await app.browser_file_location(('Local files', 'Unopened')))
            self.assertIn('new.txt', [entry.label for entry in browser.entries])

        app.loop.run_until_complete(exercise())

    def test_native_back_diagnostics_bound_routes_and_exclude_names(self):
        import json
        from mobile_build.native_tests.tests.logisticsmobile.files_checks import download_navigation_state
        secret = 'PRIVATE-FOLDER-AND-DOCUMENT-SENTINEL'
        source, body = NS(), NS()
        screens = [('folder:' + secret, NS(), None) for _ in range(20)]
        screens.insert(0, ('remote-browser', source, None))
        routes = NS(screens={'files': screens}, roots={'files': NS()}, body=lambda *args: body)
        app = NS(routes=routes, native_host=NS(state=NS(destination='files'), adapter=None),
                 navigation_generation=42, visible_reader=lambda: None, active_host=True,
                 loading=False, current=NS(private=True, modified=False, name=secret), _impl=NS())
        tokens = {}
        state = download_navigation_state(app, source, tokens)
        self.assertTrue(state['source_retained'])
        self.assertEqual(state['route_count'], 21)
        self.assertEqual(len(state['routes']), 16)
        self.assertTrue(all(route['kind'] == 'folder' for route in state['routes']))
        self.assertNotIn(secret, json.dumps(state))
        self.assertEqual(download_navigation_state(app, source, tokens)['source'], state['source'])
        self.assertNotEqual(state['body'], state['source'])

    def test_completed_download_back_keeps_real_cloud_browser_route(self):
        from features.rclone.transfers.mobile.models import TransferOutcome
        from mobile_build.tests.support.readers import RemoteClient
        app = create_app(self)
        app.show_cloud(present=False)
        app.cloud_client = RemoteClient()
        import toga
        app.show_view(toga.Box(), destination='files', route='text-destination', title='Earlier picker')
        app.show_cloud()
        retained = app.routes.body('files')
        self.assertIn(app.cloud_view, retained.children)
        picker = app.editor_picker()
        request = RemoteDownload(NS(remote='Fixture'), 'note.txt', False)
        app.loop.run_until_complete(picker.show_destination('note.txt', request))
        with patch.object(RemoteDownload, 'execute', return_value=TransferOutcome('download')), \
                patch.object(app.main_window, 'dialog', new=AsyncMock(return_value=True)):
            self.assertTrue(app.loop.run_until_complete(picker.complete_destination()))
        self.assertEqual(app.routes.screens['files'][-1][0], 'transfer-detail')
        self.assertTrue(app.routes.back())
        self.assertIs(app.routes.body('files'), retained)
        self.assertIn(app.cloud_view, retained.children)
        self.assertNotIn('text-destination', [screen[0] for screen in app.routes.screens['files']])

    def test_cancel_new_download_preserves_source_above_an_older_picker(self):
        import toga
        app = create_app(self)
        app.show_cloud(present=False)
        app.show_view(toga.Box(), destination='files', route='text-destination', title='Earlier picker')
        app.show_cloud()
        retained = app.routes.body('files')
        picker = app.editor_picker()
        request = RemoteDownload(NS(remote='Fixture'), 'note.txt', False)
        app.loop.run_until_complete(picker.show_destination('note.txt', request))
        result = picker.cancel_text_destination()
        if hasattr(result, '__await__'):
            app.loop.run_until_complete(result)
        self.assertIs(app.routes.body('files'), retained)
        self.assertIn(app.cloud_view, retained.children)
        self.assertIsNone(picker.panel)
        self.assertNotIn('text-destination', [screen[0] for screen in app.routes.screens['files']])

    def test_native_picker_retirement_preserves_newer_folder_controllers(self):
        from mobile.app.routes import MobileRoutes
        owner = MobileRoutes.__new__(MobileRoutes)
        base, old, source = object(), object(), object()
        panes = [NS(controller=object()) for _ in range(3)]
        root, navigation = object(), Mock()
        adapter = NS(navigation=[navigation], containers=[(None, root)],
                     navigation_for=Mock(return_value=navigation), release_pane=Mock())
        owner.host = NS(adapter=adapter, destinations=['files'], state=NS(routes={}))
        owner.screens = {'files': [('browser', base, panes[0]),
                                  ('text-destination', old, panes[1]),
                                  ('remote-browser', source, panes[2])]}
        owner.changing = False
        owner.origins = {('files', 'text-destination'): 'documents'}
        owner.folders, owner.render = NS(forget=Mock()), Mock()
        owner._selection_returns = {}
        owner.retire_destination_picker('files')
        navigation.setViewControllers.assert_called_once_with(
            [root, panes[0].controller, panes[2].controller], animated=False)
        adapter.release_pane.assert_called_once_with(panes[1])
        self.assertIs(owner.screens['files'][-1][1], source)
        self.assertEqual(owner.host.state.routes['files'], ['browser', 'remote-browser'])
        self.assertFalse(owner.changing)

    def test_native_download_cancel_already_popped_does_not_pop_source_twice(self):
        import toga
        app = create_app(self)
        app.show_cloud(present=False)
        app.show_view(toga.Box(), destination='files', route='text-destination', title='Earlier picker')
        app.show_cloud()
        retained = app.routes.body('files')
        picker = app.editor_picker()
        request = RemoteDownload(NS(remote='Fixture'), 'note.txt', False)
        app.loop.run_until_complete(picker.show_destination('note.txt', request))
        app.routes.trim('files', len(app.routes.screens['files']) - 1)
        picker.cancel_text_destination(dismissed=True)
        self.assertIs(app.routes.body('files'), retained)
        self.assertIsNone(picker.panel)
        self.assertNotIn('text-destination', [screen[0] for screen in app.routes.screens['files']])

    def test_transfer_back_returns_to_retained_source_folder(self):
        import toga
        app = create_app(self)
        app.show_cloud(present=False)
        source = toga.Box()
        app.show_view(source, destination='files', route='remote-browser', title='Source folder')
        retained = app.routes.body('files')
        async def start(app, destination, target):
            app.show_view(toga.Box(), route='transfers', title='Transfer')
            return True
        request = NS(kind='download', title='Download locally', primary='Download here', complete=start)
        picker = app.editor_picker()
        app.loop.run_until_complete(picker.show_destination('note.txt', request))
        with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value=True)):
            self.assertTrue(app.loop.run_until_complete(picker.complete_destination()))
        self.assertNotIn('text-destination', [s[0] for s in app.routes.screens['files']])
        self.assertTrue(app.routes.back())
        self.assertIs(app.routes.body('files'), retained)
        self.assertIn(source, retained.children)

    def test_destination_picker_offers_only_on_device_locations(self):
        app=create_app(self)
        app.show_cloud(present=False)
        source=NS(private=True)
        request=RemoteDownload(source,'note.txt',False)
        crypt_root=Path(app.private_root)/'fake-crypt'
        crypt_root.mkdir()
        crypt=LocalFiles(crypt_root)
        crypt.private=True
        def available_crypts(*, roots=None):
            if roots is not None:
                roots['empty unlocked - Encrypted Copy']=('Empty', 'a'*64)
            return {'unlocked - Encrypted Copy':crypt}
        with patch.object(app,'existing_crypt_locations',side_effect=available_crypts), \
             patch.object(app,'linked_crypt_locations',return_value={}):
            app.loop.run_until_complete(app.editor_picker().show_destination('note.txt',request))
        picker=app.editor_picker()
        self.assertIn('Local',picker.editor_storage_roots)
        self.assertIn('Received Files',picker.editor_storage_roots)
        self.assertIn('Shared Files',picker.editor_storage_roots)
        self.assertIn('unlocked - Encrypted Copy',picker.editor_storage_roots)
        self.assertNotIn('empty unlocked - Encrypted Copy',picker.editor_storage_roots)
        self.assertEqual(picker.picker_primary.text,'Download here')
        self.assertIs(picker.operation.destination_action,request)
        shared = picker.editor_storage_roots['Shared Files']
        self.assertFalse(shared.include_collections)
        self.assertNotIn('Local', [row['name'] for row in shared.list()])
        self.assertNotIn('Received Files', [row['name'] for row in shared.list()])
        from services.documents.collection_drive import collection_path
        app.loop.run_until_complete(picker.browser_editor_location(('Shared Files', collection_path(app.private_root).name)))
        self.assertEqual(picker.save_as_storage.value,'Local')
        self.assertEqual(picker.picker_folder.value,'')
        picker.cancel_text_destination()

    def test_download_lists_workspaces_drives_without_a_connect_button_and_preserves_name(self):
        from mobile.files.external import Volume, locations
        app = create_app(self)
        app.show_cloud(present=False)
        run = app.loop.run_until_complete
        request = NS(kind='download', title='Download locally', primary='Download here',
                     complete=AsyncMock(return_value=True))
        picker = app.editor_picker()
        with TemporaryDirectory() as raw, TemporaryDirectory() as read_only:
            inventory = locations(app)
            inventory.refresh([Volume('USB', Path(raw)), Volume('SD', Path(read_only), read_only=True)])
            disk, locked = inventory.roots.values()
            with patch('mobile.workspaces.external.choose_external', new=AsyncMock()) as connect:
                run(picker.show_destination('note.txt', request))
                self.assertFalse(hasattr(picker, 'picker_external'))
                self.assertNotIn(locked.label, picker.editor_storage_roots)
                picker.save_as_name.value = 'renamed.txt'
                self.assertTrue(run(picker.browser_editor_location((disk.label, ''))))
                self.assertEqual(picker.save_as_name.value, 'renamed.txt')
                connect.assert_not_awaited()
            with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value=True)):
                self.assertTrue(run(picker.complete_destination()))
            request.complete.assert_awaited_once_with(app, disk, 'renamed.txt')

    def test_saved_drive_reopens_only_when_selected_and_rejects_a_forgotten_grant(self):
        from mobile.files.apple_drives import SavedFolder
        from mobile.files.external import Volume, locations
        app = create_app(self)
        app.show_cloud(present=False)
        run = app.loop.run_until_complete
        picker = app.editor_picker()
        request = NS(kind='download', title='Download locally', primary='Download here',
                     complete=AsyncMock(return_value=True))
        with TemporaryDirectory() as raw:
            inventory = locations(app)
            inventory.refresh([Volume('USB', Path(raw))])
            disk, = inventory.roots.values()
            with (patch('mobile.files.apple_drives.apple_host', return_value=True),
                  patch('mobile.workspaces.external_tab.picker_drives', new=AsyncMock(
                      return_value={disk.label: SavedFolder('saved')})),
                  patch('mobile.workspaces.external_tab.reopen_saved_folder',
                        new=AsyncMock(side_effect=[None, disk])) as reopen):
                run(picker.show_destination('note.txt', request))
                reopen.assert_not_awaited()
                previous = picker.editor_picker_location
                self.assertFalse(run(picker.browser_editor_location((disk.label, ''))))
                self.assertEqual(picker.editor_picker_location, previous)
                self.assertIn('Workspaces', picker.save_as_status.value)
                self.assertTrue(run(picker.browser_editor_location((disk.label, ''))))
                self.assertIs(picker.editor_storage_roots[disk.label], disk)
                self.assertEqual(reopen.await_count, 2)
                request.complete.assert_not_awaited()

    def test_confirmation_hands_selected_destination_to_transfer_and_cancel_does_not(self):
        app=create_app(self)
        app.show_cloud(present=False)
        request=NS(kind='download',title='Download locally',primary='Download here',
                   complete=AsyncMock(return_value=True))
        picker=app.editor_picker()
        app.loop.run_until_complete(picker.show_destination('note.txt',request))
        with patch.object(app.main_window,'dialog',new=AsyncMock(return_value=False)):
            self.assertFalse(app.loop.run_until_complete(picker.complete_destination()))
        request.complete.assert_not_called()
        with patch.object(app.main_window,'dialog',new=AsyncMock(return_value=True)):
            self.assertTrue(app.loop.run_until_complete(picker.complete_destination()))
        self.assertEqual(request.complete.await_args.args[2],'note.txt')
        self.assertFalse(app.cloud_busy)
        self.assertIsNone(picker.operation.destination_action)

    def test_remote_menu_offers_download_and_checks_preview_eligibility(self):
        for path, directory, extra in (
                ('selected', False, set()), ('selected', True, {'Open folder'}),
                ('note.txt', False, {'Open preview'}), ('comic.cbz', False, {'Open preview'})):
            row=dict(path=path,directory=directory,size=256)
            owner=NS(rclone_ui=NS(private_label=lambda text:text),cloud_open_remote='Cloud',
                     cloud_client=NS(generation=1,supports_streaming=True),
                     remote_browser=Mock(),download_remote_item=Mock())
            CloudUI.show_remote_item_actions(owner,row)
            actions=dict(owner.remote_browser.show_item_menu.call_args.args[0])
            self.assertEqual(set(actions), {'Download locally…', *extra})
            actions['Download locally…']()
            owner.download_remote_item.assert_called_once_with(row)
