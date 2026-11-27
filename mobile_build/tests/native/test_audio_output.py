"""Output consent, cross-scene revocation and Settings contracts (no hardware claims)."""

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
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from services.audio_output import OutputPolicy, approvals, output
from mobile.audio_output import AudioOutput
from mobile.preferences import Preferences

SPEAKER = output('test', 'speaker', 'Built-in speaker')
CAR = output('test', 'car-address', 'Car', bluetooth=True)
HEADSET = output('test', 'headset-address', 'Headset', bluetooth=True)


class PolicyTests(unittest.TestCase):
    def test_all_route_changes_require_separate_play_and_duplicate_events_do_not(self):
        policy = OutputPolicy()
        approved = {CAR.identity: CAR.label, HEADSET.identity: HEADSET.label}
        for route in [(SPEAKER,), (CAR,), (HEADSET,), (SPEAKER,), None, (CAR,)]:
            self.assertTrue(policy.observe(route))
            self.assertFalse(policy.permitted(approved))
            if route:
                self.assertTrue(policy.request_play(approved))
                self.assertFalse(policy.observe(route))
                self.assertTrue(policy.permitted(approved))
            else:
                self.assertFalse(policy.request_play(approved))

    def test_unknown_identity_and_same_display_name_cannot_inherit_approval(self):
        policy = OutputPolicy()
        approved = {CAR.identity: CAR.label}
        for item in [output('test', '', 'Car', bluetooth=True), output('test', 'impostor', 'Car', bluetooth=True)]:
            policy.observe((item,))
            self.assertFalse(policy.request_play(approved))
        self.assertNotIn('car-address', json.dumps(approved))

    def test_preference_validation_rejects_ambiguous_or_unbounded_approvals(self):
        for raw in ['{}', '[{}]', '[{"id":"name","name":"Car"}]',
                    json.dumps([dict(id=CAR.identity, name='Car')]*2),
                    json.dumps([dict(id=CAR.identity, name='Car\n')])]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                approvals(raw)


class ConsentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.route = (SPEAKER,)
        self.dialog = AsyncMock(return_value=False)
        self.protected = True
        self.privacy = NS(inactive=False, saved_content=None, disposed=False, captured=False,
                          gates=lambda: (NS(locked=False),) if self.protected else (),
                          sensitive=lambda: self.protected)
        self.app = NS(preferences=Preferences(Path(self.temp.name)), active_host=True,
            screen_privacy=self.privacy, main_window=NS(dialog=self.dialog), loop=asyncio.get_running_loop())
        from mobile.protection import for_app
        scope = for_app(self.app)
        scope.register(self, lambda: self.privacy.gates())
        self.addCleanup(scope.dispose)
        self.native = NS(outputs=lambda: self.route, in_call=lambda: False, dispose=Mock())
        self.owner = AudioOutput(self.app, self.native)
        self.app.audio_output = self.owner
        self.addCleanup(self.owner.dispose)
        self.pause_video = Mock()
        self.pause_speech = Mock()
        self.owner.register('video', self.pause_video)
        self.owner.register('speech', self.pause_speech)

    async def prompt_done(self):
        task = self.owner.prompt
        if task is not None:
            await task

    async def test_before_play_approval_never_resumes_any_player(self):
        self.route = (CAR,)
        self.dialog.return_value = True
        self.assertFalse(self.owner.request_play())
        await self.prompt_done()
        self.assertIn(CAR.identity, self.owner.approved())
        self.assertFalse(self.owner.permitted())
        self.assertTrue(self.owner.request_play())
        self.assertTrue(self.owner.permitted())
        self.assertEqual(Preferences(Path(self.temp.name)).values, self.app.preferences.values)
        self.pause_video.assert_called()
        self.pause_speech.assert_called()

    async def test_decline_cancel_and_unknown_output_never_approve_or_resume(self):
        for decision in [False, None]:
            self.dialog.return_value = decision
            self.route = (CAR,)
            self.assertFalse(self.owner.request_play())
            await self.prompt_done()
            self.assertEqual(self.owner.approved(), {})
            self.assertFalse(self.owner.permitted())
        self.route = None
        self.assertFalse(self.owner.request_play())
        await self.prompt_done()
        self.assertEqual(self.owner.approved(), {})

    async def test_revoke_while_playing_affects_all_scenes_and_players(self):
        other_app = NS(preferences=Preferences(Path(self.temp.name)), active_host=True,
            screen_privacy=self.privacy, main_window=NS(dialog=self.dialog), loop=asyncio.get_running_loop())
        other = AudioOutput(other_app, self.native)
        self.addCleanup(other.dispose)
        pause_other = Mock()
        other.register('other-video', pause_other)
        self.route = (CAR,)
        self.owner.refresh()
        await self.prompt_done()
        self.owner.save({CAR.identity: CAR.label})
        self.assertTrue(self.owner.request_play())
        self.assertTrue(other.request_play())
        self.owner.save({})
        self.assertFalse(self.owner.policy.manual_play)
        self.assertFalse(other.policy.manual_play)
        self.assertEqual(other.approved(), {})
        pause_other.assert_called()
        self.assertFalse(other.request_play())
        await (other.prompt or asyncio.sleep(0))

    async def test_route_auth_and_settings_changes_reject_stale_dialog_decisions(self):
        for change in ['route', 'auth', 'settings']:
            future = asyncio.get_running_loop().create_future()
            async def dialog(*args):
                return await future
            self.app.main_window.dialog = dialog
            self.route = (CAR,)
            self.owner.offer(explicit=True) if self.owner.policy.route == self.route else self.owner.refresh()
            task = self.owner.prompt
            await asyncio.sleep(0)
            if change == 'route':
                self.route = (SPEAKER,)
                self.owner.refresh()
            elif change == 'auth':
                self.owner.invalidate()
            else:
                self.owner.save({})
            future.set_result(True)
            if task is not None:
                await task
            # A fresh prompt may now exist; it is not the stale approval.
            self.assertEqual(self.owner.approved(), {})
            if self.owner.prompt is not None:
                self.owner.prompt.cancel()
                await asyncio.gather(self.owner.prompt, return_exceptions=True)

    async def test_interruption_capture_and_duplicate_events_never_grant_play(self):
        self.assertTrue(self.owner.request_play())
        for _ in range(2):
            self.owner.interrupt(True)
            self.assertFalse(self.owner.request_play())
        self.owner.interrupt(False)
        self.assertFalse(self.owner.permitted())
        self.assertTrue(self.owner.request_play())
        self.owner.capture_changed(True)
        self.assertFalse(self.owner.request_play())
        self.owner.capture_changed(False)
        self.assertFalse(self.owner.permitted())

    async def test_android_video_and_speech_share_one_monitor_through_rapid_transitions(self):
        from features.books.mobile.media_controls import SpeechPlayback
        from features.books.mobile.speech import SpeechSession
        from mobile_build.tests.editing.test_speech_media import Media

        self.native.set_polling = Mock()
        engine = NS(ready=True, speak=Mock(), stop=Mock())
        panel = NS()
        speech = SpeechPlayback(panel, self.app, audio_output=self.owner, factory=Media)
        self.addCleanup(speech.dispose)
        panel.session = SpeechSession(engine, on_range=Mock(), on_state=lambda state, _: speech.changed(state))
        panel.session.can_speak = speech.can_start

        self.native.set_polling.assert_not_called()  # Registered players can be paused.
        self.owner.set_playback_active('video', True)
        self.owner.set_playback_active('video', True)
        self.assertTrue(speech.request_start())
        panel.session.play('Generated read-aloud passage.')
        self.owner.set_playback_active('video', False)
        self.native.set_polling.assert_called_once_with(True)
        engine.speak.assert_called_once()
        panel.session.pause()
        self.owner.set_playback_active('video', True)
        self.owner.unregister('video')
        self.owner.set_playback_active('video', True)  # Late native report from the retired decoder.
        self.assertEqual([call.args[0] for call in self.native.set_polling.call_args_list],
                         [True, False, True, False])

    async def test_android_pending_speech_retires_on_route_loss_and_play_queries_synchronously(self):
        from features.books.mobile.media_controls import SpeechPlayback
        from features.books.mobile.speech import SpeechSession

        self.native.set_polling = Mock()
        self.native.refresh_outputs = Mock(side_effect=lambda: self.route)
        self.native.in_call = Mock(return_value=True)
        engine = NS(ready=True, speak=Mock(), stop=Mock())
        panel = NS()
        speech = SpeechPlayback(panel, self.app, audio_output=self.owner)
        self.addCleanup(speech.dispose)
        panel.session = SpeechSession(engine, on_range=Mock(), on_state=lambda state, _: speech.changed(state))
        panel.session.can_speak = speech.can_start
        self.assertFalse(speech.request_start())  # A call blocks even with no route timer.
        self.native.set_polling.assert_not_called()
        self.native.in_call.return_value = False
        self.assertTrue(speech.request_start())
        self.native.refresh_outputs.assert_called()
        with speech.monitor_pending_output() as pending:
            self.assertTrue(pending())
            self.native.set_polling.assert_called_once_with(True)
            self.route = (CAR,)
            self.owner.refresh()
            self.assertFalse(pending())
            self.native.set_polling.assert_called_with(False)
            self.assertFalse(speech.can_start())
            self.assertFalse(speech.request_start())  # No approval for the newly selected route.
        await self.prompt_done()
        self.assertEqual(self.native.set_polling.call_count, 2)
        engine.speak.assert_not_called()

    async def test_settings_lists_persisted_device_and_remove_revokes_audio(self):
        import toga
        from mobile.settings.audio import controls
        self.owner.save({CAR.identity: CAR.label})
        box = toga.Box()
        rows = controls(self.app, box)
        row = rows.children[0].children[0]
        self.assertIn('Car', row.children[0].text)
        self.assertIn(CAR.identity[:8], row.children[0].text)
        row.children[1].on_press()
        self.assertEqual(self.owner.approved(), {})
        self.assertIn('No approved Bluetooth', rows.children[0].text)
        self.assertEqual(Preferences(Path(self.temp.name)).values['approved_bluetooth_devices'], '[]')

    async def test_media_activation_rechecks_output_before_granting_play(self):
        def activate():
            self.route = (CAR,)
            return True
        self.native.prepare = activate
        self.assertFalse(self.owner.request_play())
        await self.prompt_done()
        self.assertFalse(self.owner.permitted())
        self.assertEqual(self.owner.approved(), {})

    async def test_play_cannot_follow_an_approved_route_switch_during_activation(self):
        self.owner.save({HEADSET.identity: HEADSET.label, CAR.identity: CAR.label})
        self.route = (HEADSET,)
        self.owner.refresh()
        def activate():
            self.route = (CAR,)
            return True
        self.native.prepare = activate
        self.assertFalse(self.owner.request_play())
        self.assertFalse(self.owner.permitted())
        self.assertTrue(self.owner.request_play())

    async def test_return_before_monitor_delivery_requires_a_new_play(self):
        self.owner.save({HEADSET.identity: HEADSET.label})
        self.route = (HEADSET,)
        self.assertTrue(self.owner.request_play())
        self.pause_video.reset_mock()
        self.route = (CAR,)
        self.assertFalse(self.owner.permitted())
        self.route = (HEADSET,)
        self.assertFalse(self.owner.permitted())
        self.pause_video.assert_not_called()
        await asyncio.sleep(0)
        self.pause_video.assert_called_once()
        self.assertTrue(self.owner.request_play())

    async def test_delayed_video_open_does_not_play_on_a_new_approved_headset(self):
        from features.video.mobile.player import open_video, MobileVideo
        self.native.set_polling = Mock()
        self.owner.save({CAR.identity: CAR.label, HEADSET.identity: HEADSET.label})
        self.route = (HEADSET,)
        self.app.require_feature = self.app.checkpoint = lambda *args: True
        attempts = []
        player = NS(allowed=lambda: True, audio_output=self.owner, prepare=lambda: (0, []),
                    present=Mock(), transport=NS(resume=Mock()), closed=False)
        async def wait_ready():
            self.native.set_polling.assert_called_once_with(True)
            self.route = (CAR,)
            self.owner.refresh()   # The timer can see a silent selection change while opening.
            self.route = (HEADSET,)
            self.owner.refresh()
            self.assertTrue(self.owner.request_play())  # New, separate user gesture.
            return True
        player.native = NS(wait_ready=wait_ready, play=lambda: attempts.append(MobileVideo.request_play(player)))
        with patch('features.video.mobile.player.VideoContent', return_value=NS(remote=False)), patch(
                'features.video.mobile.player.MobileVideo', return_value=player), patch(
                'services.documents.mobile_storage.remember_video'):
            self.assertTrue(await open_video(self.app, NS(), 'Orchid-Frame-491.mp4'))
        self.assertEqual(attempts, [False])
        self.assertEqual([call.args[0] for call in self.native.set_polling.call_args_list], [True, False])
        self.assertTrue(self.owner.permitted())  # Old open left the newer grant alone.
        self.assertTrue(MobileVideo.request_play(player))

    async def test_paused_publication_and_late_timer_follow_protected_consent(self):
        from features.books.mobile.media_controls import SpeechPlayback
        from features.books.mobile.speech import SpeechSession
        from mobile_build.tests.editing.test_speech_media import Media
        engine = NS(ready=True, speak=Mock(), stop=Mock())
        panel = NS(document_title=lambda: 'Cobalt-Finch-731.epub')
        playback = SpeechPlayback(panel, self.app, audio_output=self.owner, factory=Media)
        self.addCleanup(playback.dispose)
        session = panel.session = SpeechSession(engine, on_range=Mock(), on_state=lambda state, _: playback.changed(state))
        session.can_speak = playback.can_start
        self.protected = False
        self.route = (CAR,)
        self.assertTrue(playback.request_start())
        session.play('Copper satellites whisper violet marmalade.')
        session.pause()
        ordinary = playback.media
        self.assertEqual(ordinary.title, 'Cobalt-Finch-731.epub')
        self.protected = True
        self.owner.scope.changed()
        self.assertTrue(ordinary.closed)
        self.assertIsNone(playback.media)
        self.assertFalse(playback.command('play'))
        self.assertEqual(engine.speak.call_count, 1)

        self.owner.save({HEADSET.identity: HEADSET.label})
        self.route = (HEADSET,)
        self.owner.refresh()
        self.assertTrue(playback.request_start())
        session.resume()
        session.pause()
        private = playback.media
        self.assertEqual(private.title, 'Read aloud')
        with patch.object(self.app, 'screen_privacy', None):
            self.assertEqual(playback.content(), 'Read aloud')
        # A timer fires after selection changes but before monitor delivery.
        self.route = (CAR,)
        playback.timer_changed('Time remaining: 14:59')
        self.assertTrue(private.closed)
        self.assertIsNone(playback.media)
        self.owner.refresh()
        await self.prompt_done()
        self.assertEqual(session.state, 'paused')
        self.assertFalse(playback.command('play'))
        self.protected = False
        self.owner.scope.changed()
        self.assertTrue(playback.request_start())
        session.resume()
        self.assertEqual(playback.media.title, 'Cobalt-Finch-731.epub')

    async def test_reconnect_blocks_decoder_before_notification_and_allows_retry(self):
        from features.books.mobile.media_controls import SpeechPlayback
        from features.books.mobile.speech import SpeechSession
        from features.video.mobile.player import MobileVideo
        engine = NS(ready=True, speak=Mock(), stop=Mock())
        session = SpeechSession(engine, on_range=Mock(), on_state=Mock())
        video = NS(allowed=lambda *args: True, audio_output=self.owner, opening_play_context=None,
                   transport=NS(resume=Mock()), failure_message=None)
        speech = SpeechPlayback(NS(session=session), self.app, audio_output=self.owner)
        self.addCleanup(speech.dispose)
        session.can_speak = speech.can_start
        self.assertTrue(MobileVideo.request_play(video))
        self.assertTrue(MobileVideo.playback_allowed(video))
        self.assertTrue(speech.request_start())
        session.play('Synthetic text.')
        engine.speak.assert_called_once()
        engine.stop.reset_mock()
        self.pause_video.reset_mock()

        # The route query can change before the native callback is delivered.
        self.route = (CAR,)
        self.assertFalse(MobileVideo.playback_allowed(video))
        self.assertFalse(speech.can_start())
        self.assertEqual(self.owner.policy.route, (SPEAKER,))
        self.pause_video.assert_not_called()
        for _ in range(2):
            self.owner.refresh()
        self.pause_video.assert_called_once()
        self.assertEqual(session.state, 'paused')
        engine.stop.assert_called_once()
        await self.prompt_done()
        self.dialog.assert_awaited_once()
        self.assertEqual(self.owner.approved(), {})

        self.dialog.return_value = True
        self.assertFalse(speech.request_start())
        await self.prompt_done()
        self.assertEqual(self.dialog.await_count, 2)
        self.assertFalse(MobileVideo.playback_allowed(video))
        self.assertFalse(speech.can_start())
        self.assertTrue(speech.request_start())
        session.resume()
        self.assertEqual(session.state, 'speaking')
        self.assertEqual(engine.speak.call_count, 2)
        session.stop()
        self.assertTrue(MobileVideo.request_play(video))
        self.owner.refresh()
        self.assertTrue(MobileVideo.playback_allowed(video))

    async def test_connected_at_start_can_be_approved_from_settings(self):
        import toga
        from mobile.settings.audio import controls
        self.route = (HEADSET,)
        self.owner.dispose()
        owner = self.app.audio_output = AudioOutput(self.app, self.native)
        self.addCleanup(owner.dispose)
        self.assertFalse(owner.permitted())
        self.assertIsNone(owner.prompt)

        box = toga.Box()
        controls(self.app, box)
        action = next(child for child in box.children if isinstance(child, toga.Button)
                      and child.text == 'Approve current output…')
        self.dialog.return_value = True
        await action.on_press._raw(action)
        self.assertIn(HEADSET.identity, owner.approved())
        self.assertFalse(owner.permitted())
        self.assertTrue(owner.request_play())

    async def test_backgrounding_rejects_queued_prompt_without_presenting_it(self):
        self.route = (CAR,)
        self.owner.refresh()
        task = self.owner.prompt
        self.privacy.inactive = True
        self.owner.invalidate(pause=False)
        if task is not None:
            await task
        self.dialog.assert_not_awaited()
        self.assertFalse(self.owner.request_play())
        self.assertIsNone(self.owner.prompt)

    async def test_capture_pause_callback_cannot_reauthorize_playback(self):
        attempts = []
        self.owner.register('reentrant', lambda: attempts.append(self.owner.request_play()))
        self.assertTrue(self.owner.request_play())
        self.owner.capture_changed(True)
        self.assertEqual(attempts, [False])
        self.owner.capture_changed(False)
        self.assertFalse(self.owner.permitted())

    async def test_ordinary_playback_never_reads_approvals_even_with_unknown_output(self):
        self.protected = False
        self.owner.approved = Mock(side_effect=AssertionError('Ordinary playback read the list'))
        for route in [(CAR,), (output('test', '', 'Unreadable Bluetooth', bluetooth=True),), None]:
            self.route = route
            self.assertTrue(self.owner.request_play())
            self.assertTrue(self.owner.permitted())
        self.dialog.assert_not_awaited()
        self.owner.approved.assert_not_called()

    async def test_ordinary_output_switch_does_not_force_separate_play(self):
        self.protected = False
        self.assertTrue(self.owner.request_play())
        self.pause_video.reset_mock()
        self.pause_speech.reset_mock()
        for route in [(CAR,), (HEADSET,), (SPEAKER,)]:
            self.route = route
            self.owner.refresh()
            self.assertTrue(self.owner.permitted())
        self.pause_video.assert_not_called()
        self.pause_speech.assert_not_called()
        self.assertIsNone(self.owner.prompt)

    async def test_credential_metadata_refresh_preserves_current_play_in_either_mode(self):
        from mobile.privacy_effects import retire_stale_content
        self.app.video_player = NS(retire_stale=Mock())
        self.app.credential_document_lists = NS(refresh=Mock())
        self.app.retire_private_comic_batch = Mock()
        self.app.refresh_folder_actions = Mock()
        for protected in (False, True):
            self.protected = protected
            self.assertTrue(self.owner.request_play())
            revision = self.owner.policy.revision
            self.pause_video.reset_mock()
            with patch('features.notebooks.mobile.documents.retire_stale_notebooks'), patch(
                    'features.books.mobile.media_controls.enforce_privacy'):
                retire_stale_content(self.app)
            self.assertGreater(self.owner.policy.revision, revision)
            self.assertTrue(self.owner.permitted())
            self.pause_video.assert_not_called()
        # Source validity is checked even when ordinary audio is not paused.
        self.assertEqual(self.app.video_player.retire_stale.call_count, 2)

    async def test_ordinary_loss_and_interruptions_still_pause_until_user_play(self):
        self.protected = False
        self.route = (CAR,)
        self.assertTrue(self.owner.request_play())
        self.route = (SPEAKER,)
        self.owner.refresh(lost=True)
        self.assertFalse(self.owner.permitted())
        self.pause_video.assert_called()
        self.pause_speech.assert_called()
        self.route = (CAR,)
        self.owner.refresh()
        self.assertFalse(self.owner.permitted())
        self.assertTrue(self.owner.request_play())
        self.owner.interrupt(True)
        self.owner.interrupt(False)
        self.assertFalse(self.owner.permitted())
        self.dialog.assert_not_awaited()

    async def test_display_audio_loss_only_continues_an_eligible_ordinary_video(self):
        self.protected = False
        self.owner.register('video', self.pause_video, continues_after_display_disconnect=lambda: True)
        self.route = (output('test', 'display', 'TV'),)
        self.assertTrue(self.owner.request_play())
        self.pause_video.reset_mock()
        self.pause_speech.reset_mock()
        self.route = (SPEAKER,)
        self.owner.refresh(lost=True, display_lost=True)
        self.assertTrue(self.owner.permitted())
        self.pause_video.assert_not_called()
        self.pause_speech.assert_called_once()
        self.protected = True
        self.assertTrue(self.owner.request_play())
        self.pause_video.reset_mock()
        self.owner.refresh(lost=True, display_lost=True)
        self.pause_video.assert_called_once()
        self.assertFalse(self.owner.permitted())

    async def test_ordinary_playback_ignores_settings_list_removal(self):
        self.protected = False
        self.route = (CAR,)
        self.owner.save({CAR.identity: CAR.label})
        self.assertTrue(self.owner.request_play())
        self.pause_video.reset_mock()
        self.owner.save({})
        self.assertTrue(self.owner.permitted())
        self.pause_video.assert_not_called()

    async def test_retained_protection_still_requires_consent_after_credentials_clear(self):
        self.protected = False
        retained = Mock(spec=['restricted'])
        retained.restricted = True
        self.owner.register(retained, Mock())
        from mobile.protection import for_app
        release = for_app(self.app).register(retained, lambda: (), protected=lambda: retained.restricted)
        self.route = (CAR,)
        self.assertTrue(self.owner.protected())
        self.assertFalse(self.owner.request_play())
        await self.prompt_done()
        self.owner.unregister(retained)
        release()
        self.assertFalse(self.owner.protected())
        self.assertTrue(self.owner.request_play())

    async def test_pending_approval_cannot_apply_after_protection_ends(self):
        future = asyncio.get_running_loop().create_future()
        async def dialog(*args):
            return await future
        self.app.main_window.dialog = dialog
        self.route = (CAR,)
        self.owner.refresh()
        task = self.owner.prompt
        await asyncio.sleep(0)
        self.protected = False
        future.set_result(True)
        await task
        self.assertEqual(self.owner.approved(), {})
        self.assertFalse(self.owner.permitted())
        self.assertTrue(self.owner.request_play())

    async def test_protection_entry_invalidates_ordinary_play_without_route_change(self):
        self.protected = False
        self.assertTrue(self.owner.request_play())
        attempts = []
        self.owner.register('reentrant', lambda: attempts.append(self.owner.request_play()))
        self.protected = True
        self.owner.scope.changed()
        self.assertFalse(self.owner.permitted())
        self.assertEqual(attempts, [False])
        self.pause_video.assert_called()
        self.protected = False
        self.owner.scope.changed()
        self.assertFalse(self.owner.permitted())
        self.assertTrue(self.owner.request_play())

    async def test_worker_protection_change_finishes_pausing_before_another_play(self):
        from threading import Thread
        self.protected = False
        self.assertTrue(self.owner.request_play())
        self.protected = True
        worker = Thread(target=self.owner.scope.changed)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertFalse(self.owner.request_play())
        await asyncio.sleep(0)
        self.assertTrue(self.owner.request_play())

    async def test_ordinary_permission_query_skips_native_routes_and_pause_effects(self):
        self.protected = False
        self.assertTrue(self.owner.request_play())
        self.owner.native.outputs = Mock(side_effect=AssertionError('Permission query refreshed routes'))
        self.pause_video.reset_mock()
        self.assertTrue(self.owner.permitted())
        self.pause_video.assert_not_called()

    async def test_malformed_approvals_do_not_block_ordinary_or_crash_protected_play(self):
        self.app.preferences.values['approved_bluetooth_devices'] = '{broken'
        self.protected = False
        self.route = (CAR,)
        self.assertTrue(self.owner.request_play())
        self.protected = True
        self.owner.scope.changed()
        self.assertFalse(self.owner.request_play())
        await self.prompt_done()
        self.assertFalse(self.owner.permitted())

    async def test_failing_player_pause_still_pauses_other_players(self):
        self.assertTrue(self.owner.request_play())
        self.owner.register('broken', Mock(side_effect=RuntimeError('pause failed')))
        later = Mock()
        self.owner.register('later', later)
        with self.assertRaisesRegex(RuntimeError, 'pause failed'):
            self.owner.pause()
        later.assert_called_once()
        self.assertFalse(self.owner.permitted())
        self.owner.unregister('broken')

    async def test_disposal_retries_failures_and_ignores_late_callbacks(self):
        from mobile.audio_output import _owners
        broken = Mock(side_effect=[RuntimeError('pause failed'), None])
        healthy = Mock()
        self.owner.register('broken', broken)
        self.owner.register('healthy', healthy)
        self.owner.prompt = Mock()
        prompt = self.owner.prompt
        self.native.dispose.side_effect = [RuntimeError('native removal failed'), None]

        with self.assertRaisesRegex(RuntimeError, 'pause failed'):
            self.owner.dispose()
        prompt.cancel.assert_called_once_with()
        self.native.dispose.assert_called_once_with()
        self.assertNotIn(self.owner, self.owner.scope.listeners)
        self.assertNotIn(self.owner, _owners)
        revision = self.owner.policy.revision
        self.owner.refresh(lost=True)
        self.owner.interrupt(True)
        self.owner.protection_changed(True)
        self.owner.pause()  # A protection change may already have queued it.
        self.assertEqual(self.owner.policy.revision, revision)
        broken.assert_called_once_with()

        self.owner.dispose()
        self.owner.dispose()
        self.assertEqual(broken.call_count, 2)
        self.assertEqual(self.native.dispose.call_count, 2)
        healthy.assert_called_once_with()
        prompt.cancel.assert_called_once_with()

    async def test_constructor_releases_monitor_and_subscriptions_after_refresh_failure(self):
        from mobile.audio_output import _owners
        native = Mock()
        failure = RuntimeError('refresh failed')
        owners = set(_owners)
        listeners = set(self.owner.scope.listeners)
        with patch.object(AudioOutput, 'refresh', side_effect=failure):
            with self.assertRaises(RuntimeError) as raised:
                AudioOutput(self.app, native=native)
        self.assertIs(raised.exception, failure)
        native.dispose.assert_called_once_with()
        self.assertEqual(set(_owners), owners)
        self.assertEqual(set(self.owner.scope.listeners), listeners)


