"""Transfer feedback preserves navigation and leaves local reader commands usable."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

import toga

from mobile.app.application import LogisticsMobile
from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
from mobile_build.tests.support.readers import RemoteClient

TEST_STAGE = TestStage.REGRESSION


class NativeTransferNotificationTests(TestCase):
    def test_ios_native_settings_recheck_and_safe_payload(self):
        from types import SimpleNamespace
        from commonUtils.runtime.notifications import Notice
        from mobile.system import transfer_notice_delivery_native as native

        authority = SimpleNamespace(authorizationStatus=1, alertSetting=2,
                                    notificationCenterSetting=2, lockScreenSetting=2)
        application = SimpleNamespace(applicationState=2)
        center = Mock()
        center.getNotificationSettingsWithCompletionHandler.side_effect = lambda callback: callback(1)
        center.addNotificationRequest.side_effect = lambda request, withCompletionHandler: withCompletionHandler(None)
        center.requestAuthorizationWithOptions.side_effect = lambda options, completionHandler: completionHandler(True, None)
        content = SimpleNamespace()
        request = Mock()
        classes = {
            'UNUserNotificationCenter': SimpleNamespace(currentNotificationCenter=lambda: center),
            'UIApplication': SimpleNamespace(sharedApplication=application),
            'UNMutableNotificationContent': SimpleNamespace(alloc=lambda: SimpleNamespace(init=lambda: content)),
            'UNNotificationRequest': SimpleNamespace(requestWithIdentifier=request),
        }
        rubicon = SimpleNamespace(ObjCClass=classes.__getitem__, ObjCInstance={1: authority}.__getitem__, objc_id=object,
                                  Block=lambda callback, *_: callback)
        loop = SimpleNamespace(is_closed=lambda: False, call_later=Mock(),
                               call_soon_threadsafe=lambda callback, *args: callback(*args))
        app = SimpleNamespace(loop=loop)
        observed = []
        notice = Notice('synthetic-id', 'transfer', 'Transfer complete', 'Open Transfers for details.')
        with patch.dict('sys.modules', {'rubicon.objc': rubicon}), patch('ctypes.CDLL'), \
                patch.object(native, 'backend', return_value='toga_iOS'):
            native.post(app, notice, allow=lambda: True, done=observed.append)
            self.assertEqual(observed, [False])
            center.requestAuthorizationWithOptions.assert_not_called()
            native.request(app, observed.append)
            self.assertEqual(observed, [False, True])
            authority.authorizationStatus = 2
            application.applicationState = 0
            native.post(app, notice, allow=lambda: True, done=observed.append)
            request.assert_not_called()
            application.applicationState = 2
            native.post(app, notice, allow=lambda: True, done=observed.append)
            self.assertEqual(observed, [False, True, False, True])
            request.assert_called_once_with('synthetic-id', content=content, trigger=None)
            self.assertEqual(vars(content), {'title': notice.title, 'body': notice.message})

            pending = []
            center.getNotificationSettingsWithCompletionHandler.side_effect = pending.append
            native.post(app, notice, allow=lambda: True, done=observed.append)
            delay, timeout, allowed = loop.call_later.call_args.args
            self.assertEqual(delay, native.IOS_SETTINGS_TIMEOUT)
            timeout(allowed)
            pending[0](1)
            self.assertEqual(observed, [False, True, False, True, False])
            request.assert_called_once()

    def test_android_native_permission_and_channel_gate_delivery(self):
        from types import SimpleNamespace
        from commonUtils.runtime.notifications import Notice
        from mobile.system import transfer_notice_delivery_native as native

        manager = Mock()
        manager.areNotificationsEnabled.return_value = True
        manager.getNotificationChannel.return_value.getImportance.return_value = 0
        context = Mock()
        context.getSystemService.return_value = manager
        context.checkSelfPermission.return_value = -1
        context.getPackageManager.return_value.getLaunchIntentForPackage.return_value = None
        activity = Mock()
        activity.getApplicationContext.return_value = context
        app = SimpleNamespace(_impl=SimpleNamespace(native=activity))
        notification = SimpleNamespace(Builder=Mock(), BigTextStyle=Mock(), VISIBILITY_PUBLIC=1)
        android = {
            'android.app': SimpleNamespace(Notification=notification, NotificationChannel=Mock(),
                NotificationManager=SimpleNamespace(IMPORTANCE_DEFAULT=3, IMPORTANCE_NONE=0), PendingIntent=Mock()),
            'android.content': SimpleNamespace(Intent=Mock()),
            'android.os': SimpleNamespace(Build=SimpleNamespace(VERSION=SimpleNamespace(SDK_INT=34))),
        }
        notice = Notice('synthetic-id', 'transfer', 'Transfer complete', 'Open Transfers for details.')
        with patch.dict('sys.modules', android):
            self.assertFalse(native._post_android(app, notice))
            context.checkSelfPermission.assert_called_once_with(native.ANDROID_PERMISSION)
            manager.createNotificationChannel.assert_not_called()
            context.checkSelfPermission.return_value = 0
            self.assertFalse(native._post_android(app, notice))
            manager.notify.assert_not_called()
            manager.getNotificationChannel.return_value.getImportance.return_value = 3
            self.assertTrue(native._post_android(app, notice))
            builder = notification.Builder.return_value
            builder.setContentTitle.assert_called_once_with(notice.title)
            builder.setContentTitle.return_value.setContentText.assert_called_once_with(notice.message)
            manager.notify.assert_called_once_with(notice.id, 0, builder.build.return_value)


class TransferFeedbackTests(TestCase):
    def test_native_background_fixture_uses_shared_files_during_transfer(self):
        from threading import Event
        from mobile_build.tests.support.app import mobile_app
        from mobile_build.native_tests.tests.logisticsmobile.mirror_checks import browse_local_during_transfer
        from services.documents.collection_drive import collection_path, use_shared_local, _shared_local_roots

        for shared in (False, True):
            with self.subTest(shared_documents=shared), TemporaryDirectory() as root, \
                    patch.dict(_shared_local_roots), mobile_app(root=Path(root) / 'private') as app:
                if shared:
                    public = Path(root) / 'Public Documents'
                    public.mkdir()
                    use_shared_local(app.private_root, public)
                folder = collection_path(app.private_root) / 'Browse during pull'
                folder.mkdir(parents=True)
                (folder / 'Local note.txt').write_text('Unrelated local file')
                app.show_cloud(present=False)
                app.transfer_busy = True
                app.transfer_controller()._transfer_cancel = Event()
                app.set_cloud_busy(True)
                app.loop.run_until_complete(browse_local_during_transfer(app, folder.name))

    def test_download_handoff_keeps_workspaces_usable_during_and_after_transfer(self):
        import asyncio
        from threading import Event
        from types import SimpleNamespace
        from commonUtils.runtime.operations import check_cancelled
        from features.rclone.remote.mobile.downloads import RemoteDownload
        from features.rclone.transfers.mobile.models import TransferOutcome

        app = self.app
        async def exercise(outcome):
            started, release = Event(), Event()
            app.show_workspaces()
            source = toga.Box()
            app.show_view(source, destination='files', route='remote-browser', title='Source')
            retained = app.routes.body('files')
            picker = app.editor_picker()
            await picker.show_destination('download.txt', RemoteDownload(
                SimpleNamespace(remote='Fixture'), 'download.txt', False))
            def work(*args, **kwargs):
                started.set()
                if not release.wait(5):
                    raise RuntimeError('Download fixture timed out')
                check_cancelled(args[3])
                if outcome == 'failed':
                    raise OSError('Connection lost')
                return TransferOutcome('download', status='complete')
            with patch.object(RemoteDownload, 'execute', side_effect=work), \
                    patch.object(app.main_window, 'dialog', new=AsyncMock(return_value=True)):
                task = asyncio.create_task(picker.complete_destination())
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 5))
                    self.assertTrue(app.transfer_busy)
                    self.assertTrue(app.routes.back())
                    # Previously Back exposed the cleared, disabled picker;
                    # tab switches retained that unusable Workspaces screen.
                    self.assertIs(app.routes.body('files'), retained)
                    self.assertIn(source, retained.children)
                    app.routes.return_to('home')
                    app.routes.return_to('files')
                    self.assertIs(app.routes.body('files'), retained)
                    self.assertIsNone(picker.panel)
                    self.assertIsNone(picker._work)
                    self.assertTrue(await app.show_files(local_root=True))
                    if outcome == 'cancelled':
                        app.cancel_mirror_transfer()
                finally:
                    release.set()
                    result = await task
                self.assertEqual(result, outcome == 'complete')
            self.assertFalse(app.transfer_busy)
            self.assertFalse(app.cloud_busy)
            self.assertNotIn('text-destination', [s[0] for s in app.routes.screens['files']])
            app.show_workspaces()
            self.assertTrue(all(button.enabled for button in app.folder_source_buttons.values()))
            self.assertTrue(await app.show_files(local_root=True))
        for outcome in ('complete', 'failed', 'cancelled'):
            with self.subTest(outcome=outcome):
                app.loop.run_until_complete(exercise(outcome))

    def test_away_completion_checks_lifecycle_permissions_and_locked_credentials(self):
        from commonUtils.runtime.notifications import Completion
        from mobile.system import transfer_notice_delivery

        app = self.app
        owner = app.transfer_controller()
        now = 0
        viewed = []
        closed = []
        def banner(host, notice, details):
            viewed.append((notice, details))
            return lambda: closed.append(notice.id)

        def start(outcome):
            def work(client, cancelled, progress):
                nonlocal now
                if outcome != 'short':
                    now += 30
                if outcome == 'locked':
                    client.generation += 1
                    raise OSError('Synthetic token secret and /private/fixture.txt')
                return ('complete', 1)
            return app.loop.run_until_complete(app.run_mirror_work(
                work, 'pull', source='Private:fixture.txt', destination='/private/fixture.txt'))

        def post(host, notice, *, allow, done):
            self.assertTrue(allow())
            done(False)  # Denied, disabled channel, or failed to schedule.

        with patch('features.rclone.transfers.mobile.transfers_screen.start_transfer_notice',
                   side_effect=lambda: Completion(30, clock=lambda: now)), \
                patch('mobile.system.transfer_notice_delivery_native.banner', side_effect=banner), \
                patch('mobile.system.transfer_notice_delivery_native.post', side_effect=post) as system:
            app.show_home()
            self.assertTrue(start('short'))
            self.assertEqual(viewed, [])
            self.assertTrue(start('success'))
            self.assertEqual(len(viewed), 1)
            owner.execution.view.finished()
            self.assertEqual(len(viewed), 1)
            viewed[-1][1]()
            self.assertEqual(app.routes.screens[app.native_host.state.destination][-1][0], 'transfer-detail')

            app.show_home()
            app.preferences.values[transfer_notice_delivery.PREFERENCE] = 'true'
            with patch.object(app.screen_privacy, 'inactive', True):
                self.assertFalse(start('locked'))
                self.assertFalse(start('locked'))
                self.assertEqual(len(viewed), 1)
                self.assertEqual(system.call_count, 2)
                posted = [call.args[1] for call in system.call_args_list]
                self.assertEqual(len({notice.id for notice in posted}), 2)
                self.assertTrue(all(notice.message == 'Unlock in Logistics to review the transfer.'
                                    for notice in posted))
                self.assertNotIn('Synthetic token', app.transfer_message)
            notices = transfer_notice_delivery.for_app(app)
            self.addCleanup(notices.dispose)
            transfer_notice_delivery.sync(app)
            self.assertEqual(len(viewed), 2)
            self.assertIn(viewed[0][0].id, closed)
            notices.advance()
            self.assertEqual(len(viewed), 3)

    def test_rclone_sleep_lease_survives_cancel_until_worker_retires(self):
        import asyncio
        from threading import Event
        from commonUtils.runtime.operations import check_cancelled
        app = self.app
        started, release = Event(), Event()
        awake = Mock()
        def work(client, cancelled, progress):
            started.set()
            if not release.wait(5):
                raise RuntimeError('Transfer fixture timed out')
            check_cancelled(cancelled)
            return 1
        async def exercise():
            with patch.object(app, 'mirror_connection_ready', AsyncMock(return_value=True)), \
                    patch('mobile.system.keep_awake.AwakeLease', return_value=awake):
                task = asyncio.create_task(app.run_mirror_work(work, 'pull'))
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 5))
                    self.assertTrue(app.transfer_busy)
                    with patch.object(app.cloud_client, 'cancel') as cancel:
                        app.cancel_mirror_transfer()
                        app.cancel_mirror_transfer()
                        cancel.assert_called_once()
                    app.publish_mirror_progress(app.transfer_epoch, dict(phase='Transferring', done=2, total=10, files=0))
                    self.assertTrue(app.transfer_message.startswith('Stopping transfer'))
                    self.assertIsNone(app.transfer_percentage)
                    awake.close.assert_not_called()
                finally:
                    release.set()
                    await task
                awake.close.assert_called_once_with()
                self.assertFalse(app.transfer_busy)
        app.loop.run_until_complete(exercise())

    def test_rclone_failure_releases_sleep_lease(self):
        awake = Mock()
        def failed(*args):
            raise OSError('Transfer failed')
        with patch.object(self.app, 'mirror_connection_ready', AsyncMock(return_value=True)), \
                patch('mobile.system.keep_awake.AwakeLease', return_value=awake):
            self.assertFalse(self.app.loop.run_until_complete(self.app.run_mirror_work(failed, 'pull')))
        awake.close.assert_called_once_with()
        self.assertFalse(self.app.transfer_busy)
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        LogisticsMobile.storage_root = Path(temporary.name)
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, self.app.loop)
        self.addCleanup(self.app.main_window.close)
        self.app.cloud_client = RemoteClient()
        self.app.show_cloud(present=False)

    def test_play_and_search_retain_finished_folder_paths_in_transfer_details(self):
        from types import SimpleNamespace
        from features.rclone.transfers.playback import TransferFiles
        app = self.app
        files = TransferFiles(lambda: None)
        app.transfer_controller().state.transfer_files = files
        app.transfer_busy = True
        app.transfer_epoch = 9
        authority = SimpleNamespace()
        root = Path(LogisticsMobile.storage_root)
        for index in range(33):
            name = f'Season {index}/episode.mp4'
            member = files.member(name, 1, authority)
            path = root/name
            path.parent.mkdir()
            path.write_bytes(b'x')
            member.ready(path, path.stat(), published=False)
        active = files.member('current.mp4', 1024, authority)
        active.playable = True
        app.show_transfers(detail=True)
        app.publish_mirror_progress(9, dict(phase='Transferring', files=33, total_files=34,
            done=99, total=1024, active=1, active_files=[dict(name=active.name, bytes=99, size=1024)]))
        view = app.transfer_view
        self.assertEqual(len(view.model['finished_files']), 30)
        self.assertIn(active.name, view.model['playing_files'])
        native = view.native_fallback
        self.assertIs(native.finished_group.parent, native.body)
        with patch('features.video.playback.mobile.player.open_video', new_callable=AsyncMock) as play:
            app.loop.run_until_complete(view.dispatch('play-file', dict(id=active.token)))
            play.assert_awaited_once_with(app, active, active.name)
            app.loop.run_until_complete(view.dispatch('find-finished', dict(query='Season 32/')))
            name, token = view.model['finished_files'][0]
            self.assertEqual(name, 'Season 32/episode.mp4')
            app.routes.back()
            app.show_transfers(detail=True)
            self.assertEqual(app.transfer_view.model['finished_files'], [(name, token)])
            app.loop.run_until_complete(app.transfer_view.dispatch('play-file', dict(id=token)))
            play.assert_awaited_with(app, files.select(token), name)

    def test_progress_uses_compact_metrics_and_discloses_secondary_counters(self):
        app = self.app
        app.transfer_busy = True
        app.transfer_epoch = 7
        app.transfer_endpoints = ('Local/Photos', 'Cloud:Photos')
        app.show_transfers(detail=True)
        app.publish_mirror_progress(7, dict(phase='Transferring', files=2, total_files=4,
            done=12500000, total=25000000, active=1, listed=12, checks=8))
        controller = app.transfer_controller()
        model = app.transfer_view.model
        self.assertEqual(model['percentage'], 50)
        self.assertEqual(model['files'], 2)
        self.assertEqual(model['total_files'], 4)
        self.assertEqual(model['checks'], 8)
        first = app.transfer_view
        app.show_transfers(detail=True)
        self.assertIs(app.transfer_view, first)
        self.assertEqual(controller.transfer_files.text, 'Files\n2 / 4')
        app.publish_mirror_progress(7, dict(phase='Removing destination entries', files=0,
            done=0, total=0, file_delete_attempts=3, folder_removal_attempts=2))
        model = app.transfer_view.model
        self.assertEqual(model['phase'], 'transfer')
        self.assertEqual(model['status'], 'Removing destination entries…')
        self.assertIsNone(model['percentage'])
        app.publish_mirror_progress(7, dict(phase='Sync complete; verifying local copy', files=0,
            done=0, total=0, file_delete_attempts=3, folder_removal_attempts=2))
        controller.state.busy = False
        controller.state.result = 'complete'
        controller.render_transfer_summary()
        self.assertEqual(app.transfer_view.model['file_delete_attempts'], 3)
        self.assertEqual(app.transfer_view.model['folder_removal_attempts'], 2)

    def test_transfer_settings_remain_reachable_from_setup_and_return_to_setup(self):
        app = self.app
        app.loaded_remote_names = lambda: ['Personal']
        app.cloud_busy = False
        app.show_local_push('Personal')
        setup = app.transfer_controller()._transfer_setup_surface
        app.loop.run_until_complete(setup.dispatch('settings', {}))
        self.assertEqual(app.routes.screens['files'][-1][0], 'transfer-settings')
        panel = app.body
        # Cancel is the last button of the feature's native settings form.
        form = panel.children[0] if len(panel.children) == 1 else panel
        while not any(isinstance(child, toga.Button) and child.text == 'Cancel' for child in form.children):
            form = form.children[-1]
        next(child for child in form.children if isinstance(child, toga.Button) and child.text == 'Cancel').on_press()
        self.assertEqual(app.routes.screens['files'][-1][0], 'local-push')
        self.assertFalse(setup.closed)

    def test_declined_credentials_leave_push_setup_usable(self):
        app = self.app
        app.loaded_remote_names = lambda: ['Personal']
        app.cloud_busy = False
        app.show_local_push('Personal')
        setup = app.transfer_controller()._transfer_setup_surface
        setup.pending = None
        setup.delivered_revision = setup.revision
        async def exercise():
            with patch.object(app, 'require_remote_credentials_async', new=AsyncMock(return_value=False)):
                await setup.dispatch('start-review', dict(revision=str(setup.revision)))
                self.assertFalse(await app.transfer_task)
            self.assertFalse(setup.closed)
            self.assertEqual(app.routes.screens['files'][-1][0], 'local-push')
        app.loop.run_until_complete(exercise())

    def test_readers_never_show_sync_status(self):
        from mobile.reading.reader_chrome import reader_buttons, transfer_control
        app = self.app
        app.show_documents(destination='documents')
        view = app.editor_view.document_view
        app.transfer_busy = app.transfer_notification = True
        app.transfer_percentage = 42
        app.refresh_transfer_status()
        self.assertIsNone(view.transfer_banner)
        self.assertIsNone(transfer_control(app, view))
        self.assertEqual(reader_buttons(app, view), list(view._native_reader_buttons()))
        self.assertIsNone(getattr(app, '_sync_status_tick', None))

    def test_workspaces_reuses_one_transfers_icon_without_mounting_on_other_tabs(self):
        app = self.app
        app.show_workspaces()
        button = app.folder_transfers_button
        self.assertEqual(button.accessible_name, 'Transfers')
        self.assertEqual(button._impl._surface_roles, ('transparent', 'text', False))
        self.assertFalse(button._impl._surface_eink_outlined)
        app.transfer_busy = True
        app.transfer_percentage = 42
        app._transfer_cancel = Mock()
        for source in ('Local', 'rclone', 'Network shares'):
            app.change_folder_source(source)
            app.refresh_transfer_status()
            self.assertEqual(list(app._files_status_row.children), [app.folder_source_tabs])
            self.assertIs(button.parent, app.body.children[0]._destination_actions[0])
            self.assertIn('42%', button.accessible_name)
            self.assertEqual(button._impl._surface_roles[0], 'transparent')
        button.on_press()
        self.assertEqual(app.routes.screens['files'][-1][0], 'transfers')
        app.routes.back()
        app.transfer_percentage = None
        for destination in ('home', 'documents', 'chat', 'settings'):
            app.routes.return_to(destination)
            app.refresh_transfer_status()
            self.assertIsNone(getattr(app, '_sync_status_tick', None))
            self.assertFalse(app.routes.screens[destination])
        app._transfer_cancel.set.assert_not_called()

    def test_same_progress_and_indeterminate_progress_do_not_repaint(self):
        app = self.app
        app.show_workspaces()
        app.transfer_busy = True
        app.transfer_percentage = 42
        app.refresh_transfer_status()
        button = app.folder_transfers_button
        with patch.object(button.renderer, 'apply') as paint:
            for _ in range(5):
                app.refresh_transfer_status()
            paint.assert_not_called()
        app.transfer_percentage = 73
        app.refresh_transfer_status()
        self.assertIn('73%', button.accessible_name)
        app.transfer_percentage = None
        app.refresh_transfer_status()
        with patch.object(button.renderer, 'apply') as paint:
            for _ in range(5):
                app.refresh_transfer_status()
            paint.assert_not_called()
        app.show_documents(destination='documents')
        self.assertIsNone(getattr(app, '_sync_status_tick', None))
        app.transfer_busy = False
        app.transfer_notification = False

    def test_eink_sync_indicator_distinguishes_activity_completion_and_stop(self):
        app = self.app
        app.show_workspaces()
        button = app.folder_transfers_button
        with patch('mobile.workspaces.transfer_status.eink_enabled', return_value=True):
            button.update(True, 42, False)
            active = button.renderer.icons['sync-progress']
            self.assertEqual(active.arcs[0][-1], 360 * 42 / 100)
            button.update(False, 100, True, notified=True)
            completed = button.renderer.icons['sync-progress']
            self.assertEqual(completed.fallback, '✓')
            self.assertIn('finished', button.accessible_name)
            button.update(False, 42, False, notified=True)
            stopped = button.renderer.icons['sync-progress']
            self.assertEqual(stopped.fallback, '×')
            self.assertIn('stopped', button.accessible_name)
        button.update(False, 42, False, notified=True)
        ordinary = button.renderer.icons['sync-progress']
        self.assertEqual(ordinary.fallback, '↻')
        self.assertLess(ordinary.stroke_width, active.stroke_width)

    def test_completion_timeout_clears_notice_but_cannot_dismiss_a_later_transfer(self):
        app = self.app
        scheduled = []
        original = app.loop.call_later

        def later(delay, callback, *args, **kwargs):
            if delay == 5 and callback.__name__ == 'clear_completion':
                scheduled.append(callback)
                return Mock()
            return original(delay, callback, *args, **kwargs)

        with patch.object(app.loop, 'call_later', side_effect=later):
            self.assertTrue(app.loop.run_until_complete(app.run_mirror_work(
                lambda client, cancelled, progress: ('complete', 0), 'pull')))
        self.assertTrue(app.transfer_notification)
        self.assertEqual(len(scheduled), 1)
        scheduled[0]()
        self.assertFalse(app.transfer_notification)
        app.transfer_notification = app.transfer_busy = True
        app.transfer_epoch += 1
        scheduled[0]()
        self.assertTrue(app.transfer_notification)
        app.transfer_busy = False
        scheduled[0]()
        self.assertTrue(app.transfer_notification)

    def test_details_back_returns_to_each_origin_and_does_not_cancel_transfer(self):
        app = self.app
        for destination in ('home', 'files', 'documents'):
            with self.subTest(destination=destination):
                app.routes.return_to(destination)
                origin = app.body
                app.transfer_busy = True
                app._transfer_cancel = Mock()
                app.show_transfers(detail=True)
                app.show_transfers(detail=True)  # A progress/completion redraw keeps the same return path.
                self.assertEqual(app.native_host.state.destination, destination)
                app.loop.run_until_complete(app.transfer_view.dispatch('background', {}))
                self.assertIs(app.body, origin)
                self.assertTrue(app.transfer_busy)
                app._transfer_cancel.set.assert_not_called()
                app.show_transfers(detail=True)
                self.assertTrue(app.routes.system_back())
                self.assertIs(app.body, origin)

    def test_cloud_preview_explains_transfer_block_without_touching_client(self):
        app = self.app
        app.transfer_busy = True
        app.set_cloud_busy(True)
        with patch.object(app.main_window, 'dialog', new=AsyncMock()) as dialog:
            self.assertFalse(app.loop.run_until_complete(app.open_remote_document(
                dict(path='note.txt', directory=False, size=1))))
        dialog.assert_awaited_once()
        self.assertIsInstance(dialog.await_args.args[0], toga.InfoDialog)
        self.assertIn('Local copy', app.cloud_status.value)
        self.assertTrue(app.transfer_busy)


    def test_local_comic_menu_uses_activity_and_dispatches_during_transfer(self):
        app = self.app
        folder = app.private_root / 'LocalFiles'
        folder.mkdir(exist_ok=True)
        _, comic = make_books(folder)
        from mobile_build.tests.support.readers import open_legacy_import
        app.loop.run_until_complete(open_legacy_import(app, comic))
        reader = app.readers.active
        app.transfer_busy = True
        app.set_cloud_busy(True)
        menu = reader.reader_actions
        with patch.object(app._impl, 'native', object(), create=True):
            self.assertIs(menu.native_context(), app._impl.native)
        command = next(callback for title, callback in menu.actions if title == 'Comic pages')
        menu.invoke(command)
        self.assertTrue(app.transfer_busy)
        from mobile.app.routes import contains
        self.assertTrue(contains(app.body, reader.reader_tools_view))

    def test_recent_remote_reference_explains_block_before_credentials_or_loading(self):
        from mobile.documents.sources import reopen_file
        app = self.app
        app.transfer_busy = True
        app.set_cloud_busy(True)
        origin = app.body
        with patch.object(app.main_window, 'dialog', new=AsyncMock()) as dialog:
            self.assertFalse(app.loop.run_until_complete(reopen_file(app,
                dict(type='remote', remote='Files', identity='a' * 64, key='note.txt'))))
        dialog.assert_awaited_once()
        self.assertIs(app.body, origin)
        self.assertFalse(app.cloud_client.calls)

    def test_new_and_retained_uncached_remote_sessions_explain_transfer_block(self):
        import asyncio
        from features.rclone.remote.mobile.readers import RemoteReaders
        app = self.app
        copies = RemoteReaders(app.cloud_client, 'Files')
        self.assertTrue(app.loop.run_until_complete(app.open_crypt(copies=copies, key='note.txt')))
        owner = app.private_sessions.active
        app.transfer_busy = True
        app.set_cloud_busy(True)
        app.cloud_client.calls.clear()
        with patch.object(app.main_window, 'dialog', new=AsyncMock()) as dialog:
            self.assertFalse(app.loop.run_until_complete(app.open_crypt(copies=copies, key='note.txt')))
            self.assertFalse(app.private_sessions.activate(owner.session.id))
            app.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(dialog.await_count, 2)
        self.assertFalse(app.cloud_client.calls)
        self.assertTrue(app.transfer_busy)


class AwakeLeaseTests(TestCase):
    def test_android_overlapping_requests_restore_original_view_flag(self):
        from types import SimpleNamespace as NS
        from mobile.system.keep_awake import AwakeLease
        class Backend:
            __module__ = 'toga_android.app'
            @property
            def native(self):
                return self
            def getWindow(self):
                return NS(getDecorView=lambda: view)
        for original in (False, True):
            with self.subTest(original=original):
                view = Mock()
                view.getKeepScreenOn.return_value = original
                app = NS(_impl=Backend())
                first, second = AwakeLease(app), AwakeLease(app)
                first.close()
                view.setKeepScreenOn.assert_called_with(True)
                second.close()
                view.setKeepScreenOn.assert_called_with(original)
                count = view.setKeepScreenOn.call_count
                second.close()
                self.assertEqual(view.setKeepScreenOn.call_count, count)
                self.assertIsNone(app._transfer_awake_state)
