"""Exercise the Android LibVLC audio tail and seek recovery on an owned emulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from io import BytesIO
import json
from pathlib import Path
import subprocess
import time
from uuid import uuid4

from PIL import Image
from build_manager.android_emulators import AndroidEmulator
from logistics_build.build_retention import scratch
from mobile_build.validation.video.android_qa_shell import (
    BUNDLE, ROOT, activity_component, build_debug_apk, capture_screen, copy_emulator_files, install_awake,
    manager_android_environment, read_cache_file, read_cache_json, wait_for_result, write_qa_shell_project,
    write_source_hashes)

ACTIVITY = 'VideoAudioTailQAActivity'
# Configuration changes the activity handles itself, beyond those the PiP shell declares.
CONFIG_CHANGES = ('|density|fontScale|fontWeightAdjustment|locale|layoutDirection|colorMode'
                  '|keyboard|navigation|touchscreen|mcc|mnc')
# FLAG_ACTIVITY_REORDER_TO_FRONT: return to the paused activity instead of starting a new one.
REORDER_TO_FRONT = '0x00020000'


def make_fixture(movie, video_seconds, audio_seconds, *, captions=False, avc_aac=False,
                 stereo_aac=False, vp8_aac=False):
    """Write an MKV with English and French audio tracks of independent length, optionally captioned.

    The default is 10-bit HEVC with 5.1 E-AC-3; the flags choose H.264, stereo AAC or VP8 controls.
    """
    other_audio = ['-f', 'lavfi', '-i', f'sine=frequency=880:sample_rate=48000:duration={audio_seconds}']
    other_track = ['-map', '2:a', '-metadata:s:a:0', 'language=eng',
                   '-metadata:s:a:1', 'language=fra']
    subtitle_source, subtitle_track = [], []
    if captions:
        cues = movie.with_suffix('.srt')
        cues.write_text('1\n00:00:00,100 --> 00:00:03,950\n<font color="#ffff00">BASELINE CAPTION</font>\n\n'
                        '2\n00:00:06,000 --> 00:00:20,000\n<font color="#ffff00">TAIL CAPTION</font>\n')
        subtitle_source = ['-i', str(cues)]
        subtitle_track = ['-map', '3:s', '-c:s', 'srt',
            '-metadata:s:s:0', 'language=eng', '-disposition:s:0', 'default']
    picture = 'color=c=0x102040:' if captions else 'testsrc2='
    if avc_aac:
        video_codec = ['-c:v', 'libx264', '-preset', 'fast', '-pix_fmt', 'yuv420p', '-bf', '2']
    elif vp8_aac:
        video_codec = ['-c:v', 'libvpx', '-pix_fmt', 'yuv420p', '-threads', '1']
    else:
        video_codec = ['-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le',
                       '-x265-params', 'pools=1:frame-threads=1:log-level=error', '-bf', '2']
    audio_codec = ['-c:a', 'aac', '-ac', '2'] if avc_aac or stereo_aac or vp8_aac else ['-c:a', 'eac3', '-ac', '6']
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
        f'{picture}size=160x90:rate=12:duration={video_seconds}', '-f', 'lavfi', '-i',
        f'sine=frequency=440:sample_rate=48000:duration={audio_seconds}', *other_audio, *subtitle_source,
        '-map', '0:v', '-map', '1:a', *other_track, *subtitle_track,
        *video_codec, '-g', '24', *audio_codec, str(movie)], check=True)
    if captions:
        cues.unlink()


def write_tail_fixture(movie, output, *, video_tail, captions, background_resume, avc_aac, stereo_aac, vp8_aac):
    """Write the selected tail fixture and record its streams in ``fixture.json``."""
    video_seconds, audio_seconds = (12, 3) if video_tail else (4, 12)
    if background_resume:
        video_seconds = audio_seconds = 25
        avc_aac = True
    make_fixture(movie, video_seconds, audio_seconds, captions=captions,
                 avc_aac=avc_aac, stereo_aac=stereo_aac, vp8_aac=vp8_aac)
    (output / 'fixture.json').write_bytes(subprocess.check_output(
        ['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(movie)]))


class AudioTailSession:
    """Host side of one running audio-tail check: Settings round trip and caption evidence."""

    def __init__(self, emulator, serial, env, output, *, video_tail, captions, background_resume):
        self.emulator, self.serial, self.env, self.output = emulator, serial, env, output
        self.captions, self.background_resume = captions, background_resume
        self.returned = False
        self.captures = {}
        # Caption kinds the activity must prove on screen in its final run.
        self.expected = {'baseline', 'backseek'}
        if video_tail:
            self.expected.update(('saved-tail', 'natural-tail'))
        else:
            self.expected.add('replay')

    def step(self):
        """Handle at most one pending background return and caption request."""
        if self.background_resume and not self.returned:
            self.return_from_background()
        if self.captions:
            self.capture_requested_caption()

    def return_from_background(self):
        """Once the activity has switched away, bring the same paused activity back."""
        marker = read_cache_file(self.emulator, self.serial, self.env, 'background-resume-ready')
        if marker.strip() == b'ready':
            time.sleep(1)
            self.emulator.invoke('-s', self.serial, 'shell', 'am', 'start', '-f', REORDER_TO_FRONT, '-n',
                                 activity_component(ACTIVITY))
            self.returned = True

    def capture_requested_caption(self):
        """Screenshot a requested caption state; acknowledge it once yellow text shows over the video."""
        request = read_cache_json(self.emulator, self.serial, self.env, 'caption-request.json')
        if request is None:
            return
        kind, run_id = request['kind'], request['run']
        if kind not in self.expected or not run_id.isdecimal():
            raise ValueError('Unknown Android caption evidence request')
        if (run_id, kind) in self.captures:
            return
        screenshot = capture_screen(self.emulator, self.serial, self.env)
        image = Image.open(BytesIO(screenshot)).convert('RGB')
        width, height = image.size
        # The activity adds a magenta marker to its player window, so its splash is never sampled.
        marker = image.crop((0, 0, width // 3, height // 4)).get_flattened_data()
        showing_player = sum(r > 245 and 10 < g < 40 and 220 < b < 245 for r, g, b in marker) > 30
        if not showing_player:
            return
        pixels = image.crop((width // 10, height // 3, width * 9 // 10, height * 4 // 5)).get_flattened_data()
        yellow = sum(r > 210 and g > 210 and b < 70 for r, g, b in pixels)
        blue = sum(25 < b < 130 and b > g + 12 and g > r + 5 for r, g, b in pixels)
        (self.output / (kind + '-latest.png')).write_bytes(screenshot)
        if yellow >= 10 and blue >= 100:
            self.captures[(run_id, kind)] = dict(clock=request['clock'], yellow=yellow, blue=blue)
            (self.output / (kind + '.png')).write_bytes(screenshot)
            self.emulator.invoke('-s', self.serial, 'shell', 'run-as', BUNDLE, 'touch',
                                 f'cache/caption-{run_id}-{kind}.done')

    def finish(self, result):
        """Save the activity's result; raise unless it passed with every caption kind proven."""
        (self.output / 'android-result.json').write_text(json.dumps(result, indent=2))
        pixels = {kind: value for (run_id, kind), value in self.captures.items() if run_id == result['run']}
        if self.captions:
            (self.output / 'caption-pixels.json').write_text(json.dumps(pixels, indent=2))
        if not result['success']:
            raise RuntimeError(result['error'])
        if self.captions and set(pixels) != self.expected:
            raise AssertionError('Native captions were not proven wherever the video was active')


