"""Play a generated fast-start MP4 across a transfer's publication boundary."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection, IncompleteRead
import os
import shutil
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from commonUtils.runtime.resources.selection import ResourceChoice
from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from features.rclone.transfers.download_recovery import DownloadQueue, recover
from features.rclone.transfers.playback import TransferFiles
from features.video.playback.content import VideoContent
from features.video.playback.transport import VideoTransport
from logistics_build.build_retention import scratch
from features.video.tests.desktop.video_fixtures import transfer_movie

TEST_STAGE = TestStage.EXTENDED
MIB = 1024 * 1024


def get(url, start, count):
    url = urlsplit(url)
    with closing(HTTPConnection(url.hostname, url.port, timeout=12)) as connection:
        connection.request('GET', url.path, headers={'Range': f'bytes={start}-{start + count - 1}'})
        reply = connection.getresponse()
        if reply.status != 206:
            raise AssertionError(reply.status)
        return reply.read()


class HeldSource:
    chunk_size = MIB

    def __init__(self, raw):
        self.raw = raw
        self.version = dict(size=len(raw), encoded=False, version='fixture', algorithm='sha256',
                            checksum=sha256(raw).hexdigest())
        self.held, self.release = Event(), Event()
        self.remote_reads = []
        self.online = True

    def stat(self):
        return dict(self.version)

    def read(self, version, offset, count):
        if offset == 2 * MIB:
            self.held.set()
            if not self.release.wait(25):
                raise TimeoutError('Fixture writer timed out.')
        return self.raw[offset:offset + count]

    def playback_range(self, version, offset, count):
        if not self.online or version != self.version:
            raise ValueError('Source changed or disconnected.')
        self.remote_reads.append(offset)
        return self.raw[offset:offset + count]


class TransferVideoTests(QtTestCase):
    def test_real_player_keeps_decoder_and_tracks_when_paused_or_playing(self):
        from features.video.playback.desktop.player import VideoWindow
        from features.video.tests.desktop.decoder_fixtures import headless_vlc_playback
        if not shutil.which('ffmpeg'):
            self.skipTest('FFmpeg fixture generator required')
        with scratch() as root, patch('commonUtils.filesystem.storage.cache_directory', return_value=root / 'cache'):
            raw = transfer_movie(root).read_bytes()
            for paused in (False, True):
                with self.subTest(paused=paused), ThreadPoolExecutor(1) as pool:
                    source = HeldSource(raw)
                    files = TransferFiles(lambda: None)
                    member = files.member('Season/Episode.mp4', len(raw), SimpleNamespace())
                    target = root / f'episode-{paused}.mp4'
                    future = pool.submit(recover, DownloadQueue(root, ['synthetic'], lambda: None), {},
                        target, source, check=lambda: None, progress=lambda *args: None, playback=member)
                    window = None
                    try:
                        self.assertTrue(source.held.wait(8))
                        self.assertEqual(files.select(files.model()['playing_files'][member.name]), member)
                        window = VideoWindow(ResourceChoice(member, member.name), backend_factory=headless_vlc_playback)
                        window.show()
                        self.wait_until(lambda: window.have_frame and window.player.position() > 250, timeout=12,
                                        message=lambda: window.status.text())
                        decoder, url = window.player.native, window.transport.url
                        # Exercise a real native track selection and an uncopied range.
                        tracks = decoder.audio_get_track_description()
                        positive = [key for key, _ in tracks if key >= 0]
                        self.assertGreaterEqual(len(positive), 2)
                        decoder.audio_set_track(positive[-1])
                        window.seek_to(14000)
                        self.wait_until(lambda: window.player.position() >= 13500 and window.have_frame, timeout=10)
                        self.assertTrue(any(offset >= 2 * MIB for offset in source.remote_reads))
                        if paused:
                            window.pause_requested()
                            self.wait_until(lambda: not window.requested_play)
                        position = window.player.position()
                        source.release.set()
                        self.wait_until(future.done, timeout=10)
                        self.assertEqual(future.result(), target)
                        files.stop()
                        source.online = False
                        self.assertEqual(get(url, len(raw) - 100, 100), raw[-100:])
                        self.assertIs(decoder, window.player.native)
                        self.assertEqual(url, window.transport.url)
                        self.assertEqual(decoder.audio_get_track(), positive[-1])
                        self.assertEqual(window.requested_play, not paused)
                        if paused:
                            self.assertLess(abs(window.player.position() - position), 220)
                        else:
                            self.wait_until(lambda: window.player.position() > position + 200)
                        window.seek_to(1500)
                        self.wait_until(lambda: 1100 <= window.player.position() <= 2400)
                    finally:
                        source.release.set()
                        if window is not None:
                            window.close()

    def test_waiting_read_is_superseded_and_closing_player_keeps_copy_running(self):
        raw = (b'\0\0\0\x18ftypisom' + bytes(12) + b'\0\0\0\x10moov' + bytes(8)).ljust(5 * MIB, b'x')
        with scratch() as root, ThreadPoolExecutor(2) as pool:
            source = HeldSource(raw)
            source.playback_range = None
            files = TransferFiles(lambda: None)
            member = files.member('Episode.mp4', len(raw), SimpleNamespace())
            future = pool.submit(recover, DownloadQueue(root, ['test'], lambda: None), {}, root/'saved.mp4',
                source, check=lambda: None, progress=lambda *args: None, playback=member)
            try:
                self.assertTrue(source.held.wait(5))
                waiting = Event()
                with closing(VideoContent(member, member.name)) as content, closing(VideoTransport(content,
                        waiting=lambda token, active: waiting.set() if active else None)) as transport:
                    ahead = pool.submit(get, transport.url, 4 * MIB, 17)
                    self.assertTrue(waiting.wait(5))
                    self.assertEqual(get(transport.url, 64, 17), raw[64:81])
                    with self.assertRaises(IncompleteRead):
                        ahead.result(4)
                self.assertFalse(future.done())
            finally:
                source.release.set()
            future.result(5)
            self.assertTrue(member.published)
            self.assertEqual((root/'saved.mp4').read_bytes(), raw)

    def test_cancel_then_resume_retires_waiting_reader_and_preserves_published_file(self):
        from commonUtils.runtime.operations import OperationCancelled, check_cancelled
        raw = (b'\0\0\0\x18ftypisom' + bytes(12) + b'\0\0\0\x10moov' + bytes(8)).ljust(5 * MIB, b'x')
        with scratch() as root, ThreadPoolExecutor(2) as pool:
            source = HeldSource(raw)
            source.playback_range = None
            queue = DownloadQueue(root, ['retry-test'], lambda: None)
            first = TransferFiles(lambda: None)
            earlier = root/'earlier.mp4'
            earlier.write_bytes(raw[:512])
            complete = first.member(earlier.name, 512, SimpleNamespace())
            complete.ready(earlier, earlier.stat(), published=True)
            pending = first.member('episode.mp4', len(raw), SimpleNamespace())
            cancelled = Event()
            target = root/'episode.mp4'
            writer = pool.submit(recover, queue, {}, target, source, check=lambda: check_cancelled(cancelled.is_set),
                                 progress=lambda *_: None, playback=pending)
            try:
                self.assertTrue(source.held.wait(5))
                waiting = Event()
                with closing(VideoContent(pending, pending.name)) as content, closing(VideoTransport(content,
                        waiting=lambda token, active: waiting.set() if active else None)) as transport:
                    ahead = pool.submit(get, transport.url, 4*MIB, 97)
                    self.assertTrue(waiting.wait(5))
                    cancelled.set()
                    source.release.set()
                    with self.assertRaises(OperationCancelled):
                        writer.result(5)
                    first.stop()
                    with self.assertRaises(IncompleteRead):
                        ahead.result(5)
                self.assertFalse(target.exists())
                self.assertEqual(first.select(complete.token).read(0, 100), raw[:100])
                saved = queue.matching({}, target)
                self.assertEqual(saved['offset'], 2*MIB)
                retry = TransferFiles(lambda: None)
                member = retry.member(pending.name, len(raw), SimpleNamespace())
                recover(queue, {}, target, source, key=saved['id'], check=lambda: None,
                        progress=lambda *_: None, playback=member)
                self.assertTrue(member.published)
                self.assertNotEqual(member.token, pending.token)
                pending.ready(target, target.stat(), published=True)
                self.assertFalse(pending.published)
                with self.assertRaises(PermissionError):
                    first.select(pending.token)
                self.assertEqual(member.read(4*MIB, 97), raw[4*MIB:4*MIB+97])
            finally:
                source.release.set()

    def test_selected_copyto_publishes_under_changed_destination_name(self):
        from features.rclone.remote.executable import get_rclone_path
        from features.rclone.remote.resources import RemoteResources
        from features.rclone.transfers.remote_download import download_remote_item
        binary = get_rclone_path()
        if not binary.is_file():
            self.skipTest('Pinned rclone required')
        with scratch() as root:
            source = root/'source'
            source.mkdir()
            (source/'season').mkdir()
            movie = source/'season'/'episode.mp4'
            movie.write_bytes(b'generated finished fixture')
            config = root/'test.conf'
            config.write_text(f'[Fixture]\ntype = alias\nremote = {source}\n')
            provider = RemoteResources(config, 'Fixture', binary=binary)
            self.addCleanup(provider.close)
            files = TransferFiles(provider.check)
            target = root/'renamed.mp4'
            download_remote_item(provider, 'season/episode.mp4', target, cancelled=lambda: False,
                                 recoverable=False, listing=files)
            files.stop()
            name, token = files.model()['finished_files'][0]
            self.assertEqual(name, 'season/episode.mp4')
            member = files.select(token)
            self.assertEqual(member.local, target)
            movie.unlink()
            with closing(VideoContent(member, name)) as content, content.open() as stream:
                self.assertEqual(stream.read(), b'generated finished fixture')

    def test_real_desktop_workspace_pull_retains_all_matches(self):
        from commonUtils.ui.tasks.process_progress import _windows
        from features.rclone.remote.executable import get_rclone_path
        from features.rclone.transfers.sync import rclone_sync
        binary = get_rclone_path()
        if not binary.is_file() or not shutil.which('ffmpeg'):
            self.skipTest('Pinned rclone and FFmpeg required')
        # Local aliases can clone a file instantly, bypassing the throttled reader.
        with scratch() as root, patch.dict(os.environ, RCLONE_DISABLE='Copy'):
            source, destination = root/'remote', root/'local'
            source.mkdir()
            destination.mkdir()
            for season in ('A', 'B'):
                (source/season).mkdir()
                for n in range(18):
                    (source/season/f'{n:02}.txt').write_text(str(n))
            transfer_movie(root).rename(source/'movie.mp4')
            config = root/'test.conf'
            config.write_text(f'[Fixture]\ntype = alias\nremote = {source}\n')
            self.assertTrue(rclone_sync('Fixture:', destination, config_path=config, executable_path=binary,
                                       playback_config=config, bw_limit=1))
            window = _windows[-1]
            try:
                files = window.transfer_files.files
                self.wait_until(lambda: 'movie.mp4' in files.model()['playing_files'], timeout=12,
                                message=lambda: repr((files.model(), window.log.toPlainText()[:4500], window.log.toPlainText()[-2600:])))
                self.assertTrue(window.busy)
                member = files.select(files.model()['playing_files']['movie.mp4'])
                with closing(VideoContent(member, member.name)) as content, closing(VideoTransport(content)) as transport:
                    expected = (source/'movie.mp4').read_bytes()
                    self.assertEqual(get(transport.url, 8 * MIB, 95), expected[8 * MIB:8 * MIB + 95])
                    self.wait_until(lambda: files.stopped, timeout=30, message=lambda: window.log.toPlainText()[-2000:])
                    self.assertTrue(member.published)
                    self.assertEqual(files.model()['finished_count'], 37)
                    controls = window.transfer_files
                    controls.refresh()
                    self.assertEqual(controls.finished.count(), 30)
                    controls.next.click()
                    self.assertEqual(controls.finished.count(), 7)
                    controls.search.setText('17.txt')
                    self.assertEqual({n for n, _ in files.model()['finished_files']}, {'A/17.txt', 'B/17.txt'})
                    (source/'movie.mp4').unlink()
                    self.assertEqual(get(transport.url, 200, 95), expected[200:295])
            finally:
                if window.busy:
                    window.runner.cancel()
                    self.wait_until(lambda: not window.busy)
                window.close()
