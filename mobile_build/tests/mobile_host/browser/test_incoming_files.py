"""Native ready handoff publication, conflict and recovery contracts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from mobile.system import incoming_files
from mobile.system.incoming_files import consume, inbox_path, start_receiving, valid_name
from mobile_build.validation.file_sharing.incoming import fixture_layout as contract
from services.documents.collection_drive import use_shared_local, _shared_local_roots


class IncomingTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.queue = self.root / 'incoming'
        self.queue.mkdir()
        self.inbox = inbox_path(self.root)

    def delivery(self, name='hello.txt', data=b'hello'):
        path = self.queue / (uuid4().hex + '.ready')
        path.mkdir()
        (path / 'metadata.json').write_text(json.dumps(dict(name=name)))
        (path / 'payload').write_bytes(data)
        return path

    def test_native_handoff_contract_fixtures(self):
        fixture = Path(__file__).with_name('incoming_contract_fixture.json')
        for number, case in enumerate(json.loads(fixture.read_text(encoding='utf-8'))):
            with self.subTest(case=case['case']):
                directory = self.root / str(number)
                queue, inbox = directory / contract.QUEUE_DIRECTORY, directory / 'Files'
                queue.mkdir(parents=True)
                inbox.mkdir()
                (queue / contract.PRODUCER_LOCK).touch()
                retained = {}
                for delivery in case['deliveries']:
                    path = queue / delivery['directory']
                    path.mkdir()
                    files = {contract.PAYLOAD_FILE: delivery['payload'].encode('utf-8')}
                    if 'metadata' in delivery:
                        data = delivery['metadata'].encode('utf-8')
                        files[contract.METADATA_FILE] = data
                        if 'name' in delivery:
                            self.assertEqual(contract.metadata_name(data), delivery['name'])
                        else:
                            with self.assertRaises(ValueError):
                                contract.metadata_name(data)
                    for filename, data in files.items():
                        (path / filename).write_bytes(data)
                    if delivery.get('retained'):
                        retained[path.name] = files

                self.assertEqual(consume(queue, inbox), tuple(case['counts']))
                self.assertEqual({path.name: {item.name: item.read_bytes() for item in path.iterdir()}
                                  for path in queue.iterdir() if path.is_dir()}, retained)
                self.assertTrue((queue / contract.PRODUCER_LOCK).is_file())
                self.assertEqual({path.name: path.read_bytes() for path in inbox.iterdir()},
                                 {name: data.encode('utf-8') for name, data in case['published'].items()})
                if not retained:
                    self.assertEqual(consume(queue, inbox), (0, 0))

    def test_enabled_layout_publishes_to_current_device_provider_without_overwrite(self):
        from mobile.files.local_sources import device_files, PhoneFiles
        from services.documents.phone_storage_paths import _enabled, reserved_phone_name
        from services.documents.migrations.mobile_layout import prepare_android, prepare_layout

        for platform in ('android', 'ios'):
            with self.subTest(platform=platform):
                private = self.root / platform / 'private'
                private.mkdir(parents=True)
                self.addCleanup(_enabled.discard, private)
                if platform == 'ios':
                    documents = self.root / platform / 'Documents'
                    documents.mkdir()
                    use_shared_local(private, documents)
                    self.addCleanup(_shared_local_roots.pop, private, None)
                    prepare_layout(private, documents, ios=True)
                    expected = documents
                else:
                    prepare_android(private)
                    expected = private / 'Files'
                original = expected / 'été.txt'
                original.write_bytes(b'original\r\n\n')
                self.delivery(name=original.name, data=b'incoming\n\n')
                self.assertEqual(inbox_path(private), expected)
                self.assertEqual(consume(self.queue, inbox_path(private), reserved=reserved_phone_name), (1, 0))
                provider = device_files(private)
                self.assertIsInstance(provider, PhoneFiles)
                self.assertEqual(provider.root, expected)
                self.assertEqual({row['name'] for row in provider.list()}, {'été.txt', 'été (1).txt'})
                self.assertEqual(original.read_bytes(), b'original\r\n\n')
                self.assertEqual((provider.root / 'été (1).txt').read_bytes(), b'incoming\n\n')
                self.assertFalse((expected / 'Received Files').exists())
                self.assertEqual(consume(self.queue, inbox_path(private), reserved=reserved_phone_name), (0, 0))

    def test_existing_user_file_is_never_overwritten(self):
        (self.inbox / 'hello.txt').write_bytes(b'user data')
        self.delivery()
        self.assertEqual(consume(self.queue, self.inbox), (1, 0))
        self.assertEqual((self.inbox / 'hello.txt').read_bytes(), b'user data')
        self.assertEqual((self.inbox / 'hello (1).txt').read_bytes(), b'hello')

    def test_unready_and_invalid_records_are_preserved(self):
        partial = self.queue / (uuid4().hex + '.partial')
        partial.mkdir()
        bad = self.delivery(name='../escape')
        self.assertEqual(consume(self.queue, self.inbox), (0, 1))
        self.assertTrue(partial.exists())
        self.assertTrue(bad.exists())
        self.assertEqual(list(self.inbox.iterdir()), [])

    def test_symlinked_payload_metadata_destination_and_queue_are_rejected(self):
        outside = self.root / 'outside'
        outside.write_bytes(b'do not modify')
        delivery = self.delivery()
        (delivery / 'payload').unlink()
        (delivery / 'payload').symlink_to(outside)
        self.assertEqual(consume(self.queue, self.inbox), (0, 1))
        self.assertEqual(outside.read_bytes(), b'do not modify')
        linked = self.root / 'linked'
        linked.symlink_to(self.queue, target_is_directory=True)
        with self.assertRaises(ValueError):
            consume(linked, self.inbox)

    def test_partial_copy_failure_retains_ready_source_and_cleans_temporary(self):
        delivery = self.delivery()
        with patch('mobile.system.incoming_files.shutil.copyfileobj', side_effect=OSError('full')):
            self.assertEqual(consume(self.queue, self.inbox), (0, 1))
        self.assertEqual((delivery / 'payload').read_bytes(), b'hello')
        self.assertEqual(list(self.inbox.iterdir()), [])
        self.assertEqual(consume(self.queue, self.inbox), (1, 0))

    def test_interrupted_publication_retries_without_a_duplicate(self):
        delivery = self.delivery()
        with patch('mobile.system.incoming_files.shutil.rmtree', side_effect=OSError('interrupted')):
            self.assertEqual(consume(self.queue, self.inbox), (0, 1))
        self.assertEqual(consume(self.queue, self.inbox), (1, 0))
        self.assertEqual([p.name for p in self.inbox.iterdir()], ['hello.txt'])
        self.assertFalse(delivery.exists())

    def test_changed_destination_after_interruption_preserves_both_copies(self):
        delivery = self.delivery()
        (delivery / 'receipt.json').write_text(json.dumps(dict(name='hello.txt',
            sha256=sha256(b'hello').hexdigest(), size=5)))
        (self.inbox / 'hello.txt').write_bytes(b'changed')
        self.assertEqual(consume(self.queue, self.inbox), (0, 1))
        self.assertEqual((self.inbox / 'hello.txt').read_bytes(), b'changed')
        self.assertTrue(delivery.exists())

    def test_limits_hostile_names_and_oversized_unknown_streams(self):
        for name in ('', '.', '..', '/absolute', 'a/b', 'a\\b', 'a\0b', 'a\nb', 'x' * 241):
            with self.assertRaises(ValueError):
                valid_name(name)
        delivery = self.delivery(data=b'123456')
        with patch('mobile.system.incoming_files.MAX_FILE', 5):
            self.assertEqual(consume(self.queue, self.inbox), (0, 1))
        self.assertTrue(delivery.exists())

    def test_ios_inbox_is_sibling_of_shared_local(self):
        documents = self.root / 'Documents'
        private = self.root / 'Private'
        use_shared_local(private, documents)
        self.addCleanup(_shared_local_roots.pop, private, None)
        self.assertEqual(inbox_path(private), documents / 'Received Files')

    def test_existing_workspace_named_inbox_is_not_replaced(self):
        from mobile.workspaces.folder_choices import FolderDiscoverySnapshot, discover_folder_choices
        folder = self.root / 'LocalFiles/Received Files'
        folder.mkdir(parents=True)
        (folder / 'keep.txt').write_bytes(b'existing workspace')
        snapshot = FolderDiscoverySnapshot(self.root, {}, (), (), (), {})
        choices = discover_folder_choices(snapshot).choices
        self.assertEqual(choices['Received Files']['kind'], 'local')
        self.assertEqual(choices['Received Files (received)']['kind'], 'inbox')
        self.assertEqual((folder / 'keep.txt').read_bytes(), b'existing workspace')

    def test_stale_destination_temporary_is_recovered(self):
        delivery = self.delivery()
        (self.inbox / ('.incoming-' + delivery.name)).write_bytes(b'incomplete')
        self.assertEqual(consume(self.queue, self.inbox), (1, 0))
        self.assertEqual([p.name for p in self.inbox.iterdir()], ['hello.txt'])

    def test_failed_delivery_waits_for_restart_instead_of_recopying_every_poll(self):
        delivery = self.delivery(name='../escape')
        failed = set()
        self.assertEqual(consume(self.queue, self.inbox, failed_deliveries=failed), (0, 1))
        self.assertIn(delivery.name, failed)
        self.assertEqual(consume(self.queue, self.inbox, failed_deliveries=failed), (0, 0))
        self.assertEqual(consume(self.queue, self.inbox), (0, 1))

    def test_native_failure_marker_is_reported_once(self):
        (self.queue / 'failed').write_text('failed')
        self.assertEqual(consume(self.queue, self.inbox), (0, 1))
        self.assertEqual(consume(self.queue, self.inbox), (0, 0))

    def test_long_unicode_duplicate_names_fit_filesystem_limit(self):
        name = 'é' * 115 + '.txt'
        self.delivery(name=name)
        self.delivery(name=name)
        self.assertEqual(consume(self.queue, self.inbox), (2, 0))
        self.assertTrue(all(len(p.name.encode('utf-8')) <= 240 for p in self.inbox.iterdir()))

    def test_abandoned_partial_expires_without_removing_a_recent_copy(self):
        import time
        old = self.queue / (uuid4().hex + '.partial')
        recent = self.queue / (uuid4().hex + '.partial')
        old.mkdir()
        recent.mkdir()
        then = time.time() - 25 * 60 * 60
        os.utime(old, (then, then))
        self.assertEqual(consume(self.queue, self.inbox), (0, 0))
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())

    def test_inbox_is_browsable_through_normal_android_file_roots(self):
        from mobile.app.application import LogisticsMobile
        LogisticsMobile.storage_root = self.root
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, app.loop)
        self.addCleanup(app.main_window.close)
        self.delivery()
        consume(self.queue, self.inbox)
        app.loop.run_until_complete(app.show_files(location=('Received Files', '')))
        self.assertEqual(app.file_provider.root, self.inbox)
        self.assertEqual([row['name'] for row in app.file_rows.values()], ['hello.txt'])

    def receiver_host(self):
        view = object()
        return SimpleNamespace(
            loop=asyncio.get_running_loop(), private_root=self.root, active_host=True,
            incoming_status='unchanged', body=view, files_view=view,
            file_provider=SimpleNamespace(root=self.inbox), browse_files=AsyncMock(),
            incoming_notice=SimpleNamespace(text='', style=SimpleNamespace(display='none')),
        )

    def test_cancelled_receiver_waiting_for_mutation_lock_never_enters_batch(self):
        delivery = self.delivery()

        async def exercise():
            host = self.receiver_host()
            waiting = asyncio.Event()
            release, unlocked = Event(), asyncio.Event()

            @contextmanager
            def lock():
                host.loop.call_soon_threadsafe(waiting.set)
                try:
                    if not release.wait(5):
                        raise TimeoutError('Test lock was not released')
                    yield
                finally:
                    host.loop.call_soon_threadsafe(unlocked.set)

            with patch.object(incoming_files, 'native_queues', return_value=(self.queue,)), \
                 patch('commonUtils.persistence.publication.mutation_lock', lock()), \
                 patch.object(incoming_files, 'inbox_path', return_value=self.inbox) as initialize:
                start_receiving(host)
                try:
                    await asyncio.wait_for(waiting.wait(), 2)
                    host.incoming_task.cancel()
                    await asyncio.sleep(0)
                    waiting_on_worker = not host.incoming_task.done()
                finally:
                    release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(host.incoming_task, 2)
                await asyncio.wait_for(unlocked.wait(), 2)
                self.assertTrue(waiting_on_worker)
                initialize.assert_not_called()

        asyncio.run(exercise())
        self.assertTrue(delivery.exists())
        self.assertEqual(list(self.inbox.iterdir()), [])

    def test_cancelled_receiver_finishes_admitted_publication_before_retiring(self):
        delivery = self.delivery()
        copy = incoming_files.shutil.copyfileobj

        async def exercise():
            host = self.receiver_host()
            started, successor_done = asyncio.Event(), asyncio.Event()
            release = Event()

            def copy_after_cancel(*args):
                host.loop.call_soon_threadsafe(started.set)
                if not release.wait(5):
                    raise TimeoutError('Test copy was not released')
                return copy(*args)

            with patch.object(incoming_files, 'native_queues', return_value=(self.queue,)), \
                 patch.object(incoming_files.shutil, 'copyfileobj', side_effect=copy_after_cancel):
                start_receiving(host)
                try:
                    await asyncio.wait_for(started.wait(), 2)
                    self.assertTrue((delivery / 'receipt.json').is_file())
                    host.active_host = False
                    host.incoming_task.cancel('initial')
                    await asyncio.sleep(0)
                    host.incoming_task.cancel('repeated')
                    await asyncio.sleep(0)
                    waiting_on_worker = not host.incoming_task.done()
                finally:
                    release.set()
                with self.assertRaisesRegex(asyncio.CancelledError, '^initial$'):
                    await asyncio.wait_for(host.incoming_task, 2)
                self.assertTrue(waiting_on_worker)

            self.assertFalse(delivery.exists())
            self.assertEqual(host.incoming_status, 'unchanged')
            self.assertEqual(host.incoming_notice.style.display, 'none')
            host.browse_files.assert_not_awaited()
            successor = self.receiver_host()
            outcomes = []

            def record_consume(*args, **kwargs):
                result = consume(*args, **kwargs)
                outcomes.append(result)
                host.loop.call_soon_threadsafe(successor_done.set)
                return result

            with patch.object(incoming_files, 'native_queues', return_value=(self.queue,)), \
                 patch.object(incoming_files, 'consume', side_effect=record_consume):
                start_receiving(successor)
                try:
                    await asyncio.wait_for(successor_done.wait(), 2)
                finally:
                    successor.incoming_task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(successor.incoming_task, 2)
            self.assertEqual(outcomes, [(0, 0)])

        asyncio.run(exercise())
        self.assertEqual([(p.name, p.read_bytes()) for p in self.inbox.iterdir()], [('hello.txt', b'hello')])

    def test_late_storage_error_does_not_publish_to_inactive_receiver(self):
        async def exercise():
            host = self.receiver_host()
            started, release = asyncio.Event(), Event()

            def fail_after_reset(*args, **kwargs):
                host.loop.call_soon_threadsafe(started.set)
                if not release.wait(5):
                    raise TimeoutError('Test consume was not released')
                raise OSError('Storage unavailable')

            with patch.object(incoming_files, 'native_queues', return_value=(self.queue,)), \
                 patch.object(incoming_files, 'consume', side_effect=fail_after_reset):
                start_receiving(host)
                try:
                    await asyncio.wait_for(started.wait(), 2)
                    host.active_host = False
                    host._reset_scheduled = True
                finally:
                    release.set()
                await asyncio.wait_for(host.incoming_task, 4)
            self.assertEqual(host.incoming_status, 'unchanged')

        asyncio.run(exercise())