def run_audio_tail_checks(output, image=None, model=None, *, video_tail=False, captions=False, startup_control=False,
                          avc_aac=False, stereo_aac=False, vp8_aac=False, background_resume=False, wake_lease=False):
    """Build the audio-tail shell, run its native checks on an owned emulator and save the evidence."""
    if wake_lease:
        startup_control = True
    if video_tail and startup_control:
        raise ValueError('The ordinary startup control compares the forward restore path')
    if background_resume and (video_tail or captions or startup_control or stereo_aac or vp8_aac):
        raise ValueError('Background resume uses its own ordinary H.264/AAC fixture')
    output.mkdir(parents=True, exist_ok=False)
    options, env = manager_android_environment()
    with scratch(ROOT) as workspace:
        project = workspace / 'project'
        assets, sources = write_qa_shell_project(project, ACTIVITY, config_changes=CONFIG_CHANGES)
        assets.mkdir(parents=True)
        write_source_hashes(output, sources)
        write_tail_fixture(assets / 'tail.mkv', output, video_tail=video_tail, captions=captions,
                           background_resume=background_resume, avc_aac=avc_aac, stereo_aac=stereo_aac,
                           vp8_aac=vp8_aac)
        apk = build_debug_apk(project, env, output / 'android-build.log', timeout=300)
        emulator = AndroidEmulator(options['tools.android_sdk'], workspace / ('emulator-' + uuid4().hex),
                                   environment=env, startup_timeout=600, gpu='host')
        record = None
        uninstalled = False
        try:
            record = emulator.start(image or options['android.image'], model or options['android.model'])
            serial = record['serial']
            install_awake(emulator, serial, apk)
            emulator.invoke('-s', serial, 'shell', 'am', 'start', '-n', activity_component(ACTIVITY),
                '--ez', 'video_tail', str(video_tail).lower(), '--ez', 'captions', str(captions).lower(),
                '--ez', 'startup_control', str(startup_control).lower(), '--ez',
                'background_resume', str(background_resume).lower(), '--ez', 'wake_lease', str(wake_lease).lower())
            session = AudioTailSession(emulator, serial, env, output, video_tail=video_tail, captions=captions,
                                       background_resume=background_resume)
            result = wait_for_result(emulator, serial, env, 'audio-tail-result.json', seconds=100,
                                     timeout_message='Android native audio-tail checks timed out',
                                     before_each_read=session.step)
            session.finish(result)
            print(f'Android native playback checks passed. Report: {output / "android-result.json"}', flush=True)
        finally:
            try:
                if record is not None:
                    try:
                        (output / 'android-logcat.txt').write_text(emulator.invoke('-s', record['serial'], 'logcat', '-d'))
                    finally:
                        emulator.invoke('-s', record['serial'], 'uninstall', BUNDLE)
                        uninstalled = True
            finally:
                emulator.cleanup()
                copy_emulator_files(emulator, output, {'removed-lease.json': 'removed-lease.json',
                                                       'emulator.log': 'emulator.log'})
                (output / 'android-cleanup.json').write_text(json.dumps(dict(
                    uninstalled=uninstalled, removed=not emulator.marker.exists())))


