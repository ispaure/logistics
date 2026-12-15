"""Check mobile scene retirement, registration cleanup and reconnect behavior."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from mobile.documents.window_owners import DocumentAlreadyOpen, WindowOwners, hold_document
from mobile.documents.workspace import Workspace
from pathlib import Path
import toga
from mobile.app.application import LogisticsMobile
from unittest.mock import AsyncMock, Mock, patch
from mobile.platform.ios.window_scenes import SceneManager
import sys


class SceneRetirementTests(unittest.TestCase):
    def setUp(self):
        self.registrations = {}
        self.enterContext(patch('mobile.app.lifecycle._active_hosts', self.registrations))
        self.picker = self.enterContext(patch('commonUtils.ui.native.documents.cancel_document_picker'))
        self.manager = object.__new__(SceneManager)
        self.manager.app = SimpleNamespace(windows=[], factory=SimpleNamespace(), active_host=True)
        self.manager.owners = WindowOwners()
        self.manager.owners.attach('primary', self.manager.app)
        self.manager.scenes = {}
        self.manager.pending = {}
        self.manager.external_comics = Mock()
        self.manager.primary_disconnected = False
        self.manager.primary_disconnects = 0
        self.manager.deferred_workspace = None
        self.host = self.make_host()

    def make_host(self):
        host = SimpleNamespace(active_host=True, scene_active=True, window_id='b' * 32,
            private_root=Path('/scene-test'), checkpoint=Mock(return_value=True),
            release_disposable_resources=Mock(), main_window=SimpleNamespace(
                on_gain_focus=Mock(), on_lose_focus=Mock(), on_resize=Mock(), _impl=SimpleNamespace(native=Mock())),
            workspace=SimpleNamespace(sessions={'doc': SimpleNamespace(id='doc')}, invalidate=Mock()),
            text_views={}, memory_pressure=Mock(), screen_privacy=Mock(), seasonal_snow=Mock(),
            adaptive=Mock(), routes=Mock(), native_host=Mock(), audio_output=Mock(),
            startup_document_task=Mock(), _layout_participants=Mock(), _editor_picker=Mock())
        host.navigation = SimpleNamespace(app=host, window=host.main_window)
        host.scene_manager = self.manager
        self.manager.owners.attach(host.window_id, host)
        self.manager.owners.claim(host.window_id, ('managed-text', 'doc'))
        self.manager.scenes['native-scene'] = host
        self.manager.app.windows.append(host.main_window)
        host._startup_claim = str(host.private_root.resolve()) + ':' + host.window_id
        self.registrations[host._startup_claim] = host
        return host

    def install_delegate(self):
        class NativeObject:
            sharedApplication = Mock()
            def __init_subclass__(cls, **kwargs):
                pass
        self.native_application = NativeObject.sharedApplication
        self.enterContext(patch.dict(sys.modules, {
            'rubicon.objc': SimpleNamespace(ObjCClass=lambda name: NativeObject,
                ObjCProtocol=lambda name: name, objc_method=lambda method: method, objc_property=lambda: None),
            'rubicon.objc.types': SimpleNamespace(NSInteger=int),
            'toga_iOS.app': SimpleNamespace(PythonAppDelegate=NativeObject),
            'toga_iOS.window': SimpleNamespace(MainWindow=NativeObject),
        }))
        self.manager.install_ios()
        delegate = self.manager.external_scene_delegate()
        delegate.host = self.host
        return delegate

    def test_connection_rechecks_fold_and_rejects_replayed_workspace_activities(self):
        self.install_delegate()
        from hashlib import sha256
        manager = self.manager
        manager.application = self.native_application
        manager.application.supportsMultipleScenes = True
        manager.workspace_device, manager.ipad = True, False
        manager.app.native_scene = object()
        manager.app.workspace = Workspace(self.enterContext(TemporaryDirectory()))
        manager.app._hinge_status = 1
        self.host._hinge_status = 1
        self.host.workspace.sessions.clear()
        activity = SimpleNamespace(activityType='io.github.ispaure.logistics.workspace',
                                   userInfo={'workspace': 'c' * 32})
        session = SimpleNamespace(role='UIWindowSceneSessionRoleApplication',
            stateRestorationActivity=None, persistentIdentifier='generated-session')
        options = SimpleNamespace(userActivities=SimpleNamespace(allObjects=lambda: [activity]), URLContexts=None)
        manager.pending['c' * 32] = (self.host, Mock(), False, Mock())
        scene = SimpleNamespace(session=session)
        with patch.object(manager, 'make_host') as create:
            manager.external_scene_delegate().scene_willConnectToSession_options_(scene, session, options)
            self.host._hinge_status = 3
            manager.external_scene_delegate().scene_willConnectToSession_options_(scene, session, options)
            create.assert_not_called()
        self.assertFalse(manager.pending)
        self.assertEqual(self.native_application.requestSceneSessionDestruction.call_count, 2)
        self.assertNotIn(sha256(b'generated-session').hexdigest()[:32], manager.scenes)

    def test_secondary_uses_complete_host_retirement_and_releases_its_registrations(self):
        self.manager.disconnect(self.host)
        self.host.audio_output.dispose.assert_called_once_with()
        self.host.startup_document_task.cancel.assert_called_once_with()
        self.host._layout_participants.dispose.assert_called_once_with()
        self.host._editor_picker.clear.assert_called_once_with()
        self.host.release_disposable_resources.assert_not_called()
        self.assertFalse(self.host.active_host)
        self.assertTrue(self.manager.app.active_host)
        self.assertNotIn(self.host.window_id, self.manager.owners.hosts)
        self.assertFalse(self.manager.owners.writers)
        self.assertFalse(self.manager.scenes)
        self.assertFalse(self.manager.app.windows)
        self.assertFalse(self.registrations)
        self.manager.external_comics.dispose.assert_not_called()

    def test_failed_resource_retries_without_detaching_a_new_host_with_the_same_key(self):
        old = self.host
        old.memory_pressure.dispose.side_effect = RuntimeError('private-native-detail')
        with self.assertLogs('mobile.app.lifecycle', level='ERROR') as logs:
            self.manager.disconnect(old)
        self.assertNotIn('private-native-detail', '\n'.join(logs.output))
        old.audio_output.dispose.assert_called_once_with()
        old.native_host.dispose.assert_called_once_with()
        self.assertFalse(self.manager.app.windows)
        new = self.make_host()
        old.memory_pressure.dispose.side_effect = None
        self.manager.disconnect(old)
        self.assertEqual(old.memory_pressure.dispose.call_count, 2)
        old.audio_output.dispose.assert_called_once_with()
        old.checkpoint.assert_called_once_with()
        self.assertIs(self.manager.owners.hosts[old.window_id], new)
        self.assertEqual(self.manager.owners.writers[('managed-text', 'doc')], new.window_id)
        self.assertEqual(self.manager.scenes, {'native-scene': new})
        self.assertEqual(self.manager.app.windows, [new.main_window])
        self.assertIs(self.registrations[str(old.private_root.resolve()) + ':' + old.window_id], new)
        self.assertTrue(new.active_host)

    def test_retirement_closes_scene_callback_gate_before_checkpoint_and_native_cleanup(self):
        delegate = self.install_delegate()
        def callbacks():
            delegate.sceneDidBecomeActive_(None)
            delegate.sceneWillResignActive_(None)
            delegate.sceneDidEnterBackground_(None)
        focus = self.host.main_window.on_gain_focus
        def checkpoint():
            if self.host.checkpoint.call_count == 1:
                callbacks()
            return True
        self.host.checkpoint.side_effect = checkpoint
        self.host.native_host.dispose.side_effect = callbacks
        self.manager.disconnect(self.host)
        callbacks()
        self.host.checkpoint.assert_called_once_with()
        self.host.screen_privacy.reveal.assert_not_called()
        self.host.screen_privacy.interrupt.assert_not_called()
        self.host.screen_privacy.conceal.assert_not_called()
        focus.assert_not_called()

    def test_reentrant_disconnect_does_not_repeat_in_progress_cleanup(self):
        registrations_during_cleanup = []
        def dispose():
            # A native adapter can synchronously deliver another notification.
            if self.host.native_host.dispose.call_count == 1:
                self.manager.disconnect(self.host)
            registrations_during_cleanup.append(self.manager.owners.hosts.get(self.host.window_id))
        self.host.native_host.dispose.side_effect = dispose
        self.manager.disconnect(self.host)
        self.host.native_host.dispose.assert_called_once_with()
        self.assertEqual(len(registrations_during_cleanup), 1)
        self.assertIs(registrations_during_cleanup[0], self.host)
        self.host.checkpoint.assert_called_once_with()
        self.assertNotIn(self.host.window_id, self.manager.owners.hosts)

    def test_unexpected_retirement_error_still_releases_scene_registrations(self):
        from mobile.app.lifecycle import lifecycle
        with patch.object(lifecycle(self.host), 'retire_secondary_scene', side_effect=RuntimeError('synthetic')):
            with self.assertRaisesRegex(RuntimeError, 'synthetic'):
                self.manager.disconnect(self.host)
        self.assertNotIn(self.host.window_id, self.manager.owners.hosts)
        self.assertFalse(self.manager.owners.writers)
        self.assertFalse(self.manager.scenes)
        self.assertFalse(self.manager.app.windows)
        self.assertFalse(self.registrations)

    def test_primary_disconnect_reuses_live_host_on_native_reconnect(self):
        primary = self.host
        self.manager.owners.detach(primary.window_id)
        self.manager.owners.detach('primary')
        primary.window_id = 'primary'
        primary.factory = SimpleNamespace()
        primary.windows = [primary.main_window]
        self.manager.app = primary
        self.manager.owners.attach('primary', primary)
        self.manager.owners.claim('primary', ('managed-text', 'doc'))
        primary.native_scene = object()
        delegate = self.install_delegate()
        self.manager.disconnect(primary)
        self.manager.disconnect(primary)
        self.assertTrue(primary.active_host)
        self.assertTrue(self.manager.primary_disconnected)
        self.assertEqual(self.manager.primary_disconnects, 1)
        primary.checkpoint.assert_called_once_with()
        primary.audio_output.dispose.assert_not_called()
        primary.native_host.dispose.assert_not_called()
        self.assertIs(self.manager.owners.hosts['primary'], primary)
        self.assertEqual(self.manager.owners.writers[('managed-text', 'doc')], 'primary')
        session = SimpleNamespace(role='UIWindowSceneSessionRoleApplication',
            persistentIdentifier='reconnected-primary', stateRestorationActivity=None)
        scene = SimpleNamespace(session=session)
        options = SimpleNamespace(userActivities=None, URLContexts=None)
        delegate.scene_willConnectToSession_options_(scene, session, options)
        self.assertIs(delegate.host, primary)
        self.assertIs(primary.native_scene, scene)
        self.assertFalse(self.manager.primary_disconnected)
        delegate.sceneDidBecomeActive_(scene)
        primary.screen_privacy.reveal.assert_called_once_with()
        primary.main_window.on_gain_focus.assert_called_once_with()

    def test_only_restored_secondary_opens_the_full_workspace(self):
        manager = self.manager
        manager.scenes.clear()
        manager.owners.detach(self.host.window_id)
        primary = manager.app
        primary.window_id = 'primary'
        primary.main_window = SimpleNamespace(_impl=SimpleNamespace(native=Mock()))
        primary.workspace = SimpleNamespace(sessions={})
        activity = SimpleNamespace(activityType='io.github.ispaure.logistics.workspace',
                                   userInfo={'workspace': self.host.window_id})
        session = SimpleNamespace(role='UIWindowSceneSessionRoleApplication',
            stateRestorationActivity=activity, persistentIdentifier='restored-secondary')
        scene = SimpleNamespace(session=session)
        options = SimpleNamespace(userActivities=None, URLContexts=None)
        delegate_class = type(self.install_delegate())
        # UIKit invokes this method on an Objective-C proxy. A regular Python
        # method on the class would be invisible to that proxy.
        delegate = SimpleNamespace()
        with patch.object(manager, 'saved_workspace', return_value=True), patch.object(manager, 'make_host') as make:
            delegate_class.scene_willConnectToSession_options_(delegate, scene, session, options)
            make.assert_not_called()
        self.assertIs(delegate.host, primary)
        self.assertIs(primary.native_scene, scene)
        self.assertEqual(manager.scenes, {'primary': primary})
        self.assertEqual(manager.deferred_workspace, self.host.window_id)
        manager.workspace_device = True
        other = SimpleNamespace(role=session.role, stateRestorationActivity=None, persistentIdentifier='other-window')
        second_scene = SimpleNamespace(session=other)
        with patch.object(manager, 'saved_workspace', return_value=True), \
                patch.object(manager, 'make_host', return_value=self.host) as make:
            manager.external_scene_delegate().scene_willConnectToSession_options_(second_scene, other, options)
            make.assert_called_once_with(self.host.window_id)
        self.assertIs(self.host.native_scene, second_scene)
        self.assertEqual(manager.scenes, {'primary': primary, self.host.window_id: self.host})
        self.assertIsNone(manager.deferred_workspace)

    def test_remaining_active_secondary_can_recover_the_full_workspace(self):
        manager, child = self.manager, self.host
        primary = manager.app
        primary.window_id = 'primary'
        primary.main_window = SimpleNamespace(_impl=SimpleNamespace(native=Mock()), on_gain_focus=Mock())
        primary.screen_privacy = SimpleNamespace(reveal=Mock())
        primary.native_scene = object()
        manager.primary_disconnected = True
        scene = child.native_scene = SimpleNamespace()
        delegate_class = type(self.install_delegate())
        delegate = SimpleNamespace(host=child, window=child.main_window._impl.native)
        child.checkpoint.return_value = False
        self.assertFalse(manager.recover_primary(child))
        self.assertTrue(child.active_host)
        child.checkpoint.return_value = True
        delegate_class.sceneDidBecomeActive_(delegate, scene)
        self.assertIs(delegate.host, primary)
        self.assertIs(primary.native_scene, scene)
        self.assertFalse(manager.primary_disconnected)
        self.assertFalse(child.active_host)
        self.assertEqual(manager.scenes, {'primary': primary})
        self.assertEqual(manager.deferred_workspace, child.window_id)
        primary.screen_privacy.reveal.assert_called_once_with()
        self.native_application.requestSceneSessionActivation.assert_not_called()

    def test_voluntary_close_veto_keeps_secondary_live(self):
        self.host.checkpoint.return_value = False
        self.assertFalse(self.manager.close_window(self.host))
        self.assertTrue(self.host.active_host)
        self.assertIs(self.manager.owners.hosts[self.host.window_id], self.host)
        self.host.audio_output.dispose.assert_not_called()
        self.picker.assert_not_called()


class WindowOwnerTests(unittest.TestCase):
    def test_creation_rechecks_originating_display_and_coalesces_requests(self):
        from mobile.platform.ios.window_scenes import is_external_scene, is_workspace_scene
        manager = object.__new__(SceneManager)
        host = SimpleNamespace(_hinge_status=3, settings_status=SimpleNamespace(text=''), loop=Mock(),
            native_scene=object(), active_host=True, workspace=SimpleNamespace(sessions={}))
        manager.app = SimpleNamespace(settings_status=SimpleNamespace(text=''), _hinge_status=1)
        manager.owners = WindowOwners()
        manager.owners.attach('origin', host)
        manager.application = Mock(supportsMultipleScenes=True)
        manager.workspace_device, manager.ipad = True, False
        manager.primary_disconnected = False
        manager.deferred_workspace = None
        manager.pending = {}
        manager.reconcile_scenes = Mock()
        native = Mock()
        with patch.dict(sys.modules, {'rubicon.objc': SimpleNamespace(
                ObjCClass=lambda name: native, Block=lambda function, *args: function, objc_id=object)}):
            self.assertTrue(manager.new_window(origin=host))
            self.assertFalse(manager.new_window(origin=host))
            call = manager.application.requestSceneSessionActivation.call_args.kwargs
            self.assertIs(call['options'].requestingScene, host.native_scene)
            call['errorHandler'](None)
            self.assertEqual(host.settings_status.text, 'The system could not open another window.')
            self.assertEqual(manager.app.settings_status.text, '')
            self.assertFalse(manager.pending)
            host._hinge_status = 1
            self.assertFalse(manager.new_window(origin=host))
            self.assertEqual(manager.application.requestSceneSessionActivation.call_count, 1)
            host._hinge_status = 2
            self.assertTrue(manager.creation_available(host))
            manager.application.supportsMultipleScenes = False
            self.assertFalse(manager.creation_available(host))
            manager.application.supportsMultipleScenes = True
            manager.workspace_device = False
            self.assertFalse(manager.creation_available(host))
            manager.workspace_device = manager.ipad = True
            self.assertTrue(manager.creation_available(manager.app))
        for role in ('UIWindowSceneSessionRoleExternalDisplayNonInteractive', 'UIWindowSceneSessionRoleExternalDisplay'):
            self.assertTrue(is_external_scene(role))
            self.assertFalse(is_workspace_scene(role))
        self.assertFalse(is_workspace_scene('UIWindowSceneSessionRoleReaderCover'))
        self.assertFalse(is_external_scene('UIWindowSceneSessionRoleReaderCover'))

    def test_inflight_holds_outlive_retirement_and_retained_protection_blocks_admission(self):
        from services.protection import ProtectionScope
        with TemporaryDirectory() as directory:
            owners = WindowOwners()
            process = ProtectionScope()
            def attach():
                workspace = Workspace(directory)
                host = SimpleNamespace(workspace=workspace, _protection=process.window())
                owners.attach('window', host)
                workspace.window_owners, workspace.window_id = owners, 'window'
                return host
            old = attach()
            identity = ('provider-session', 'generated-key')
            finish = old.workspace.hold(identity, private=True)
            self.assertFalse(owners.can_add())
            owners.detach('window')
            new = attach()
            with self.assertRaises(DocumentAlreadyOpen) as denied:
                new.workspace.hold(identity)
            self.assertEqual(denied.exception.window_id, 'window')
            with self.assertRaisesRegex(ValueError, 'closed'):
                old.workspace.hold(identity)
            retain = process.retain(object(), lambda: (), protected=lambda: True)
            finish()
            self.assertFalse(owners.can_add())
            retain()
            self.assertTrue(owners.can_add())
            fresh = new.workspace.hold(identity)
            finish()
            self.assertEqual(len(owners._holds), 1)
            fresh()

    def test_open_image_from_files_during_an_alias_open_then_retry_after_close(self):
        import asyncio
        from threading import Event
        from commonUtils.runtime.resources.local import LocalFiles
        from mobile.documents.sources import open_local_document
        from mobile_build.tests.support.app import mobile_app
        from mobile_build.tests.support.pdf import PNG
        from services.documents.mobile_storage import document_copies
        with mobile_app(retire_documents=True) as app:
            manager = app.scene_manager
            manager.window_class = toga.Window
            child = manager.make_host('b' * 32)
            base = app.private_root / 'Generated'
            (base / 'Nested').mkdir(parents=True)
            image = base / 'Nested' / 'image.png'
            image.write_bytes(PNG)
            copy = base / 'copy.png'
            copy.write_bytes(PNG)
            copies = document_copies(LocalFiles(base))
            original = copies.open
            started, release = Event(), Event()
            def blocked(*args, **kwargs):
                started.set()
                if not release.wait(5):
                    raise RuntimeError('Timed out waiting for the competing open')
                return original(*args, **kwargs)
            async def exercise():
                child.show_documents()
                child.editor.value = 'Sibling draft'
                child.show_settings()
                before = child.workspace.active, child.body, child.navigation_generation
                task = asyncio.create_task(app.open_crypt(copies=copies, key='Nested/image.png'))
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 5))
                    with patch('mobile.documents.providers.private_sessions.prompt_message', new_callable=AsyncMock) as notice:
                        self.assertFalse(await open_local_document(child, image))
                        notice.assert_awaited_once_with(child.main_window, 'Could not open document',
                            'This document is already open in another Logistics window.')
                    self.assertEqual((child.workspace.active, child.body, child.navigation_generation), before)
                    self.assertEqual(child.editor.value, 'Sibling draft')
                    with self.assertRaises(ValueError):
                        hold_document(child, LocalFiles(base), 'Nested', subtree=True)
                finally:
                    release.set()
                    self.assertTrue(await task)
                owner = app.private_sessions.active
                self.assertTrue(owner.session.shared_read)
                self.assertTrue(await open_local_document(child, copy))
                self.assertTrue(app.private_sessions.close(owner.session.id, discard=True, force=True))
                self.assertTrue(await open_local_document(child, image))
                closing = child.private_sessions.active
                closing.set_document_busy(True)
                manager.disconnect(child)
                try:
                    with patch('mobile.documents.providers.private_sessions.prompt_message', new_callable=AsyncMock) as notice:
                        self.assertFalse(await open_local_document(app, image))
                        self.assertEqual(notice.await_args.args[2],
                            'This document is already open in another Logistics window.')
                finally:
                    closing.set_document_busy(False)
                    await child.private_sessions._scene_retirement
                self.assertIsNone(closing.crypt_reader)
                self.assertTrue(await open_local_document(app, image))
            try:
                with patch.object(copies, 'open', side_effect=blocked):
                    app.loop.run_until_complete(exercise())
            finally:
                release.set()
                manager.disconnect(child)

    def test_secondary_folder_and_open_callbacks_belong_to_its_window(self):
        from mobile_build.tests.support.app import mobile_app
        with mobile_app(retire_documents=True) as app:
            manager = app.scene_manager
            manager.window_class = toga.Window
            child = manager.make_host('b' * 32)
            try:
                app.show_settings()
                before = app.body, app.navigation_generation, app.workspace.active
                from mobile.platform.ios.destination_rail import DestinationRail
                rail = object.__new__(DestinationRail)
                rail.host, rail.active, rail.layout = child.native_host, True, Mock()
                rail.select('files')
                folder = child.folder_controller()
                self.assertIn(folder.folder_picker_view, child.routes.roots['files'].children)
                self.assertEqual(set(folder.folder_source_buttons), {'Local'})
                self.assertEqual(set(folder.folder_local_buttons), {'Rclone', 'Others'})
                browser = child.ordinary_scene_browser()
                label = next(iter(browser.roots))
                root = child.storage_provider(label, browser.roots).root
                (root / 'Generated').mkdir()
                (root / 'Generated' / 'note.txt').write_text('Secondary window note')
                self.assertTrue(app.loop.run_until_complete(browser.browse((label, ''))))
                self.assertTrue(app.loop.run_until_complete(browser.open_folder({'path': 'Generated'})))
                self.assertEqual(browser.browser.location, (label, 'Generated'))
                self.assertTrue(app.loop.run_until_complete(browser.open_file({'path': 'Generated/note.txt'})))
                self.assertEqual(child.private_sessions.active.crypt_reader.text, 'Secondary window note')
                from mobile.documents.sources import show_in_folder
                self.assertTrue(app.loop.run_until_complete(show_in_folder(child, child.private_sessions.active.session)))
                self.assertTrue(browser.browser.selected)
                self.assertEqual((app.body, app.navigation_generation, app.workspace.active), before)
                self.assertIs(child.app, child)
                self.assertIs(child.preferences.feature_preferences, app.preferences)
                app.settings_navigation.choose('Appearance')
                child.preferences.save(text_font_size='18')
                app.loop.run_until_complete(asyncio.sleep(0))
                self.assertEqual(app.text_font_size_choice.value, '18')
                child.show_settings()
                child.settings_navigation.choose('Appearance')
                app.preferences.save(text_font_size='20')
                app.loop.run_until_complete(asyncio.sleep(0))
                self.assertEqual(child.text_font_size_choice.value, '20')
                self.assertEqual(child.preferences.values['text_font_size'], '20')
                self.assertEqual(child.recent_documents.path, app.recent_documents.path)
                self.assertTrue(any(item.title == 'note.txt' for item in child.recent_documents.sessions()))
                self.assertTrue(any(item.title == 'note.txt' for item in app.recent_documents.sessions()))
                with patch.object(child.credential_document_lists, 'clear_recent') as clear_credentials:
                    app.loop.run_until_complete(child.hub_controller().clear_recent_documents())
                    clear_credentials.assert_not_called()
                self.assertFalse(any(item.title == 'note.txt' for item in app.recent_documents.sessions()))
            finally:
                manager.disconnect(child)

    def test_scene_focus_and_app_interruption_with_shared_credential(self):
        import asyncio
        from threading import Event
        from services.session_auth import ResumePassword
        from mobile_build.tests.support.app import mobile_app
        with mobile_app(retire_documents=True) as app:
            manager = app.scene_manager
            manager.window_class = toga.Window
            child = manager.make_host('b' * 32)
            manager.application = SimpleNamespace(applicationState=0)
            app.native_scene = SimpleNamespace(activationState=0)
            app.scene_active = True
            manager.scenes['a'] = app
            gate = ResumePassword('generated-password')
            process = app.protection.process
            release = process.register_credentials(self, lambda: (gate,))
            started, finish = Event(), Event()
            original = gate.verify
            def blocked(secret):
                started.set()
                if not finish.wait(5):
                    raise RuntimeError('Verification fixture timed out')
                return original(secret)
            async def exercise():
                manager.scene_activity(child, False)
                self.assertFalse(gate.locked)
                self.assertTrue(child.screen_privacy._folder_work_paused)
                manager.application.applicationState = 1
                manager.scene_activity(child, False)
                self.assertTrue(gate.locked)
                manager.application.applicationState = 0
                manager.scene_activity(child, True)
                app.screen_privacy.refresh()
                child.screen_privacy.lock_password.value = 'generated-password'
                checking = asyncio.create_task(child.screen_privacy.unlock())
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 5))
                    app.screen_privacy.lock_password.value = 'generated-password'
                    await app.screen_privacy.unlock()
                    self.assertIn('already in progress', app.screen_privacy.lock_status.text)
                    gate.lock()
                finally:
                    finish.set()
                    await checking
                self.assertTrue(gate.locked)
                app.screen_privacy.lock_password.value = 'generated-password'
                await app.screen_privacy.unlock()
                self.assertFalse(gate.locked)
                self.assertIs(child.screen_privacy.gates()[0], gate)
            try:
                with patch.object(gate, 'verify', side_effect=blocked):
                    app.loop.run_until_complete(exercise())
            finally:
                finish.set()
                release()
                del app.native_scene
                manager.application = None
                manager.disconnect(child)

    def test_notes_alias_notebook_recovery_and_save_as_use_the_requesting_window(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from features.notebooks.documents.notebook import Notebook
        from mobile.documents.sources import open_local_document
        from features.notes_library.mobile.sessions import open_library_note
        from mobile_build.tests.support.app import mobile_app
        from features.notebooks.documents.mobile.workspace import open_notebook
        from services.documents.collection_drive import collection_path
        with mobile_app(retire_documents=True) as app:
            manager = app.scene_manager
            manager.window_class = toga.Window
            child = manager.make_host('b' * 32)
            root = collection_path(app.private_root)
            (root / '.obsidian').mkdir(parents=True, exist_ok=True)
            note = root / 'reference.md'
            note.write_text('Generated note')
            book = root / 'drawing.rmdoc'
            book.write_bytes(Notebook.new('Generated notebook').to_bytes())
            async def exercise():
                self.assertTrue(await open_local_document(app, note))
                app.private_sessions.active.crypt_text.value = 'Original unsaved draft'
                child.show_settings()
                before = child.workspace.active, child.body, child.navigation_generation
                with patch('services.mobile_prompts.message', new_callable=AsyncMock) as notice:
                    self.assertFalse(await open_library_note(child, LocalFiles(root), '', note.name))
                    notice.assert_awaited_once_with(child.main_window, 'Could not open document',
                        'This document is already open in another Logistics window.')
                self.assertEqual((child.workspace.active, child.body, child.navigation_generation), before)
                await child.show_text_destination(note.name, b'Sibling draft')
                with patch('mobile.documents.pickers.editor_picker.saving.prompt_confirm', new_callable=AsyncMock, return_value=True), patch(
                        'mobile.documents.pickers.editor_picker.saving.prompt_message', new_callable=AsyncMock) as notice:
                    await child.save_text_destination()
                    notice.assert_awaited_once_with(child.main_window, 'Could not open document',
                        'This document is already open in another Logistics window.')
                self.assertEqual(note.read_text(), 'Generated note')
                self.assertEqual(app.private_sessions.active.crypt_text.value, 'Original unsaved draft')
                self.assertEqual(child.save_as_data, b'Sibling draft')
                child.cancel_text_destination()
                self.assertTrue(await open_notebook(app, path=book))
                session = app.notebook_panel.session
                before = child.workspace.active, child.body
                with patch('features.notebooks.documents.mobile.workspace.prompt_message', new_callable=AsyncMock) as notice:
                    self.assertFalse(await open_notebook(child, key=session.resource))
                    self.assertFalse(await open_notebook(child, path=book))
                    self.assertEqual(notice.await_count, 2)
                    for call in notice.await_args_list:
                        self.assertEqual(call.args, (child.main_window, 'Could not open document',
                            'This document is already open in another Logistics window.'))
                self.assertEqual((child.workspace.active, child.body), before)
            try:
                app.loop.run_until_complete(exercise())
            finally:
                manager.disconnect(child)

    def test_failed_secondary_startup_releases_its_identity_and_leaves_primary_live(self):
        from unittest.mock import patch
        from mobile.app.lifecycle import _active_hosts
        from mobile_build.tests.support.app import mobile_app
        with mobile_app() as app:
            manager = app.scene_manager
            manager.window_class = toga.Window
            identifier = 'c' * 32
            windows = set(app.windows)
            owners = dict(manager.owners.hosts)
            writers = dict(manager.owners.writers)
            failed = []
            attach = LogisticsMobile._attach_startup_window
            def fail(host, restored_document):
                attach(host, restored_document)
                failed.append(host)
                raise ValueError('synthetic late scene startup failure')
            with patch.object(LogisticsMobile, '_attach_startup_window', fail):
                with self.assertRaisesRegex(ValueError, 'synthetic late scene startup failure'):
                    manager.make_host(identifier)
            self.assertFalse(failed[0].active_host)
            self.assertTrue(app.active_host)
            self.assertEqual(set(app.windows), windows)
            self.assertEqual(manager.owners.hosts, owners)
            self.assertEqual(manager.owners.writers, writers)
            self.assertNotIn(str(app.private_root.resolve()) + ':' + identifier, _active_hosts)
            restored = manager.make_host(identifier)
            self.assertTrue(restored.active_host)
            self.assertIs(manager.owners.hosts[identifier], restored)
            manager.disconnect(restored)

    def test_scene_activity_before_privacy_initialization_waits_for_ready_host(self):
        from unittest.mock import Mock
        from mobile.platform.ios.window_scenes import SceneManager
        host = SimpleNamespace(main_window=SimpleNamespace(on_gain_focus=Mock()), checkpoint=Mock())
        SceneManager.scene_activity(host, True)
        self.assertTrue(host.scene_active)
        SceneManager.scene_activity(host, False)
        self.assertFalse(host.scene_active)
        host.main_window.on_gain_focus.assert_not_called()
        host.checkpoint.assert_not_called()
        host.screen_privacy = SimpleNamespace(reveal=Mock(), interrupt=Mock())
        SceneManager.scene_activity(host, True)
        host.screen_privacy.reveal.assert_called_once()
        host.main_window.on_gain_focus.assert_called_once()
        SceneManager.scene_activity(host, False)
        host.screen_privacy.interrupt.assert_called_once()
        host.checkpoint.assert_called_once()

    def test_independent_host_callbacks_and_restoration(self):
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory)
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            app.show_documents()
            manager = app.scene_manager
            manager.window_class = toga.Window
            child = manager.make_host('b' * 32)
            self.assertIs(child.commands, app.commands)
            child.show_documents()
            self.assertNotEqual(app.current.id, child.current.id)
            self.assertIsNot(app.routes, child.routes)
            child.editor.value = 'Child draft'
            app.editor.value = 'Primary draft'
            self.assertFalse(child.open_document(app.current.id))
            self.assertEqual(child.editor.value, 'Child draft')
            child.show_settings()
            self.assertTrue(child.checkpoint())
            key = child.current.id
            from unittest.mock import Mock
            keyboard = child._keyboard_dismissal = Mock()
            primary_keyboard = app._keyboard_dismissal = Mock()
            manager.disconnect(child)
            keyboard.dispose.assert_called_once()
            manager.disconnect(child)
            keyboard.dispose.assert_called_once()
            primary_keyboard.dispose.assert_not_called()
            restored = manager.make_host('b' * 32)
            self.assertEqual(restored.current.id, key)
            self.assertEqual(restored.editor.value, 'Child draft')
            self.assertEqual(restored.native_host.state.destination, 'settings')
            self.assertEqual(app.editor.value, 'Primary draft')

    def test_duplicate_writer_private_boundary_and_release(self):
        with TemporaryDirectory() as directory:
            owners = WindowOwners()
            a, b = Workspace(directory + '/a'), Workspace(directory + '/b')
            for key, workspace in [('a', a), ('b', b)]:
                owners.attach(key, SimpleNamespace(workspace=workspace))
                workspace.window_owners, workspace.window_id = owners, key
            first = a.open('managed-text', 'a' * 32, 'text')
            with self.assertRaisesRegex(ValueError, 'already open in another Logistics window'):
                b.open('managed-text', 'a' * 32, 'text')
            with self.assertRaisesRegex(ValueError, 'protected'):
                b.open('provider-session', 'secret', 'text', transient=True)
            self.assertFalse(a.close(first.id, guard=lambda value: False))
            self.assertEqual(owners.writers[first.identity], 'a')
            self.assertTrue(a.close(first.id, guard=lambda value: True))
            second = b.open('managed-text', 'a' * 32, 'text')
            owners.detach('b')
            self.assertNotIn(second.identity, owners.writers)
