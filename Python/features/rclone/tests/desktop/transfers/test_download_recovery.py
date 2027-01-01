"""Exercise recovery at data, credential, publication and source-version boundaries."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from hashlib import sha256
import multiprocessing
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from commonUtils.testing.stages import TestStage
from features.rclone.transfers import download_recovery as recovery

TEST_STAGE = TestStage.REGRESSION


class Fixture:
    def __init__(self):
        self.data = bytes(range(251)) * 1401
        self.reads = []
        self.version = 'one'

    def stat(self):
        return dict(size=len(self.data), version=self.version, encoded=False,
                    algorithm='sha256', checksum=sha256(self.data).hexdigest())

    def read(self, version, offset, count):
        self.reads.append((offset, count))
        return self.data[offset:offset + count]


def kill_worker(directory, boundary):
    root = Path(directory)
    target = root / 'output.bin'
    queue = recovery.DownloadQueue(root, 'fixture authority', lambda: None)
    save, rename = queue.save, recovery.rename_exclusive
    def checkpoint(job):
        if boundary == 'creation' and job['state'] == 'copying':
            os._exit(73)
        save(job)
    def publish(stage, destination):
        if destination != target and boundary == 'reservation':
            os._exit(73)
        if destination == target and boundary == 'before rename':
            os._exit(73)
        rename(stage, destination)
        if destination == target and boundary == 'after rename':
            os._exit(73)
    with patch.object(queue, 'save', side_effect=checkpoint), patch.object(recovery, 'rename_exclusive', side_effect=publish):
        recovery.recover(queue, {'path': 'source'}, target, Fixture(), check=lambda: None, progress=lambda *_: None)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.target = self.root / 'output.bin'
        self.source = Fixture()
        self.unlocked = True
        self.queue = recovery.DownloadQueue(self.root, 'fixture authority', self.check)
        self.enterContext(patch.object(recovery, 'CHUNK', 65536))

    def check(self):
        if not self.unlocked:
            raise PermissionError('locked')

    def run_copy(self, stop=None):
        def progress(offset, size):
            if offset == stop:
                raise InterruptedError('interruption')
        return recovery.recover(self.queue, {'path': 'source'}, self.target, lambda: self.source,
                                check=self.check, progress=progress)

    def interrupt(self, at=3*65536):
        with self.assertRaises(InterruptedError):
            self.run_copy(at)
        job, = self.queue.jobs()
        self.assertEqual(job['offset'], at)
        self.assertFalse(self.target.exists())
        return job, recovery.stage_path(self.target, job)

    def test_second_interruption_discards_only_uncommitted_tail(self):
        job, stage = self.interrupt()
        with stage.open('ab') as stream:
            stream.write(b'uncommitted tail')
        self.queue = recovery.DownloadQueue(self.root, 'fixture authority', self.check)
        self.source.reads.clear()
        self.interrupt(at=4*65536)
        self.assertEqual(self.source.reads, [(job['offset'], 65536)])
        self.run_copy()
        self.assertEqual(self.target.read_bytes(), self.source.data)
        self.assertEqual(self.queue.jobs(), [])

    def desktop_stream_source(self, stream_factory, retrying):
        from features.rclone.transfers import desktop_download_source

        reader = desktop_download_source.DesktopRanges.__new__(desktop_download_source.DesktopRanges)
        reader.provider, reader.path, reader.http = object(), 'source', None
        reader.retrying = retrying
        reader.selection_check = None
        reader.stat = self.source.stat
        reader.chunk_size = recovery.CHUNK
        self.enterContext(patch.object(desktop_download_source, 'open_rclone_stream', stream_factory))
        self.enterContext(patch.object(desktop_download_source, 'RETRY_DELAYS', (0, 0)))
        return reader

    def test_desktop_automatically_reconnects_from_its_verified_offset(self):
        from features.rclone.transfers.desktop_download_stream import DownloadInterrupted

        starts, retries = [], []
        fixture = self.source
        chunk = recovery.CHUNK

        @contextmanager
        def open_stream(_provider, _path, offset, count, check):
            starts.append((offset, count))
            first = offset == 0

            class Stream:
                position = offset

                def read(self, length):
                    check()
                    if first and self.position >= chunk:
                        raise DownloadInterrupted('Simulated interrupted range')
                    data = fixture.data[self.position:self.position + length]
                    self.position += len(data)
                    return data

                def finish(self):
                    assert self.position == len(fixture.data)

            yield Stream()

        reader = self.desktop_stream_source(open_stream, lambda *event: retries.append(event))
        with patch.object(recovery, '_prefix', wraps=recovery._prefix) as verify:
            recovery.recover(self.queue, {'path': 'source'}, self.target, reader, check=self.check,
                             progress=lambda *_: None)
        length = len(fixture.data)
        self.assertEqual(starts, [(0, length), (chunk, length - chunk)])
        self.assertEqual(retries, [(chunk, length, 1, 0)])
        self.assertEqual([call.args[1] for call in verify.call_args_list], [0, length])
        self.assertEqual(self.target.read_bytes(), fixture.data)
        self.assertEqual(self.queue.jobs(), [])

    def test_desktop_retries_stop_when_cancelled_or_the_source_changes(self):
        from commonUtils.runtime.operations import OperationCancelled
        from features.rclone.transfers.desktop_download_stream import DownloadInterrupted

        fixture = self.source
        chunk = recovery.CHUNK
        for action in ('cancel', 'change'):
            with self.subTest(action=action):
                self.target = self.root / f'{action}.bin'
                fixture.version = 'original'
                opened = []
                cancelled = False

                @contextmanager
                def open_stream(_provider, _path, offset, _count, _check):
                    opened.append(offset)

                    class Stream:
                        position = offset

                        def read(self, count):
                            if self.position == chunk:
                                raise DownloadInterrupted('Simulated interrupted range')
                            self.position += count
                            return fixture.data[offset:offset + count]

                    yield Stream()

                def retrying(*_):
                    nonlocal cancelled
                    if action == 'cancel':
                        cancelled = True
                    else:
                        fixture.version = 'changed'

                def check():
                    if cancelled:
                        raise OperationCancelled()

                reader = self.desktop_stream_source(open_stream, retrying)
                expected = OperationCancelled if action == 'cancel' else ValueError
                with self.assertRaises(expected):
                    recovery.recover(self.queue, {'path': 'source'}, self.target, reader, check=check,
                                     progress=lambda *_: None)
                self.assertEqual(opened, [0])
                job = self.queue.matching({'path': 'source'}, self.target)
                self.assertEqual(job['offset'], chunk)
                self.assertFalse(self.target.exists())

    @unittest.skipUnless(os.name == 'posix', 'requires sparse ftruncate')
    def test_large_checkpoint_resumes_only_the_missing_range(self):
        offset = 100 * 1024**3
        payload = b'final short range'
        size = offset + len(payload)
        prefix_digest = sha256(b'verified sparse fixture prefix')

        for encrypted in (False, True):
            with self.subTest(encrypted=encrypted):
                job, stage = self.interrupt()
                source = dict(size=size, version='large fixture', encoded=encrypted, algorithm='')
                tail = b'@' * 16 + payload if encrypted else payload
                stored_offset = recovery._stored(offset, encrypted)
                with stage.open('r+b') as stream:
                    stream.truncate(stored_offset)
                job.update(offset=offset, source=source, digest=prefix_digest.hexdigest())
                self.queue.save(job)
                self.queue = recovery.DownloadQueue(self.root, 'fixture authority', self.check)

                def hash_sparse_fixture(stream, length, algorithm, check, progress=None):
                    # Stand in for the already hashed sparse prefix. This test verifies the
                    # logical and stored offsets without reading 100 GiB of synthetic zeros.
                    self.assertIn(length, (stored_offset, stored_offset + len(tail)))
                    stream.seek(stored_offset)
                    digest = prefix_digest.copy()
                    if length > stored_offset:
                        saved_tail = stream.read(len(tail))
                        self.assertEqual(saved_tail, tail)
                        digest.update(saved_tail)
                    return digest, None

                progress = []
                with patch.object(recovery, '_prefix', side_effect=hash_sparse_fixture), \
                        patch.object(self.source, 'stat', return_value=source), \
                        patch.object(self.source, 'read', return_value=tail) as read:
                    recovery.recover(self.queue, job['selection'], self.target, self.source, check=self.check,
                                     progress=lambda done, total: progress.append((done, total)), key=job['id'])
                read.assert_called_once_with(source, offset, len(payload))
                self.assertEqual(progress, [(offset, size), (size, size)])
                self.assertEqual(self.target.stat().st_size, stored_offset + len(tail))
                self.assertEqual(self.queue.jobs(), [])
                self.assertFalse(stage.exists())
                self.target.unlink()

    def test_changed_source_partial_and_collision_preserve_user_files(self):
        job, stage = self.interrupt()
        self.source.reads.clear()
        self.source.version = 'replacement'
        with self.assertRaisesRegex(ValueError, 'source version changed'):
            self.run_copy()
        self.source.version = 'one'
        with stage.open('r+b') as stream:
            stream.write(b'X')
        with self.assertRaisesRegex(ValueError, 'contents changed'):
            self.run_copy()
        stage.rename(stage.with_suffix('.moved'))
        stage.write_bytes(b'replacement')
        with self.assertRaisesRegex(ValueError, 'replaced'):
            self.queue.discard(job['id'], self.target)
        self.target.write_bytes(b'user file')
        with self.assertRaises(FileExistsError):
            self.run_copy()
        self.assertEqual(self.target.read_bytes(), b'user file')
        self.assertEqual(stage.read_bytes(), b'replacement')
        self.assertFalse(self.source.reads)

    def test_lock_and_remaining_space_checked_before_read(self):
        job, stage = self.interrupt()
        self.unlocked = False
        with self.assertRaises(PermissionError):
            self.queue.jobs()
        self.unlocked = True
        remaining = len(self.source.data) - job['offset']
        self.source.reads.clear()
        usage = shutil.disk_usage(self.root)
        with patch.object(shutil, 'disk_usage', return_value=usage._replace(free=remaining-1)):
            with self.assertRaisesRegex(OSError, 'free space'):
                self.run_copy()
        self.assertFalse(self.source.reads)
        with patch.object(shutil, 'disk_usage', return_value=usage._replace(free=remaining)):
            self.run_copy()

    def test_crashes_on_both_sides_of_exclusive_publication(self):
        real = recovery.rename_exclusive
        def before_publish(stage, target):
            if target == self.target:
                raise InterruptedError()
            real(stage, target)
        with patch.object(recovery, 'rename_exclusive', side_effect=before_publish):
            with self.assertRaises(InterruptedError):
                self.run_copy()
        self.assertFalse(self.target.exists())
        self.source.reads.clear()
        def published(stage, target):
            real(stage, target)
            raise InterruptedError()
        with patch.object(recovery, 'rename_exclusive', side_effect=published), \
                patch.object(self.source, 'stat', side_effect=FileNotFoundError):
            with self.assertRaises(InterruptedError):
                self.run_copy()
        with patch.object(self.source, 'stat', side_effect=FileNotFoundError):
            self.run_copy()
        self.assertEqual(self.target.read_bytes(), self.source.data)
        self.assertFalse(self.source.reads)
        self.assertEqual(self.queue.jobs(), [])
        self.assertEqual(list(self.root.glob('*.partial')), [])

    def test_interrupted_stage_creation_can_resume_or_discard(self):
        save = self.queue.save
        def before_copy(job):
            if job['state'] == 'copying':
                raise InterruptedError()
            save(job)
        for action in ('discard', 'replace', 'retry'):
            with self.subTest(action=action):
                with patch.object(self.queue, 'save', side_effect=before_copy), self.assertRaises(InterruptedError):
                    self.run_copy()
                job, = self.queue.jobs()
                self.assertEqual((job['state'], job['inode'], job['offset']), ('creating', None, 0))
                self.assertFalse(self.source.reads)
                stage = recovery.stage_path(self.target, job)
                if action == 'retry':
                    self.run_copy()
                    self.assertEqual(self.target.read_bytes(), self.source.data)
                else:
                    if action == 'replace':
                        moved = stage.rename(stage.with_suffix('.moved'))
                        stage.write_bytes(moved.read_bytes())
                        with self.assertRaisesRegex(ValueError, 'replaced'):
                            self.run_copy()
                    self.queue.discard(job['id'], self.target)
                    self.assertEqual(stage.exists(), action == 'replace')
                self.assertFalse(self.queue.jobs())

    def test_content_checksum_blocks_wrong_ranges(self):
        self.source.read = lambda version, offset, count: self.source.data[:count]
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.run_copy()
        self.assertFalse(self.target.exists())

    def test_process_loss_during_creation_and_publication(self):
        for boundary in ('reservation', 'creation', 'before rename', 'after rename'):
            with self.subTest(boundary=boundary):
                process = multiprocessing.get_context('spawn').Process(target=kill_worker, args=(self.root, boundary))
                process.start()
                try:
                    process.join(20)
                    self.assertEqual(process.exitcode, 73)
                finally:
                    if process.is_alive():
                        process.terminate()
                        process.join()
                    process.close()
                self.assertEqual(self.target.exists(), boundary == 'after rename')
                self.source.reads.clear()
                if boundary in ('reservation', 'creation'):
                    self.run_copy()
                else:
                    with patch.object(self.source, 'stat', side_effect=AssertionError('Remote opened during publication')):
                        self.run_copy()
                    self.assertFalse(self.source.reads)
                self.assertEqual(self.target.read_bytes(), self.source.data)
                self.assertFalse(self.queue.jobs())
                self.assertEqual(list(self.root.glob('*.partial')), [])
                self.target.unlink()

    def test_restart_approval_binds_progress_and_serializes_full_copy(self):
        selection = {'path': 'source'}
        job, stage = self.interrupt()
        unsupported = recovery.RestartRequired('Download from byte zero?')
        with patch.object(self.source, 'stat', side_effect=unsupported), self.assertRaisesRegex(
                recovery.RestartRequired, '196,608 verified bytes'):
            self.run_copy()
        def restart(approved, size):
            return self.queue.restart(selection, self.target, approved, size)
        with self.assertRaisesRegex(ValueError, 'Review'), restart(None, len(self.source.data)):
            self.fail('Restart without consent')
        with self.assertRaisesRegex(OSError, 'space'), restart(unsupported.checkpoint, 2**62):
            self.fail('Restart without space')
        self.assertTrue(stage.exists())
        newer, _ = self.interrupt(at=4*65536)
        with self.assertRaisesRegex(ValueError, 'advanced'), restart(unsupported.checkpoint, len(self.source.data)):
            self.fail('Stale restart approval')
        with restart(recovery.RestartRequired().bind(newer).checkpoint, len(self.source.data)):
            self.assertFalse(stage.exists())
            with self.assertRaisesRegex(ValueError, 'Another download'):
                self.run_copy()
        self.assertFalse(self.queue.jobs())

    def test_competing_writer_is_refused_before_fetch(self):
        with self.queue.writer(self.target):
            with self.assertRaisesRegex(ValueError, 'Another download'):
                self.run_copy()
        self.assertFalse(self.source.reads)