class SpeechResumeGateTests(unittest.TestCase):
    def test_native_paused_utterance_cannot_bypass_output_revocation(self):
        from features.books.mobile.speech import SpeechSession
        engine = NS(resume_utterance=Mock())
        session = SpeechSession(engine, on_range=Mock(), on_state=Mock())
        session.state = 'paused'
        session.native_paused = True
        session.can_speak = lambda: False
        session.resume()
        engine.resume_utterance.assert_not_called()
        self.assertEqual(session.state, 'paused')

    def test_shared_credential_gate_blocks_plain_speech_until_authorized(self):
        from features.books.mobile.media_controls import SpeechPlayback
        privacy = NS(sensitive=lambda: True, inactive=False, saved_content=object(),
                     captured=False, gates=lambda: (NS(locked=True),))
        app = NS(active_host=True, screen_privacy=privacy,
                 preferences=NS(values={'session_speech_when_locked': 'false'}))
        panel = NS(session=NS(state='paused'))
        playback = SpeechPlayback(panel, app, factory=Mock())
        try:
            self.assertFalse(playback.credential_start())
            app.preferences.values['session_speech_when_locked'] = 'true'
            self.assertTrue(playback.credential_start())
            privacy.captured = True
            self.assertFalse(playback.credential_start())
        finally:
            playback.dispose()


