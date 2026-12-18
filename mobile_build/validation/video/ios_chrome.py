"""Compile current iOS video chrome and test it on a disposable simulator.

Uses an explicit existing VLCKit simulator framework; outputs and the simulator
are removed through build_manager even when the probe fails. No personal app or
simulator is modified. Results cover UIKit/decoder behavior, not physical touch.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from dataclasses import dataclass
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from hashlib import sha256
from pathlib import Path
import plistlib
import shutil
import subprocess
import time
from threading import Thread
from uuid import uuid4

from build_manager.apple_simulators import AppleSimulators
from mobile_build.build_support.video_build import install_remux_headers
from logistics_build.build_retention import scratch

ROOT = Path(__file__).resolve().parents[3]
BUNDLE = 'io.github.ispaure.logisticsvideochromeqa'
NATIVE_CHECKS = 'mobile_build/validation/video/native_checks'
# Each focused check replaces the chrome checks: (case flag, native source, scene delegate class).
# The first selected flag wins.
SCENE_CHECKS = (
    ('background_audio', 'video_background_audio_checks.m', 'LGVideoBackgroundAudioChecks'),
    ('subtitle_tail', 'video_duration_tail_checks.m', 'LGVideoDurationTailChecks'),
    ('video_tail', 'video_video_tail_checks.m', 'LGVideoVideoTailChecks'),
    ('audio_tail', 'video_audio_tail_checks.m', 'LGVideoAudioTailChecks'),
    ('seek_recovery', 'video_seek_recovery_checks.m', 'LGVideoSeekRecoveryChecks'),
    ('audio_switch', 'video_audio_switch_checks.m', 'LGVideoAudioSwitchChecks'),
    ('airplay_controls', 'video_airplay_checks.m', 'LGVideoAirPlayChecks'),
)
CHROME_CHECKS = ('video_chrome_checks.m', 'LGVideoChromeChecks')
TONE = 'sine=frequency=440:sample_rate=48000'
SECOND_TONE = 'sine=frequency=880:sample_rate=48000'
HDR10_PARAMETERS = 'hdr10=1:colorprim=9:transfer=16:colormatrix=9'
X265_QUIET = 'pools=1:frame-threads=1:log-level=error'


@dataclass(frozen=True)
class ChromeCase:
    """The options of one video chrome probe run."""

    model: str
    orientation: str = 'portrait'
    hdr: bool = False
    resume: int = 0
    fold: bool = False
    movie: Path | None = None
    url: str | None = None
    duration: int = 30000
    unknown_duration: bool = False
    pause_transitions: bool = False
    pip_controls: bool = False
    pip_subtitles: bool = False
    embedded_subtitles: bool = False
    external_display: bool = False
    airplay_controls: bool = False
    audio_switch: bool = False
    seek_recovery: bool = False
    audio_tail: bool = False
    video_tail: bool = False
    subtitle_tail: bool = False
    background_audio: bool = False
    runtime_version: str | None = None
    inline_subtitles: bool = False
    pip_pause_baseline: bool = False

    def scene_check(self):
        """Return (native source, scene delegate class) of the selected check."""
        return next(((source, delegate) for flag, source, delegate in SCENE_CHECKS if getattr(self, flag)),
                    CHROME_CHECKS)

    @property
    def fixture_name(self):
        """Matroska carries the tail and inline-subtitle fixtures; everything else uses MP4."""
        return 'fixture.mkv' if self.audio_tail or self.video_tail or self.subtitle_tail or self.inline_subtitles else 'fixture.mp4'


def run_chrome_probe(framework, output, model, orientation='portrait', hdr=False, resume=0, fold=False, *,
                     movie=None, url=None, duration=30000, unknown_duration=False, pause_transitions=False,
                     pip_controls=False, pip_subtitles=False, embedded_subtitles=False, external_display=False,
                     airplay_controls=False, audio_switch=False, seek_recovery=False, audio_tail=False,
                     video_tail=False, subtitle_tail=False, background_audio=False, runtime_version=None,
                     inline_subtitles=False, pip_pause_baseline=False, recovery_lease=None):
    """Compile the native chrome checks into a scratch app and run them on an owned simulator."""
    case = ChromeCase(model, orientation, hdr, resume, fold, movie=movie, url=url, duration=duration,
                      unknown_duration=unknown_duration, pause_transitions=pause_transitions,
                      pip_controls=pip_controls, pip_subtitles=pip_subtitles, embedded_subtitles=embedded_subtitles,
                      external_display=external_display, airplay_controls=airplay_controls,
                      audio_switch=audio_switch, seek_recovery=seek_recovery, audio_tail=audio_tail,
                      video_tail=video_tail, subtitle_tail=subtitle_tail, background_audio=background_audio,
                      runtime_version=runtime_version, inline_subtitles=inline_subtitles,
                      pip_pause_baseline=pip_pause_baseline)
    output.mkdir(parents=True, exist_ok=False)
    session = ChromeSimulatorSession(AppleSimulators(), case, output, recovery_lease)
    with scratch(Path(os.environ.get('LOGISTICS_STORAGE_OWNER_ROOT', ROOT))) as workspace:
        app = build_chrome_app(case, framework, workspace, output)
        session.run(app)


# Scratch app

def build_chrome_app(case, framework, workspace, output):
    """Return an ad-hoc signed scratch app with the compiled checks, VLCKit and fixtures."""
    app = workspace / 'Video Chrome QA.app'
    app.mkdir()
    (app / 'Frameworks').mkdir()
    shutil.copytree(framework, app / 'Frameworks/VLCKit.framework', symlinks=True)
    fixture_movie = app / case.fixture_name
    compile_chrome_checks(case, framework, workspace, app, output)
    write_fixture_media(case, workspace, app, fixture_movie)
    record_fixture_streams(case, fixture_movie, output)
    write_info_plist(case, app)
    subprocess.run(['codesign', '--force', '--deep', '--sign', '-', str(app)], check=True, capture_output=True)
    return app


def compile_chrome_checks(case, framework, workspace, app, output):
    """Compile the production controller with the selected native checks; record source hashes."""
    source = workspace / 'main.m'
    controller = ROOT / 'Python/features/video/mobile/ios/VideoPlayer.m'
    checks = ROOT / NATIVE_CHECKS / case.scene_check()[0]
    geometry = ('#define LG_VIDEO_FOLD_QA 1\n' +
                (ROOT / NATIVE_CHECKS / 'video_fold_geometry.m').read_text()) if case.fold else ''
    source.write_text('#import ' + json.dumps(str(controller)) + '\n' + geometry + checks.read_text())
    if case.airplay_controls:
        install_remux_headers(workspace)
    sdk = subprocess.check_output(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], text=True).strip()
    command = ['xcrun', 'clang', '-fobjc-arc', '-fmodules', '-fmodules-cache-path=' + str(workspace / 'modules'),
               '-I', str(checks.parent), '-I', str(framework / 'Headers'), '-I', str(workspace / 'VideoFFmpeg'), '-target', 'arm64-apple-ios17.0-simulator', '-isysroot', sdk, '-I', str(ROOT / 'Python/mobile/platform/ios/native'), '-F', str(framework.parent),
               '-framework', 'UIKit', '-framework', 'AVFoundation', '-framework', 'AVKit', '-framework', 'CoreImage', '-framework', 'CallKit', '-framework', 'VLCKit',
               '-Wl,-rpath,@executable_path/Frameworks', str(source), '-o', str(app / 'VideoChromeQA')]
    result = subprocess.run(command, text=True, capture_output=True)
    (output / 'compile.log').write_text(result.stdout + result.stderr)
    result.check_returncode()
    (output / 'source.json').write_text(json.dumps(dict(model=case.model,
        sources={str(path.relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
                 for path in [*controller.parent.glob('*.m'), checks, ROOT / NATIVE_CHECKS / 'video_pip_checks.m']}), indent=2))


def write_info_plist(case, app):
    """Write the app's Info.plist; QA* keys pass the case options to the native checks."""
    (app / 'Info.plist').write_bytes(plistlib.dumps(dict(CFBundleIdentifier=BUNDLE,
        CFBundleName='Video Chrome QA', QAOrientation=case.orientation, QAHDR=case.hdr, QAResume=case.resume,
        QAFold=case.fold, QAURL=case.url or '', QADuration=case.duration, QAUnknownDuration=case.unknown_duration,
        QAStreamProbe=bool(case.url), QAPauseTransitions=case.pause_transitions, QAPipControls=case.pip_controls,
        QAPipSubtitles=case.pip_subtitles, QAPipEmbedded=case.embedded_subtitles,
        QAPipPauseBaseline=case.pip_pause_baseline, QAExternalDisplay=case.external_display,
        QAInlineSubtitles=case.inline_subtitles, UIBackgroundModes=['audio'],
        NSAppTransportSecurity=dict(NSAllowsLocalNetworking=True),
        CFBundleExecutable='VideoChromeQA', CFBundleVersion='1',
        CFBundleShortVersionString='1.0', CFBundlePackageType='APPL', MinimumOSVersion='17.0',
        UIDeviceFamily=[1, 2], UILaunchScreen={},
        UIApplicationSceneManifest=dict(UIApplicationSupportsMultipleScenes=False, UISceneConfigurations={
            'UIWindowSceneSessionRoleApplication': [dict(UISceneConfigurationName='QA',
                                                         UISceneDelegateClassName=case.scene_check()[1])]}),
        UISupportedInterfaceOrientations=['UIInterfaceOrientationPortrait', 'UIInterfaceOrientationLandscapeLeft',
                                          'UIInterfaceOrientationLandscapeRight'])))


