"""Xcode cache ownership and activity checks use metadata, never display names."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from datetime import datetime, timezone
import os
from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from build_manager.locking import workspace_lock
from build_manager.retention import prune
from logistics_build.xcode_storage import access_order, owned_workspace, storage_group


class XcodeStorageTests(unittest.TestCase):
    def test_owned_caches_prune_while_foreign_corrupt_linked_and_active_survive(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve(); project = root / 'project'; cache = root / 'cache'
            source_root = project / 'mobile_build/.tools/build-manager/snapshots'
            for i in range(7):
                snapshot = source_root / (str(i) * 64); snapshot.mkdir(parents=True)
                source = snapshot / 'mobile_build/build/logisticsmobile/ios/xcode/App.xcodeproj'
                path = cache / ('cache-' + str(i)); path.mkdir(parents=True)
                (path / 'info.plist').write_bytes(plistlib.dumps(dict(WorkspacePath=str(source),
                    LastAccessedDate=datetime.fromtimestamp(1000 + i, timezone.utc).replace(tzinfo=None))))
                os.utime(path, (1000 + i, 1000 + i))
            # The folder name is not the project identity.
            foreign = cache / 'Logistics_Mobile-foreign'; foreign.mkdir()
            (foreign / 'info.plist').write_bytes(plistlib.dumps(dict(WorkspacePath=str(root / 'other/build/App.xcodeproj'))))
            corrupt = cache / 'bad'; corrupt.mkdir(); (corrupt / 'info.plist').write_bytes(b'bad')
            (cache / 'link').symlink_to(cache / 'cache-0', target_is_directory=True)
            (source_root / ('0' * 64) / '.keep').touch()
            processes = 'xcodebuild -project ' + str(source_root / ('1' * 64)) + '/mobile_build/build/App.xcodeproj'
            spec = storage_group(project, cache_root=cache, processes=processes, now=100000)
            with workspace_lock((source_root / ('2' * 64)).with_suffix('.lock')):
                selected = prune(**spec, keep=1, age_days=0, order_key=access_order, apply=True)
            self.assertEqual({Path(p).name for p in selected}, {'cache-3', 'cache-4', 'cache-5'})
            self.assertTrue(all((cache / n).exists() for n in ('cache-0', 'cache-1', 'cache-2', 'cache-6', 'bad', foreign.name)))

    def test_snapshot_projects_under_tmp_build_are_owned(self):
        root = Path('/checkout')
        snapshot = root / 'tmp/build/snapshots' / ('b' * 64)
        self.assertTrue(owned_workspace(root, snapshot / 'mobile_build/build/app/ios/xcode/App.xcodeproj'))
        self.assertFalse(owned_workspace(root, snapshot / 'mobile_build/App.xcodeproj'))
        self.assertFalse(owned_workspace(root, Path('/other/tmp/build/snapshots') / ('b' * 64) /
                                         'mobile_build/build/App.xcodeproj'))

    def test_recent_access_and_open_xcode_are_protected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'cache'; path.mkdir()
            source = root / 'mobile_build/build/App.xcodeproj'
            (path / 'info.plist').write_bytes(plistlib.dumps(dict(WorkspacePath=str(source),
                LastAccessedDate=datetime.fromtimestamp(10000, timezone.utc).replace(tzinfo=None))))
            os.utime(path, (1, 1))
            source.mkdir(parents=True)
            xcode = '/Applications/Xcode 27.1.app/Contents/MacOS/Xcode'
            for processes, now in [('', 10001), (xcode, 100000)]:
                self.assertFalse(storage_group(root, processes=processes, now=now)['eligible'](path))
            # Xcode cannot have a deleted project open, so its old cache can go.
            source.rmdir()
            self.assertTrue(storage_group(root, processes=xcode, now=100000)['eligible'](path))

    def test_temporary_root_alias_uses_the_same_ownership_activity_and_snapshot_lock(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            temp_root = root / 'private' / 'tmp'
            alias = root / 'tmp'
            project = temp_root / 'checkout'
            snapshot = project / 'mobile_build/.tools/build-manager/snapshots' / ('a' * 64)
            snapshot.mkdir(parents=True)
            alias.symlink_to(temp_root, target_is_directory=True)
            source = snapshot / 'mobile_build/build/App.xcodeproj'
            alias_source = alias / source.relative_to(temp_root)
            cache_root = root / 'caches'
            cache = cache_root / 'owned'
            cache.mkdir(parents=True)
            metadata = cache / 'info.plist'

            with patch('logistics_build.xcode_storage.TEMP_ALIAS', alias):
                for recorded, active in ((alias_source, source), (source, alias_source)):
                    metadata.write_bytes(plistlib.dumps(dict(WorkspacePath=str(recorded))))
                    os.utime(cache, (1, 1))
                    options = dict(cache_root=cache_root, now=100000)
                    idle = storage_group(project, processes='', **options)
                    running = storage_group(project, processes='xcodebuild -project ' + str(active), **options)
                    self.assertTrue(idle['eligible'](cache))
                    self.assertFalse(running['eligible'](cache))
                    self.assertEqual(idle['lock_path'](cache), snapshot.with_suffix('.lock'))
                    with workspace_lock(snapshot.with_suffix('.lock')):
                        self.assertEqual(prune(**idle, keep=0, age_days=0), [])
                    pin = snapshot / '.keep'
                    pin.touch()
                    self.assertFalse(idle['eligible'](cache))
                    pin.unlink()

                self.assertEqual(prune(**idle, keep=0, age_days=0, apply=True), [str(cache)])

    def test_unavailable_process_inventory_fails_closed(self):
        with patch('logistics_build.xcode_storage.subprocess.check_output', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                storage_group(Path('/project'))
