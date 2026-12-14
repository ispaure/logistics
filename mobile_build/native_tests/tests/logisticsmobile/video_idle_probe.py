"""Count settled and foreground video work around real decoder transitions."""

import asyncio
import json
from pathlib import Path
import traceback

from commonUtils.testing.stages import TestStage
from mobile.app.application import LogisticsMobile
from .unified_progress_video_probe import Playback, java_field
from .video_probe import android_frame, until

TEST_STAGE = TestStage.REGRESSION


def counters(owner, playback):
    controller = playback.controller
    native = (lambda key: getattr(controller, key)()) if playback.android else (lambda key: getattr(controller, key))
    return dict(watch=int(native('playbackWatchCallbacks')), timeline=int(native('timelineCallbacks')),
                cache_updates=int(native('cacheUpdates')), cache_payloads=owner.cache_payloads,
                saves=owner.checkpoint_dispatches)


async def exercise(app):
    from commonUtils.runtime.resources.local import LocalFiles
    from features.video.playback.mobile.player import open_video
    from features.video.playback.content import VideoContent
    from features.video.playback.progress import VideoProgress

    report = dict(success=False, cases=[])
    try:
        if getattr(app, 'startup_task', None) is not None:
            await asyncio.shield(app.startup_task)
        android = type(app._impl).__module__.startswith('toga_android.')
        fixture = Path(__file__).with_name('video-fixtures') / ('tracks.mkv' if android else 'tracks.mp4')
        path = app.private_root / fixture.name
        path.write_bytes(fixture.read_bytes())
        provider = LocalFiles(path.parent)

        async def open_fixture():
            assert await open_video(app, provider, path.name)
            return app.video_player, Playback(app.video_player)

        async def measure(name, seconds, *quiet):
            before = counters(owner, playback)
            await asyncio.sleep(seconds)
            after = counters(owner, playback)
            delta = {key: after[key] - before[key] for key in before}
            report['cases'].append(dict(name=name, seconds=seconds, **delta))
            assert all(delta[key] == 0 for key in quiet), (name, delta)
            return delta

        owner, playback = await open_fixture()
        controller = playback.controller
        report['platform'] = 'android' if playback.android else 'ios'
        report['fixture'] = fixture.name
        await until(lambda: playback.playing() and playback.clock() > 1000, timeout=60)
        colors = await android_frame(owner) if playback.android else None
        if not playback.android:
            assert playback.value(playback.player, 'hasVideoOut')
        report['cases'].append(dict(name='first_frame', clock=playback.clock(), colors=colors))

        if playback.android:
            controller.enterFullscreenWithControls()
            tap = java_field(controller, 'root').getChildAt(1).performClick
            tap()
        else:
            controller.setControlsShown(False)
        hidden = await measure('hidden_controls', 2, 'timeline', 'cache_updates', 'cache_payloads')
        assert hidden['watch'] > 0 and playback.playing(), hidden
        before = counters(owner, playback)['timeline']
        if playback.android:
            tap()
        else:
            controller.setControlsShown(True)
        await until(lambda: counters(owner, playback)['timeline'] > before)

        if not playback.android:
            checkpoint = playback.clock()
            saves = owner.checkpoint_dispatches
            owner.conceal()
            assert bool(controller.localAudioInBackground)
            background = await measure('ordinary_background_audio', 2, 'timeline', 'cache_updates', 'cache_payloads')
            assert background['watch'] > 0 and playback.clock() > checkpoint + 800
            assert owner.checkpoint_dispatches > saves
            before = counters(owner, playback)['timeline']
            controller.foregroundNotification(None)
            await until(lambda: counters(owner, playback)['timeline'] > before)

        owner.native.pause()
        await until(lambda: not playback.playing() and not owner.progress_workers and owner.pending_progress is None)
        await asyncio.sleep(.75)
        await measure('settled_pause', 6, 'watch', 'timeline', 'cache_updates', 'cache_payloads', 'saves')
        assert owner.cache_payloads == 0

        # Use a controlled cache snapshot to isolate native invalidation from
        # the asynchronous arrival of bytes. Decoder playback remains local.
        payload = dict(local=False, approximate=True, ranges=[[0, .25]])
        content = owner.content
        class CacheFixture:
            remote = True

            def __getattr__(self, name):
                return getattr(content, name)

            def buffered_ranges(self):
                return payload

        owner.content = CacheFixture()
        owner.native.configure(owner.controls.settings.json(), json.dumps(owner.controls.queue.rows()))
        await until(lambda: counters(owner, playback)['cache_updates'] == 1)
        owner.publish_cache_ranges()
        owner.native.cached_ranges(payload)
        await measure('unchanged_remote_range', 1, 'watch', 'timeline', 'cache_updates', 'cache_payloads', 'saves')
        if playback.android:
            tap()
        else:
            controller.setControlsShown(False)
        payload = dict(local=False, approximate=True, ranges=[[0, .5]])
        owner.publish_cache_ranges()
        assert owner.cache_payloads == 1
        if playback.android:
            tap()
        else:
            controller.setControlsShown(True)
        await until(lambda: counters(owner, playback)['cache_updates'] == 2)
        assert owner.cache_payloads == 2
        report['cases'].append(dict(name='cache_refresh_on_reveal', payloads=2, updates=2))
        owner.content = content
        owner.native.configure(owner.controls.settings.json(), json.dumps(owner.controls.queue.rows()))

        target = 9500
        before = counters(owner, playback)['saves']
        owner.native.seek(target)
        interaction = await measure('paused_seek', 3, 'cache_updates', 'cache_payloads')
        assert 1 <= interaction['watch'] <= 6 and not playback.playing(), interaction
        assert owner.native.position()[0] == target
        if counters(owner, playback)['saves'] > before:
            assert abs(owner.progress.position - target) <= 750
        await measure('settled_after_seek', 2, 'watch', 'timeline', 'cache_updates', 'cache_payloads', 'saves')

        owner.native.play()
        await until(lambda: playback.playing() and playback.clock() > target + 500)
        await until(lambda: len(playback.tracks(False)) == 2)
        tracks = playback.tracks(False)
        selected = playback.selected(False)
        track, row = next((index, row) for index, row in tracks if playback.key(row, False) not in selected)
        key = playback.key(row, False)
        await owner.controls.command('settings', json.dumps(dict(audio_track=track, audio_track_key=key)))
        await until(lambda: playback.selected(False) == [key] and owner.native.progress_position()[0] > target + 800)
        report['cases'].append(dict(name='track_switch', clock=playback.clock()))
        expected = owner.native.progress_position()[0]
        assert expected > target
        playback.player = None
        await owner.close()
        with_checkpoint = VideoContent(provider, path.name)
        try:
            saved = VideoProgress(with_checkpoint, app.private_root / 'Video', app=app)
            reopened = saved.load()
            assert expected <= reopened <= expected + 1300, (expected, reopened)
            saved.retire()
        finally:
            with_checkpoint.close()
        report['cases'].append(dict(name='close_reopen', confirmed=expected, reopened=reopened))

        owner, playback = await open_fixture()
        await until(lambda: owner.native.progress_position()[0] >= reopened, timeout=60)
        duration = owner.progress.duration
        owner.native.seek(duration - 4500)
        await until(lambda: owner.native.position()[1] and owner.progress.completed)
        await asyncio.sleep(.75)
        await measure('settled_end', 6, 'watch', 'timeline', 'cache_updates', 'cache_payloads', 'saves')
        owner.native.play()
        await until(lambda: not owner.native.position()[1] and playback.playing() and 400 < playback.clock() < 4000)
        assert owner.cache_payloads == 0, 'Local playback sent a cache payload'
        report['cases'].append(dict(name='replay', clock=playback.clock()))
        source = owner.content.source
        from unittest.mock import patch
        playback.player = None
        with patch.object(source, 'check_access', side_effect=PermissionError('Probe grant revoked')):
            owner.retire_stale()
            assert owner.closed and not owner.allowed()
            if playback.android:
                assert java_field(playback.controller, 'root').getParent() is None
        await owner.close()
        assert app.video_player is None
        report['cases'].append(dict(name='permission_loss', retired=True))
        report['success'] = True
    except Exception:
        report['error'] = traceback.format_exc()
    finally:
        owner = getattr(app, 'video_player', None)
        if owner is not None:
            await owner.close()
        (Path(app.paths.cache) / 'video-probe-result.json').write_text(json.dumps(report, indent=2))
        print('VIDEO_IDLE_RESULT=' + json.dumps(report), flush=True)


class VideoIdleProbe(LogisticsMobile):
    def startup(self):
        self.storage_root = Path(self.paths.cache) / 'video-idle-private'
        super().startup()

    def on_running(self):
        if getattr(self, '_video_idle_task', None) is None:
            self._video_idle_task = self.loop.create_task(exercise(self))


def main():
    return VideoIdleProbe('Logistics Video QA', 'io.github.ispaure.logisticsmobile')