# Fixture media

def write_fixture_media(case, workspace, app, fixture_movie):
    """Write the fixture movie, its caption variants and any extra AirPlay fixtures into the app."""
    if case.pip_subtitles:
        (app / 'captions.srt').write_text('1\n00:00:00,000 --> 00:00:08,000\nFIRST PIP CAPTION\n\n2\n00:00:08,000 --> 00:00:29,000\n<font color="#ffff00">SECOND PIP CAPTION</font>\n')
    if case.background_audio:
        (app / 'captions.srt').write_text('1\n00:00:00,000 --> 00:00:29,000\nLOCAL VIDEO CAPTION\n')
    if case.movie is not None:
        shutil.copyfile(case.movie, fixture_movie)
    else:
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', fixture_picture(case),
                        *fixture_audio_arguments(case), '-t', fixture_seconds(case),
                        '-threads', '1', *video_codec_arguments(case.hdr), str(fixture_movie)], check=True)
    if case.subtitle_tail:
        captions = workspace / 'long.srt'
        captions.write_text('1\n00:00:01,000 --> 00:00:20,000\nLONG CAPTION MUST NOT EXTEND PLAYBACK\n')
        muxed = workspace / 'long-caption.mkv'
        subprocess.run(['ffmpeg', '-v', 'error', '-i', str(fixture_movie), '-i', str(captions),
            '-map', '0', '-map', '1', '-c', 'copy', str(muxed)], check=True)
        shutil.move(muxed, fixture_movie)
    if case.inline_subtitles:
        captions = workspace / 'inline.srt'
        captions.write_text('1\n00:00:00,400 --> 00:00:25,000\n<font color="#ff28cb">Subtitle check\nSecond line</font>\n')
        muxed = workspace / 'inline.mkv'
        subprocess.run(['ffmpeg', '-v', 'error', '-i', str(fixture_movie), '-i', str(captions),
            '-map', '0:v', '-map', '1:s', '-c', 'copy', '-disposition:s:0', 'default', str(muxed)], check=True)
        shutil.move(muxed, fixture_movie)
    if case.embedded_subtitles or case.background_audio:
        muxed = workspace / 'captioned.mp4'
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-i', str(fixture_movie),
            '-i', str(app / 'captions.srt'), '-c:v', 'copy', '-c:a', 'copy', '-c:s', 'mov_text',
            '-disposition:s:0', 'default', str(muxed)], check=True)
        shutil.move(muxed, fixture_movie)
    if case.airplay_controls:
        write_airplay_tail_fixtures(workspace, app)
        write_airplay_caption_fixtures(workspace, app)


