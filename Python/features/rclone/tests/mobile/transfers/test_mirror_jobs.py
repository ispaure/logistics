"""Publication recovery, push conflicts and ciphertext-only mapping records."""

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
import os
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from features.rclone.transfers.mobile.jobs import MirrorJobs
from mobile_build.tests.support.mirror import MirrorClient


class MirrorJobTests(unittest.TestCase):
    def test_push_batches_cleanup_names_without_directory_validation(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Secret', 'private')
            for i in range(300):
                (store.target(job) / f'Folder{i}').mkdir()
            original = client.request
            batches = []
            def request(action, **values):
                if action == 'crypt_paths':
                    batches.append(values['entries'])
                    return [entry['path'] for entry in values['entries']]
                return original(action, **values)
            with patch.object(client, 'request', side_effect=request):
                store.execute_push(job['id'], client)
            # Push uploads ciphertext as-is; directory names are not decoded.
            self.assertFalse(any(entry['directory'] for batch in batches for entry in batch))
            self.assertTrue(all(len(batch) <= 256 for batch in batches))

    def test_missing_final_progress_does_not_turn_successful_pull_into_failure(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            phases = []
            with patch('features.rclone.transfers.mobile.transport.mirror_progress',
                       side_effect=ValueError('Progress unavailable')), \
                    patch.object(store, 'inspect', side_effect=AssertionError('Readable Pull must not inventory the tree')):
                job, _ = store.create(client, 'Remote', 'folder',
                                      progress=lambda **values: phases.append(values['phase']))
            self.assertEqual(phases[0], 'Discovering / checking files')
            self.assertEqual((store.target(job) / 'note.txt').read_bytes(), client.data['folder/note.txt'])
            self.assertIn(job['id'], MirrorJobs(directory).jobs)

    def test_matching_cipher_opens_local_copy_without_authorizing_new_cloud_account(self):
        from features.rclone.transfers.mobile.jobs import local_copy_location, remote_location
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Secret', 'private')
            client.identity = 'c' * 64  # A different cloud account.
            client.resolve_remote = lambda name, identity, *, cipher=False: 'Renamed' if cipher else name
            client.package_records = (dict(crypt_identities={'Renamed': job['cipher_identity']}),)
            self.assertEqual(local_copy_location(client, job), ('Renamed', job['prefix']))
            with self.assertRaisesRegex(ValueError, 'matching connection'):
                remote_location(client, job)
            with self.assertRaisesRegex(ValueError, 'connection changed'):
                store.pull(job['id'], client)
            client.package_records = (dict(crypt_identities={'Renamed': 'd' * 64}),)
            with self.assertRaisesRegex(ValueError, 'matching connection'):
                local_copy_location(client, job)

    def test_replacement_package_alias_reuses_existing_local_mapping(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            original = dict(job)
            client.resolve_remote = lambda name, identity: 'Remote @ Replacement'
            proposal = store.prepare_review(client, 'Remote @ Replacement', 'folder')
            self.assertEqual(proposal, original)
            self.assertEqual(store.execute_review(proposal, client).status, 'updated')
            self.assertEqual(MirrorJobs(directory).jobs[job['id']], original)

    def test_save_refuses_records_that_cannot_be_restored(self):
        from uuid import uuid4
        for invalid in ('mismatched_key', 'too_many'):
            with self.subTest(invalid=invalid), TemporaryDirectory() as directory:
                store, client = MirrorJobs(directory), MirrorClient()
                job, _ = store.create(client, 'Remote', 'folder')
                if invalid == 'too_many':
                    # The boundary itself must remain writable and restorable.
                    for index in range(15):
                        key = uuid4().hex
                        store.jobs[key] = dict(job, id=key, target=f'Copy-{index}')
                    store.save()
                expected = {key: dict(value) for key, value in store.jobs.items()}
                original = store.path.read_bytes()
                key = uuid4().hex
                store.jobs[key] = dict(job) if invalid == 'mismatched_key' else dict(job, id=key, target='Over-limit')
                with self.assertRaises(ValueError):
                    store.save()
                self.assertEqual(store.path.read_bytes(), original)
                restored = MirrorJobs(directory)
                self.assertFalse(restored.error)
                self.assertEqual(restored.jobs, expected)

    def test_records_growing_after_preflight_are_read_with_a_hard_limit(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'mirror-jobs.json'
            original = b'{"schema":4,"jobs":[]}'
            path.write_bytes(original)
            oversized = original + b' ' * (4 * 1024 * 1024)
            open_path = Path.open
            def grow_before_read(candidate, mode='r', *args, **kwargs):
                if candidate == path and mode == 'rb':
                    with open_path(path, 'wb') as output:
                        output.write(oversized)
                return open_path(candidate, mode, *args, **kwargs)
            with patch.object(Path, 'open', grow_before_read):
                store = MirrorJobs(directory)
            self.assertTrue(store.error)
            self.assertEqual(store.jobs, {})
            self.assertLessEqual(len(store.original), 4 * 1024 * 1024 + 1)
            self.assertEqual(path.read_bytes(), oversized)
            with self.assertRaises(ValueError):
                store.save()

    def test_encrypted_pull_downloads_entries_removed_during_local_preflight(self):
        import os

        remote, folder, filename = 'Secret', 'private', 'opaque-name'
        for removed in ('file', 'directory'):
            with self.subTest(removed=removed), TemporaryDirectory() as directory:
                store, client = MirrorJobs(directory), MirrorClient()
                job, _ = store.create(client, remote, folder)
                target = store.target(job)
                # Both a missing cloud file and a directory removed after it
                # was queued for inspection are valid destination states.
                entry = target / filename if removed == 'file' else target / 'vanishing'
                if removed == 'directory':
                    entry.mkdir()
                else:
                    entry.write_bytes(b'outdated local content')
                method = 'lstat' if removed == 'file' else 'scandir'
                original = getattr(os, method)
                vanished = []
                def disappear(path, *args, **kwargs):
                    if Path(path) == entry and not vanished:
                        vanished.append(entry)
                        entry.unlink() if removed == 'file' else entry.rmdir()
                    return original(path, *args, **kwargs)
                with patch.object(os, method, disappear):
                    store.pull(job['id'], client)
                self.assertTrue(vanished)
                expected = client.data[job['prefix'] + '/' + filename]
                self.assertEqual((target / filename).read_bytes(), expected)

    def test_pull_missing_entry_policy_does_not_hide_links_or_permission_errors(self):
        from features.rclone.transfers.local_policy import transfer_inventory
        with TemporaryDirectory() as directory:
            root = Path(directory)
            link = root / 'broken-link'
            link.symlink_to(root / 'missing')
            for copy_links in (False, True):
                with self.subTest(copy_links=copy_links), self.assertRaisesRegex(ValueError, 'links cannot'):
                    transfer_inventory(root, copy_links=copy_links, allow_missing=True)
            link.unlink()
            policy = 'features.rclone.transfers.local_policy.os'
            with patch(policy + '.scandir', side_effect=PermissionError('storage access denied')):
                with self.assertRaises(PermissionError):
                    transfer_inventory(root, allow_missing=True)
            with patch(policy + '.scandir', side_effect=FileNotFoundError('root unavailable')):
                with self.assertRaises(FileNotFoundError):
                    transfer_inventory(root, allow_missing=True)
            entry = root / 'file'
            entry.touch()
            original = os.lstat
            # Strict snapshots (used for Push) must still fail on removal,
            # while Pull may skip an entry removed during its scan.
            def missing(path, *args, **kwargs):
                if Path(path) == entry:
                    raise FileNotFoundError('source disappeared')
                return original(path, *args, **kwargs)
            with patch(policy + '.lstat', missing):
                with self.assertRaises(FileNotFoundError):
                    transfer_inventory(root)
                self.assertEqual(transfer_inventory(root, allow_missing=True), {})

    def test_pull_does_not_report_success_when_destination_root_disappears(self):
        import shutil
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            original = client.request
            def unavailable(action, **values):
                result = original(action, **values)
                if action == 'mirror_sync':
                    shutil.rmtree(store.target(job))
                return result
            with patch.object(client, 'request', side_effect=unavailable):
                with self.assertRaisesRegex(FileNotFoundError, 'destination became unavailable'):
                    store.pull(job['id'], client)

    def test_inspect_large_copy_and_keep_link_and_cancellation_checks(self):
        with TemporaryDirectory() as directory:
            store = MirrorJobs(directory)
            local = store.root / 'LocalFiles' / 'Large'
            local.mkdir(parents=True)
            for index in range(10001):
                (local / f'{index:05}.txt').touch()
            for copy_links in (False, True):
                with self.subTest(copy_links=copy_links):
                    self.assertEqual(len(store.inspect(local, copy_links=copy_links)), 10001)
                    with self.assertRaisesRegex(ValueError, 'cancelled'):
                        store.inspect(local, lambda: True, copy_links=copy_links)
                    link = local / 'zz-linked-folder'
                    link.symlink_to(local, target_is_directory=True)
                    try:
                        with self.assertRaisesRegex(ValueError, 'Linked directories'):
                            store.inspect(local, copy_links=copy_links)
                    finally:
                        link.unlink()

    def test_inferred_push_uses_folder_name_and_specific_push_uses_remote_subfolder(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            local = store.root / 'LocalFiles' / 'Books'
            local.mkdir(parents=True)
            (local / 'note.txt').write_bytes(b'new book')
            whole = store.prepare_push(client, 'Books')
            self.assertEqual((whole['remote'], whole['prefix'], whole['target']), ('Books', '', 'Books'))
            specific = store.prepare_push(client, 'Books', remote='Library', specific=True)
            self.assertEqual((specific['remote'], specific['prefix'], specific['target']), ('Library', 'Books', 'Books'))
            self.assertFalse(store.path.exists())
            store.execute_review(specific, client, new=True, push=True)
            self.assertEqual(client.data['Books/note.txt'], b'new book')
            with self.assertRaisesRegex(ValueError, 'belongs to another copy'):
                store.prepare_push(client, 'Books')

    def test_ordinary_file_link_is_followed_but_crypt_link_is_rejected(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            source = store.root / 'outside.txt'
            source.write_bytes(b'linked file contents')
            (store.target(job) / 'link.txt').symlink_to(source)
            store.execute_push(job['id'], client)
            self.assertEqual(client.data['folder/link.txt'], source.read_bytes())
            with self.assertRaisesRegex(ValueError, 'links cannot be transferred'):
                store.inspect(store.target(job), copy_links=False)

    def test_push_cleans_only_allowlisted_junk_and_authenticates_encrypted_junk_first(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Secret', 'private')
            root = store.target(job)
            junk = root / 'opaque-junk'
            junk.write_bytes(b'RCLONE\x00\x00' + b'synthetic ciphertext')
            plain = root / '.DS_Store'
            plain.write_bytes(b'generated plaintext')
            request = client.request
            def native(action, **values):
                if action == 'crypt_path':
                    return dict(path=values['path'].replace('opaque-junk', 'Thumbs.db'))
                if action == 'mirror_validate' and values['path'].endswith('opaque-junk'):
                    raise ValueError('ciphertext authentication failed')
                return request(action, **values)
            with patch.object(client, 'request', side_effect=native):
                with self.assertRaisesRegex(ValueError, 'authentication failed'):
                    store.execute_push(job['id'], client)
                junk.write_bytes(b'corrupted ciphertext header')
                with self.assertRaisesRegex(ValueError, 'authentication failed'):
                    store.execute_push(job['id'], client)
            self.assertTrue(junk.exists(), 'encrypted junk must authenticate before deletion')
            self.assertFalse(plain.exists())
            def valid(action, **values):
                if action == 'crypt_path':
                    return dict(path=values['path'].replace('opaque-junk', 'Thumbs.db'))
                return request(action, **values)
            keep = root / 'keep.skip'
            keep.write_bytes(b'keep local bytes')
            with patch.object(client, 'request', side_effect=valid):
                store.execute_push(job['id'], client)
            self.assertFalse(junk.exists())
            self.assertTrue(keep.exists(), 'custom exclusions never authorize local deletion')

    def test_current_mappings_drop_unused_baselines_without_moving_files(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Secret', 'private folder title')
            target = store.target(job)
            (target / 'opaque-name').write_bytes(b'local edits')
            records = json.loads(store.path.read_bytes())
            records['schema'] = 3
            records['jobs'][0]['baseline'] = {'opaque-name': 'd' * 64}
            store.path.write_text(json.dumps(records))
            before = store.path.read_bytes()
            restored = MirrorJobs(directory)
            self.assertFalse(restored.error)
            self.assertNotIn('baseline', restored.jobs[job['id']])
            self.assertEqual(store.path.read_bytes(), before, 'Loading must not rewrite records')
            restored.save()
            self.assertEqual(json.loads(store.path.read_bytes())['schema'], 4)
            self.assertEqual(restored.target(job), target)
            self.assertEqual((target / 'opaque-name').read_bytes(), b'local edits')

    def test_empty_subfolder_push_and_stable_source_snapshot(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            (store.target(job) / 'empty').mkdir()
            self.assertEqual(store.execute_push(job['id'], client), 0)
            self.assertIn('folder/empty', client.directories)
            self.assertNotIn('baseline', store.jobs[job['id']])
            self.assertNotIn('baseline', json.loads(store.path.read_text())['jobs'][0])

    def test_metadata_inspection_reads_no_contents_and_rejects_crypt_hardlinks(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            with patch.object(Path, 'open', side_effect=AssertionError('No content reads')):
                self.assertIn('note.txt', store.inspect(store.target(job), copy_links=True))
            secret, _ = store.create(client, 'Secret', 'private')
            os.link(store.target(secret) / 'opaque-name', store.target(secret) / 'hard-linked')
            with self.assertRaisesRegex(ValueError, 'unsupported entry'):
                store.execute_push(secret['id'], client)

    def test_crypt_push_uploads_ciphertext_without_reading_file_contents(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Secret', 'private')
            (store.target(job) / 'opaque-name').write_bytes(b'local ciphertext edits')
            original, actions = client.request, []
            def record(action, **values):
                actions.append(action)
                return original(action, **values)
            with patch.object(client, 'request', side_effect=record):
                store.execute_push(job['id'], client)
            self.assertNotIn('mirror_validate', actions)
            self.assertIn('mirror_sync', actions)
            self.assertEqual(client.data[job['prefix'] + '/opaque-name'], b'local ciphertext edits')

    def test_crypto_accounts_cannot_claim_the_same_local_remote_name(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            first, _ = store.create(client, 'Secret', 'private folder title')
            first_file = store.target(first) / 'opaque-name'
            first_file.write_bytes(b'first account local edits')
            client.identity = 'c' * 64
            client.data['encoded/opaque-name'] = b'second account ciphertext'
            with self.assertRaisesRegex(ValueError, 'belongs to another copy'):
                store.create(client, 'Secret', 'private folder title')
            self.assertEqual(len(store.jobs), 1)
            self.assertEqual(first_file.read_bytes(), b'first account local edits')

    def test_new_local_copy_keeps_exact_remote_name_and_existing_names_stay_readable(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Example-LIb-Books', storage='Local')
            self.assertEqual(job['target'], 'Example-LIb-Books')
            self.assertEqual(store.target(job).name, 'Example-LIb-Books')
            restored = MirrorJobs(directory)
            same, _ = restored.create(client, 'Example-LIb-Books', storage='Local')
            self.assertEqual(same['id'], job['id'])
            self.assertEqual(same['target'], 'Example-LIb-Books')
            self.assertTrue(restored.target(same).is_dir())

    def test_unmapped_or_case_conflicting_folder_is_preserved(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            target = Path(directory) / 'LocalFiles' / 'remote'
            target.mkdir(parents=True)
            (target / 'keep.txt').write_text('local edit')
            with self.assertRaisesRegex(ValueError, 'already exists'):
                store.create(client, 'Remote', storage='Local')
            self.assertEqual((target / 'keep.txt').read_text(), 'local edit')

    def test_review_execution_uses_exact_proposed_destination(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            proposal = store.prepare_review(client, 'Remote', 'folder', storage='Local')
            reviewed = store.target(proposal)
            self.assertEqual(proposal['target'], 'folder')
            self.assertFalse(reviewed.exists())
            store.execute_review(proposal, client, new=True)
            self.assertEqual(store.target(store.jobs[proposal['id']]), reviewed)
            self.assertEqual((reviewed / 'note.txt').read_bytes(), b'first')
            changed = dict(proposal, target='other')
            with self.assertRaisesRegex(ValueError, 'destination changed'):
                store.execute_review(changed, client)
            self.assertFalse((store.root / 'LocalFiles' / 'other').exists())
            store.jobs.pop(proposal['id'])
            store.save()
            with self.assertRaisesRegex(ValueError, 'mapping changed'):
                store.execute_review(proposal, client)

    def test_sync_forwards_real_counters_and_final_snapshot(self):
        from threading import Event
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            received = Event()
            updates = []
            def report(**values):
                updates.append(values)
                if values.get('active'):
                    received.set()
            original = client.request
            def slow(action, **values):
                if action == 'mirror_sync':
                    if not received.wait(3):
                        raise AssertionError('No live progress received')
                result = original(action, **values)
                if action == 'mirror_progress':
                    result.update(file_delete_attempts=2, folder_removal_attempts=1)
                return result
            client.request = slow
            store.pull(job['id'], client, progress=report)
            live = next(value for value in updates if value.get('active'))
            self.assertEqual((live['files'], live['total_files'], live['done'], live['total']), (1, 2, 5, 10))
            self.assertEqual((live['listed'], live['checks']), (3, 1))
            self.assertEqual(updates[-1]['files'], 1)
            for value in (live, updates[-1]):
                self.assertEqual(value['file_delete_attempts'], 2)
                self.assertEqual(value['folder_removal_attempts'], 1)

    def test_external_record_edits_refuse_push_without_replacing_metadata(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            (store.target(job) / 'note.txt').write_bytes(b'local edit')
            proposal = dict(job)
            external = store.path.read_bytes() + b'\n'
            store.path.write_bytes(external)
            with self.assertRaisesRegex(OSError, 'records changed'):
                store.execute_review(proposal, client, push=True)
            self.assertEqual(store.path.read_bytes(), external)
            self.assertEqual(client.data['folder/note.txt'], b'first')

    def test_plain_sync_removes_destination_only_files_within_selected_scope(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            target = store.target(job)
            (target / 'local-only.txt').write_bytes(b'local only')
            (target / 'note.txt').write_bytes(b'local edit')
            store.pull(job['id'], client)
            self.assertFalse((target / 'local-only.txt').exists())
            self.assertEqual((target / 'note.txt').read_bytes(), b'first')
            self.assertNotIn('snapshots', job)
            (target / 'note.txt').unlink()
            (target / 'added.txt').write_bytes(b'added')
            client.data['folder/nested/removed.txt'] = b'remove me'
            client.data['elsewhere/keep.txt'] = b'outside selected folder'
            self.assertEqual(store.execute_push(job['id'], client), 1)
            self.assertEqual({key for key in client.data if key.startswith('folder/')}, {'folder/added.txt'})
            self.assertEqual(client.data['elsewhere/keep.txt'], b'outside selected folder')
            self.assertEqual(client.backups, [])

    def test_crypt_records_contain_only_raw_names_and_ciphertext(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, result = store.create(client, 'Secret', 'private folder title')
            self.assertEqual(result, ('updated', None))
            self.assertEqual((store.target(job) / 'opaque-name').read_bytes(), b'ciphertext')
            self.assertNotIn(b'private folder title', store.path.read_bytes())
            self.assertNotIn(b'ciphertext', store.path.read_bytes())
            restored = MirrorJobs(directory)
            self.assertEqual(restored.jobs[job['id']]['prefix'], 'encoded')
            restored.remove(job['id'])
            self.assertTrue(store.target(job).exists())

    def test_changed_connection_and_reviewed_local_changes_never_upload(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            target = store.target(job) / 'note.txt'
            target.write_bytes(b'local edit')
            target.write_bytes(b'changed after review')
            client.identity = 'c' * 64
            with self.assertRaisesRegex(ValueError, 'connection changed'):
                store.execute_review(dict(job), client, push=True)
            with self.assertRaisesRegex(ValueError, 'connection changed'):
                store.pull(job['id'], client)
            self.assertEqual(client.data['folder/note.txt'], b'first')
            self.assertEqual(target.read_bytes(), b'changed after review')

    def test_failed_sync_keeps_destination_mapping_for_retry_and_symlinks_refuse_push(self):
        with TemporaryDirectory() as directory:
            store, client = MirrorJobs(directory), MirrorClient()
            job, _ = store.create(client, 'Remote', 'folder')
            original = client.request
            def fail(action, **values):
                if action == 'mirror_sync':
                    (store.target(job) / 'partial.txt').write_bytes(b'completed before failure')
                    raise ValueError('sync cancelled')
                return original(action, **values)
            with patch.object(client, 'request', side_effect=fail):
                with self.assertRaisesRegex(ValueError, 'cancelled'):
                    store.pull(job['id'], client)
            restored = MirrorJobs(directory)
            self.assertIn(job['id'], restored.jobs)
            self.assertEqual((store.target(job) / 'partial.txt').read_bytes(), b'completed before failure')
            self.assertNotIn('snapshots', job)
            (store.target(job) / 'linked').symlink_to('/private/tmp')
            with self.assertRaisesRegex(ValueError, 'Linked'):
                store.execute_push(job['id'], client)

    def test_confirmed_wipe_removes_both_storage_types_without_inventory_or_following_links(self):
        for remote in ('Remote', 'Secret'):
            with self.subTest(remote=remote), TemporaryDirectory() as directory, TemporaryDirectory() as outside:
                store, client = MirrorJobs(directory), MirrorClient()
                job, _ = store.create(client, remote, 'folder')
                target = store.target(job)
                keep = Path(outside) / 'keep.txt'
                keep.write_text('outside storage')
                (target / 'linked').symlink_to(outside, target_is_directory=True)
                (target / 'added-after-confirmation').write_text('also delete')
                sibling = target.parent / 'sibling'
                sibling.mkdir()
                with (patch.object(store, 'inspect', side_effect=AssertionError('No content scan')),
                      patch('commonUtils.runtime.resources.mutations.inventory', side_effect=AssertionError('No inventory'))):
                    store.delete_copy(job['id'])
                self.assertFalse(target.exists())
                self.assertTrue(sibling.exists())
                self.assertEqual(keep.read_text(), 'outside storage')
                self.assertNotIn(job['id'], MirrorJobs(directory).jobs)
                self.assertEqual(client.data['folder/note.txt'], b'first')

    def test_obsolete_recovery_records_are_preserved_without_running_a_migration(self):
        for schema in (1, 2):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                store, client = MirrorJobs(directory), MirrorClient()
                job, _ = store.create(client, 'Remote', 'folder')
                backup = store.root / 'TransferSnapshots' / 'old-copy'
                backup.mkdir(parents=True)
                (backup / 'note.txt').write_bytes(b'preserve old data')
                records = json.loads(store.path.read_bytes())
                records.update(schema=schema, pending=None)
                store.path.write_text(json.dumps(records))
                original = store.path.read_bytes()
                restored = MirrorJobs(directory)
                self.assertTrue(restored.error)
                with self.assertRaises(ValueError):
                    restored.create(client, 'Remote', 'folder')
                self.assertEqual(store.path.read_bytes(), original)
                self.assertTrue(store.target(job).exists())
                self.assertEqual((backup / 'note.txt').read_bytes(), b'preserve old data')

    def test_wipe_rejects_roots_parent_traversal_and_linked_targets(self):
        with TemporaryDirectory() as directory:
            store = MirrorJobs(directory)
            local = store.root / 'LocalFiles'
            local.mkdir()
            target = local / 'linked'
            target.symlink_to(store.root, target_is_directory=True)
            for path in (store.root, local, store.root / 'LocalCryptFolders',
                         local / '..' / 'mirror-jobs.json', target):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    store.wipe_folder(path)
            self.assertTrue(local.exists())

    def test_malformed_manifest_is_preserved(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'mirror-jobs.json'
            path.write_bytes(b'{ broken')
            store = MirrorJobs(directory)
            self.assertTrue(store.error)
            with self.assertRaises(ValueError):
                store.create(MirrorClient(), 'Remote', 'folder')
            self.assertEqual(path.read_bytes(), b'{ broken')


class MirrorProgressDisplayTests(unittest.TestCase):
    def test_discovery_does_not_restart_animation_and_transfer_shows_real_work(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from features.rclone.transfers.mobile.transfers_screen import MirrorUI
        bar = SimpleNamespace(max=None, value=0, start=Mock(), stop=Mock())
        origin = SimpleNamespace(max=None, value=0, start=Mock(), stop=Mock())
        app = SimpleNamespace(active_host=True, transfer_epoch=1, transfer_busy=True,
                              transfer_progress=bar, cloud_transfer_progress=origin,
                              refresh_transfer_status=Mock(),
                              transfer_status_label=SimpleNamespace(text=''), cloud_status=SimpleNamespace(value=''))
        discovering = dict(phase='Discovering / checking files', files=0, done=0, total=0,
                           listed=24, checks=8)
        for _ in range(3):
            MirrorUI.publish_mirror_progress(app, 1, discovering)
        bar.start.assert_not_called()
        origin.start.assert_not_called()
        self.assertIn('Files found: 24', app.transfer_message)
        live = dict(phase='Transferring', files=2, total_files=4, done=12_500_000, total=25_000_000, active=1)
        for _ in range(3):
            MirrorUI.publish_mirror_progress(app, 1, live)
        bar.stop.assert_called_once()
        origin.stop.assert_called_once()
        self.assertEqual(bar.value, 50)
        self.assertIn('50% of known work', app.transfer_message)
        self.assertIn('Files copied: 2 of 4 found so far', app.transfer_message)
        self.assertIn('Copying now: 1 files', app.transfer_message)
        self.assertIn('12.50 / 25.00 MB (known so far)', app.transfer_message)
        MirrorUI.publish_mirror_progress(app, 1, dict(live, done=6_250_000))
        self.assertEqual(bar.value, 25)  # Byte progress takes precedence over files.
        self.assertIn('25% of known work', app.transfer_message)
        MirrorUI.publish_mirror_progress(app, 1, dict(phase='Transferring', files=0, done=32_250_000, total=0))
        self.assertIn('32.25 MB transferred', app.transfer_message)
        bar.start.assert_called_once()
        MirrorUI.publish_mirror_progress(app, 0, live)
        self.assertIsNone(bar.max)

    def test_file_total_fallback_and_unknown_totals(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from features.rclone.transfers.mobile.transfers_screen import MirrorUI
        bar = SimpleNamespace(max=None, value=0, start=Mock(), stop=Mock())
        app = SimpleNamespace(active_host=True, transfer_epoch=1, transfer_busy=True,
                              transfer_progress=bar, refresh_transfer_status=Mock(),
                              transfer_status_label=SimpleNamespace(text=''), cloud_status=SimpleNamespace(value=''))
        for files, total_files, expected in ((1, 4, 25), (4, 4, 99)):
            MirrorUI.publish_mirror_progress(app, 1, dict(phase='Checking', files=files,
                                                        total_files=total_files, done=0, total=0))
            self.assertEqual(bar.value, expected)
            self.assertIn(f'{expected}% of known work', app.transfer_message)
        for verified, expected in ((None, None), (1, 25), (5, None)):
            MirrorUI.publish_mirror_progress(app, 1, dict(phase='Sync complete; verifying local copy',
                done=4, total=4, files=1, verified_bytes=verified, verification_total=4))
            self.assertEqual(app.transfer_percentage, expected)
            self.assertEqual(bar.max, 100 if expected is not None else None)
        MirrorUI.publish_mirror_progress(app, 1, dict(phase='Checking', files=5, total_files=4, done=0, total=0))
        self.assertIsNone(app.transfer_percentage)
        MirrorUI.publish_mirror_progress(app, 1, dict(phase='Discovering', files=0, done=0, total=0))
        self.assertIsNone(app.transfer_percentage)
        self.assertNotIn('%', app.transfer_message)
        self.assertIsNone(bar.max)

    def test_reopening_details_and_banner_keep_known_percentage(self):
        from mobile.app.application import LogisticsMobile
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            try:
                app.transfer_busy = True
                app.transfer_percentage = 42
                app.show_transfers(present=False)
                self.assertEqual(app.transfer_progress.max, 100)
                self.assertEqual(app.transfer_progress.value, 42)
                surface = app.transfer_view
                app.show_transfers()
                self.assertIs(app.transfer_view, surface)
                self.assertEqual(app.transfer_progress.value, 42)
            finally:
                app.transfer_controller().dispose()
                app.main_window.close()
                close_loop(app.loop)
                LogisticsMobile.storage_root = None
