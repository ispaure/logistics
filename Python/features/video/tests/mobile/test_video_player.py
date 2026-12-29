"""Mobile playback admission, privacy lifetime and generated project wiring."""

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
from contextlib import contextmanager, nullcontext
from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
import xml.etree.ElementTree as ET

from mobile_build.build_support.video_build import configure_android, configure_ios
from features.video.casting.mobile.admission import CastAction, CastAdmission, CastOutput


class VideoMobileLifetimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_cast_admission_serializes_attempts_and_fences_late_callbacks(self):
        from threading import Barrier
        admission = CastAdmission()
        a = self.player(restricted=False, admission=admission)
        b = self.player(restricted=False, admission=admission)
        together = Barrier(2)

        def try_cast(player, output):
            together.wait(timeout=2)
            return admission.transition(player, output, CastAction.ACQUIRE)

        tokens = await asyncio.gather(asyncio.to_thread(try_cast, a, CastOutput.AIRPLAY),
                                      asyncio.to_thread(try_cast, b, CastOutput.VLC))
        self.assertEqual(sum(bool(token) for token in tokens), 1)
        winner, output, loser, other = ((a, CastOutput.AIRPLAY, b, CastOutput.VLC) if tokens[0]
                                        else (b, CastOutput.VLC, a, CastOutput.AIRPLAY))
        token = max(tokens)
        self.assertTrue(admission.blocked(loser))
        self.assertEqual(admission.transition(loser, CastOutput.DISPLAY, CastAction.ACQUIRE), 0)
        self.assertEqual(admission.transition(winner, output, CastAction.ACTIVE, token), 0)
        self.assertEqual(admission.transition(winner, output, CastAction.PREPARE, token), token)
        self.assertEqual(admission.transition(winner, output, CastAction.ACTIVE, token), token)
        self.assertEqual(admission.transition(winner, output, CastAction.RELEASE, token), 0)
        self.assertEqual(admission.transition(winner, output, CastAction.RETIRE, token), token)
        self.assertEqual(admission.transition(loser, other, CastAction.ACQUIRE), 0)
        self.assertEqual(admission.transition(winner, output, CastAction.RELEASE, token), token)
        replacement = admission.transition(loser, other, CastAction.ACQUIRE)
        self.assertGreater(replacement, token)
        self.assertEqual(admission.transition(winner, output, CastAction.RELEASE, token), 0)
        self.assertIs(admission.owner, loser)
        loser.app.video_player = SimpleNamespace()
        self.assertEqual(admission.transition(loser, other, CastAction.CHECK, replacement), 0)
        self.assertIs(admission.owner, loser)

    async def test_cast_source_stays_owned_until_native_and_remux_retire(self):
        from threading import Event
        admission = CastAdmission()
        a = self.player(restricted=False, admission=admission)
        b = self.player(restricted=False, admission=admission)
        a.native.airplay_active.return_value = False
        native_stopped = a.app.loop.create_future()
        a.native.dispose.return_value = native_stopped
        entered, allow_prepare, closing, allow_close = (Event() for _ in range(4))
        stream = Mock()

        def prepare(*args):
            entered.set()
            if not allow_prepare.wait(3):
                raise TimeoutError('Controlled preparation timed out')
            return stream

        def close():
            closing.set()
            if not allow_close.wait(3):
                raise TimeoutError('Controlled stream close timed out')

        stream.close.side_effect = close
        token = self.claim_airplay(a)
        with patch('features.video.playback.mobile.ios.airplay_file', return_value=Path('/unused/movie.mkv')), patch(
                'features.video.playback.mobile.mkv.MKVStream', side_effect=prepare) as remux:
            a.controls.dispatch('airplay', str(token))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                await b.controls.command('airplay', str(token))
                remux.assert_called_once()
                retirement = a.retire()
                self.assertEqual(self.claim_airplay(b), 0)
                allow_prepare.set()
                self.assertTrue(await asyncio.to_thread(closing.wait, 1))
                native_stopped.set_result(None)
                self.assertFalse(retirement.done())
                self.assertEqual(self.claim_airplay(b), 0)
            finally:
                allow_prepare.set()
                allow_close.set()
                if not native_stopped.done():
                    native_stopped.set_result(None)
                await a.close()
        self.assertGreater(self.claim_airplay(b), token)
        await a.controls.command('airplayDetached', str(token))
        self.assertIs(admission.owner, b)
        stream.close.assert_called_once()

    async def test_favourite_uses_host_capability_and_reports_errors(self):
        owner = self.player(restricted=False)
        favourite = AsyncMock()
        owner.app.presentation = SimpleNamespace(favourite_resource=favourite)
        await owner.controls.command('favourite', '')
        favourite.assert_awaited_once_with(owner.content.provider, owner.content.path, kind='video')
        owner.native.status.assert_called_with('Added to favourites')
        favourite.side_effect = ValueError('Storage unavailable')
        await owner.controls.command('favourite', '')
        owner.native.status.assert_called_with('Storage unavailable')
        self.assertFalse(owner.closed)

    async def test_airplay_hands_off_without_reopening_the_logistics_player(self):
        owner = self.player(restricted=False)
        native = owner.native
        native.airplay_active.return_value = False
        owner.content.check = Mock()
        path = Path('/unused/movie.mkv')
        stream = Mock()
        with patch('features.video.playback.mobile.ios.airplay_file', return_value=path), patch(
                'features.video.playback.mobile.mkv.MKVStream', return_value=stream):
            await self.prepare_airplay(owner)
        self.assertIs(owner.native, native)
        native.start_airplay.assert_called_once_with(path, stream)
        native.dispose.assert_not_called()
        self.assertIs(owner.mkv_stream, stream)
        await self.detach_airplay(owner)
        stream.close.assert_called_once_with()
        self.assertIsNone(owner.mkv_stream)

    async def test_airplay_admission_failure_keeps_local_playback(self):
        owner = self.player(restricted=False)
        owner.native.airplay_active.return_value = False
        path = Path('/unused/movie.mkv')
        with patch('features.video.playback.mobile.ios.airplay_file', return_value=path), patch(
                'features.video.playback.mobile.mkv.MKVStream', side_effect=ValueError('MKV unavailable')):
            await self.prepare_airplay(owner)
        owner.native.airplay_preparation_failed.assert_called_with('MKV unavailable')
        owner.native.start_airplay.assert_not_called()
        owner.native.pause.assert_not_called()
        self.assertFalse(owner.switching_player)

    async def test_mp4_airplay_uses_the_same_subtitle_renditions_as_mkv(self):
        owner = self.player(restricted=False)
        owner.native.airplay_active.return_value = False
        owner.content.check = Mock()
        stream = Mock()
        path = Path('/unused/movie.mp4')
        with patch('features.video.playback.mobile.ios.airplay_file', return_value=path), patch(
                'features.video.playback.mobile.mkv.MKVStream', return_value=stream):
            await self.prepare_airplay(owner)
        owner.native.start_airplay.assert_called_once_with(path, stream)
        await owner.close()
        stream.close.assert_called_once_with()
        self.assertIsNone(owner.mkv_stream)

    async def test_mp4_native_fallback_does_not_bypass_revocation(self):
        from features.video.playback.mobile.mkv import UnsupportedAirPlayMedia
        for revoked in (False, True):
            with self.subTest(revoked=revoked):
                owner = self.player(restricted=False)
                owner.native.airplay_active.return_value = False
                owner.content.check = Mock()
                path = Path('/unused/movie.mp4')
                def unsupported(*args):
                    if revoked:
                        owner.content.require_external.side_effect = ValueError('Revoked')
                    raise UnsupportedAirPlayMedia('Unsupported codec')
                with patch('features.video.playback.mobile.ios.airplay_file', return_value=path), patch(
                        'features.video.playback.mobile.mkv.MKVStream', side_effect=unsupported):
                    await self.prepare_airplay(owner)
                if revoked:
                    owner.native.start_airplay.assert_not_called()
                else:
                    owner.native.start_airplay.assert_called_once_with(path, None)

    async def test_airplay_fallback_is_limited_to_unsupported_non_mkv_profiles(self):
        from features.video.playback.mobile.mkv import UnsupportedAirPlayMedia
        for suffix, error, fallback in (
                ('.mov', UnsupportedAirPlayMedia('Unsupported codec'), True),
                ('.m4v', UnsupportedAirPlayMedia('Unsupported codec'), True),
                ('.mkv', UnsupportedAirPlayMedia('Unsupported codec'), False),
                ('.mp4', OSError('Read failed'), False)):
            with self.subTest(suffix=suffix, error=type(error)):
                owner = self.player(restricted=False)
                owner.native.airplay_active.return_value = False
                owner.content.check = Mock()
                path = Path('/unused/movie' + suffix)
                with patch('features.video.playback.mobile.ios.airplay_file', return_value=path), patch(
                        'features.video.playback.mobile.mkv.MKVStream', side_effect=error):
                    await self.prepare_airplay(owner)
                if fallback:
                    owner.native.start_airplay.assert_called_once_with(path, None)
                else:
                    owner.native.start_airplay.assert_not_called()
                    owner.native.airplay_preparation_failed.assert_called_once_with(str(error))
                self.assertIsNone(owner.cancel_remux)
                self.assertFalse(owner.switching_player)

    async def test_provisional_airplay_stream_closes_on_failed_handoff_and_can_retry(self):
        for failure in ('rejected', 'revoked', 'changed', 'native_error'):
            with self.subTest(failure=failure):
                owner = self.player(restricted=False)
                native = owner.native
                native.airplay_active.return_value = False
                owner.content.check = Mock()
                stream, retry_stream = Mock(), Mock()

                def prepare(*args):
                    if failure == 'revoked':
                        owner.content.require_external.side_effect = PermissionError('Revoked')
                    elif failure == 'changed':
                        owner.content.check.side_effect = ValueError('Changed')
                    return stream

                native.start_airplay.return_value = failure != 'rejected'
                if failure == 'native_error':
                    native.start_airplay.side_effect = OSError('Native failed')
                with patch('features.video.playback.mobile.ios.airplay_file', return_value=Path('/unused/movie.mkv')), patch(
                        'features.video.playback.mobile.mkv.MKVStream', side_effect=prepare) as remux:
                    await self.prepare_airplay(owner)
                    stream.close.assert_called_once_with()
                    self.assertIsNone(owner.mkv_stream)
                    self.assertIsNone(owner.cancel_remux)
                    self.assertFalse(owner.switching_player)
                    if failure in ('revoked', 'changed'):
                        native.start_airplay.assert_not_called()
                    native.airplay_preparation_failed.assert_called_once()
                    owner.content.require_external.side_effect = None
                    owner.content.check.side_effect = None
                    native.start_airplay.side_effect = None
                    native.start_airplay.return_value = True
                    remux.side_effect = None
                    remux.return_value = retry_stream
                    await self.prepare_airplay(owner)
                self.assertIs(owner.mkv_stream, retry_stream)
                retry_stream.close.assert_not_called()
                await owner.close()
                retry_stream.close.assert_called_once_with()

    async def test_cancelled_remux_keeps_retirement_waiting_for_worker_and_provisional_close(self):
        from threading import Event
        owner = self.player(restricted=False)
        native = owner.native
        native.airplay_active.return_value = False
        entered, release, closing, finish_close = (Event() for _ in range(4))
        stream = Mock()
        events = []

        def prepare(*args):
            entered.set()
            if not release.wait(3):
                raise TimeoutError('Controlled remux timed out')
            return stream

        def close_stream():
            closing.set()
            if not finish_close.wait(3):
                raise TimeoutError('Controlled stream close timed out')
            events.append('stream')

        stream.close.side_effect = close_stream
        owner.content.close.side_effect = lambda: events.append('content')
        release_protection = owner._release_protection
        owner._release_protection = Mock(side_effect=lambda: (events.append('protection'), release_protection()))
        with patch('features.video.playback.mobile.ios.airplay_file', return_value=Path('/unused/movie.mkv')), patch(
                'features.video.playback.mobile.mkv.MKVStream', side_effect=prepare):
            owner.controls.dispatch('airplay', str(self.claim_airplay(owner)))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                command, = owner.controls.jobs
                command.cancel()
                await asyncio.sleep(0)
                self.assertTrue(owner.cancel_remux.is_set())
                retirement = owner.retire()
                owner.content.close.assert_not_called()
                self.assertFalse(retirement.done())
                release.set()
                self.assertTrue(await asyncio.to_thread(closing.wait, 1))
                command.cancel()  # Repeated cancellation cannot abandon close.
                await asyncio.sleep(0)
                self.assertFalse(command.done())
                self.assertFalse(retirement.done())
                owner.content.close.assert_not_called()
                owner._release_protection.assert_not_called()
            finally:
                release.set()
                finish_close.set()
                await asyncio.wait_for(owner.close(), 2)
        self.assertTrue(command.cancelled())
        self.assertEqual(events, ['stream', 'content', 'protection'])
        stream.close.assert_called_once_with()
        native.start_airplay.assert_not_called()
        self.assertIsNone(owner.cancel_remux)
        self.assertFalse(owner.switching_player)

    async def test_retirement_waits_for_uncancelled_preparation_to_discard_its_stream(self):
        from threading import Event
        owner = self.player(restricted=False)
        native = owner.native
        native.airplay_active.return_value = False
        entered, release = Event(), Event()
        stream = Mock()

        def prepare(*args):
            entered.set()
            if not release.wait(3):
                raise TimeoutError('Controlled remux timed out')
            return stream

        with patch('features.video.playback.mobile.ios.airplay_file', return_value=Path('/unused/movie.mkv')), patch(
                'features.video.playback.mobile.mkv.MKVStream', side_effect=prepare):
            owner.controls.dispatch('airplay', str(self.claim_airplay(owner)))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                retirement = owner.retire()
                self.assertTrue(owner.cancel_remux.is_set())
                await asyncio.sleep(0)
                self.assertFalse(retirement.done())
                owner.content.close.assert_not_called()
            finally:
                release.set()
                await asyncio.wait_for(owner.close(), 2)
        native.start_airplay.assert_not_called()
        stream.close.assert_called_once_with()
        owner.content.close.assert_called_once_with()

    async def test_cancellation_during_rejected_handoff_close_waits_before_retiring_source(self):
        from threading import Event
        owner = self.player(restricted=False)
        owner.native.airplay_active.return_value = False
        owner.native.start_airplay.return_value = False
        owner.content.check = Mock()
        entered, release = Event(), Event()
        stream = Mock()
        events = []

        def close_stream():
            entered.set()
            if not release.wait(3):
                raise TimeoutError('Controlled stream close timed out')
            events.append('stream')

        stream.close.side_effect = close_stream
        owner.content.close.side_effect = lambda: events.append('content')
        release_protection = owner._release_protection
        owner._release_protection = Mock(side_effect=lambda: (events.append('protection'), release_protection()))
        with patch('features.video.playback.mobile.ios.airplay_file', return_value=Path('/unused/movie.mkv')), patch(
                'features.video.playback.mobile.mkv.MKVStream', return_value=stream):
            owner.controls.dispatch('airplay', str(self.claim_airplay(owner)))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                command, = owner.controls.jobs
                command.cancel()
                await asyncio.sleep(0)
                command.cancel()
                retirement = owner.retire()
                await asyncio.sleep(0)
                self.assertFalse(command.done())
                self.assertFalse(retirement.done())
                owner.content.close.assert_not_called()
                owner._release_protection.assert_not_called()
            finally:
                release.set()
                await asyncio.wait_for(owner.close(), 2)
        self.assertTrue(command.cancelled())
        self.assertEqual(events, ['stream', 'content', 'protection'])
        stream.close.assert_called_once_with()
        self.assertIsNone(owner.cancel_remux)
        self.assertFalse(owner.switching_player)

    async def test_retained_stream_release_drains_close_and_propagates_failure(self):
        from threading import Event
        owner = self.player(restricted=False)
        stream = Mock()
        entered, release = Event(), Event()

        def close_stream():
            entered.set()
            if not release.wait(3):
                raise TimeoutError('Controlled stream close timed out')
            raise OSError('Stream close failed')

        stream.close.side_effect = close_stream
        owner.mkv_stream = stream
        closing = asyncio.create_task(owner.release_airplay_stream())
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            self.assertIsNone(owner.mkv_stream)
            closing.cancel()
            await asyncio.sleep(0)
            self.assertFalse(closing.done())
            await owner.release_airplay_stream()
            stream.close.assert_called_once_with()
        finally:
            release.set()
            with self.assertRaisesRegex(OSError, 'Stream close failed'):
                await closing
        stream.close.side_effect = None

    async def test_airplay_detach_closes_revoked_stream_before_retry(self):
        from threading import Event
        owner = self.player(restricted=False)
        owner.native.airplay_active.return_value = False
        owner.content.check = Mock()
        owner.content.check_access.side_effect = PermissionError('Revoked')
        entered, release = Event(), Event()
        previous, replacement = Mock(), Mock()

        def close_stream():
            entered.set()
            if not release.wait(3):
                raise TimeoutError('Controlled stream close timed out')

        previous.close.side_effect = close_stream
        owner.mkv_stream = previous
        self.claim_airplay(owner)
        detached = asyncio.create_task(self.detach_airplay(owner))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            owner.content.check_access.side_effect = None
            path = Path('/unused/movie.mkv')
            with patch('features.video.playback.mobile.ios.airplay_file', return_value=path), patch(
                'features.video.playback.mobile.mkv.MKVStream', return_value=replacement
            ) as prepare:
                self.assertEqual(self.claim_airplay(owner), 0)
                prepare.assert_not_called()
                release.set()
                await detached
                await self.prepare_airplay(owner)
                prepare.assert_called_once()
            owner.native.start_airplay.assert_called_once_with(path, replacement)
            self.assertIs(owner.mkv_stream, replacement)
        finally:
            release.set()
            await detached

    async def test_provisional_stream_close_failure_propagates_after_cancelled_preparation(self):
        from threading import Event
        owner = self.player(restricted=False)
        owner.native.airplay_active.return_value = False
        entered, release = Event(), Event()
        stream = Mock()
        stream.close.side_effect = OSError('Provisional close failed')

        def prepare(*args):
            entered.set()
            if not release.wait(3):
                raise TimeoutError('Controlled remux timed out')
            return stream

        with patch('features.video.playback.mobile.ios.airplay_file', return_value=Path('/unused/movie.mkv')), patch(
                'features.video.playback.mobile.mkv.MKVStream', side_effect=prepare):
            preparation = asyncio.create_task(self.prepare_airplay(owner))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                preparation.cancel()
                await asyncio.sleep(0)
            finally:
                release.set()
                with self.assertRaisesRegex(OSError, 'Provisional close failed'):
                    await preparation
        owner.native.airplay_preparation_failed.assert_not_called()
        stream.close.assert_called_once_with()
        stream.close.side_effect = None
        self.assertIsNone(owner.cancel_remux)
        self.assertFalse(owner.switching_player)

    def claim_airplay(self, owner):
        admission = owner.cast_admission
        token = admission.transition(owner, CastOutput.AIRPLAY, CastAction.ACQUIRE)
        if token:
            owner.test_airplay_token = token
            admission.transition(owner, CastOutput.AIRPLAY, CastAction.PREPARE, token)
        return token

    def retire_airplay(self, owner):
        token = owner.test_airplay_token
        return owner.cast_admission.transition(owner, CastOutput.AIRPLAY, CastAction.RETIRE, token)

    async def prepare_airplay(self, owner):
        token = self.claim_airplay(owner)
        await owner.prepare_airplay(token)
        if owner.cast_admission.retiring(owner, CastOutput.AIRPLAY, token):
            await owner.finish_airplay(token)

    async def detach_airplay(self, owner):
        self.retire_airplay(owner)
        await owner.controls.command('airplayDetached', str(owner.test_airplay_token))

    def player(self, *, restricted=True, admission=None):
        from features.video.playback.mobile.player import MobileVideo
        app = SimpleNamespace(audio_output=Mock(), active_host=True, private_root=Path('/unused'), loop=asyncio.get_running_loop())
        app.scene_manager = SimpleNamespace(cast_admission=admission or CastAdmission())
        from mobile.privacy.protection import for_app
        app.protection = for_app(app)
        content = SimpleNamespace(provider=SimpleNamespace(storage_id='test', private=False),
            source=SimpleNamespace(expected=(1,), check_access=Mock()), path='movie.mkv',
            restricted=restricted, check_access=Mock(), require_external=Mock(), close=Mock())
        with patch('features.video.playback.mobile.player.VideoTransport'):
            owner = MobileVideo(app, content)
        owner.protection.register(app, lambda: getattr(getattr(app, 'screen_privacy', None), 'gates', lambda: ())())
        self.addCleanup(owner.protection.dispose)
        self.addAsyncCleanup(owner.close)
        owner.native = Mock()
        owner.native.airplay_preparation_failed.side_effect = lambda message: self.retire_airplay(owner)
        disposal = app.loop.create_future()
        disposal.set_result(None)
        owner.native.dispose.return_value = disposal
        owner.native.position.return_value = (12000, False)
        owner.native.progress_position.return_value = (-1, False)
        owner.native.progress_active.return_value = False
        owner.progress = Mock()
        app.video_player = owner
        return owner

    async def test_newest_speed_selection_wins_slow_preference_write(self):
        import json
        from threading import Event
        from features.video.playback.session import PlaybackSettings
        owner = self.player(restricted=False)
        entered, release = Event(), Event()
        persisted = []
        def flush(rate):
            if rate == 2.:
                entered.set()
                if not release.wait(2):
                    raise TimeoutError('Controlled preference write timed out')
            if rate is not None:
                persisted.append(rate)
        owner.controls.store.observe = Mock(side_effect=lambda values, **kwargs: (PlaybackSettings.from_dict(values), values['rate']))
        owner.progress.flush.side_effect = flush
        first = asyncio.create_task(owner.controls.command('settings', '{"rate": 2.0}'))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            newest = asyncio.create_task(owner.controls.command('settings', '{"rate": 0.5}'))
            await asyncio.sleep(0)
            release.set()
            await asyncio.wait_for(asyncio.gather(first, newest), 2)
        finally:
            release.set()
        self.assertEqual(persisted, [2., .5])
        self.assertEqual(owner.controls.settings.rate, .5)
        owner.native.configure.assert_called_once()
        self.assertEqual(json.loads(owner.native.configure.call_args.args[0])['rate'], .5)

    async def test_subtitle_attachment_rechecks_presentation_after_saving(self):
        from threading import Event
        from features.video.playback.session import PlaybackSettings
        for transition in ('close', 'hide', 'revoke'):
            with self.subTest(transition=transition):
                owner = self.player(restricted=False)
                native = owner.native
                subtitle = Mock(path='movie.en.srt', size=100)
                entered, release = Event(), Event()

                def flush(token):
                    if token is not None:
                        entered.set()
                        if not release.wait(2):
                            raise TimeoutError('Controlled subtitle write timed out')

                owner.controls.store.observe = Mock(side_effect=lambda values, **kwargs: (PlaybackSettings.from_dict(values), object()))
                owner.progress.flush.side_effect = flush
                retirement = None
                with patch('features.video.playback.mobile.controls.SubtitleContent', return_value=subtitle):
                    owner.controls.dispatch('subtitleAttach', subtitle.path)
                    try:
                        self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                        if transition == 'close':
                            retirement = owner.retire()
                            native.dispose.assert_called_once()
                        elif transition == 'hide':
                            owner.hidden = True
                        else:
                            owner.content.check_access.side_effect = PermissionError('Revoked')
                        owner.content.close.assert_not_called()
                    finally:
                        release.set()
                        await asyncio.wait_for(owner.controls.finish(), 2)
                        if retirement is not None:
                            await asyncio.wait_for(asyncio.shield(retirement), 2)
                native.configure.assert_not_called()
                native.add_subtitle.assert_not_called()
                owner.transport.add_subtitle.assert_called_once_with(subtitle)
                subtitle.close.assert_called_once()
                self.assertEqual(owner.subtitles, [])
                await owner.close()

    async def test_subtitle_attachment_persists_selection_and_retains_until_close(self):
        from features.video.playback.session import PlaybackSettings
        owner = self.player(restricted=False)
        native = owner.native
        subtitle = Mock(path='movie.en.srt', size=100)
        owner.controls.store.observe = Mock(side_effect=lambda values, **kwargs: (PlaybackSettings.from_dict(values), None))
        owner.transport.add_subtitle.return_value = 'http://127.0.0.1/subtitle'
        with patch('features.video.playback.mobile.controls.SubtitleContent', return_value=subtitle):
            await owner.controls.command('subtitleAttach', subtitle.path)
        self.assertEqual(owner.controls.settings.subtitle_file, subtitle.path)
        self.assertIsNone(owner.controls.settings.subtitle_track)
        native.configure.assert_called_once()
        native.add_subtitle.assert_called_once_with('http://127.0.0.1/subtitle')
        native.play.assert_not_called()
        subtitle.close.assert_not_called()
        self.assertEqual(owner.subtitles, [subtitle])
        await owner.close()
        subtitle.close.assert_called_once()

    async def test_discovered_sidecar_selection_configures_then_attaches(self):
        from features.video.playback.session import PlaybackSettings
        owner = self.player(restricted=False)
        subtitle = Mock(path='Subtitles/movie.fr.srt')
        owner.subtitles = [subtitle]
        owner.transport.add_subtitle.return_value = 'http://127.0.0.1/subtitle.srt'
        owner.controls.settings = PlaybackSettings(subtitle_track=0)
        owner.controls.store.observe = Mock(
            side_effect=lambda values, **kwargs: (PlaybackSettings.from_dict(values), None))
        calls = []
        owner.native.configure.side_effect = lambda *args: calls.append('configure')
        owner.native.add_subtitle.side_effect = lambda *args: calls.append('attach')
        await owner.controls.command('subtitleSelect', 'movie.fr.srt')
        self.assertEqual(calls, ['configure', 'attach'])
        owner.transport.add_subtitle.assert_called_once_with(subtitle)
        owner.native.add_subtitle.assert_called_once_with('http://127.0.0.1/subtitle.srt')
        self.assertIsNone(owner.controls.settings.subtitle_track)
        self.assertEqual(owner.controls.settings.subtitle_file, subtitle.path)

    async def test_failed_subtitle_preference_write_releases_unpublished_resource(self):
        owner = self.player(restricted=False)
        subtitle = Mock(path='movie.en.srt', size=100)
        owner.controls.store.observe = Mock(side_effect=OSError('Cannot save settings'))
        with patch('features.video.playback.mobile.controls.SubtitleContent', return_value=subtitle):
            await owner.controls.command('subtitleAttach', subtitle.path)
        owner.native.status.assert_called_with('Cannot save settings')
        owner.native.configure.assert_not_called()
        owner.native.add_subtitle.assert_not_called()
        owner.transport.add_subtitle.assert_called_once_with(subtitle)
        subtitle.close.assert_called_once()
        self.assertEqual(owner.subtitles, [])

    async def test_invalid_subtitle_transport_is_rejected_before_saving_selection(self):
        owner = self.player(restricted=False)
        subtitle = Mock(path='movie.en.srt', size=100)
        owner.controls.store.observe = Mock()
        owner.transport.add_subtitle.side_effect = ValueError('Subtitle changed')
        with patch('features.video.playback.mobile.controls.SubtitleContent', return_value=subtitle):
            await owner.controls.command('subtitleAttach', subtitle.path)
        owner.transport.add_subtitle.assert_called_once_with(subtitle)
        owner.controls.store.observe.assert_not_called()
        owner.native.add_subtitle.assert_not_called()
        owner.native.status.assert_called_with('Subtitle changed')
        subtitle.close.assert_called_once()

    async def test_show_in_folder_keeps_source_alive_until_browser_has_adopted_it(self):
        from features.video.playback.mobile.controls import native_options
        owner = self.player(restricted=False)
        owner.content.path = 'Season 1/Episode 1.mkv'
        owner.content.remote = False
        import json
        options = json.loads(native_options('{}', owner.content))
        self.assertEqual(options['video_title'], 'Episode 1.mkv')
        self.assertEqual(options['video_path'], 'Season 1/Episode 1.mkv')
        self.assertEqual(options['source_label'], 'Local file')
        async def reveal(app, location):
            self.assertIs(app, owner.app)
            self.assertEqual(location, dict(provider=owner.content.provider, key=owner.content.path))
            owner.native.pause.assert_called_once()
            owner.native.hide.assert_called_once()
            owner.content.close.assert_not_called()
            return True
        with patch('mobile.documents.sources.show_folder_location', side_effect=reveal), patch(
                'services.documents.mobile_storage.document_source', return_value=(SimpleNamespace(remote=False), owner.content.path)), patch(
                'services.documents.mobile_reading.reading_capabilities', return_value=SimpleNamespace(remote=False)):
            # Exercise dispatch too: retirement must not wait on its own command.
            owner.controls.dispatch('showInFolder')
            await asyncio.sleep(0)
            jobs = list(owner.controls.jobs)
            await asyncio.wait_for(asyncio.gather(*jobs), 1)
        self.assertTrue(owner.closed)
        owner.content.close.assert_called_once()

    async def test_cloud_folder_failure_still_retires_video(self):
        owner = self.player()
        with patch('mobile.documents.sources.show_folder_location', AsyncMock(side_effect=OSError('Unavailable'))) as reveal, patch(
                'services.documents.mobile_storage.document_source', return_value=(SimpleNamespace(remote='drive:'), 'Season/movie.mkv')), patch(
                'services.documents.mobile_reading.reading_capabilities', return_value=SimpleNamespace(remote=True)):
            await owner.controls.command('showInFolder', '')
        reveal.assert_awaited_once_with(owner.app, dict(remote='drive:', key='Season/movie.mkv'))
        self.assertTrue(owner.closed)
        owner.content.close.assert_called_once()

    async def test_title_badge_follows_source_storage_not_process_privacy(self):
        from features.video.playback.mobile.controls import native_options
        import json
        owner = self.player(restricted=True)
        for remote, private, label in ((False, False, 'Local file'), (False, True, 'Local encrypted file'),
                                       (True, False, 'Cloud file'), (True, True, 'Cloud file')):
            owner.content.remote = remote
            owner.content.provider.private = private
            options = json.loads(native_options('{}', owner.content))
            self.assertEqual(options['source_label'], label)
            self.assertEqual(options['source_remote'], remote)

    async def test_session_lock_hides_surface_and_unlock_restores_without_autoplay(self):
        owner = self.player()
        owner.conceal()
        self.assertTrue(owner.hidden)
        owner.native.pause_for_background.assert_called_once()
        owner.native.hide.assert_called_once()
        owner.transport.suspend.assert_called_once()
        owner.content.check_access.side_effect = PermissionError('locked')
        owner.reveal()
        owner.native.show.assert_not_called()
        owner.content.check_access.side_effect = None
        owner.reveal()
        owner.native.show.assert_called_once()
        owner.native.play.assert_not_called()
        await asyncio.sleep(.02)
        await owner.close()
        owner.content.close.assert_called_once()

    async def test_stream_failure_uses_safe_category_and_does_not_pause_playable_data(self):
        owner = self.player()
        owner.stream_failed('read')
        owner.native.transport_failed.assert_called_once_with(
            'Video data could not be read. Check the connection, then press Play to retry.')
        owner.native.pause.assert_not_called()
        owner.hidden = True
        owner.stream_failed('access')
        self.assertEqual(owner.native.transport_failed.call_count, 1)

    async def test_data_ready_while_hidden_clears_native_wait_before_reveal(self):
        owner = self.player()
        token = object()
        owner.network_waiting(token, True)
        owner.conceal()
        owner.network_waiting(token, False)
        self.assertEqual(owner.native.network_waiting.call_count, 1)
        owner.reveal()
        owner.native.network_waiting.assert_called_with(False)
        owner.native.play.assert_not_called()
        await asyncio.sleep(.02)

    async def test_overlapping_network_reads_hold_until_all_are_ready(self):
        owner = self.player()
        first, second = object(), object()
        owner.network_waiting(first, True)
        owner.network_waiting(second, True)
        owner.network_waiting(first, False)
        owner.network_waiting(second, False)
        self.assertEqual([call.args[0] for call in owner.native.network_waiting.call_args_list],
                         [True, True, True, False])
        owner.closed = True
        owner.network_waiting(first, True)
        self.assertEqual(owner.native.network_waiting.call_count, 4)
        owner.closed = False

    async def test_native_controls_deny_pending_resume_even_if_own_gate_is_unlocked(self):
        owner = self.player()
        privacy = SimpleNamespace(inactive=True, saved_content=None, gates=lambda: ())
        owner.app.screen_privacy = privacy
        self.assertFalse(owner.allowed())
        owner.transport.resume.assert_not_called()
        privacy.inactive = False
        privacy.saved_content = object()  # A presentation widget is not authorization state.
        self.assertTrue(owner.allowed())
        owner.transport.resume.assert_not_called()
        privacy.saved_content = None
        privacy.gates = lambda: (SimpleNamespace(locked=True),)
        self.assertFalse(owner.allowed())
        privacy.gates = lambda: ()
        self.assertTrue(owner.allowed())
        self.assertEqual(owner.content.check_access.call_count, 2)
        owner.retire()

    async def test_new_session_retires_an_existing_unrestricted_native_surface(self):
        owner = self.player(restricted=False)
        owner.native_restricted = False
        owner.app.screen_privacy = SimpleNamespace(inactive=False, gates=lambda: (SimpleNamespace(locked=False),))
        self.assertFalse(owner.allowed(external=True))
        native = owner.native
        owner.retire_stale()
        native.dispose.assert_called_once()
        self.assertTrue(owner.closed)

    async def test_audio_policy_revocation_disposes_named_presentation_before_screen_refresh(self):
        owner = self.player(restricted=False)
        owner.native_restricted = False
        native = owner.native
        _, pause = owner.audio_output.register.call_args.args
        pause()
        native.pause.assert_called_once()
        native.dispose.assert_not_called()

        owner.app.screen_privacy = SimpleNamespace(inactive=False, gates=lambda: (SimpleNamespace(locked=False),))
        pause()
        self.assertTrue(owner.closed)
        native.dispose.assert_called_once()
        native.pause.assert_called_once()

    async def test_plain_video_conceals_when_another_session_protects_the_app(self):
        owner = self.player(restricted=False)
        owner.app.screen_privacy = SimpleNamespace(inactive=True, gates=lambda: (SimpleNamespace(locked=False),))
        owner.conceal()
        self.assertTrue(owner.hidden)
        owner.native.hide.assert_called_once()
        owner.retire()
        await asyncio.sleep(.01)

    async def test_leaving_protection_retires_an_ordinary_players_fixed_native_policy(self):
        owner = self.player(restricted=False)
        owner.native_restricted = True
        native = owner.native
        owner.retire_changed_policy()
        native.dispose.assert_called_once()
        self.assertTrue(owner.closed)
        await owner.close()
        self.assertIsNone(owner.app.video_player)

    async def test_retained_session_content_keeps_its_native_policy_without_credentials(self):
        owner = self.player(restricted=True)
        owner.native_restricted = True
        self.assertTrue(owner.protection.process.protected())
        owner.retire_changed_policy()
        owner.native.dispose.assert_not_called()
        self.assertFalse(owner.closed)

    async def test_ordinary_background_policy_delegates_pip_but_does_not_hide(self):
        owner = self.player(restricted=False)
        owner.conceal()
        owner.native.pause_for_background.assert_called_once()
        owner.native.hide.assert_not_called()
        self.assertFalse(owner.hidden)
        await asyncio.sleep(.02)
        await owner.close()

    async def test_revocation_retires_native_decoder_and_transport(self):
        owner = self.player()
        native = owner.native
        owner.content.source.check_access.side_effect = ValueError('revoked')
        owner.retire_stale()
        native.dispose.assert_called_once()
        await owner.close()
        owner.transport.close.assert_called_once()
        self.assertIsNone(owner.app.video_player)
        self.assertFalse(owner.allowed())

    async def test_failed_checkpoint_does_not_open_or_read_video(self):
        from features.video.playback.mobile.player import open_video
        app = SimpleNamespace(require_feature=lambda name: True, checkpoint=lambda: False)
        with patch('features.video.playback.mobile.player.VideoContent') as content:
            self.assertFalse(await open_video(app, Mock(), 'movie.mp4'))
            content.assert_not_called()

    async def test_failed_player_construction_releases_acquired_resources(self):
        from features.video.playback.mobile.player import open_video
        for failure in ('progress', 'controls', 'protection'):
            with self.subTest(failure=failure):
                app = SimpleNamespace(require_feature=lambda name: True, checkpoint=lambda: True,
                    loop=asyncio.get_running_loop(), private_root=Path('/unused'),
                    audio_output=Mock(monitor_opening=lambda: nullcontext((None, None))), protection=Mock())
                content = Mock()
                with patch('features.video.playback.mobile.player.VideoContent', return_value=content), patch(
                        'features.video.playback.mobile.player.VideoTransport') as transport, patch(
                        'features.video.playback.mobile.player.VideoProgress') as progress, patch(
                        'features.video.playback.mobile.controls.PlaybackControls') as controls:
                    failing = dict(progress=progress, controls=controls,
                                   protection=app.protection.register)[failure]
                    failing.side_effect = RuntimeError('Controlled construction failure')
                    with self.assertRaisesRegex(RuntimeError, 'Controlled construction failure'):
                        await open_video(app, Mock(), 'movie.mp4')
                    transport.return_value.close.assert_called_once()
                    content.close.assert_called_once()
                    self.assertFalse(hasattr(app, 'video_player'))
                    if failure == 'protection':
                        app.audio_output.unregister.assert_called_once_with(
                            app.audio_output.register.call_args.args[0])
                    else:
                        app.audio_output.register.assert_not_called()

    async def test_failed_native_retirement_keeps_protection_until_disposal_succeeds(self):
        owner = self.player()
        owner.native.dispose.side_effect = RuntimeError('native disposal failed')
        with self.assertRaisesRegex(RuntimeError, 'native disposal failed'):
            owner.retire()
        self.assertTrue(owner.closed)
        self.assertTrue(owner.protection.process.protected())
        owner.content.close.assert_not_called()
        owner.native.dispose.side_effect = None
        owner.retire()
        await owner.close()
        self.assertFalse(owner.protection.process.protected())

    async def test_pending_native_teardown_keeps_source_protected_after_window_disposal(self):
        owner = self.player()
        barrier = owner.app.loop.create_future()
        owner.native.dispose.return_value = barrier
        owner.retire()
        owner.protection.dispose()
        self.assertTrue(owner.closed)
        self.assertFalse(owner.allowed())
        self.assertTrue(owner.protection.process.protected())
        owner.content.close.assert_not_called()
        owner.transport.close.assert_not_called()
        close = asyncio.create_task(owner.close())
        await asyncio.sleep(0)
        self.assertFalse(close.done())
        close.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await close
        self.assertFalse(barrier.cancelled())
        barrier.set_result(None)
        await owner.close()
        owner.content.close.assert_called_once()
        self.assertFalse(owner.protection.process.protected())

    async def test_close_retains_source_until_remote_discovery_finishes(self):
        owner = self.player()
        barrier = asyncio.Event()
        owner.discovery = asyncio.create_task(barrier.wait())
        close = asyncio.create_task(owner.close())
        try:
            await asyncio.sleep(.02)
            owner.native.dispose.assert_called_once()
            owner.content.close.assert_not_called()
            self.assertFalse(close.done())
        finally:
            barrier.set()
            await close
        owner.content.close.assert_called_once()

    async def test_checkpoint_finishes_before_protected_source_disposal(self):
        owner = self.player()
        observation = object()
        owner.progress.observe.return_value = observation
        owner.accept_sample(12000)
        def assert_flushed():
            owner.progress.flush.assert_called_once_with(observation)
            owner.progress.retire.assert_called_once()
        native = owner.native
        owner.content.close.side_effect = assert_flushed
        await owner.close()
        native.position.assert_not_called()
        native.progress_position.assert_called_once_with()


    async def test_confirmed_native_seek_is_published_without_an_empty_close_dispatch(self):
        owner = self.player()
        native = owner.native
        observation = object()
        owner.progress.observe.return_value = observation
        await owner.controls.command('progress', '15000')
        owner.progress.observe.assert_called_once_with(15000, completed=False)
        owner.progress.flush.assert_called_once_with(observation)
        await owner.close()
        native.position.assert_not_called()
        self.assertEqual(native.progress_position.call_count, 2)
        owner.progress.flush.assert_called_once_with(observation)

    async def test_idle_watch_keeps_access_checks_without_cache_or_save_work(self):
        owner = self.player(restricted=False)
        owner.content.remote = True
        owner.content.buffered_ranges = Mock()
        ticks = 0
        async def sleep(_):
            nonlocal ticks
            ticks += 1
            if ticks > 6:
                raise asyncio.CancelledError
        with patch('features.video.playback.mobile.player.asyncio.sleep', sleep):
            await owner.watch()
        self.assertEqual(owner.content.check_access.call_count, 6)
        owner.content.buffered_ranges.assert_not_called()
        owner.native.progress_position.assert_not_called()
        owner.progress.flush.assert_not_called()
        self.assertEqual(owner.checkpoint_dispatches, 0)

    async def test_active_watch_dispatches_the_latest_confirmed_sample_at_five_seconds(self):
        owner = self.player(restricted=False)
        owner.content.remote = False
        owner.native.progress_active.return_value = True
        owner.native.progress_position.side_effect = [(time * 1000, False) for time in range(1, 7)]
        observations = [object() for _ in range(6)]
        owner.progress.observe.side_effect = observations
        ticks = 0

        async def sleep(_):
            nonlocal ticks
            ticks += 1
            if ticks > 6:
                raise asyncio.CancelledError

        with patch('features.video.playback.mobile.player.asyncio.sleep', sleep):
            await owner.watch()
        owner.progress.flush.assert_called_once_with(observations[4])
        self.assertIs(owner.pending_progress, observations[5])
        owner.native.progress_position.side_effect = None
        await owner.close()
        self.assertEqual(owner.progress.flush.call_args.args, (observations[5],))

    async def test_cache_updates_are_remote_visible_and_changed(self):
        owner = self.player(restricted=False)
        owner.content.remote = False
        owner.content.buffered_ranges = Mock(return_value=dict(local=False, approximate=True, ranges=[[0, .25]]))
        owner.native.cache_ranges_visible.return_value = True
        await owner.controls.command('cacheVisible', '')
        owner.content.buffered_ranges.assert_not_called()
        owner.content.remote = True
        owner.native.cache_ranges_visible.return_value = False
        await owner.controls.command('cacheVisible', '')
        owner.content.buffered_ranges.assert_not_called()
        owner.native.cache_ranges_visible.return_value = True
        await owner.controls.command('cacheVisible', '')
        await owner.controls.command('cacheVisible', '')
        self.assertEqual(owner.cache_payloads, 1)
        owner.content.buffered_ranges.return_value = dict(local=False, approximate=True, ranges=[[0, .5]])
        owner.native.cache_ranges_visible.return_value = False
        await owner.controls.command('cacheVisible', '')
        owner.native.cache_ranges_visible.return_value = True
        await owner.controls.command('cacheVisible', '')
        self.assertEqual(owner.cache_payloads, 2)
        self.assertEqual(owner.native.cached_ranges.call_count, 2)

    async def test_pause_and_end_dispatch_each_dirty_checkpoint_once(self):
        owner = self.player(restricted=False)
        owner.progress.observe.side_effect = [object(), object()]
        await owner.controls.command('paused', '12000')
        await owner.controls.command('paused', '12000')
        await owner.controls.command('ended', '')
        await owner.controls.command('ended', '')
        self.assertEqual(owner.checkpoint_dispatches, 2)
        self.assertEqual(owner.progress.flush.call_count, 2)


    async def test_locked_video_history_status_reaches_native_surface(self):
        owner = self.player()
        owner.progress.flush.return_value = 'locked'
        owner.progress.resume_notice = 'Previous ZIP password needed.'
        await owner.flush_progress(object())
        owner.native.status.assert_called_once_with(owner.progress.resume_notice)

    async def test_close_captures_a_replay_before_the_first_watch_tick(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from features.video.playback.content import VideoContent
        from services.documents.completion import video_percent
        from features.video.playback.progress import VideoProgress

        root = Path(self.enterContext(TemporaryDirectory()))
        path = root / 'Episode.mkv'
        path.write_bytes(b'Video fixture' * 512)
        for position, expected in ((3500, 100), (4300, 43)):
            with self.subTest(position=position):
                owner = self.player(restricted=False)
                owner.content = VideoContent(LocalFiles(root), path.name)
                owner.progress = VideoProgress(owner.content, root / 'Video', app=owner.app)
                owner.progress.duration = 10000
                owner.progress.save(3500)
                self.assertEqual(owner.progress.mark(True), 'saved')
                owner.last_sample = (3500, False, 10000)
                owner.native.progress_position.return_value = (position, False)
                await owner.close()
                content = VideoContent(LocalFiles(root), path.name)
                reopened = VideoProgress(content, root / 'Video', app=owner.app)
                try:
                    self.assertEqual(reopened.load(), position)
                    self.assertEqual(video_percent(reopened.record()), expected)
                finally:
                    reopened.retire()
                    content.close()

    async def test_close_saves_explicit_end_before_decoder_confirms_seek(self):
        owner = self.player(restricted=False)
        owner.last_sample = (3500, False, 10000)
        owner.progress.duration = 10000
        owner.native.progress_position.return_value = (-1, True)
        observation = object()
        owner.progress.observe.return_value = observation

        await owner.close()

        owner.progress.observe.assert_called_once_with(0, completed=True)
        owner.progress.flush.assert_called_once_with(observation)

    async def test_seek_selection_saves_while_paused_and_supersedes_older_clock(self):
        owner = self.player(restricted=False)
        owner.native.progress_position.return_value = (7200, False)
        observation = object()
        owner.progress.observe.return_value = observation

        await owner.controls.command('seekSelected', '')
        await owner.controls.command('paused', '3500')
        await owner.close()

        owner.progress.observe.assert_called_once_with(7200, completed=False)
        owner.progress.flush.assert_called_once_with(observation)

    async def test_airplay_tracks_survive_later_progress_writes_and_reopen(self):
        import json
        from commonUtils.runtime.resources.local import LocalFiles
        from features.video.playback.mobile.controls import PlaybackControls
        from features.video.playback.content import VideoContent
        from features.video.playback.progress import VideoProgress

        owner = self.player(restricted=False)
        root = Path(self.enterContext(TemporaryDirectory()))
        owner.app.private_root = root
        path = root / 'Episode.mkv'
        path.write_bytes(b'Video fixture' * 512)
        owner.content = VideoContent(LocalFiles(root), path.name)
        owner.progress = VideoProgress(owner.content, root / 'Video', app=owner.app)
        owner.controls = PlaybackControls(owner)
        audio = '[["French","fr",[1633772320]],0]'
        for updates in (dict(audio_track=0, audio_track_key='local-audio'),
                        dict(airplay_audio_track_key=audio), dict(airplay_subtitle_track_key='off')):
            await owner.controls.command('settings', json.dumps(updates))
        owner.progress.duration = 10000
        await owner.flush_progress(owner.accept_sample(7800))
        await owner.close()

        content = VideoContent(LocalFiles(root), path.name)
        try:
            reopened = VideoProgress(content, root / 'Video', app=owner.app)
            self.addCleanup(reopened.retire)
            self.assertEqual(reopened.load(), 7800)
            self.assertEqual(reopened.settings.airplay_audio_track_key, audio)
            self.assertEqual(reopened.settings.airplay_subtitle_track_key, 'off')
            self.assertEqual(reopened.settings.audio_track, 0)
            self.assertEqual(reopened.settings.audio_track_key, 'local-audio')
        finally:
            content.close()

    async def test_protected_controls_save_through_mobile_credential_cipher(self):
        import base64
        import json
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from os import urandom
        from features.video.playback.mobile.controls import PlaybackControls
        from features.video.playback.progress import VideoProgress

        class Client:
            generation = 1
            identity = 'a' * 64
            package_records = (dict(saved=False, document_cache_id='fixture',
                                    crypt_identities={'Secret': identity}),)

            def connection_identity(self, remote):
                return 'b' * 64

            def request(self, action, **values):
                assert values['id'] == 'fixture'
                cipher = AESGCM(b'p' * 32)
                data = base64.b64decode(values['data'])
                if action == 'document_lists_seal':
                    nonce = urandom(12)
                    result = nonce + cipher.encrypt(nonce, data, None)
                elif action == 'document_lists_open':
                    result = cipher.decrypt(data[:12], data[12:], None)
                else:
                    raise AssertionError(action)
                return base64.b64encode(result).decode()

        owner = self.player()
        root = Path(self.enterContext(TemporaryDirectory()))
        owner.app.private_root = root
        owner.app.cloud_client = client = Client()
        owner.content.provider = SimpleNamespace(private=True, client=client, remote='Secret',
                                                  identity=client.identity, storage_id='fixture',
                                                  storage_namespace='localcrypt', relative=lambda path: path,
                                                  entry=Mock(side_effect=FileNotFoundError))
        owner.content.path = 'Hidden-film.mkv'
        owner.content.check = Mock()
        owner.progress = VideoProgress(owner.content, root / 'Video', app=owner.app)
        self.assertEqual(owner.progress.load(), 0)
        self.assertEqual(owner.progress.state.mode, 'encrypted')
        owner.controls = PlaybackControls(owner)
        values = dict(audio_track=1, audio_track_key='voice-choice', subtitle_track=-1,
                      subtitle_delay_ms=350, subtitle_scale=1.25)
        await owner.controls.command('settings', json.dumps(values))
        self.assertEqual(owner.progress.state.write_status, 'saved')
        self.assertFalse((root / 'ReaderPositions/Local').exists())
        encrypted, = (root / 'ReaderPositions').glob('*.zip')
        for private_value in (b'Hidden-film', b'voice-choice', b'subtitle_delay_ms'):
            self.assertNotIn(private_value, encrypted.read_bytes())
        reopened = VideoProgress(owner.content, root / 'Video', app=owner.app)
        reopened.load()
        for key, value in values.items():
            self.assertEqual(getattr(reopened.settings, key), value)


class VideoBuildTests(unittest.TestCase):
    def test_android_pip_refresh_is_idempotent_and_preserves_other_network_policy(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            manifest = project / 'app/src/main/AndroidManifest.xml'
            manifest.parent.mkdir(parents=True)
            manifest.write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android">
<application android:networkSecurityConfig="@xml/existing"><activity android:name="Main" android:configChanges="uiMode">
<intent-filter><category android:name="android.intent.category.LAUNCHER" /></intent-filter>
</activity></application></manifest>''')
            configure_android(project)
            configure_android(project)
            application = ET.parse(manifest).getroot().find('application')
            def attr(name):
                return '{http://schemas.android.com/apk/res/android}' + name
            self.assertEqual(application.get(attr('networkSecurityConfig')), '@xml/existing')
            activity = application.find('activity')
            self.assertEqual(activity.get(attr('supportsPictureInPicture')), 'true')
            self.assertEqual(activity.get(attr('configChanges')).count('screenSize'), 1)

    def test_ios_pinned_framework_and_native_source_survive_repeat_refresh(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            app = project / 'LogisticsMobile'
            app.mkdir()
            (app / 'main.m').write_text('#import <UIKit/UIKit.h>\nint main() {}')
            (app / 'LogisticsMobile-Info.plist').write_bytes(plistlib.dumps({'Keep': True}))
            pbx = project / 'Logistics Mobile.xcodeproj/project.pbxproj'
            pbx.parent.mkdir()
            pbx.write_bytes(plistlib.dumps(dict(rootObject='project', objects={
                'project': {}, 'app': dict(productType='com.apple.product-type.application', buildPhases=['frameworks'], buildConfigurationList='configs'),
                'configs': dict(buildConfigurations=['debug']), 'debug': dict(buildSettings={}),
                'frameworks': dict(isa='PBXFrameworksBuildPhase', files=[])})))
            configure_ios(project)
            configure_ios(project)
            result = plistlib.loads(pbx.read_bytes())
            self.assertEqual(len(result['objects']['project']['packageReferences']), 1)
            self.assertEqual(len(result['objects']['frameworks']['files']), 4)
            self.assertEqual(result['objects']['debug']['buildSettings']['HEADER_SEARCH_PATHS'].count(
                '$(BUILT_PRODUCTS_DIR)/VLCKit.framework/Headers'), 1)
            packages = [value for value in result['objects'].values() if value.get('isa') == 'XCRemoteSwiftPackageReference']
            self.assertEqual(packages[0]['requirement']['kind'], 'revision')
            self.assertEqual((app / 'main.m').read_text().count('Support/VideoPlayer.m'), 1)
            self.assertTrue(plistlib.loads((app / 'LogisticsMobile-Info.plist').read_bytes())['Keep'])

    def test_mobile_allowlist_contains_video_engine_and_platform_sources(self):
        from mobile_build.tools import load_source_modules
        from services.mobile_features import document_feature
        _, sources = load_source_modules(Path(__file__).resolve().parents[5])
        self.assertIn('features/video/playback/content.py', sources)
        self.assertIn('features/video/mobile/ios/VideoPlayer.m', sources)
        self.assertIn('features/video/mobile/android/io/github/ispaure/logistics/video/CastDiscovery.java', sources)
        # Local native compilation can mask a helper omitted from staged sources.
        import re
        owner = Path(__file__).resolve().parents[5] / 'Python/features/video/mobile/ios'
        for native in owner.glob('*.m'):
            for helper in re.findall(r'#import "([^"\n]+\.m)"', native.read_text()):
                if (owner / helper).is_file():
                    self.assertIn('features/video/mobile/ios/' + helper, sources)
                else:
                    import json
                    host = Path(__file__).resolve().parents[5] / 'Python/mobile'
                    modules = json.loads((host / 'mobile_sources.json').read_text())['modules']
                    self.assertIn('platform/ios/native/' + helper, modules)
                    self.assertTrue((host / 'platform/ios/native' / helper).is_file())
        self.assertEqual(document_feature('movie.MKV'), 'video')


class CloudVideoDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_cloud_browser_dispatches_video_without_document_materialization(self):
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock
        from features.rclone.remote.mobile.browser_view import CloudUI
        app = SimpleNamespace(require_feature=lambda name: True)
        resource = Mock()
        resource.readers.side_effect = AssertionError('Video must not use a document snapshot')

        @asynccontextmanager
        async def activity(message):
            yield lambda message: None

        controller = SimpleNamespace(app=app, cloud_busy=False, cloud_open_remote='Secret',
            selected_cloud_remote=lambda: 'Secret', cloud_client=SimpleNamespace(supports_streaming=True),
            browser_state=SimpleNamespace(resource=resource), show_cloud=Mock(),
            cloud_status=SimpleNamespace(value=''), remote_activity=activity, open_crypt=AsyncMock())
        row = dict(path='movie.MKV', size=10**10, directory=False)
        with patch('services.documents.mobile_storage.open_provider_document', new_callable=AsyncMock) as open_video:
            open_video.return_value = True
            self.assertTrue(await CloudUI.open_remote_document(controller, row))
            open_video.assert_awaited_once_with(app, resource, 'movie.MKV')
        controller.open_crypt.assert_not_called()
        resource.readers.assert_not_called()

    async def test_xvid_avi_uses_bounded_local_ios_header(self):
        from io import BytesIO
        from features.video.playback.formats import AVI_HEADER_BYTES, avi_uses_xvid
        from features.video.playback.mobile.player import MobileVideo

        def chunk(tag, body):
            return tag + len(body).to_bytes(4, 'little') + body + b'\0' * (len(body) % 2)

        def avi(handler=b'xvid', codec=b'XVID'):
            video = chunk(b'strh', b'vids' + handler + bytes(48))
            video += chunk(b'strf', (40).to_bytes(4, 'little') + bytes(12) + codec + bytes(20))
            audio = chunk(b'LIST', b'strl' + chunk(b'strh', b'audsXVID' + bytes(48)))
            header = chunk(b'LIST', b'hdrl' + chunk(b'JUNK', b'pad') + audio + chunk(b'LIST', b'strl' + video))
            return chunk(b'RIFF', b'AVI ' + header + chunk(b'LIST', b'movi' + bytes(AVI_HEADER_BYTES)))

        fixture = avi()
        self.assertTrue(avi_uses_xvid(fixture[:AVI_HEADER_BYTES]))
        for prefix in (fixture[:100], avi(codec=b'MJPG'), avi(handler=b'FMP4'),
                       chunk(b'RIFF', b'WAVE' + fixture[12:]),
                       chunk(b'RIFF', b'AVI ' + chunk(b'JUNK', fixture))):
            self.assertFalse(avi_uses_xvid(prefix))

        for platform, remote, path, selected in (
                ('toga_iOS.app', False, 'sample.AVI', True),
                ('toga_iOS.app', True, 'sample.avi', False),
                ('toga_android.app', False, 'sample.avi', False),
                ('toga_iOS.app', False, 'sample.mp4', False)):
            with self.subTest(platform=platform, remote=remote, path=path):
                backend = type('App', (), {'__module__': platform})()
                owner = object.__new__(MobileVideo)
                owner.app = SimpleNamespace(_impl=backend)
                owner.uses_xvid_avi = False
                owner.prepare_media_bounds = Mock()
                owner.prepare_sidecars = Mock(return_value=[])
                owner.progress = Mock(load=lambda: 0)
                owner.controls = SimpleNamespace(store=Mock())
                stream = BytesIO(fixture)
                with patch.object(stream, 'read', wraps=stream.read) as read:
                    owner.content = SimpleNamespace(path=path, remote=remote,
                        media_bounds=None, open=Mock(return_value=stream))
                    self.assertEqual(owner.prepare(), (0, []))
                    self.assertEqual(owner.uses_xvid_avi, selected)
                    if selected:
                        read.assert_called_once_with(AVI_HEADER_BYTES)
                    else:
                        owner.content.open.assert_not_called()

    async def test_optional_cloud_sidecar_failure_does_not_block_video(self):
        from features.video.playback.mobile.player import MobileVideo
        owner = object.__new__(MobileVideo)
        owner.app = SimpleNamespace(_impl=None)
        owner.progress = Mock(load=lambda: 1234)
        owner.controls = SimpleNamespace(store=Mock())
        owner.content = SimpleNamespace(path='movie.mp4', remote=True, media_bounds=None,
            provider=Mock(list=Mock(side_effect=OSError('listing unavailable'))))
        owner.prepare_media_bounds = Mock()  # Independent optional timing lookup owns its own coverage.
        self.assertEqual(owner.prepare(), (1234, []))
        owner.content.provider.list.assert_not_called()
        self.assertEqual(owner.prepare_sidecars(), [])
        owner.content.remote = False
        with self.assertRaises(OSError):
            owner.prepare()

    async def test_session_remote_resume_does_not_perform_network_metadata_on_controls(self):
        from features.video.playback.progress import VideoProgress
        content = SimpleNamespace(provider=SimpleNamespace(remote_storage=True, identity='test'),
            path='movie.mkv', source=SimpleNamespace(expected=(1,)),
            check_access=Mock(), check=Mock(side_effect=AssertionError('Network stat on control thread')))
        cipher = SimpleNamespace(transform=lambda data, identity, decode=False: data[6:] if decode else b'opaque' + data)
        with TemporaryDirectory() as root:
            progress = VideoProgress(content, root, remote_cipher=cipher)
            progress.save(3456)
            restored = VideoProgress(content, root, remote_cipher=cipher)
            self.assertEqual(restored.load(), 3456)
            self.assertEqual(restored.state.mode, 'session-memory')
            self.assertFalse(list(Path(root).rglob('*.bin')))
            content.check.assert_not_called()

    async def test_video_feature_cannot_be_disabled_while_player_is_open(self):
        from mobile.app.feature_settings import set_enabled
        app = SimpleNamespace(video_player=SimpleNamespace(closed=False, content=Mock()))
        with self.assertRaisesRegex(ValueError, 'Close the video'):
            set_enabled(app, 'video', False)


class VideoPresentationReadinessTests(unittest.IsolatedAsyncioTestCase):
    async def test_sibling_video_opens_paused_and_cast_source_cannot_be_replaced(self):
        from features.video.playback.mobile.player import open_video
        admission = CastAdmission()
        app = SimpleNamespace(audio_output=Mock(monitor_opening=lambda: nullcontext((None, None))),
            require_feature=lambda name: True, checkpoint=lambda: True,
            active_host=True, navigation_generation=1, video_player=None)
        sibling = SimpleNamespace(active_host=True)
        owner = sibling.video_player = SimpleNamespace(app=sibling, closed=False, cast_admission=admission,
            native=Mock(), close=AsyncMock())
        token = admission.transition(owner, CastOutput.VLC, CastAction.ACQUIRE)
        self.assertTrue(admission.transition(owner, CastOutput.VLC, CastAction.PREPARE, token))
        player = SimpleNamespace(prepare=lambda: (0, []), allowed=lambda: True, closed=False,
            present=Mock(), native=SimpleNamespace(wait_ready=AsyncMock(return_value=True), play=Mock()),
            close=AsyncMock(), discover_sidecars=AsyncMock(), cast_admission=admission)
        content = Mock()
        with patch('features.video.playback.mobile.player.VideoContent', return_value=content), patch(
                'features.video.playback.mobile.player.MobileVideo', return_value=player), patch(
                'services.documents.mobile_storage.remember_video'):
            self.assertTrue(await open_video(app, Mock(), 'second.mp4'))
            await player.discovery
            player.native.play.assert_not_called()
            owner.close.assert_not_awaited()
            self.assertIs(admission.owner, owner)
            sibling.audio_output, sibling.require_feature, sibling.checkpoint = (
                app.audio_output, app.require_feature, app.checkpoint)
            self.assertFalse(await open_video(sibling, Mock(), 'different.mp4'))
            self.assertIs(sibling.video_player, owner)
            owner.native.status.assert_called_once_with('Stop VLC Cast before opening another video.')

    async def _open_after(self, phase=0, *, tv_connected=False):
        """Open a second video in the window whose first video holds AirPlay ``phase``."""
        from features.video.playback.mobile.player import open_video
        admission = CastAdmission()
        app = SimpleNamespace(audio_output=Mock(monitor_opening=lambda: nullcontext((None, None)),
            permitted=lambda: True), require_feature=lambda name: True, checkpoint=lambda: True,
            active_host=True, navigation_generation=1)

        async def close():
            admission.retire_player(owner)
            admission.release_player(owner)
            app.video_player = None
        owner = app.video_player = SimpleNamespace(app=app, closed=False, cast_admission=admission,
            native=Mock(), close=AsyncMock(side_effect=close))
        token = admission.transition(owner, CastOutput.AIRPLAY, CastAction.ACQUIRE)
        for step in (CastAction.PREPARE, CastAction.ACTIVE)[:phase]:
            self.assertTrue(admission.transition(owner, CastOutput.AIRPLAY, step, token))
        native = SimpleNamespace(wait_ready=AsyncMock(return_value=True), play=Mock(), play_on_tv=Mock(),
            tv_connected=lambda: tv_connected)
        player = SimpleNamespace(prepare=lambda: (0, []), allowed=lambda: True, closed=False,
            present=Mock(), native=native, close=AsyncMock(), discover_sidecars=AsyncMock(),
            cast_admission=admission)
        with patch('features.video.playback.mobile.player.VideoContent', return_value=Mock()), patch(
                'features.video.playback.mobile.player.MobileVideo', return_value=player), patch(
                'services.documents.mobile_storage.remember_video'):
            self.assertTrue(await open_video(app, Mock(), 'next.mp4'))
            await player.discovery
        owner.close.assert_awaited_once()
        self.assertIsNone(admission.owner)
        self.assertIs(app.video_player, player)
        return native

    async def test_next_video_continues_an_active_airplay_session(self):
        for phase in (1, 2):  # Connecting, then playing on the TV.
            with self.subTest(phase=phase):
                native = await self._open_after(phase)
                native.play_on_tv.assert_called_once_with(wait=True)
                native.play.assert_not_called()

    async def test_unused_airplay_picker_does_not_redirect_the_next_video(self):
        native = await self._open_after()
        native.play.assert_called_once_with()
        native.play_on_tv.assert_not_called()

    async def test_video_opened_while_mirroring_prefers_the_selected_tv(self):
        native = await self._open_after(tv_connected=True)
        native.play_on_tv.assert_called_once_with(wait=False)
        native.play.assert_not_called()

    async def test_cancelled_native_readiness_waits_for_teardown(self):
        from features.video.playback.mobile.player import open_video

        ready, closing, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        content = Mock(remote=False)
        app = SimpleNamespace(audio_output=Mock(monitor_opening=lambda: nullcontext((None, None))),
            require_feature=lambda name: True, checkpoint=lambda: True,
            active_host=True, video_player=None)

        async def wait_ready():
            ready.set()
            await asyncio.Future()

        async def close():
            closing.set()
            await release.wait()
            content.close()
            app.video_player = None

        player = SimpleNamespace(prepare=lambda: (0, []), close=close, present=Mock(),
            allowed=lambda: True, closed=False, native=SimpleNamespace(wait_ready=wait_ready, play=Mock()))
        with patch('features.video.playback.mobile.player.VideoContent', return_value=content), patch(
                'features.video.playback.mobile.player.MobileVideo', return_value=player), patch(
                'services.documents.mobile_storage.remember_video') as remember:
            opening = asyncio.create_task(open_video(app, Mock(), 'movie.mp4'))
            try:
                await asyncio.wait_for(ready.wait(), 2)
                self.assertIs(app.video_player, player)
                opening.cancel('cancel during readiness')
                await asyncio.wait_for(closing.wait(), 2)
                for _ in range(2):
                    opening.cancel('cancel during teardown')
                    await asyncio.sleep(0)
                    self.assertFalse(opening.done())
                    content.close.assert_not_called()
                release.set()
                with self.assertRaisesRegex(asyncio.CancelledError, 'cancel during readiness'):
                    await opening
            finally:
                release.set()
                if not ready.is_set():
                    opening.cancel()
                await asyncio.gather(opening, return_exceptions=True)
            player.present.assert_called_once_with(0, [], fullscreen=False)
            player.native.play.assert_not_called()
            remember.assert_not_called()
            self.assertIsNone(app.video_player)
            content.close.assert_called_once()

    async def test_cancelled_acquisition_reclaims_late_content(self):
        from threading import Event
        from features.video.playback.mobile.player import open_video

        for fails in (False, True):
            with self.subTest(fails=fails):
                loop = asyncio.get_running_loop()
                entered, release = asyncio.Event(), Event()
                app = SimpleNamespace(audio_output=Mock(monitor_opening=lambda: nullcontext((None, None))),
                    require_feature=lambda name: True, checkpoint=lambda: True)
                content = Mock()

                def acquire(*args):
                    loop.call_soon_threadsafe(entered.set)
                    if not release.wait(5):
                        raise TimeoutError('Acquisition test gate timed out')
                    if fails:
                        raise OSError('Source unavailable')
                    return content

                with patch('features.video.playback.mobile.player.VideoContent', side_effect=acquire), patch(
                        'features.video.playback.mobile.player.MobileVideo') as player:
                    opening = asyncio.create_task(open_video(app, Mock(), 'movie.mp4'))
                    try:
                        await asyncio.wait_for(entered.wait(), 2)
                        for reason in ('original cancellation', 'repeated cancellation'):
                            opening.cancel(reason)
                            await asyncio.sleep(0)
                            self.assertFalse(opening.done())
                            content.close.assert_not_called()
                        release.set()
                        with self.assertRaisesRegex(asyncio.CancelledError, 'original cancellation'):
                            await opening
                    finally:
                        release.set()
                        await asyncio.gather(opening, return_exceptions=True)
                    player.assert_not_called()
                self.assertEqual(content.close.call_count, 0 if fails else 1)

    async def test_cancelled_preparation_retires_before_cleanup_and_waits_for_close(self):
        from threading import Event
        from features.video.playback.mobile.player import open_video

        loop = asyncio.get_running_loop()
        preparing, closing, finish_close = asyncio.Event(), asyncio.Event(), asyncio.Event()
        finish_prepare, prepared = Event(), Event()
        app = SimpleNamespace(audio_output=Mock(monitor_opening=lambda: nullcontext((None, None))),
            require_feature=lambda name: True, checkpoint=lambda: True,
            active_host=True, video_player=None)
        content = Mock()

        def prepare():
            loop.call_soon_threadsafe(preparing.set)
            if not finish_prepare.wait(5):
                raise TimeoutError('Preparation test gate timed out')
            prepared.set()
            return 0, []

        async def close():
            self.assertTrue(prepared.is_set())
            closing.set()
            await finish_close.wait()
            content.close()

        player = SimpleNamespace(prepare=prepare, close=close, present=Mock(),
            allowed=lambda: True, closed=False, native=SimpleNamespace(play=Mock()))
        with patch('features.video.playback.mobile.player.VideoContent', return_value=content), patch(
                'features.video.playback.mobile.player.MobileVideo', return_value=player), patch(
                'services.documents.mobile_storage.remember_video') as remember:
            opening = asyncio.create_task(open_video(app, Mock(), 'movie.mp4'))
            try:
                await asyncio.wait_for(preparing.wait(), 2)
                opening.cancel('original cancellation')
                await asyncio.sleep(0)
                opening.cancel('during preparation')
                await asyncio.sleep(0)
                self.assertFalse(closing.is_set())
                self.assertFalse(opening.done())
                finish_prepare.set()
                await asyncio.wait_for(closing.wait(), 2)
                opening.cancel('during close')
                await asyncio.sleep(0)
                opening.cancel('again during close')
                await asyncio.sleep(0)
                self.assertFalse(opening.done())
                content.close.assert_not_called()
                finish_close.set()
                with self.assertRaisesRegex(asyncio.CancelledError, 'original cancellation'):
                    await opening
            finally:
                finish_prepare.set()
                finish_close.set()
                await asyncio.gather(opening, return_exceptions=True)
            player.present.assert_not_called()
            player.native.play.assert_not_called()
            remember.assert_not_called()
            self.assertIsNone(app.video_player)
            content.close.assert_called_once()

    async def test_open_waits_for_native_presentation_and_rechecks_navigation(self):
        from unittest.mock import AsyncMock
        from features.video.playback.mobile.player import open_video
        app = SimpleNamespace(audio_output=Mock(monitor_opening=lambda: nullcontext((None, None))),
            require_feature=lambda name: True, checkpoint=lambda: True,
            active_host=True, navigation_generation=1, video_player=None)
        ready = AsyncMock(return_value=True)
        player = SimpleNamespace(prepare=lambda: (0, []), allowed=lambda: True, closed=False,
            present=Mock(), native=SimpleNamespace(wait_ready=ready, play=Mock()), close=AsyncMock(),
            discover_sidecars=AsyncMock(), cast_admission=None)
        with patch('features.video.playback.mobile.player.VideoContent'), patch(
                'features.video.playback.mobile.player.MobileVideo', return_value=player), patch(
                'services.documents.mobile_storage.remember_video') as remember:
            self.assertTrue(await open_video(app, Mock(), 'movie.mp4'))
        await player.discovery
        player.discover_sidecars.assert_awaited_once()
        remember.assert_called_once()
        ready.assert_awaited_once()
        player.native.play.assert_called_once()
        player.native.play.reset_mock()
        self.assertIs(app.video_player, player)
        app.video_player = None
        def moved():
            app.navigation_generation += 1
            return True
        ready.side_effect = moved
        with patch('features.video.playback.mobile.player.VideoContent'), patch(
                'features.video.playback.mobile.player.MobileVideo', return_value=player), patch(
                'services.documents.mobile_storage.remember_video') as remember:
            self.assertFalse(await open_video(app, Mock(), 'movie.mp4'))
        remember.assert_not_called()
        player.native.play.assert_not_called()
        player.close.assert_awaited_once()


class IOSPresentationPrivacyTests(unittest.TestCase):
    def test_audio_labels_keep_identity_without_repeating_generic_metadata(self):
        from features.video.tracks.audio import audio_label

        self.assertEqual(audio_label(2, title='Surround', codec='Audio Coding 3 (AC-3)',
            channels=6, sample_rate=48000), '#2 · AC-3 · 6 ch')
        self.assertEqual(audio_label(1, language='English', title='Director commentary',
            description='Director commentary', codec='mp4a', channels=2, sample_rate=44100,
            default=True), '#1 · English · Director commentary · AAC · Stereo · 44.1 kHz · Default')
        self.assertEqual(audio_label(3, title='English', language='English', codec='truehd',
            channels=8), '#3 · English · TrueHD · 8 ch')
        self.assertEqual(audio_label(4, title='Track 4', language='und'), '#4 · Audio')
        self.assertEqual(audio_label(5, title='Original theatrical mix'), '#5 · Original theatrical mix')
        # VLC's "Title - [Language]" / "Track N - [Language]" names reduce to
        # the same parts as the AirPlay rendition for that stream.
        self.assertEqual(audio_label(2, language='French', title='Commentary - [French]',
            description='Commentary', codec='ec-3', channels=2), '#2 · French · Commentary · E-AC-3 · Stereo')
        self.assertEqual(audio_label(1, language='English', title='Track 1 - [English]', codec='a52',
            channels=6), '#1 · English · AC-3 · 6 ch')

    def test_airplay_track_number_survives_unsupported_audio_filtering(self):
        from features.video.playback.mobile.mkv import rendition_name

        # TrueHD is the first local audio stream; its supported AC-3 alternate
        # keeps #2 even when it is the first track offered by AirPlay.
        track = dict(number=2, name='Surround', language='und', codec='ac3', channels=6)
        self.assertEqual(rendition_name(track, 1, audio=True), '#2 · AC-3 · 6 ch')

    def test_airplay_codec_identifiers_match_the_remuxed_formats(self):
        from base64 import b64encode
        from features.video.playback.mobile.mkv import codec_string

        # AVCDecoderConfigurationRecord, HEVCDecoderConfigurationRecord and
        # AudioSpecificConfig headers; Opus is sent as AAC-LC, never as Opus.
        cases = [
            ('h264', '01640028', 'avc1.640028'),
            ('hevc', '010220000000b0000000000099', 'hvc1.2.4.L153.B0'),
            ('hevc', '01616000000090000100000078', 'hvc1.A1.6.H120.90.00.01'),
            ('aac', '1190', 'mp4a.40.2'),
            ('aac', '2b92', 'mp4a.40.5'),
            ('ac3', '', 'ac-3'), ('eac3', '', 'ec-3'), ('opus', '', 'mp4a.40.2'),
        ]
        for codec, header, expected in cases:
            with self.subTest(codec=codec, header=header):
                self.assertEqual(codec_string(dict(codec=codec,
                    configuration=b64encode(bytes.fromhex(header)).decode('ascii'))), expected)
        for codec, header in [('h264', b'\x01'), ('hevc', b'\x01\x02'), ('aac', b'')]:
            with self.subTest(invalid=codec), self.assertRaises(ValueError):
                codec_string(dict(codec=codec, configuration=b64encode(header).decode('ascii')))

    def test_hls_exhausted_audio_segments_are_gaps_without_extending_timeline(self):
        from features.video.playback.mobile.mkv import playlist
        result = playlist([0, 2000, 4000, 6000], 'm4s', initialization=True, end_ms=3008).decode()
        self.assertEqual(result.count('#EXT-X-GAP'), 2)
        self.assertIn('#EXT-X-GAP\n#EXTINF:2.000,\nsegment-2.m4s', result)
        self.assertEqual(result.count('#EXTINF:'), 4)
        self.assertIn('#EXTINF:1.008,\nsegment-1.m4s\n#EXT-X-GAP\n#EXTINF:0.992,\ngap-1.m4s', result)
        self.assertTrue(result.endswith('#EXT-X-ENDLIST\n'))
        self.assertNotIn('#EXT-X-GAP', playlist([0, 2000, 4000], 'vtt').decode())

    def test_airplay_master_advertises_receiver_track_roles_and_codecs(self):
        from base64 import b64encode
        from features.video.playback.mobile.mkv import master_playlist

        audio = {
            'audio-1': dict(id=1, name='Commentary', language='en', channels=2, codec='opus', commentary=True),
            'audio-2': dict(id=2, name='Main', language='en', channels=6, codec='eac3'),
            'audio-3': dict(id=3, name='French', language='fr', channels=6, codec='ac3'),
            'audio-4': dict(id=4, name='Description', language='en', channels=2, codec='opus', visualImpaired=True),
        }
        subtitles = {
            'text-5': dict(id=5, name='English', language='en'),
            'text-6': dict(id=6, name='Forced', language='en', forced=True),
            'text-7': dict(id=7, name='SDH', language='en', hearingImpaired=True),
            'text-8': dict(id=8, name='Invalid"\nmetadata', language='en"\n#EXT-X-ENDLIST'),
        }
        video = dict(codec='hevc', configuration=b64encode(bytes.fromhex('010220000000b0000000000099')).decode('ascii'),
                     width=3840, height=2160, range='PQ', frameRate=24000 / 1001)
        master = master_playlist(audio, subtitles, 2, 40_000_000, video).decode('utf-8')
        rows = master.splitlines()
        self.assertEqual(sum(row.startswith('#EXT-X-MEDIA:') for row in rows), 8)
        main = next(row for row in rows if 'URI="audio-2/' in row)
        self.assertIn('DEFAULT=YES,AUTOSELECT=YES', main)
        self.assertIn('NAME="#2 · en · Main · E-AC-3 · 6 ch"', main)
        commentary = next(row for row in rows if 'URI="audio-1/' in row)
        self.assertIn('DEFAULT=NO,AUTOSELECT=NO', commentary)
        self.assertIn('NAME="#1 · en · Commentary · AAC · Stereo"', commentary)
        french = next(row for row in rows if 'URI="audio-3/' in row)
        self.assertIn('AUTOSELECT=YES,LANGUAGE="fr"', french)
        description = next(row for row in rows if 'URI="audio-4/' in row)
        self.assertIn('CHARACTERISTICS="public.accessibility.describes-video"', description)
        forced = next(row for row in rows if 'URI="text-6/' in row)
        self.assertIn('AUTOSELECT=YES,FORCED=YES,LANGUAGE="en"', forced)
        sdh = next(row for row in rows if 'URI="text-7/' in row)
        self.assertIn('CHARACTERISTICS="public.accessibility.transcribes-spoken-dialog,public.accessibility.describes-music-and-sound"', sdh)
        unknown = next(row for row in rows if 'URI="text-8/' in row)
        self.assertIn('LANGUAGE="und"', unknown)
        self.assertNotIn('#EXT-X-ENDLIST', master)
        variant = next(row for row in rows if row.startswith('#EXT-X-STREAM-INF:'))
        self.assertIn('CODECS="hvc1.2.4.L153.B0,mp4a.40.2,ec-3,ac-3,wvtt"', variant)
        self.assertIn('RESOLUTION=3840x2160', variant)
        self.assertIn('VIDEO-RANGE=PQ', variant)
        self.assertIn('FRAME-RATE=23.976', variant)
        for rate in (0, -1, float('inf'), float('nan')):
            with self.subTest(rate=rate), self.assertRaisesRegex(ValueError, 'frame rate'):
                master_playlist(audio, subtitles, 2, 40_000_000, {**video, 'frameRate': rate})
        self.assertIn('AUDIO="audio"', variant)
        self.assertIn('SUBTITLES="text"', variant)

    def test_webvtt_preserves_overlapping_cues_and_maps_the_video_clock(self):
        from features.video.playback.mobile.mkv import webvtt_segment
        cues = [(5900, 6400, '<i>Hello &amp; goodbye</i>\nSecond line'),
                (6000, 8000, '&lt;literal&gt;'), (12000, 13000, 'Next segment')]
        segment = webvtt_segment(cues, 6000, 12000, timestamp_offset=267).decode()
        self.assertIn('MPEGTS:24030\n\n', segment)
        self.assertIn('00:00:05.900 --> 00:00:06.400\nHello &amp; goodbye\nSecond line', segment)
        self.assertIn('&lt;literal&gt;', segment)
        self.assertNotIn('<i>', segment)
        self.assertNotIn('Next segment', segment)
        self.assertTrue(webvtt_segment([], 0, 6000).endswith(b'\n\n'))
        clipped = webvtt_segment([(1000, 20000, 'Tail'), (18000, 22000, 'After')], 0, 18000, playable_end=18000).decode()
        self.assertIn('00:00:01.000 --> 00:00:18.000', clipped)
        self.assertNotIn('After', clipped)

    @contextmanager
    def mkv_stream(self, *, sidecars=(), path=Path('/movie.mkv'), embedded=True):
        from contextlib import nullcontext
        from threading import Event
        from features.video.playback.mobile.mkv import MKVStream

        allowed = Mock(return_value=True)
        owner = SimpleNamespace(allowed=allowed, content=Mock(size=200_000, media_bounds=None), subtitles=list(sidecars))
        import json
        engine = SimpleNamespace(
            renditionsJSON=lambda: json.dumps(dict(boundaries=[0, 6000, 12000, 18000],
                video=dict(codec='h264', configuration='AWQAKA==', width=1920, height=1080, frameRate=24),
                defaultAudio=1, audio=[dict(id=1, name='Main', language='eng', channels=6, codec='ac3'),
                                       dict(id=2, name='Commentary', language='eng', channels=2, codec='opus')],
                text=[dict(id=3, name='Spanish', language='spa')] if embedded else [])),
            initializationForTrack=Mock(return_value=SimpleNamespace(payload=b'init')),
            fragment=Mock(return_value=SimpleNamespace(payload=b'abcdef')),
            textSegment=Mock(return_value='[[11900, 12500, "Hello & goodbye"]]'))
        bridge = Mock()
        bridge.streamAddress.return_value = '127.0.0.1'
        bridge.alloc.return_value.initWithPath.return_value = engine
        def from_native(data):
            return data.payload

        modules = {
            'rubicon': SimpleNamespace(),
            'rubicon.objc': SimpleNamespace(ObjCClass=lambda _: bridge, py_from_ns=from_native),
            'rubicon.objc.runtime': SimpleNamespace(autoreleasepool=nullcontext),
        }
        with patch.dict('sys.modules', modules):
            cancelled = Event()
            stream = MKVStream(owner, path, cancelled)
            try:
                yield stream, engine, allowed
            finally:
                stream.close()

    def test_mp4_and_mkv_sidecars_are_selectable_and_recheck_access(self):
        from io import BytesIO
        from urllib.error import HTTPError
        from urllib.request import urlopen

        data = b'1\n00:00:11,900 --> 00:00:12,500\nSidecar caption\n'
        for extension in ('mp4', 'mkv'):
            with self.subTest(container=extension):
                subtitle = Mock(path='movie.en.srt', size=len(data), restricted=False)
                subtitle.open.side_effect = lambda: BytesIO(data)
                with self.mkv_stream(sidecars=[subtitle], path=Path('/movie.' + extension), embedded=False) as (stream, engine, _):
                    with urlopen(stream.url, timeout=2) as response:
                        self.assertIn(b'TYPE=SUBTITLES', response.read())
                    uri = stream.url.replace('video.m3u8', 'sidecar-0/segment-2.vtt')
                    with urlopen(uri, timeout=2) as response:
                        self.assertIn(b'00:00:11.900 --> 00:00:12.500\nSidecar caption', response.read())
                    engine.textSegment.assert_not_called()
                    subtitle.require_external.side_effect = ValueError('Revoked')
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(uri, timeout=2)
                    self.assertEqual(denied.exception.code, 404)

    def test_mp4_without_text_tracks_keeps_native_delivery(self):
        from features.video.playback.mobile.mkv import UnsupportedAirPlayMedia
        with self.assertRaises(UnsupportedAirPlayMedia), self.mkv_stream(path=Path('/movie.mp4'), embedded=False):
            self.fail('An MP4 without subtitles should retain native delivery.')

    def test_mkv_hls_range_and_revocation(self):
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        with self.mkv_stream() as (stream, engine, allowed):
            with urlopen(stream.url, timeout=2) as response:
                master = response.read()
                self.assertIn(b'URI="audio-2/index.m3u8"', master)
                self.assertIn(b'URI="text-3/index.m3u8"', master)
            for group in ('video', 'audio-2', 'text-3'):
                uri = stream.url.replace('video.m3u8', group + '/index.m3u8')
                with urlopen(uri, timeout=2) as response:
                    self.assertEqual(response.read().count(b'#EXTINF:6.000,'), 3)
            subtitle = stream.url.replace('video.m3u8', 'text-3/segment-2.vtt')
            with urlopen(subtitle, timeout=2) as response:
                self.assertIn(b'00:00:11.900 --> 00:00:12.500\nHello &amp; goodbye', response.read())
            alternate_audio = stream.url.replace('video.m3u8', 'audio-2/segment-1.m4s')
            with urlopen(alternate_audio, timeout=2) as response:
                self.assertEqual(response.read(), b'abcdef')
            fragment = stream.url.replace('video.m3u8', 'video/segment-2.m4s')
            request = Request(fragment, headers={'Range': 'bytes=2-4'})
            with urlopen(request, timeout=2) as response:
                self.assertEqual(response.status, 206)
                self.assertEqual(response.read(), b'cde')
            with urlopen(Request(fragment, method='HEAD'), timeout=2) as response:
                self.assertEqual(response.headers['Content-Length'], '6')
            self.assertEqual(engine.fragment.call_args_list, [unittest.mock.call(1, track=2), unittest.mock.call(2, track=-1)])
            with self.assertRaises(HTTPError) as unrouted:
                urlopen(fragment.replace(stream.route, '/unknown/'), timeout=2)
            self.assertEqual(unrouted.exception.code, 404)
            allowed.return_value = False
            with self.assertRaises(HTTPError) as revoked:
                urlopen(fragment, timeout=2)
            self.assertEqual(revoked.exception.code, 404)
            self.assertEqual(engine.fragment.call_args_list, [unittest.mock.call(1, track=2), unittest.mock.call(2, track=-1)])
            diagnostics = stream.request_diagnostics()
            self.assertEqual(diagnostics['requests'], 7)
            self.assertEqual(diagnostics['source_reads'], 2)
            self.assertIsNotNone(diagnostics['response_age'])

    def test_mkv_bidirectional_seek_waits_for_old_requests_and_rechecks_access(self):
        from itertools import product
        from threading import Event, Thread
        from urllib.error import HTTPError
        from urllib.request import urlopen

        for (start, target), (route, track), revoke in product(
                ((2, 0), (0, 2)), (('video', -1), ('audio-2', 2)), (False, True)):
            with self.subTest(start=start, target=target, route=route, revoke=revoke), self.mkv_stream() as (stream, engine, allowed):
                # Seek to an uncached earlier/later video or audio fragment
                # while the four previous responses are still unwinding.
                stream.resource(f'{route}/segment-{start}.m4s')
                engine.fragment.reset_mock()
                held = 4
                for _ in range(held):
                    self.assertTrue(stream.slots.acquire(False))
                slots = stream.slots
                waiting, complete = Event(), Event()
                results, errors = [], []

                class ObservedSlots:
                    def acquire(self, *args, **kwargs):
                        acquired = slots.acquire(*args, **kwargs)
                        if not acquired:
                            waiting.set()
                        return acquired

                    def release(self):
                        slots.release()

                stream.slots = ObservedSlots()

                def request():
                    try:
                        url = stream.url.replace('video.m3u8', f'{route}/segment-{target}.m4s')
                        with urlopen(url, timeout=3) as response:
                            results.append((response.status, response.read()))
                    except Exception as error:
                        errors.append(error)
                    finally:
                        complete.set()

                worker = Thread(target=request)
                worker.start()
                try:
                    self.assertTrue(waiting.wait(2), 'Seek did not reach the occupied slots')
                    self.assertFalse(complete.wait(.1), 'Seek was rejected during an ordinary request burst')
                    if revoke:
                        allowed.return_value = False
                    else:
                        slots.release()
                        held -= 1
                    self.assertTrue(complete.wait(2), 'Waiting seek did not finish')
                    if revoke:
                        self.assertEqual(results, [])
                        self.assertEqual(len(errors), 1)
                        self.assertIsInstance(errors[0], HTTPError)
                        self.assertEqual(errors[0].code, 404)
                        engine.fragment.assert_not_called()
                    else:
                        self.assertEqual(errors, [])
                        self.assertEqual(results, [(200, b'abcdef')])
                        engine.fragment.assert_called_once_with(target, track=track)
                finally:
                    for _ in range(held):
                        slots.release()
                    worker.join(3)

    def test_mkv_busy_receiver_wait_is_bounded(self):
        from urllib.error import HTTPError
        from urllib.request import urlopen

        with self.mkv_stream() as (stream, engine, _):
            for _ in range(4):
                self.assertTrue(stream.slots.acquire(False))
            try:
                with patch('features.video.playback.mobile.mkv.monotonic', side_effect=[0, 0, 11]):
                    with self.assertRaises(HTTPError) as busy:
                        urlopen(stream.url.replace('video.m3u8', 'video/segment-0.m4s'), timeout=2)
                self.assertEqual(busy.exception.code, 503)
                engine.fragment.assert_not_called()
            finally:
                for _ in range(4):
                    stream.slots.release()

    def test_background_audio_admits_only_ordinary_unmapped_local_video(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from features.video.playback.mobile.ios import ordinary_local_video
        from features.video.playback.content import VideoContent

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'movie.avi').write_bytes(b'ordinary background audio')
            content = VideoContent(LocalFiles(root), 'movie.avi')
            try:
                self.assertTrue(ordinary_local_video(content))
                content.remote = True
                self.assertFalse(ordinary_local_video(content))
                content.remote = False
                with patch.object(content.provider, 'private', True, create=True):
                    self.assertFalse(ordinary_local_video(content))
                with patch.object(content.source, 'backend', Mock()):
                    self.assertFalse(ordinary_local_video(content))
            finally:
                content.close()

    def test_native_airplay_only_opens_admitted_ordinary_local_files(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from commonUtils.runtime.platform import OS
        from features.video.playback.mobile.ios import airplay_file
        from features.video.playback.content import VideoContent
        from services.documents.collection_drive import MobileLocalFiles

        with TemporaryDirectory() as directory, patch('commonUtils.runtime.platform.get_os', return_value=OS.IOS):
            root = Path(directory)
            path = root / 'My movie.MP4'
            path.write_bytes(b'local movie fixture')
            other = root / 'My movie.mkv'
            other.write_bytes(b'matroska fixture')
            preferences = SimpleNamespace(values={})
            for provider_type in (LocalFiles, MobileLocalFiles):
                with self.subTest(provider=provider_type):
                    content = VideoContent(provider_type(root), path.name)
                    self.addCleanup(content.close)
                    owner = SimpleNamespace(app=SimpleNamespace(preferences=preferences),
                        content=content, allowed=Mock(return_value=True))
                    preferences.values.clear()
                    self.assertIsNone(airplay_file(owner))
                    preferences.values['native_video_airplay'] = 'true'
                    self.assertEqual(airplay_file(owner), path)
                    owner.allowed.return_value = False
                    self.assertIsNone(airplay_file(owner))
                    owner.allowed.return_value = True
                    content.provider.private = True
                    self.assertIsNone(airplay_file(owner))
                    content.provider.private = False
                    content.remote = True
                    self.assertIsNone(airplay_file(owner))
                    content.remote = False
                    content.source.backend = Mock()
                    self.assertIsNone(airplay_file(owner))
                    content.source.backend = None
                    owner.content = VideoContent(provider_type(root), other.name)
                    self.addCleanup(owner.content.close)
                    self.assertEqual(airplay_file(owner), other)
                    owner.content = content
            path.write_bytes(b'replaced')
            self.assertIsNone(airplay_file(owner))

    def test_delayed_presentation_rechecks_authorization_and_hidden_state(self):
        from features.video.playback.mobile.ios import IOSVideo
        owner = SimpleNamespace(closed=False, hidden=False, allowed=Mock(return_value=False))
        adapter = object.__new__(IOSVideo)
        adapter.disposed = False
        adapter.owner = owner
        adapter.native = Mock()
        adapter.presentation = object()
        adapter.show()
        adapter.native.revealSurface.assert_not_called()
        owner.allowed.return_value = True
        owner.hidden = True
        adapter.show()
        adapter.native.revealSurface.assert_not_called()

    def test_conceal_cancels_delayed_presentation_and_dismisses_the_video_stack(self):
        import sys
        from features.video.playback.mobile.ios import IOSVideo
        adapter = object.__new__(IOSVideo)
        adapter.native = Mock()
        adapter.dismissal = None
        loop = Mock()
        adapter.owner = SimpleNamespace(app=SimpleNamespace(loop=loop))
        presenter = SimpleNamespace(dismissViewControllerAnimated=Mock())
        adapter.container = presenter.presentedViewController = SimpleNamespace(
            presentingViewController=presenter, presentedViewController=object())
        pending = adapter.presentation = Mock()
        with patch.dict(sys.modules, {'rubicon.objc': SimpleNamespace(Block=lambda callback, _: callback)}):
            adapter.hide()
        pending.cancel.assert_called_once()
        adapter.native.suspendForLock.assert_called_once()
        presenter.dismissViewControllerAnimated.assert_called_once_with(False, completion=adapter.dismissal_callback)
        adapter.dismissal_callback()
        loop.call_soon_threadsafe.assert_called_once_with(adapter.dismissal.set_result, None)
        self.assertIsNone(adapter.presentation)