def fixture_picture(case):
    """Return the lavfi picture source of the generated fixture."""
    if case.audio_tail:
        return 'testsrc2=size=128x72:rate=12:duration=3'
    if case.pip_subtitles:
        # The picture turns partly red at eight seconds, when the second caption starts.
        return "color=c=0x102040:size=640x360:rate=24,drawbox=w=iw:h=ih/3:c=0xD01020:t=fill:enable='gte(t,8)'"
    if case.inline_subtitles:
        return 'color=c=0x102040:size=640x360:rate=24'
    return 'testsrc2=size=128x72:rate=12'


def fixture_seconds(case):
    """Return the generated fixture's length in seconds, as an ffmpeg argument."""
    return '3' if case.subtitle_tail else '10' if case.audio_tail or case.video_tail else '30'


def fixture_audio_arguments(case):
    """Return the audio inputs, maps and codecs of the generated fixture (none by default)."""
    if case.audio_switch:
        return ['-f', 'lavfi', '-i', TONE, '-f', 'lavfi', '-i', SECOND_TONE,
                '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:a', 'aac', '-ac:a:0', '6',
                '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=fra']
    if case.audio_tail:
        return ['-f', 'lavfi', '-i', TONE + ':duration=10', '-map', '0:v', '-map', '1:a', '-c:a', 'aac']
    if case.video_tail:
        return ['-f', 'lavfi', '-i', TONE + ':duration=3', '-f', 'lavfi', '-i', SECOND_TONE + ':duration=3',
                '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:a', 'eac3', '-ac', '6',
                '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=jpn']
    if case.subtitle_tail:
        return ['-f', 'lavfi', '-i', TONE + ':duration=3', '-c:a', 'aac']
    if case.pip_subtitles:
        return ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-c:a', 'aac']
    if case.airplay_controls or case.background_audio or case.seek_recovery:
        return ['-f', 'lavfi', '-i', TONE, '-c:a', 'aac']
    return []


