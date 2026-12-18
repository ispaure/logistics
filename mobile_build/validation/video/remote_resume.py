"""Measure real iOS VLC resume through rclone ranges, with synthetic MKV only."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
from time import monotonic, sleep

from logistics_build.build_retention import scratch
from mobile_build.validation.video.ios_chrome import run_chrome_probe
from features.rclone.remote import executable
from features.rclone.credentials import application_session as session
from features.rclone.remote.resources import RemoteResources
from features.video.playback.content import VideoContent
from features.video.playback.transport import VideoTransport
from tests.support.local_crypt_fixture import crypt_fixture


def write_resume_movie(movie):
    """Write a three-minute constant-bitrate HDR HEVC MKV with a keyframe every two seconds."""
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=12',
        '-t', '180', '-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le',
        '-x265-params', 'pools=1:frame-threads=1:log-level=error:keyint=24:bitrate=1200:vbv-maxrate=1200:vbv-bufsize=1200:colorprim=9:transfer=16:colormatrix=9',
        '-color_primaries', 'bt2020', '-color_trc', 'smpte2084', '-colorspace', 'bt2020nc', str(movie)], check=True)


def delayed_range_reader(read, calls):
    """Wrap ``read_range`` to record each call and add 150 ms plus 2 MiB/s of latency."""
    def measured(offset, count):
        row = dict(offset=offset, count=count, start=monotonic())
        calls.append(row)
        sleep(.15 + count / (2 * 1024 * 1024))
        try:
            return read(offset, count)
        finally:
            row['seconds'] = monotonic() - row['start']
    return measured


def measured_remote(calls):
    """Return a RemoteResources class whose streams record and slow every range read."""
    class MeasuredRemote(RemoteResources):
        @contextmanager
        def open(self, path):
            with super().open(path) as stream:
                stream.read_range = delayed_range_reader(stream.read_range, calls)
                yield stream
    return MeasuredRemote


def write_range_report(output, movie, calls):
    """Save every range read, with start times relative to the first read."""
    output.mkdir(parents=True, exist_ok=True)
    first = min((row['start'] for row in calls), default=0)
    for row in calls:
        row['start'] -= first
    (output / 'ranges.json').write_text(json.dumps(dict(size=movie.stat().st_size, ranges=calls,
        scope='Real rclone alias ranges; 150 ms plus 2 MiB/s simulated delay; no Dropbox account'), indent=2))


def measure_remote_resume(framework, output, *, unknown_duration=False):
    """Resume a delayed rclone-served MKV at two minutes in the chrome probe; check skipped clusters stay unread."""
    binary = executable.get_rclone_path()
    calls = []
    with scratch() as workspace, crypt_fixture(workspace, binary) as fixture:
        movie = fixture.plain / 'resume.mkv'
        write_resume_movie(movie)
        session.remember(fixture.context, dict(session.credentials(fixture.context), Plain=dict(type='alias', remote=str(fixture.plain))))
        provider = measured_remote(calls)(fixture.context, 'Plain', binary=binary)
        content = VideoContent(provider, movie.name)
        transport = VideoTransport(content)
        try:
            run_chrome_probe(framework, output, 'iPhone Duo', hdr=True, resume=120000,
                             movie=movie, url=transport.url, duration=180000, unknown_duration=unknown_duration)
            # This constant-bitrate fixture must leave the middle third unread:
            # initial metadata and the two-minute cue suffice for first frames.
            size = movie.stat().st_size
            assert not any(size / 3 < row['offset'] < size / 2 for row in calls), 'MKV resume scanned the preceding clusters'
        finally:
            transport.close()
            content.close()
            provider.close()
            write_range_report(output, movie, calls)


def main():
    """Run the remote resume measurement from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--framework', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--unknown-duration', action='store_true')
    args = parser.parse_args()
    measure_remote_resume(args.framework.resolve(), args.output.resolve(), unknown_duration=args.unknown_duration)


if __name__ == '__main__':
    main()
