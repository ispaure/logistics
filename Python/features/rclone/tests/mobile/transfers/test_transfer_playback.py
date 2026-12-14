"""Synthetic host-bridge acceptance for playing retained Pull and download rows."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
from threading import Event
import unittest
from uuid import uuid4

from commonUtils.testing.stages import TestStage
from commonUtils.archives.zip_access import open_archive
from commonUtils.runtime.resources.local import LocalFiles
from features.rclone.localcrypt.mobile.resources import encrypted_storage
from features.rclone.remote.mobile.cloud_bridge import CloudClient
from features.rclone.mobile.service import native_service
from features.rclone.remote.access import NativeRemoteLocation
from features.rclone.transfers.mobile.transport import sync_copy
from features.rclone.transfers.playback import TransferFiles
from features.rclone.transfers.transfer_options import TransferOptions
from features.video.playback.content import VideoContent
from logistics_build.build_retention import scratch

TEST_STAGE = TestStage.EXTENDED
MIB = 1024 * 1024


def credential_fixture(package):
    with open_archive(package, 'w', password='synthetic-password') as archive:
        archive.writestr('Cloud.txt', '[Cloud]\ntype=memory\n')
        archive.writestr('Secret.txt', '[Secret]\ntype=crypt\nremote=Cloud:encrypted\n'
                         'password=kbLdY_D-MRsrDH6_akD3SfOzlJ0VseUk2jfUrywMSTOLmTrSvFOxCkP94a-Ul-w\n')


class PlaybackRangeRevisionTests(unittest.TestCase):
    def test_source_replaced_after_opening_native_range_is_not_played(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from features.rclone.remote.mobile.download_recovery import NativeRanges
        source = SimpleNamespace(client=Mock(), remote='Cloud', identity='synthetic')
        source.client.request.side_effect = [base64.b64encode(b'old bytes').decode(),
                                            dict(size=MIB, version='replacement')]
        ranges = NativeRanges(source, 'movie.mp4', SimpleNamespace(private=False), None, lambda: None)
        with self.assertRaisesRegex(ValueError, 'source changed'):
            ranges.playback_range(dict(size=MIB, version='original'), 0, 9)
        self.assertIsNone(ranges.pipe)


@unittest.skipUnless(os.getenv('LOGISTICS_REMOTE_BRIDGE'), 'Requires the rebuilt host bridge')
class MobileTransferPlaybackTests(unittest.TestCase):
    def setUp(self):
        from features.video.tests.desktop.video_fixtures import transfer_movie
        self.root = self.enterContext(scratch())
        self.upload = self.root / 'fixture'
        self.upload.mkdir()
        self.movie = transfer_movie(self.upload)
        self.raw = self.movie.read_bytes()
        self.client = CloudClient(library=os.environ['LOGISTICS_REMOTE_BRIDGE'])
        self.addCleanup(self.client.clear)
        package = self.root/'fixture.zip'
        if supplied := os.environ.get('LOGISTICS_TRANSFER_VIDEO_PACKAGE'):
            package = Path(supplied)
        else:
            credential_fixture(package)
        self.client.request('import', package=base64.b64encode(package.read_bytes()).decode(),
                            password='synthetic-password', package_name='fixture.zip', session_only=True)
        self.cloud = native_service(self.client).remotes.open(NativeRemoteLocation('Cloud'))
        self.secret = native_service(self.client).remotes.open(NativeRemoteLocation('Secret'))
        self.addCleanup(self.cloud.close)
        self.addCleanup(self.secret.close)

    def mobile_player(self, member):
        from commonUtils.testing.event_loop import close_loop
        from features.video.playback.mobile.player import MobileVideo
        from mobile.app.application import LogisticsMobile
        LogisticsMobile.storage_root = self.root/'player'
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, app.loop)
        self.addCleanup(app.main_window.close)
        app.cloud_client = self.client
        player = MobileVideo(app, VideoContent(member, member.name))
        self.addCleanup(lambda: app.loop.run_until_complete(player.close()) if not player.closed else None)
        self.assertEqual(player.prepare(), (0, []))
        return player

    def upload_folder(self, source):
        self.client.request('mirror_sync', remote=source.remote, identity=source.identity, path='season',
                            run=uuid4().hex, push=True, decrypted=True, local_path=str(self.upload))

    def test_protected_download_authenticates_stage_and_final_and_lock_revokes_player(self):
        self.upload_folder(self.secret)
        destination = encrypted_storage(self.root/'app', self.client, 'Secret')
        self.addCleanup(destination.close)
        physical = destination.transfer_location('episode.mp4')
        files = TransferFiles(self.secret.check)
        release, held = Event(), Event()
        def report(**values):
            if values['phase'] == 'Transferring' and values['done'] >= 4*MIB and not held.is_set():
                held.set()
                if not release.wait(12):
                    raise TimeoutError('fixture remained held')
        report.transfer_files = files
        with ThreadPoolExecutor(1) as pool:
            from features.rclone.remote.mobile.downloads import RemoteDownload
            request = RemoteDownload(self.secret, 'season/source.mp4', False)
            worker = pool.submit(request.execute, self.client, destination, 'episode.mp4', lambda: False,
                                 report, root=self.root/'app')
            try:
                if not held.wait(5):
                    worker.result(3)
                    self.fail('missing protected checkpoint')
                token, = files.model()['playing_files'].values()
                file = files.select(token)
                self.assertTrue(file.session_only)
                player = self.mobile_player(file)
                self.assertTrue(player.restricted)
                self.assertFalse(physical.exists())
                self.assertEqual(file.local.read_bytes()[:8], b'RCLONE\0\0')
                self.assertNotIn(self.raw[:64], file.local.read_bytes())
                with closing(VideoContent(file, file.name)) as content, content.open() as stream:
                    with self.assertRaises(PermissionError):
                        content.require_external()
                    self.assertEqual(stream.read(1234), self.raw[:1234])
                    file.privacy_gate.lock()
                    self.assertFalse(player.allowed())
                    with self.assertRaises(PermissionError):
                        stream.read(31)
                    with self.assertRaises(PermissionError):
                        content.check_access()
                    self.assertTrue(file.privacy_gate.authorize(file.privacy_gate.revision))
                    stream.seek(8*MIB)
                    self.assertEqual(stream.read(91), self.raw[8*MIB:8*MIB+91])
                    release.set()
                    worker.result(10)
                    files.stop()
                    self.assertTrue(file.published)
                    self.assertIs(player.content.provider, file)
                    self.assertTrue(player.allowed())
                    stream.seek(5*MIB)
                    self.assertEqual(stream.read(83), self.raw[5*MIB:5*MIB+83])
                self.assertNotIn(self.raw[:64], physical.read_bytes())
                self.client.clear()
                with self.assertRaises((OSError, ValueError)):
                    file.entry(file.name)
            finally:
                release.set()

    def test_throttled_workspace_pull_serves_ahead_and_then_local(self):
        self.upload_folder(self.cloud)
        files = TransferFiles(self.cloud.check)
        updates = []
        def progress(**values):
            updates.append(values)
        progress.transfer_files = files
        local = self.root / 'ordinary'
        local.mkdir()
        job = dict(remote='Cloud', identity=self.cloud.identity, prefix='season', crypt=False)
        with ThreadPoolExecutor(1) as pool:
            worker = pool.submit(sync_copy, job, self.client, check=lambda *_: self.cloud.check(),
                                 local_path=lambda: local, push=False, cancelled=lambda: False, progress=progress,
                                 options=TransferOptions(bw_limit=1))
            with files.changed:
                ready = files.changed.wait_for(lambda: bool(files.model()['playing_files']), 7)
            self.assertTrue(ready, updates[-1:])
            file = files.select(files.model()['playing_files']['source.mp4'])
            self.assertFalse(worker.done())
            with closing(VideoContent(file, file.name)) as content, content.open() as stream:
                self.assertEqual(stream.read(64), self.raw[:64])
                self.assertLess(file.prefix, 8*MIB)
                stream.seek(8*MIB)
                self.assertEqual(stream.read(104), self.raw[8*MIB:8*MIB+104])
                self.assertEqual(worker.result(20), 1)
                files.stop()
                self.assertTrue(file.published)
                stream.seek(2*MIB)
                self.assertEqual(stream.read(123), self.raw[2*MIB:2*MIB+123])

    def test_folder_searches_duplicate_names_while_later_member_is_staged(self):
        for directory in ('A', 'B'):
            folder = self.upload/directory
            folder.mkdir()
            for count in range(17):
                (folder/f'{count}.txt').write_text(str(count))
            (folder/'first.mp4').write_bytes(self.raw[:60000])
        self.upload_folder(self.cloud)
        local = self.root/'local'
        local.mkdir()
        files = TransferFiles(self.cloud.check)
        release, held = Event(), Event()
        def progress(**values):
            if any(row['name'] == 'source.mp4' and row['bytes'] >= 4*MIB for row in values.get('active_files', [])):
                if not held.is_set():
                    held.set()
                    if not release.wait(10):
                        raise TimeoutError('fixture remained held')
        progress.transfer_files = files
        from features.rclone.remote.mobile.downloads import RemoteDownload
        request = RemoteDownload(self.cloud, 'season', True)
        with ThreadPoolExecutor(1) as pool:
            worker = pool.submit(request.execute, self.client, LocalFiles(local), 'Saved', lambda: False, progress,
                                 root=self.root/'app', parallel=False)
            try:
                if not held.wait(10):
                    worker.result(2)
                    self.fail('missing folder checkpoint')
                self.assertEqual(files.model()['finished_count'], 36)
                self.assertEqual(len(files.model()['finished_files']), 30)
                files.query = 'first.mp4'
                rows = dict(files.model()['finished_files'])
                self.assertEqual(set(rows), {'A/first.mp4', 'B/first.mp4'})
                file = files.select(rows['B/first.mp4'])
                self.assertFalse(file.published)
                with closing(VideoContent(file, file.name)) as content, content.open() as stream:
                    self.assertEqual(stream.read(30), self.raw[:30])
                    release.set()
                    worker.result(10)
                    self.assertTrue(file.published)
                    stream.seek(500)
                    self.assertEqual(stream.read(30), self.raw[500:530])
                self.assertTrue((local/'Saved/B/first.mp4').is_file())
            finally:
                release.set()
