"""Compile production Android video code in a disposable native PiP QA shell."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
import subprocess
from uuid import uuid4

from PIL import Image
from build_manager.android_emulators import AndroidEmulator
from build_manager.retention import lease, remove_tree
from logistics_build.build_retention import owned_scratch, scratch, scratch_location
from mobile_build.validation.video.android_qa_shell import (
    BUNDLE, ROOT, activity_component, build_debug_apk, capture_screen, copy_emulator_files, install_awake,
    manager_android_environment, read_cache_json, wait_for_result, write_qa_shell_project, write_source_hashes)

ACTIVITY = 'VideoPipQAActivity'
# Evidence the fixture requests: one full-screen frame, then PiP frames per subtitle state.
CAPTURE_NAMES = ('fullscreen', 'white', 'yellow', 'back', 'off', 'restored')


def is_pinned_manager_scratch(path):
    """Return whether ``path`` is a Manager-owned scratch workspace pinned by ``.keep``."""
    return scratch_location(path, ROOT) and owned_scratch(path) and (path / '.keep').is_file()


@contextmanager
def retained_workspace(path, *, keep=False):
    """Lease a pinned scratch build for reuse; unpin and remove it afterwards unless ``keep``."""
    if not is_pinned_manager_scratch(path):
        raise ValueError('Reuse requires an explicitly pinned manager scratch workspace.')
    with lease(path):
        if not is_pinned_manager_scratch(path):
            raise ValueError('Retained scratch ownership or pin changed.')
        try:
            yield path
        finally:
            if not keep:
                (path / '.keep').unlink()
                remove_tree(path, ownership_files=('.manager-scratch',))


def write_pip_fixture(assets):
    """Write a solid dark-blue minute-long clip and two timed captions (white, then yellow)."""
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
        'color=c=0x102040:size=640x360:rate=24', '-f', 'lavfi', '-i',
        'anullsrc=channel_layout=mono:sample_rate=44100', '-t', '60', '-threads', '1', '-c:v', 'libx264',
        '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '32k', '-shortest', str(assets / 'fixture.mp4')], check=True)
    (assets / 'captions.srt').write_text('1\n00:00:00,000 --> 00:00:10,000\nFIRST PIP CAPTION\n\n2\n00:00:10,000 --> 00:00:59,000\n<font color="#ffff00">SECOND PIP CAPTION</font>\n')


class PipEvidence:
    """Answers the fixture's capture requests with screenshots and PiP pixel counts."""

    def __init__(self, emulator, serial, env, output):
        self.emulator, self.serial, self.env, self.output = emulator, serial, env, output
        self.observations = {}

    def capture_requested(self):
        """Screenshot a pending capture request; acknowledge it once usable evidence is saved."""
        request = read_cache_json(self.emulator, self.serial, self.env, 'pip-capture.json')
        if request is None:
            return
        name = request['name']
        if name not in CAPTURE_NAMES:
            raise ValueError('Unknown PiP evidence request')
        screen = capture_screen(self.emulator, self.serial, self.env)
        if name == 'fullscreen':
            (self.output / 'fullscreen.png').write_bytes(screen)
            self.acknowledge()
            return
        image = Image.open(BytesIO(screen)).convert('RGB')
        # The fixture has a solid dark blue video plane; bright pixels inside
        # the PiP bounds are VLC's white/yellow subtitle glyphs.
        cropped = image.crop(tuple(request['bounds']))
        pixels = list(cropped.get_flattened_data())
        blue = sum(b > r + 20 and b > g + 10 and b < 150 for r, g, b in pixels)
        # Android briefly covers the resized PiP with an app-icon transition
        # surface. Wait for the actual video plane; white overlay pixels cannot
        # establish subtitle rendering.
        if blue < len(pixels) * .9:
            return
        (self.output / ('pip-' + name + '.png')).write_bytes(screen)
        self.observations[name] = dict(bounds=request['bounds'], clock=request['clock'],
            subtitle_track=request['subtitleTrack'],
            white=sum(r > 180 and g > 180 and b > 180 for r, g, b in pixels),
            yellow=sum(r > 180 and g > 180 and b < 100 for r, g, b in pixels),
            blue=blue)
        (self.output / 'pixels.json').write_text(json.dumps(self.observations, indent=2))
        self.acknowledge()

    def acknowledge(self):
        """Tell the fixture its capture request was answered."""
        self.emulator.invoke('-s', self.serial, 'shell', 'run-as', BUNDLE, 'rm', 'cache/pip-capture.json')
        self.emulator.invoke('-s', self.serial, 'shell', 'run-as', BUNDLE, 'touch', 'cache/pip-capture-done')


