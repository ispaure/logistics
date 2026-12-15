"""Count Android main-queue route queries with a generated local clip and passage."""

import asyncio
import json
from pathlib import Path
from traceback import format_exc
from types import SimpleNamespace
from unittest.mock import patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from mobile.app.application import LogisticsMobile
from . import start_native_check
from .unified_progress_video_probe import Playback, java_field
from .video_probe import until

TEST_STAGE = TestStage.REGRESSION


class AudioRouteProbe(LogisticsMobile):
    def startup(self):
        self.storage_root = Path(self.paths.cache) / 'audio-route-private'
        super().startup()

    def on_running(self):
        start_native_check(self, type(self).probe)

    async def probe(self):
        from java import dynamic_proxy, jclass
        from features.reading.speech.mobile.view import ReadAloudPanel
        from features.video.playback.mobile.player import open_video
        from features.notes_library.mobile.sessions import open_library_session

        report = dict(success=False, cases=[])
        panel = video = notes = looper = None
        try:
            if getattr(self, 'startup_task', None) is not None:
                await asyncio.shield(self.startup_task)
            monitor = self.audio_output.native.native
            poll = str(java_field(monitor, 'poll').toString())
            queries = 0

            class Printer(dynamic_proxy(jclass('android.util.Printer'))):
                def println(self, line):
                    nonlocal queries
                    line = str(line)
                    if line.startswith('>>>>>') and poll in line:
                        queries += 1

            printer = Printer()
            looper = jclass('android.os.Looper').getMainLooper()
            looper.setMessageLogging(printer)

            async def measure(name, *, active=False):
                start, before = self.loop.time(), queries
                await asyncio.sleep(1.2)
                elapsed, count = self.loop.time() - start, queries - before
                row = dict(name=name, seconds=round(elapsed, 3), periodic_queries=count)
                report['cases'].append(row)
                expected = range(3, int(elapsed * 10) + 2) if active else (0,)
                assert count in expected, row

            self.show_home()
            await measure('home')
            self.show_workspaces()
            await until(lambda: self.native_host.state.destination == 'files')
            await measure('workspaces')

            fixture = Path(__file__).with_name('video-fixtures') / 'route.webm'
            library = self.private_root / 'AudioRouteFixture'
            (library / '.obsidian').mkdir(parents=True)
            path = library / fixture.name
            path.write_bytes(fixture.read_bytes())
            provider = LocalFiles(library)
            assert await open_video(self, provider, path.name)
            video = self.video_player
            playback = Playback(video)
            if not java_field(playback.controller, 'playRequested'):
                video.native.play()  # The first request can precede Android window focus.
            await until(lambda: playback.playing() and playback.clock() > 500, timeout=45)
            await measure('video_playing', active=True)
            video.native.pause()
            await until(lambda: not playback.playing())
            await measure('video_paused')

            with patch.object(self.audio_output.native, 'refresh_outputs',
                              wraps=self.audio_output.native.refresh_outputs) as refresh:
                for _ in range(5):
                    video.native.play()
                    video.native.pause()
                video.native.play()
                report['synchronous_play_refreshes'] = refresh.call_count
                assert refresh.call_count >= 6
            await until(playback.playing)
            await measure('video_rapid_pause_play', active=True)
            audio = java_field(monitor, 'audio')
            sinks = audio.getDevices(jclass('android.media.AudioManager').GET_DEVICES_OUTPUTS)
            assert len(sinks)
            callback = java_field(monitor, 'devices')
            callback.onAudioDevicesRemoved(sinks)
            await until(lambda: not playback.playing())
            await measure('video_device_loss_injected')
            with patch.object(self.audio_output, '_pause_players',
                              wraps=self.audio_output._pause_players) as pause:
                callback.onAudioDevicesRemoved(sinks)
                pause.assert_called_once()
            await video.close()
            video = None

            entered, release, spoken = asyncio.Event(), asyncio.Event(), asyncio.Event()

            async def passage():
                entered.set()
                await release.wait()
                text = 'Generated offline read aloud for the Android route monitor. ' * 16
                return SimpleNamespace(text=text, language='en', breaks=()), 0, None

            panel = ReadAloudPanel(loop=self.loop, app=self, source=passage, on_range=lambda *_: None,
                                   close=lambda: None)
            await asyncio.wait_for(panel.ready_task, 25)
            assert panel.engine.ready, panel.engine.error
            notify_started = panel.engine.started

            def started(token):
                notify_started(token)
                spoken.set()

            panel.engine.started = started
            pending = self.loop.create_task(panel.play())
            try:
                await asyncio.wait_for(entered.wait(), 10)
                await measure('speech_pending', active=True)
            finally:
                release.set()
                await pending
            await asyncio.wait_for(spoken.wait(), 15)
            await measure('speech_playing', active=True)
            panel.pause_playback()
            await measure('speech_paused')
            panel.dispose()
            panel = None

            (library / 'Home.md').write_text('![[route.webm]]')
            notes = await open_library_session(self, provider, '', 'files')
            assert await notes.open_note('Home.md')
            assert await notes.document.wait_readable('Home.md', lambda: True)
            await notes.web.evaluate_javascript("document.querySelector('.note-video-play').click()")
            for _ in range(100):
                if await notes.web.evaluate_javascript("document.querySelector('.note-video video').currentTime > .25"):
                    break
                await asyncio.sleep(.1)
            else:
                raise AssertionError('Inline video did not start.')
            await measure('inline_video_playing', active=True)
            await notes.web.evaluate_javascript("document.querySelector('.note-video video').pause()")
            await until(lambda: not self.audio_output.active_players)
            await measure('inline_video_paused')

            await notes.web.evaluate_javascript("document.querySelector('.note-video-play').click()")
            await until(lambda: bool(self.audio_output.active_players))
            self.audio_output.dispose()
            await measure('retired')
            report['success'] = True
        except Exception:
            report['error'] = format_exc()
        finally:
            if looper is not None:
                looper.setMessageLogging(None)
            (Path(self.paths.cache) / 'video-probe-result.json').write_text(json.dumps(report, indent=2))
            print('ANDROID_AUDIO_ROUTE_RESULT=' + json.dumps(report), flush=True)
            if panel is not None:
                panel.dispose()
            if notes is not None:
                notes.close()
            if video is not None:
                await video.close()


def main():
    return AudioRouteProbe('Logistics Audio Route QA', 'io.github.ispaure.logisticsmobile')
