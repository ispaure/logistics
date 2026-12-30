"""Review fixes preserve nested ownership and surface incomplete maintenance."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage
TEST_STAGE = TestStage.REGRESSION
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from build_manager.retention import delete_owned, durable_hold, has_keep_marker, owned_entries, protection_reason
from logistics_build import build_retention as policy, storage_extras as extras


class StorageReviewTests(unittest.TestCase):
    def test_scratch_honors_nested_keep_and_workflow_hold(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with policy.scratch(root) as pinned:
                (pinned / 'evidence').mkdir()
                (pinned / 'evidence/.keep').touch()
            self.assertTrue((pinned / 'evidence/.keep').is_file())
            with policy.scratch(root) as held:
                durable_hold(held, 'paused-fixture')
            self.assertTrue(held.is_dir())
            with policy.scratch(root) as parent:
                child = parent / 'child'; child.mkdir()
                durable_hold(child, 'unknown-child-workflow')
            self.assertTrue(child.is_dir())


    def test_adopted_same_name_folders_are_distinct_and_nested_holds_win(self):
        with TemporaryDirectory() as directory:
            parent = Path(directory).resolve(); root = parent / 'project'; temporary = parent / 'tmp'
            first = root / 'test-results/probe'; first.mkdir(parents=True)
            second = temporary / 'probe'; second.mkdir(parents=True)
            with patch.object(extras.tempfile, 'gettempdir', return_value=str(temporary)), \
                    patch.object(extras.subprocess, 'check_output', return_value=''):
                for path in (first, second):
                    extras.enroll(root, 'directory', str(path))
                groups = dict(extras.directory_groups(root))
                self.assertEqual(len(groups), 2)
                child = first / 'work'; child.mkdir()
                durable_hold(child, 'unknown-outcome')
                spec = next(spec for spec in groups.values() if spec['root'] == first.parent)
                rows = owned_entries(**spec)
                self.assertIn('retained workflow', rows[0]['protected'])
                result = delete_owned(**spec, names=['probe'])
                self.assertFalse(result['removed'])
                self.assertTrue(child.is_dir())

    def test_adopted_build_manager_writer_is_not_considered_idle(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve(); probe = root / 'test-results/probe'; probe.mkdir(parents=True)
            extras.enroll(root, 'directory', str(probe))
            _, spec = next(extras.directory_groups(root))
            with patch.object(extras.subprocess, 'check_output', return_value='python -m build_manager.cli run ' + str(probe / 'plan.json')):
                self.assertFalse(spec['eligible'](probe))

    def test_linked_markers_do_not_enroll_snapshots_or_scratch(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve(); target = root / 'foreign'; target.write_text('{}')
            snapshot = root / ('a' * 64); snapshot.mkdir()
            (snapshot / '.manager-source.json').symlink_to(target)
            scratch = root / 'scratch'; scratch.mkdir()
            (scratch / '.manager-scratch').symlink_to(target)
            self.assertFalse(policy.owned_snapshot(snapshot))
            self.assertFalse(policy.owned_scratch(scratch))
            self.assertEqual(target.read_text(), '{}')

    def test_xcode_inventory_failure_is_reported_as_incomplete(self):
        with TemporaryDirectory() as directory:
            with patch.object(policy.sys, 'platform', 'darwin'), \
                    patch('logistics_build.xcode_storage.storage_group', side_effect=PermissionError('fixture denied')):
                result = policy.storage_maintenance(Path(directory).resolve())
            self.assertEqual(result['status'], 'incomplete')
            self.assertIn('Xcode', result['warnings'][0])

    def test_inventory_matches_owned_entries_without_measuring(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve() / 'owned'
            for name in ('plain', 'pinned', 'held', 'linked-pin', 'dir-named-keep', 'foreign'):
                (root / name / 'a/b').mkdir(parents=True)
            (root / 'pinned/a/b/.keep').touch()
            durable_hold(root / 'held', 'fixture')
            (root / 'linked-pin/a/b/.keep').symlink_to(root / 'plain/a')  # A linked folder is not a pin.
            (root / 'dir-named-keep/a/.keep').mkdir()
            (root / 'plain/a/outside').symlink_to(root / 'pinned/a/b')  # Links are never followed.
            spec = dict(root=root, eligible=lambda path: path.name != 'foreign')
            for path in filter(Path.is_dir, root.iterdir()):
                self.assertEqual(policy.keep_marker(path), has_keep_marker(path), path.name)
                self.assertEqual(policy.inventory_protection(path), protection_reason(path), path.name)
            with patch('build_manager.retention.allocated_bytes', side_effect=AssertionError('measured')):
                rows = policy.inventory_entries(**spec)
            expected = owned_entries(**spec)
            self.assertEqual(rows, [{key: row[key] for key in ('name', 'path', 'protected')} for row in expected])
            self.assertEqual({row['name']: bool(row['protected']) for row in rows},
                             {'dir-named-keep': False, 'held': True, 'linked-pin': False, 'plain': False, 'pinned': True})

    def test_preview_memo_is_discarded_before_live_cleanup(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()

            def inspect(path, *, apply, **kwargs):
                self.assertFalse(policy._pinned(root))
                (root / '.keep').touch()
                try:
                    self.assertEqual(policy._pinned(root), apply)
                finally:
                    (root / '.keep').unlink()
                return []

            with patch.object(policy, '_clean', side_effect=inspect):
                policy.clean(root)
                policy.clean(root, apply=True)
            self.assertIsNone(policy._INVENTORY_MEMO.get())

    def test_inventory_reads_processes_and_pins_once_per_call_only(self):
        with TemporaryDirectory() as directory:
            snapshot = Path(directory).resolve() / 'snapshot'; snapshot.mkdir()
            with patch.object(policy.subprocess, 'check_output', return_value='') as processes:
                self.assertTrue(policy.cache_idle(snapshot) and policy.cache_idle(snapshot))
                self.assertEqual(processes.call_count, 2)  # Cleanup and retention always read live state.
                token = policy._INVENTORY_MEMO.set({})
                try:
                    self.assertTrue(policy.cache_idle(snapshot) and policy.cache_idle(snapshot))
                    self.assertFalse(policy._pinned(snapshot))
                    (snapshot / '.keep').touch()
                    self.assertFalse(policy._pinned(snapshot))  # Memoized for this inventory call.
                finally:
                    policy._INVENTORY_MEMO.reset(token)
                self.assertEqual(processes.call_count, 3)
                self.assertTrue(policy._pinned(snapshot))
