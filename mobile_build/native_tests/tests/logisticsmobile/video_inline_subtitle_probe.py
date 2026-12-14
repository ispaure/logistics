"""Measure inline subtitle work and placement on the native renderer."""

# Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
# SPDX-License-Identifier: MIT

import asyncio
import json
from pathlib import Path
import shutil
import sys
import traceback

from commonUtils.testing.stages import TestStage
from mobile.app.application import LogisticsMobile
from .rotation_checks import rotate
from .unified_progress_video_probe import Playback, java_field
from .video_probe import android_frame, until

TEST_STAGE = TestStage.REGRESSION


class InlinePlayback(Playback):
    def __init__(self, owner):
        super().__init__(owner)
        if self.android:
            self.deck = java_field(self.controller, 'controlsScroll')
            self.movie = java_field(self.controller, 'video')
            self.tap = java_field(self.controller, 'root').getChildAt(1)
            self.subtitle_id = self.movie.getResources().getIdentifier(
                'surface_subtitles', 'id', owner.app._impl.native.getPackageName())
        else:
            self.deck = self.controller.controlsScroll
            self.movie = self.controller.movie

    def hidden(self):
        return self.deck.getVisibility() != 0 if self.android else bool(self.deck.hidden)

    def show_controls(self, show):
        if self.android:
            if show:
                self.controller.enterFullscreenWithControls()
            elif not self.hidden():
                self.tap.performClick()
        else:
            self.controller.setControlsShown(show)

    def count(self):
        if self.android:
            return int(self.controller.subtitleCopyRequests())
        return int(self.controller.subtitleBitmapScans)

    def clearance(self):
        if self.android:
            surface = self.movie.findViewById(self.subtitle_id)
            return -float(surface.getTranslationY()) if surface else 0
        return float(self.controller.subtitleClearance)

    def frame(self, view):
        if self.android:
            from java import jarray, jint
            position = jarray(jint)(2)
            view.getLocationInWindow(position)
            return tuple(map(int, (position[0], position[1], view.getWidth(), view.getHeight())))
        rect = view.convertRect(view.bounds, toView=self.controller.view)
        return tuple(round(float(value), 2) for value in
                     (rect.origin.x, rect.origin.y, rect.size.width, rect.size.height))

    def overlaps(self):
        x, y, w, h = self.frame(self.movie)
        a, b, u, v = self.frame(self.deck)
        return max(x, a) < min(x + w, a + u) and max(y, b) < min(y + h, b + v)

    def arrange_android_overlap(self):
        # Exercise the clearance path even when the emulator's navigation
        # insets leave a gap between the normal deck and a bottom-aligned cue.
        if self.android:
            _, video_top, _, video_height = self.frame(self.movie)
            _, deck_top, _, deck_height = self.frame(self.deck)
            offset = video_top + video_height - deck_top - deck_height - 12
            self.deck.setTranslationY(float(self.deck.getTranslationY()) + offset)

    async def painted_cue(self):
        from java import dynamic_proxy, jarray, jclass, jint

        surface = self.movie.findViewById(self.subtitle_id)
        assert surface is not None
        x, y, width, height = self.frame(surface)
        assert width > 0 and height > 0
        stride, lines = 160, max(1, round(160 * height / width))
        bitmap_type = jclass('android.graphics.Bitmap')
        bitmap = bitmap_type.createBitmap(stride, lines, bitmap_type.Config.ARGB_8888)
        pixel_copy = jclass('android.view.PixelCopy')
        completed = []

        class Listener(dynamic_proxy(pixel_copy.OnPixelCopyFinishedListener)):
            def onPixelCopyFinished(self, result):
                completed.append(int(result))

        listener = Listener()
        handler = jclass('android.os.Handler')(jclass('android.os.Looper').getMainLooper())
        try:
            pixel_copy.request(surface.getHolder().getSurface(), bitmap, listener, handler)
            await until(lambda: completed, timeout=3)
            assert completed == [0], completed
            pixels = jarray(jint)(stride * lines)
            bitmap.getPixels(pixels, 0, stride, 0, 0, stride, lines)
            painted = [(i % stride, i // stride) for i, pixel in enumerate(pixels) if pixel & 0xff000000]
            if not painted:
                return None
            left, top = map(min, zip(*painted))
            right, bottom = map(max, zip(*painted))
            return (x + left * width // stride, y + top * height // lines,
                    (right - left + 1) * width // stride, (bottom - top + 1) * height // lines)
        finally:
            if completed:
                bitmap.recycle()


async def exercise(app):
    from commonUtils.runtime.resources.local import LocalFiles
    from features.video.playback.mobile.player import open_video

    report = dict(success=False, cases=[])
    playback = None
    try:
        if getattr(app, 'startup_task', None) is not None:
            await asyncio.shield(app.startup_task)
        source = Path(__file__).with_name('video-fixtures')
        root = app.private_root / 'inline-subtitle-fixtures'
        shutil.copytree(source, root)
        split = '--split-subtitles' in sys.argv
        android = type(app._impl).__module__.startswith('toga_android.')
        pre_seek = android and source.with_name('video-inline-pre-seek').is_file()

        async def load(name):
            nonlocal playback
            # Match the qualified idle probe's startup before switching to
            # immersive controls. Entering fullscreen also changes insets.
            assert await open_video(app, LocalFiles(root), name, fullscreen=not android)
            playback = InlinePlayback(app.video_player)
            report['platform'] = 'android' if playback.android else 'ios'
            report['fixture'] = name

            def decoded():
                return playback.playing() and playback.clock() > 1000

            if android:
                try:
                    await until(decoded, timeout=27)
                except AssertionError:
                    record('decoder_startup_retry', playback.count())
                    playback.owner.native.play()
                    await until(decoded, timeout=32)
            else:
                await until(decoded, timeout=60)
            if playback.android:
                record('decoded_video', 0)['sampled_colors'] = await android_frame(playback.owner)
            else:
                assert playback.value(playback.player, 'hasVideoOut')
            playback.show_controls(True)
            return playback

        def record(name, scans):
            row = dict(name=name, fixture=report['fixture'], scans=scans, clearance=playback.clearance(), clock=playback.clock(),
                       hidden=playback.hidden(), deck=playback.frame(playback.deck), video=playback.frame(playback.movie))
            report['cases'].append(row)
            return row

        async def quiet(name, seconds=1):
            before = playback.count()
            await asyncio.sleep(seconds)
            row = record(name, playback.count() - before)
            row['seconds'] = seconds
            assert row['scans'] == 0, row
            return row

        async def independent_android(shifted_cue, clearance):
            movie = playback.movie
            geometry = playback.frame(movie)
            translation = float(movie.getTranslationY())

            async def hide():
                playback.show_controls(False)
                await until(playback.hidden)
                assert playback.clearance() == 0

            def native_placement(cue, frame):
                assert playback.frame(movie) == frame
                offset = frame[1] - geometry[1]
                assert cue is not None and abs(cue[1] - shifted_cue[1] - clearance - offset) <= 12, cue

            await hide()
            hidden = await quiet('hidden_after_fade', 2)
            hidden['cue'] = await playback.painted_cue()
            native_placement(hidden['cue'], geometry)

            _, video_y, _, video_h = geometry
            _, deck_y, _, _ = playback.frame(playback.deck)
            # Separate the actual viewport and visible deck while retaining
            # the paused surface buffer and the same subtitle track.
            movie.setTranslationY(translation + deck_y - video_y - video_h - 12)
            divided_geometry = playback.frame(movie)
            playback.show_controls(True)
            assert not playback.overlaps() and playback.clearance() == 0
            split_row = await quiet('visible_nonintersecting_deck', 2)
            assert not split_row['hidden'] and not playback.overlaps()
            split_row['cue'] = await playback.painted_cue()
            native_placement(split_row['cue'], divided_geometry)

            await hide()
            movie.setTranslationY(translation)
            before = playback.count()
            playback.show_controls(True)
            await until(lambda: playback.count() > before and playback.clearance() == clearance)
            record('intersecting_deck_restored', playback.count() - before)

            selected, track = playback.tracks(True)[0]
            key = playback.key(track, True)
            await playback.owner.controls.command('settings', '{"subtitle_track": -1}')
            await until(lambda: not playback.selected(True) and playback.clearance() == 0)
            playback.owner.native.play()
            await until(lambda: playback.playing() and playback.clock() > 4200)
            playback.show_controls(True)
            disabled = await quiet('subtitles_off_during_playback', 2)
            assert playback.playing() and not disabled['hidden'] and disabled['clearance'] == 0

            playback.show_controls(True)
            before = playback.count()
            await playback.owner.controls.command('settings', json.dumps(dict(subtitle_track=selected, subtitle_track_key=key)))
            await until(lambda: playback.selected(True) == [key] and playback.count() > before and playback.clearance() > 0)
            record('active_output_before_close', playback.count() - before)

        async def close_android_output():
            controller = playback.controller
            worker = java_field(controller, 'inlineSubtitles')
            root_view = java_field(controller, 'root')
            surface = playback.movie.findViewById(playback.subtitle_id)
            await playback.owner.close()
            assert root_view.getParent() is None
            before = playback.count()
            await asyncio.sleep(2)
            row = dict(name='closed_output', seconds=2, scans=playback.count() - before,
                       root_detached=root_view.getParent() is None, clearance=-float(surface.getTranslationY()),
                       observer_released=java_field(worker, 'observed') is None,
                       target_released=java_field(worker, 'target') is None,
                       bitmap_released=java_field(worker, 'bitmap') is None,
                       sample_pending=java_field(controller, 'handler').hasCallbacks(java_field(worker, 'sample')))
            report['cases'].append(row)
            assert row['scans'] == row['clearance'] == 0 and not row['sample_pending'], row
            assert all(row[key] for key in ('root_detached', 'observer_released', 'target_released', 'bitmap_released')), row

        async def observe_cues():
            playback.arrange_android_overlap()
            picture = playback.frame(playback.movie)
            previous = playback.count()
            playback.owner.native.seek(0)
            playback.show_controls(True)
            first = gap = short = False
            inspected = False
            deadline = asyncio.get_running_loop().time() + 8
            while asyncio.get_running_loop().time() < deadline:
                clock, clearance = playback.clock(), playback.clearance()
                if playback.android and not inspected and not playback.hidden() and 850 <= clock < 1300:
                    inspected = True
                    record('first_cue_pixels', 0)['cue'] = await playback.painted_cue()
                if not first and 500 <= clock < 1800 and clearance > 0:
                    current = playback.count()
                    record('first_cue', current - previous)
                    previous = current
                    first = True
                if first and not gap and 1850 < clock < 2500 and clearance == 0:
                    current = playback.count()
                    record('cue_gap', current - previous)
                    previous = current
                    gap = True
                if gap and 2500 <= clock < 2900 and clearance > 0:
                    record('short_cue', playback.count() - previous)
                    short = True
                    break
                await asyncio.sleep(.02)
            assert first and gap and short, (first, gap, short, playback.clock())
            assert picture == playback.frame(playback.movie), 'Caption adjustment moved the video'

        await load('embedded.mkv')
        if split:
            await until(lambda: bool(playback.controller.tabletop))
            assert not playback.overlaps()
            await quiet('duo_split_panes')
        else:
            await rotate(app, 'landscape-left')
            playback.show_controls(True)
            assert playback.overlaps(), (playback.frame(playback.movie), playback.frame(playback.deck))
            await observe_cues()
            playback.show_controls(True)
            await until(lambda: 3700 <= playback.clock() < 6500 and playback.clearance() > 0)
            playback.owner.native.pause()
            await until(lambda: not playback.playing())
            await asyncio.sleep(.6)
            original = playback.clearance()
            assert original > 0
            if playback.android:
                shifted_cue = await playback.painted_cue()
                assert shifted_cue is not None and shifted_cue[1] + shifted_cue[3] <= playback.frame(playback.deck)[1] + 12
                record('painted_above_deck', 0)['cue'] = shifted_cue
            await quiet('paused_cue', 3)
            assert playback.clearance() == original

            if pre_seek:
                report['scope'] = 'independent Android placement, disable and output retirement before paused seek'
                try:
                    await independent_android(shifted_cue, original)
                finally:
                    await close_android_output()
                report['success'] = True
                return

            before = playback.count()
            playback.owner.native.seek(9000)
            await asyncio.sleep(3)
            assert playback.count() > before and not playback.playing()
            seek = record('paused_seek', playback.count() - before)
            assert abs(seek['clock'] - 9000) <= 750, seek
            if playback.android:
                seek['cue'] = await playback.painted_cue()
                assert seek['cue'] is not None and seek['cue'][3] > shifted_cue[3], seek
            await quiet('settled_after_seek')

            before = playback.count()
            await rotate(app, 'portrait')
            await rotate(app, 'landscape-right')
            assert playback.count() > before
            record('paused_rotation', playback.count() - before)
            await quiet('settled_after_rotation')
            geometry = playback.frame(playback.movie)
            shifted = playback.clearance()
            shifted_cue = await playback.painted_cue() if playback.android else None
            assert not playback.android or (shifted > 0 and shifted_cue is not None)
            playback.show_controls(False)
            await until(playback.hidden)
            assert playback.clearance() == 0 and playback.frame(playback.movie) == geometry
            await quiet('hidden_after_fade')
            if playback.android:
                restored_cue = await playback.painted_cue()
                assert restored_cue is not None and abs(restored_cue[1] - shifted_cue[1] - shifted) <= 12
                record('painted_at_native_position', 0)['cue'] = restored_cue
            playback.show_controls(True)
            selected, track = playback.tracks(True)[0]
            key = playback.key(track, True)
            await playback.owner.controls.command('settings', '{"subtitle_track": -1}')
            await until(lambda: not playback.selected(True))
            await asyncio.sleep(.6)
            assert playback.clearance() == 0
            await quiet('subtitles_off')
            before = playback.count()
            await playback.owner.controls.command('settings', json.dumps(dict(subtitle_track=selected, subtitle_track_key=key)))
            await until(lambda: playback.selected(True) == [key] and playback.count() > before)
            record('paused_track_reselected', playback.count() - before)

            await load('external.mkv')
            await playback.owner.controls.command('subtitleAttach', 'timeline.srt')
            await until(lambda: playback.selected(True))
            await observe_cues()

            for name in ('positioned.mkv', 'bitmap.mkv'):
                await load(name)
                playback.arrange_android_overlap()
                await until(lambda: playback.selected(True) and playback.clock() > 700)
                assert playback.overlaps() and playback.clearance() == 0
                await quiet(name.removesuffix('.mkv'))
                if playback.android:
                    cue = await playback.painted_cue()
                    assert cue is not None, name
                    record('painted_at_native_position', 0)['cue'] = cue
        report['success'] = True
    except Exception:
        report['error'] = traceback.format_exc()
        if playback is not None:
            try:
                record('failure_state', playback.count())
            except Exception:
                report['diagnostic_error'] = traceback.format_exc()
    finally:
        output = Path(app.paths.cache) / 'video-probe-result.json'
        temporary = output.with_suffix('.tmp')
        temporary.write_text(json.dumps(report, indent=2))
        temporary.replace(output)


class InlineSubtitleProbe(LogisticsMobile):
    def startup(self):
        self.storage_root = Path(self.paths.cache) / 'video-inline-private'
        super().startup()

    def on_running(self):
        if getattr(self, '_inline_subtitle_task', None) is None:
            self._inline_subtitle_task = self.loop.create_task(exercise(self))


def main():
    return InlineSubtitleProbe('Logistics Video QA', 'io.github.ispaure.logisticsmobile')