class AppleRouteEventTests(unittest.TestCase):
    def test_built_in_route_can_use_its_port_type_when_uid_is_missing(self):
        from mobile.audio_output_native import AppleOutputs
        monitor = AppleOutputs.__new__(AppleOutputs)
        speaker = NS(portType='Speaker', UID=None, portName='Internal speaker')
        bluetooth = NS(portType='BluetoothA2DPOutput', UID=None, portName='Headphones')
        monitor.audio = NS(currentRoute=NS(outputs=[speaker]))
        policy = OutputPolicy()
        policy.observe(monitor.outputs())
        self.assertTrue(policy.request_play({}))
        monitor.audio.currentRoute.outputs = [bluetooth]
        policy.observe(monitor.outputs())
        self.assertFalse(policy.request_play({}))

    def make_monitor(self, center, changed, interrupted):
        from mobile.audio_output_native import AppleOutputs
        classes = {'AVAudioSession': NS(sharedInstance=object()),
                   'NSNotificationCenter': NS(defaultCenter=center),
                   'NSOperationQueue': NS(mainQueue=object())}
        objc = NS(ObjCClass=classes.__getitem__, ObjCInstance=lambda pointer: pointer.note,
                  objc_const=lambda library, name: name.encode(),
                  Block=lambda callback, *signature: callback, objc_id=object())
        with patch.dict(sys.modules, {'rubicon.objc': objc}), patch('ctypes.CDLL'):
            return AppleOutputs(changed, interrupted)

    def test_partial_registration_is_rolled_back(self):
        for index in range(2):
            with self.subTest(index=index):
                tokens = [object() for _ in range(index)]
                failure = RuntimeError('registration failed')
                center = NS(addObserverForName=Mock(side_effect=[*tokens, failure]), removeObserver=Mock())
                changed, interrupted = Mock(), Mock()
                with self.assertRaises(RuntimeError) as raised:
                    self.make_monitor(center, changed, interrupted)
                self.assertIs(raised.exception, failure)
                self.assertEqual([call.args[0] for call in center.removeObserver.call_args_list], tokens)
                for call in center.addObserverForName.call_args_list:
                    call.kwargs['usingBlock'](None)
                changed.assert_not_called()
                interrupted.assert_not_called()

    def test_failed_token_removal_does_not_block_other_tokens_and_can_retry(self):
        first, second = object(), object()
        center = NS(addObserverForName=Mock(side_effect=[first, second]),
                    removeObserver=Mock(side_effect=[RuntimeError('removal failed'), None, None]))
        changed, interrupted = Mock(), Mock()
        monitor = self.make_monitor(center, changed, interrupted)
        with self.assertRaisesRegex(RuntimeError, 'removal failed'):
            monitor.dispose()
        for call in center.addObserverForName.call_args_list:
            call.kwargs['usingBlock'](None)
        monitor.dispose()
        monitor.dispose()
        self.assertEqual([call.args[0] for call in center.removeObserver.call_args_list],
                         [first, second, first])
        changed.assert_not_called()
        interrupted.assert_not_called()

    def test_loss_reasons_are_distinct_from_ordinary_selection_changes(self):
        callbacks = {}
        def observe(name, **kwargs):
            callbacks[name] = kwargs['usingBlock']
            return object()
        center = NS(addObserverForName=Mock(side_effect=observe), removeObserver=Mock())
        changed = Mock()
        monitor = self.make_monitor(center, changed, Mock())
        try:
            callback = callbacks['AVAudioSessionRouteChangeNotification']
            for reason, lost in [(1, False), (2, True), (7, True), (8, False)]:
                for number in [reason, NS(unsignedIntegerValue=lambda: reason)]:
                    callback(NS(note=NS(userInfo={b'AVAudioSessionRouteChangeReasonKey': number})))
                    changed.assert_called_with(lost=lost)
            callback(NS(note=NS(userInfo=None)))
            changed.assert_called_with(lost=False)
            callback(NS(note=NS(userInfo={b'AVAudioSessionRouteChangeReasonKey': 2,
                b'AVAudioSessionRouteChangePreviousRouteKey': NS(outputs=[NS(portType='AirPlay')])})))
            changed.assert_called_with(lost=True, display_lost=True)
        finally:
            monitor.dispose()


class AppleApprovalPresentationTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_screen_presenter_and_dismissal_leave_dialog_retryable(self):
        from mobile.audio_output_native import show_approval
        root = NS(presentViewController=Mock())
        video = root.presentedViewController = NS(presentedViewController=None,
            isBeingPresented=False, isBeingDismissed=False, view=NS(window=object()),
            isKindOfClass=lambda cls: False)
        backend = type('WindowHost', (), {'__module__': 'toga_iOS.app'})
        loop = asyncio.get_running_loop()
        app = NS(_impl=backend(), loop=loop,
                 main_window=NS(_impl=NS(native=NS(rootViewController=root))))
        outcomes = [None, False, True]
        for outcome in outcomes:
            alert = NS(presentingViewController=None)
            dialog = NS(_impl=NS(native=alert))
            def present(controller, **kwargs):
                self.assertIs(controller, alert)
                alert.presentingViewController = video
                if outcome is not None:
                    loop.call_soon(dialog._impl.future.set_result, outcome)
                else:
                    loop.call_soon(setattr, alert, 'presentingViewController', None)
            video.presentViewController = Mock(side_effect=present)
            with patch.dict(sys.modules, {'rubicon.objc': NS(ObjCClass=lambda name: name)}):
                self.assertIs(await asyncio.wait_for(show_approval(app, dialog, valid=lambda: True), 1), outcome)
            video.presentViewController.assert_called_once()
            root.presentViewController.assert_not_called()