def video_codec_arguments(hdr):
    """Return 10-bit HDR10 HEVC or 8-bit H.264 encoder arguments."""
    if hdr:
        return ['-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le',
                '-x265-params', X265_QUIET + ':' + HDR10_PARAMETERS,
                '-color_primaries', 'bt2020', '-color_trc', 'smpte2084',
                '-colorspace', 'bt2020nc', '-tag:v', 'hvc1']
    return ['-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p']


def write_airplay_tail_fixtures(workspace, app):
    """Write HEVC clips whose video or audio track ends long before their subtitles."""
    reverse_captions = workspace / 'reverse.srt'
    reverse_captions.write_text('1\n00:00:06,000 --> 00:00:09,000\nVIDEO TAIL CAPTION\n\n2\n00:00:17,000 --> 00:00:40,000\nLONG SUBTITLE TAIL\n')
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=12:duration=18',
        '-f', 'lavfi', '-i', TONE + ':duration=3', '-i', str(reverse_captions),
        '-map', '0:v', '-map', '1:a', '-map', '2:s', '-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le',
        '-g', '24', '-bf', '2', '-x265-params', X265_QUIET,
        '-c:a', 'eac3', '-ac', '6', '-c:s', 'copy', str(app / 'reverse.mkv')], check=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-i', str(app / 'reverse.mkv'),
        '-map', '0', '-c:v', 'copy', '-c:a', 'libopus', '-ac', '2', '-c:s', 'copy',
        str(app / 'reverse-opus.mkv')], check=True)
    tail_captions = workspace / 'tail.srt'
    tail_captions.write_text('1\n00:01:00,000 --> 00:01:05,000\nAUDIO TAIL CAPTION\n\n2\n00:01:29,000 --> 00:01:50,000\nLONG SUBTITLE TAIL\n')
    aac_tail = os.environ.get('LG_TAIL_AAC')
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=12:duration=3',
        '-f', 'lavfi', '-i', TONE + ':duration=90', '-i', str(tail_captions),
        '-map', '0:v', '-map', '1:a', '-map', '2:s', '-c:s', 'copy', '-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le',
        '-g', '24', '-bf', '2', '-x265-params', X265_QUIET,
        '-c:a', 'aac' if aac_tail else 'eac3',
        '-ac', '2' if aac_tail else '6', str(app / 'tail.mkv')], check=True)