def assert_subtitles_rendered(observations, output):
    """Require subtitle glyphs in PiP whenever a track is on, and none once it is off."""
    assert set(observations) == {'white', 'yellow', 'back', 'off', 'restored'}, observations
    assert (output / 'fullscreen.png').is_file()
    for name in ('white', 'back', 'restored'):
        assert observations[name]['white'] > observations['off']['white'] + 10, observations
    assert observations['yellow']['yellow'] > observations['off']['yellow'] + 10, observations
    assert all(value['blue'] > 100 for value in observations.values()), observations


def run_pip_acceptance(output, *, reuse=None, image=None, model=None, software_decode=False, retain_build=False):
    """Build the PiP shell, run it on an owned emulator and verify PiP subtitle pixels."""
    output.mkdir(parents=True, exist_ok=False)
    options, env = manager_android_environment()
    model = model or options['android.model']
    image = image or options['android.image']
    with (scratch(ROOT) if reuse is None else retained_workspace(reuse, keep=retain_build)) as workspace:
        if retain_build:
            (workspace / '.keep').touch()
        (output / 'workspace.json').write_text(json.dumps(dict(workspace=str(workspace), retained=retain_build)))
        (output / 'configuration.json').write_text(json.dumps(dict(image=image, model=model, software_decode=software_decode, gpu='host')))
        project = workspace / 'project'
        assets, sources = write_qa_shell_project(project)
        assets.mkdir(parents=True, exist_ok=True)
        write_source_hashes(output, sources)
        write_pip_fixture(assets)
        apk = build_debug_apk(project, env, output / 'android-build.log', timeout=1200)
        emulator = AndroidEmulator(options['tools.android_sdk'], workspace / ('emulator-' + uuid4().hex), environment=env,
                                   startup_timeout=600, gpu='host')
        record = None
        try:
            record = emulator.start(image, model)
            serial = record['serial']
            install_awake(emulator, serial, apk)
            emulator.invoke('-s', serial, 'shell', 'am', 'start', '-n', activity_component(ACTIVITY),
                            '--ez', 'software_decode', str(software_decode).lower())
            evidence = PipEvidence(emulator, serial, env, output)
            result = wait_for_result(emulator, serial, env, 'video-pip-result.json', seconds=150,
                                     timeout_message='Native Android PiP acceptance timed out',
                                     before_each_read=evidence.capture_requested)
            (output / 'android-result.json').write_text(json.dumps(result, indent=2))
            if not result['success']:
                raise RuntimeError(result['error'])
            assert_subtitles_rendered(evidence.observations, output)
            acceptance = dict(success=True, controls=result['samples'], pixels=evidence.observations)
            (output / 'acceptance.json').write_text(json.dumps(acceptance, indent=2))
            print(json.dumps(acceptance), flush=True)
        finally:
            try:
                if record is not None:
                    (output / 'android-logcat.txt').write_text(emulator.invoke('-s', record['serial'], 'logcat', '-d'))
                    emulator.invoke('-s', record['serial'], 'uninstall', BUNDLE)
            finally:
                emulator.cleanup()
                copy_emulator_files(emulator, output, {'removed-lease.json': 'android-emulator-lease.json',
                                                       'emulator.log': 'android-emulator.log'})
                (output / 'android-cleanup.json').write_text(json.dumps(dict(removed=not emulator.marker.exists())))


def main():
    """Run the Android PiP acceptance from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reuse-workspace', type=Path, help='Explicitly pinned manager scratch build; removed after this run')
    parser.add_argument('--image', help='An already installed manager Android image')
    parser.add_argument('--model', help='Override the configured Android emulator hardware profile')
    parser.add_argument('--software-decode', action='store_true', help='Test-only workaround for virtual MediaCodec stalls')
    parser.add_argument('--retain-build', action='store_true', help='Pin the managed scratch build for an explicit retry; caller owns final removal')
    args = parser.parse_args()
    run_pip_acceptance(args.output.resolve(), reuse=args.reuse_workspace.resolve() if args.reuse_workspace else None,
                       image=args.image, model=args.model, software_decode=args.software_decode,
                       retain_build=args.retain_build)


if __name__ == '__main__':
    main()