def main():
    """Run the Android audio-tail checks from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--image', help='An installed Build Manager Android image')
    parser.add_argument('--model', help='Override the configured emulator hardware profile')
    parser.add_argument('--video-tail', action='store_true', help='Give video an extra nine seconds after both audio tracks end')
    parser.add_argument('--captions', action='store_true', help='Check an embedded cue through and beyond the A/V tail')
    parser.add_argument('--startup-control', action='store_true', help='Measure ordinary video startup before the forward restore')
    parser.add_argument('--background-resume', action='store_true',
                        help='Compare foreground Pause/Play with an ordinary paused switch through Settings')
    parser.add_argument('--wake-lease', action='store_true',
                        help='Check video wake ownership through startup, an audio-only tail, and restoration')
    codecs = parser.add_mutually_exclusive_group()
    codecs.add_argument('--avc-aac', action='store_true', help='Use an H.264/stereo AAC control with the same stream endpoints')
    codecs.add_argument('--stereo-aac', action='store_true', help='Keep HEVC and substitute stereo AAC for 5.1 E-AC-3')
    codecs.add_argument('--vp8-aac', action='store_true', help='Use VP8/stereo AAC with the same stream endpoints')
    args = parser.parse_args()
    run_audio_tail_checks(args.output.resolve(), args.image, args.model, video_tail=args.video_tail,
                          captions=args.captions, startup_control=args.startup_control, avc_aac=args.avc_aac,
                          stereo_aac=args.stereo_aac, vp8_aac=args.vp8_aac, background_resume=args.background_resume,
                          wake_lease=args.wake_lease)


if __name__ == '__main__':
    main()