def write_airplay_caption_fixtures(workspace, app):
    """Write bilingual SRT/ASS caption clips as HDR HEVC/Opus MKV, H.264 MKV and H.264 MP4."""
    captions = workspace / 'airplay.srt'
    captions.write_text('1\n00:00:00,000 --> 00:00:05,000\nFIRST AIRPLAY CAPTION\n\n'
                        '2\n00:00:11,900 --> 00:00:13,500\n<i>CROSSING AIRPLAY CAPTION</i>\n')
    ass = workspace / 'airplay.ass'
    subprocess.run(['ffmpeg', '-v', 'error', '-i', str(captions), str(ass)], check=True)
    # Fixed groups of eight B-frames put eight leading pictures after each CRA.
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=24000/1001',
        '-f', 'lavfi', '-i', TONE, '-i', str(captions), '-i', str(ass),
        '-map', '0:v', '-map', '1:a', '-map', '2:s', '-map', '3:s', '-t', '19', '-c:v', 'libx265',
        '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le',
        '-x265-params', (X265_QUIET + ':' + HDR10_PARAMETERS + ':'
                         'keyint=144:min-keyint=144:scenecut=0:open-gop=1:bframes=8:b-adapt=0:b-pyramid=1:rc-lookahead=16'),
        '-c:a', 'libopus', '-ac', '6', '-c:s', 'copy', '-metadata:s:s:0', 'language=eng',
        '-metadata:s:s:1', 'language=fra', str(app / 'airplay.mkv')], check=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=24000/1001',
        '-f', 'lavfi', '-i', TONE,
        '-f', 'lavfi', '-i', SECOND_TONE, '-i', str(captions), '-i', str(ass),
        '-map', '0:v', '-map', '1:a', '-map', '2:a', '-map', '3:s', '-map', '4:s', '-t', '19',
        '-c:v', 'libx264', '-preset', 'fast', '-g', '48', '-bf', '2', '-pix_fmt', 'yuv420p',
        '-c:a', 'libopus', '-ac', '6', '-c:s', 'copy',
        '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=fra', '-metadata:s:s:0', 'language=eng',
        '-metadata:s:s:1', 'language=fra', str(app / 'captions.mkv')], check=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-i', str(app / 'captions.mkv'),
        '-map', '0:v', '-map', '0:a', '-map', '0:s', '-c:v', 'copy',
        '-c:a', 'aac', '-c:s', 'mov_text', str(app / 'captions.mp4')], check=True)


def record_fixture_streams(case, fixture_movie, output):
    """Save the fixture's video stream metadata; an HDR fixture must keep its depth and PQ tags."""
    metadata = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_streams', '-of', 'json', str(fixture_movie)], text=True)
    (output / 'fixture.json').write_text(metadata)
    if case.hdr:
        stream = json.loads(metadata)['streams'][0]
        assert (stream['pix_fmt'], stream['color_transfer'], stream['color_primaries']) == (
            'yuv420p10le', 'smpte2084', 'bt2020'), 'HDR fixture lost its depth or color tags'


# Owned simulator

def select_simulator_target(client, model, runtime_version):
    """Return (runtime, device type) for the newest (or the requested) iOS runtime supporting the model."""
    runtimes = json.loads(client.invoke('list', 'runtimes', '--json'))['runtimes']
    supported = sorted((runtime for runtime in runtimes if runtime.get('isAvailable') and runtime['name'].startswith('iOS')
                        and (runtime_version is None or runtime['version'] == runtime_version)),
                       key=lambda runtime: tuple(map(int, runtime['version'].split('.'))), reverse=True)
    target = next(((runtime['identifier'], row['identifier'])
        for runtime in supported for row in runtime['supportedDeviceTypes']
        if model in row['name'] and (model != 'iPhone' or 'Duo' not in row['name'])), None)
    if target is None:
        raise ValueError(f'No installed iOS runtime for {model} ({runtime_version or "latest"})')
    return target


def lifecycle_marker(base, count):
    """Return the name of the probe's nth request file: ``base``, then ``base-1``, ``base-2``…"""
    return base if not count else f'{base}-{count}'


class ChromeSimulatorSession:
    """One owned simulator running the chrome app and answering its lifecycle requests."""

    def __init__(self, client, case, output, recovery_lease):
        self.client, self.case, self.output, self.recovery_lease = client, case, output, recovery_lease
        self.name = 'Build Manager Video Chrome QA ' + uuid4().hex
        self.device = None
        self.simulator = None
        self.result_path = None
        self.hls_server = None
        self.background_count = 0
        self.foreground_count = 0

    def run(self, app):
        """Install and launch the app, then wait for its report; always retire the simulator."""
        try:
            self.create_simulator()
            self.client.invoke('install', self.device, str(app), timeout=120)
            self.client.invoke('launch', self.device, BUNDLE)
            self.result_path = Path(self.client.invoke('get_app_container', self.device, BUNDLE, 'data')) / 'Documents/result.json'
            self.wait_for_report()
        finally:
            self.retire()

    def create_simulator(self):
        """Borrow a shared simulator (or create and boot an owned one), recording its lease for Manager recovery."""
        from logistics_build.simulator_leases import Simulator
        runtime, identifier = select_simulator_target(self.client, self.case.model, self.case.runtime_version)
        self.simulator = Simulator(self.client, self.name, identifier, runtime, purpose='Logistics video chrome')
        self.device = self.simulator.acquire()
        self.name = self.simulator.name
        lease = json.dumps(self.simulator.record(runtime=runtime, model=identifier))
        if self.recovery_lease:
            self.recovery_lease.write_text(lease)
        (self.output / 'lease.json').write_text(lease)
        self.simulator.boot()

    def document(self, name):
        """Return a file beside the result in the app's Documents folder."""
        return self.result_path.with_name(name)

    def wait_for_report(self):
        """Answer lifecycle requests until the checks report; raise unless they passed."""
        deadline = time.monotonic() + (100 if self.case.url or self.case.pip_subtitles else 50)
        while time.monotonic() < deadline:
            if self.case.airplay_controls and self.hls_server is None and self.document('hls-fixtures.json').exists():
                self.serve_hls_fixtures()
            if self.case.pip_subtitles:
                self.drive_pip_lifecycle()
            if self.case.background_audio:
                self.drive_background_audio_lifecycle()
            if self.result_path.exists():
                self.finish()
                return
            time.sleep(.2)
        raise TimeoutError('Video chrome probe did not produce a result')

    def serve_hls_fixtures(self):
        """Serve the app's AirPlay HLS fixtures and keep a decoded copy as evidence."""
        self.hls_server = serve_airplay_fixtures(self.result_path.parent)
        shutil.copyfile(self.document('hls-fixtures.json'), self.output / 'hls-fixtures.json')
        shutil.copytree(self.document('hls'), self.output / 'hls')
        verify_airplay_fragments(self.output)

    def drive_pip_lifecycle(self):
        """Background the app once PiP is ready, then foreground it once when asked."""
        if not self.background_count and self.document('pip-ready.json').exists():
            self.client.invoke('launch', self.device, 'com.apple.Preferences')
            self.background_count += 1
            time.sleep(1)
            self.client.invoke('io', self.device, 'screenshot', str(self.output / 'pip-background.png'))
            self.document('pip-background-ready').touch()
        if not self.foreground_count and self.document('pip-foreground-needed').exists():
            self.client.invoke('launch', self.device, BUNDLE)
            self.foreground_count += 1

    def drive_background_audio_lifecycle(self):
        """Background or foreground the app each time the checks publish the next marker."""
        if self.document(lifecycle_marker('background-ready', self.background_count)).exists():
            self.client.invoke('launch', self.device, 'com.apple.Preferences')
            self.background_count += 1
        if self.document(lifecycle_marker('foreground-ready', self.foreground_count)).exists():
            self.client.invoke('launch', self.device, BUNDLE)
            self.foreground_count += 1

    def finish(self):
        """Save the report and screenshots; raise unless the checks passed."""
        report = json.loads(self.result_path.read_text())
        (self.output / 'result.json').write_text(json.dumps(report, indent=2))
        for screenshot in self.result_path.parent.glob('*.png'):
            shutil.copyfile(screenshot, self.output / screenshot.name)
        if not report['success']:
            raise RuntimeError(report['error'])
        print(json.dumps(dict(success=True, model=self.case.model, samples=len(report['samples']))))

    def retire(self):
        """Stop the HLS server, save progress and logs, then remove the simulator and its lease."""
        if self.hls_server is not None:
            self.hls_server.shutdown()
            self.hls_server.server_close()
        if self.device is None:
            return
        try:
            if self.result_path is not None:
                for name in ('pip-progress.plist', 'progress.json'):
                    if self.document(name).exists():
                        shutil.copyfile(self.document(name), self.output / name)
                logs = self.client.invoke('spawn', self.device, 'log', 'show', '--last', '1m', '--style', 'compact',
                                          '--predicate', 'process == "VideoChromeQA"')
                (self.output / 'native.log').write_text(logs)
        finally:
            self.simulator.release()
            (self.output / 'cleanup.json').write_text(json.dumps(dict(
                simulator_removed=not self.simulator.shared, simulator_returned=self.simulator.shared,
                device=self.device)))
            if self.recovery_lease:
                self.recovery_lease.unlink()


# AirPlay HLS fixtures

def verify_airplay_fragments(output):
    """Decode each native fragment alone, as a receiver does after a seek."""
    checked = []
    for fragment in sorted((output / 'hls').glob('*/*/segment-*.m4s')):
        data = (fragment.parent / 'init.mp4').read_bytes() + fragment.read_bytes()
        result = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-i', 'pipe:0',
                                 '-f', 'null', '-'], input=data, capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError(f'Native fragment failed to decode: {fragment.relative_to(output)}: {result.stderr.decode()}')
        checked.append(str(fragment.relative_to(output)))
    (output / 'fragment-decode.json').write_text(json.dumps(dict(success=True, fragments=checked), indent=2))


def write_hls_playlists(documents, fixtures):
    """Write production master/media playlists and WebVTT segments beside the native fragments."""
    from features.video.playback.mobile.mkv import master_playlist, playlist, webvtt_segment

    for name, metadata in fixtures.items():
        root = documents / 'hls' / name
        audio = {f'audio-{track["id"]}': track for track in metadata['audio']}
        subtitles = {f'text-{track["id"]}': track for track in metadata['text']}
        boundaries = metadata['boundaries']
        (root / 'index.m3u8').write_bytes(master_playlist(audio, subtitles, metadata['defaultAudio'], 2_000_000, metadata['video']))
        for route in ('video', *audio):
            (root / route / 'index.m3u8').write_bytes(playlist(boundaries, 'm4s', initialization=True, end_ms=audio.get(route, {}).get('end_ms')))
        for route in subtitles:
            (root / route / 'index.m3u8').write_bytes(playlist(boundaries, 'vtt'))
            for index, (start, end) in enumerate(zip(boundaries, boundaries[1:])):
                cues = json.loads((root / route / f'segment-{index}.json').read_text())
                (root / route / f'segment-{index}.vtt').write_bytes(webvtt_segment(
                    cues, start, end, timestamp_offset=metadata['subtitleTimestampOffset'], playable_end=boundaries[-1]))


class QuietFileHandler(SimpleHTTPRequestHandler):
    """Static file handler that keeps request logs out of the probe output."""

    def log_message(self, *args):
        pass


def serve_airplay_fixtures(documents):
    """Serve production playlists and native fragments to real simulator AVKit."""
    fixtures = json.loads((documents / 'hls-fixtures.json').read_text())
    write_hls_playlists(documents, fixtures)
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietFileHandler, directory=str(documents / 'hls')))
    Thread(target=server.serve_forever, daemon=True).start()
    (documents / 'hls-urls.json').write_text(json.dumps([
        f'http://127.0.0.1:{server.server_port}/{name}/index.m3u8' for name in fixtures]))
    return server


# Command line

def main():
    """Run one video chrome probe from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--framework', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--recovery-lease', type=Path, help='Owned simulator lease for the Manager cleanup phase.')
    parser.add_argument('--model', choices=('iPhone Duo', 'iPhone', 'iPad'), default='iPhone Duo')
    parser.add_argument('--runtime', help='Use this installed iOS version instead of the newest compatible one.')
    parser.add_argument('--orientation', choices=('portrait', 'landscape'), default='portrait')
    parser.add_argument('--hdr', action='store_true', help='Decode 10-bit BT.2020 PQ HEVC and inspect the native HDR layer.')
    parser.add_argument('--pip-subtitles', action='store_true', help='Exercise composited subtitles, real PiP/background, track-off/on and skip callbacks.')
    parser.add_argument('--pip-pause-baseline', action='store_true',
                        help='Record the settled paused work of the original timer and stop before the regression checks.')
    parser.add_argument('--pip-controls', action='store_true', help='Check live PiP delegate skips, boundaries and lock; no system PiP window.')
    parser.add_argument('--subtitle-tail', action='store_true', help='Check a subtitle cue cannot extend playable A/V duration')
    parser.add_argument('--video-tail', action='store_true', help='Check video-only tails and language selection')
    parser.add_argument('--audio-tail', action='store_true', help='Play/reopen beyond video EOS with a longer real audio track, then return to video.')
    parser.add_argument('--seek-recovery', action='store_true', help='Recover real failed/stopped inputs at a new timeline target without autoplay.')
    parser.add_argument('--audio-switch', action='store_true', help='Check live two-language audio switches, paused intent and cancellation.')
    parser.add_argument('--background-audio', action='store_true', help='Check ordinary local background audio and protected-data lifecycle policy.')
    parser.add_argument('--airplay-controls', action='store_true', help='Check local mute recovery and simulated receiver loading, seeks and route layout.')
    parser.add_argument('--external-display', action='store_true', help='Exercise the live drawable handoff into a synthetic external viewport.')
    parser.add_argument('--inline-subtitles', action='store_true',
                        help='Check embedded SRT geometry through the inline control fade, with optional split panes.')
    parser.add_argument('--pause-transitions', action='store_true', help='Run native Play/Pause/Resume checks in both HDR modes without chrome timing checks.')
    parser.add_argument('--resume', type=int, default=0,
                        help='Resume position in milliseconds. With --audio-tail, check saved-position EOF and Replay.')
    parser.add_argument('--fold', action='store_true', help='Exercise a synthetic horizontal division and lower control deck.')
    parser.add_argument("--embedded-subtitles", action="store_true", help="Test a muxed subtitle track with --pip-subtitles")
    args = parser.parse_args()
    if args.embedded_subtitles and not args.pip_subtitles:
        parser.error("--embedded-subtitles requires --pip-subtitles")
    if args.pip_pause_baseline and not args.pip_subtitles:
        parser.error("--pip-pause-baseline requires --pip-subtitles")
    if args.recovery_lease and args.recovery_lease.exists():
        parser.error("Retire the previous owned simulator before creating a replacement.")
    run_chrome_probe(args.framework.resolve(), args.output.resolve(), args.model, args.orientation, args.hdr,
                     args.resume, args.fold, pause_transitions=args.pause_transitions, pip_controls=args.pip_controls,
                     pip_subtitles=args.pip_subtitles, embedded_subtitles=args.embedded_subtitles,
                     external_display=args.external_display, airplay_controls=args.airplay_controls,
                     audio_switch=args.audio_switch, seek_recovery=args.seek_recovery, audio_tail=args.audio_tail,
                     video_tail=args.video_tail, subtitle_tail=args.subtitle_tail, background_audio=args.background_audio,
                     runtime_version=args.runtime, inline_subtitles=args.inline_subtitles,
                     pip_pause_baseline=args.pip_pause_baseline, recovery_lease=args.recovery_lease)


if __name__ == '__main__':
    main()
