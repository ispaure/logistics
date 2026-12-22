"""Project retention only touches declared generated build families."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import os
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
import sys
from unittest.mock import patch

from logistics_build.build_retention import (clean, clean_builds, compiler_cache, compiler_cache_group,
                                            COMPILER_CACHE_MARKER, delete_storage, enroll_output,
                                            device_intermediates, emulator_run_group, EMULATOR_RUN_DIRECTORY,
                                            prune_device_workspaces,
                                            prune_legacy_android_payloads, prune_packaged_device_caches,
                                            scratch, snapshot_intermediates,
                                            storage_groups, storage_inventory)
from logistics_build.device_workspace_paths import DEVICE_WORKSPACES, LEGACY_DEVICE_WORKSPACES
from build_manager.locking import workspace_lock
from build_manager.retention import durable_hold, lease


def device_workspace(root, base, number, stamp, platform='android'):
    path = root / base / platform / f'{number:032x}'
    path.mkdir(parents=True)
    recipe = path / 'recipe.json'
    recipe.write_text(json.dumps(dict(schema=1, platform=platform, workspace=str(path))))
    os.utime(recipe, (stamp, stamp))
    return path


class BuildRetentionTests(unittest.TestCase):
    def test_packaged_device_cache_can_retire_early_with_verified_package(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            paths = [device_workspace(root, DEVICE_WORKSPACES, n, time.time()) for n in range(1, 5)]
            for path in paths:
                (path / 'build').mkdir()
                package = path / 'app.apk'
                package.write_bytes(b'package bytes')
                expected = sha256(package.read_bytes()).hexdigest()
                (path / 'prepared.json').write_text(json.dumps(dict(
                    workspace=str(path), platform='android', package=str(package), package_sha256=expected,
                    compiler_output_disposable=path != paths[3])))
            (paths[1] / 'app.apk').write_bytes(b'different')
            (paths[2] / '.keep').touch()
            durable_hold(paths[0], 'package can still be deployed')
            with patch('logistics_build.build_retention.cache_idle', return_value=True):
                specs = list(device_intermediates(root))
                expected = [str(paths[0] / 'build')]
                with workspace_lock(paths[0] / 'operation.lock'):
                    self.assertFalse(prune_packaged_device_caches(specs, apply=True))
                self.assertEqual(prune_packaged_device_caches(specs), expected)
                self.assertEqual(prune_packaged_device_caches(specs, apply=True), expected)
            self.assertFalse((paths[0] / 'build').exists())
            self.assertTrue((paths[0] / 'app.apk').is_file())
            self.assertTrue(all((path / 'build').is_dir() for path in paths[1:]))

    def test_legacy_android_cleanup_requires_matching_proof_and_preserves_evidence(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            android = root / 'mobile_build/.tools/build-manager/workspaces/android'
            old = time.time() - 8 * 86400
            token = 'c' * 32
            manifest = {'source_sha256': 'a' * 64}
            workspaces = [android / f'emulator-{n:032x}' for n in range(1, 5)]
            for workspace in workspaces:
                device = workspace / 'device'
                device.mkdir(parents=True)
                (device / 'removed-lease.json').write_text(json.dumps(
                    dict(token=token, name='build-manager-' + token, workspace=str(device))))
                payload = workspace / 'runtime-payload'
                payload.mkdir()
                (payload / 'source.json').write_text(json.dumps(manifest))
                (workspace / 'runtime.json').write_text(json.dumps(dict(
                    success=True, target='android', source=manifest, local_source_sha256=manifest['source_sha256'])))
                (workspace / 'runtime.log').touch()
                (workspace / 'validated-test.apk').touch()
                os.utime(payload, (old, old))
            (workspaces[1] / 'runtime.json').write_text('{}')
            (workspaces[2] / 'device/lease.json').touch()
            durable_hold(workspaces[3], 'fixture')
            expected = [str(workspaces[0] / 'runtime-payload')]
            durable_hold(android, 'parent-fixture')
            self.assertFalse(prune_legacy_android_payloads(root, apply=True))
            durable_hold(android, 'parent-fixture', release=True)
            with workspace_lock(android / 'operation.lock'):
                self.assertFalse(prune_legacy_android_payloads(root, apply=True))
            self.assertEqual(prune_legacy_android_payloads(root), expected)
            self.assertTrue(Path(expected[0]).exists())
            self.assertEqual(prune_legacy_android_payloads(root, apply=True), expected)
            self.assertFalse(Path(expected[0]).exists())
            self.assertTrue(all((path / 'runtime-payload').is_dir() for path in workspaces[1:]))
            self.assertTrue(all((workspaces[0] / filename).is_file()
                                for filename in ('runtime.json', 'runtime.log', 'validated-test.apk')))

    def test_run_state_uses_tmp_build_and_still_retires_legacy_roots(self):
        from logistics_build.locations import LEGACY_SNAPSHOTS, SNAPSHOTS, snapshot_path
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            fingerprint = 'b' * 64
            self.assertEqual(snapshot_path(root, fingerprint), root / SNAPSHOTS / fingerprint)
            legacy = root / LEGACY_SNAPSHOTS / fingerprint
            legacy.mkdir(parents=True)
            (legacy / '.manager-source.json').write_text('{}')
            # An existing legacy snapshot is reused until retention retires it.
            self.assertEqual(snapshot_path(root, fingerprint), legacy)
            groups = storage_groups(root)
            self.assertEqual(groups['Source snapshots']['root'], root / LEGACY_SNAPSHOTS)
            self.assertEqual(groups['Source snapshots / tmp']['root'], root / SNAPSHOTS)
            self.assertEqual(groups['Android emulator runs / tmp']['root'], root / EMULATOR_RUN_DIRECTORY)
            self.assertIn('.tools', groups['Android emulator runs']['root'].parts)

    def test_emulator_run_workspaces_keep_newest_pinned_held_and_recent(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            parent = root / EMULATOR_RUN_DIRECTORY
            old = time.time() - 3 * 86400

            def run(number, stamp):
                path = parent / f'emulator-{number:032x}'
                (path / 'device').mkdir(parents=True)
                for file in (path / 'build.json', path / 'device' / 'emulator.log'):
                    file.write_text('fixture')
                    os.utime(file, (stamp, stamp))
                os.utime(path / 'device', (stamp, stamp))
                os.utime(path, (stamp, stamp))
                return path

            expired = [run(i, old + i) for i in range(2)]
            pinned, held = run(2, old + 2), run(3, old + 3)
            newest = [run(i, old + i) for i in range(4, 7)]
            recent = run(7, time.time())
            unowned = parent / 'emulator-not-a-run'
            unowned.mkdir()
            (pinned / '.keep').touch()
            durable_hold(held, 'fixture')
            # The host's real process table is not this fixture's input, and is slow on a loaded host.
            idle = patch('logistics_build.build_retention._process_table', return_value='')
            idle.start(); self.addCleanup(idle.stop)
            rows = {row['path']: row for row in storage_inventory(root) if row['group'] == 'Android emulator runs / tmp'}
            self.assertNotIn(str(unowned), rows)
            self.assertEqual(rows[str(recent)]['protected'], 'Recently written')
            self.assertTrue(rows[str(pinned)]['protected'] and rows[str(held)]['protected'])
            self.assertFalse(rows[str(expired[0])]['protected'])
            self.assertFalse(delete_storage(root, {'Android emulator runs / tmp': [recent.name, pinned.name]})['removed'])
            # The recent run counts toward the newest three, so the oldest of the rest expires too.
            self.assertEqual(sorted(clean(root, apply=True)), sorted(map(str, (*expired, newest[0]))))
            self.assertTrue(all(path.is_dir() for path in (pinned, held, recent, unowned, *newest[1:])))
            self.assertEqual(delete_storage(root, {'Android emulator runs / tmp': [newest[1].name]})['removed'],
                             [str(newest[1])])

    def test_device_workspace_age_and_protection_across_roots(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            now = time.time()
            old = now - 3 * 86400
            legacy, new = LEGACY_DEVICE_WORKSPACES, DEVICE_WORKSPACES
            expired = device_workspace(root, legacy, 1, old)
            locked = device_workspace(root, new, 2, old)
            held = device_workspace(root, legacy, 3, old)
            pinned = device_workspace(root, new, 4, old)
            newest = [device_workspace(root, base, i, old + i)
                      for i, base in enumerate((new, legacy, new), 5)]
            invalid = device_workspace(root, new, 8, now)
            (invalid / 'recipe.json').write_bytes((expired / 'recipe.json').read_bytes())
            other_platform = device_workspace(root, new, 9, old, platform='ios')
            durable_hold(held, 'fixture')
            (pinned / '.keep').touch()

            with workspace_lock(locked / 'operation.lock'):
                rows = {row['path']: row for row in storage_inventory(root)}
                self.assertNotIn(str(invalid), rows)
                for protected in (locked, held, pinned):
                    self.assertTrue(rows[str(protected)]['protected'])
                    group = rows[str(protected)]['group']
                    self.assertFalse(delete_storage(root, {group: [protected.name]})['removed'])
                self.assertEqual(clean(root), [str(expired)])
                self.assertTrue(expired.exists())
                self.assertEqual(clean(root, apply=True), [str(expired)])
            self.assertFalse(expired.exists())
            self.assertTrue(all(path.is_dir() for path in (*newest, locked, held, pinned, invalid, other_platform)))

    def test_device_workspace_budget_shares_roots_and_respects_grace(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            now = time.time()
            bases = (LEGACY_DEVICE_WORKSPACES, DEVICE_WORKSPACES)
            paths = [device_workspace(root, bases[i % 2], i, now - age)
                     for i, age in enumerate((7200, 5400, 1800, 1200, 600, 300))]
            with patch('build_manager.retention.allocated_bytes', return_value=3 * 1024 ** 3):
                # Each root fits alone. Pressure removes both older entries,
                # and the fourth-newest survives within the grace period.
                expected = list(map(str, paths[:2]))
                self.assertEqual(prune_device_workspaces(root, 'android'), expected)
                self.assertEqual(prune_device_workspaces(root, 'android', apply=True), expected)
            self.assertTrue(all(path.is_dir() for path in paths[2:]))

    def test_device_workspace_cleanup_keeps_exact_group_paths(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            old, new = (device_workspace(root, base, 1, time.time())
                        for base in (LEGACY_DEVICE_WORKSPACES, DEVICE_WORKSPACES))
            for path in (old, new):
                (path / 'build').mkdir()
                (path / 'app.apk').touch()
                (path / 'prepared.json').write_text(json.dumps(dict(workspace=str(path), platform='android',
                    package=str(path / 'app.apk'), package_sha256='a' * 64)))
            with patch('logistics_build.build_retention.cache_idle', return_value=True):
                rows = {row['path']: row for row in storage_inventory(root)}
                for path, suffix in ((old, ''), (new, ' / tmp')):
                    self.assertEqual(rows[str(path)]['group'], 'Device workspaces / android' + suffix)
                    self.assertEqual(rows[str(path / 'build')]['group'],
                                     'Device build caches / android' + suffix + ' / ' + path.name)
                result = delete_storage(root, {rows[str(new / 'build')]['group']: ['build']})
                self.assertEqual(result['removed'], [str(new / 'build')])
                self.assertTrue((new / 'app.apk').is_file())
                self.assertTrue((old / 'build').is_dir())
                result = delete_storage(root, {rows[str(old)]['group']: [old.name]})
                self.assertEqual(result['removed'], [str(old)])
                self.assertFalse(delete_storage(root, {rows[str(old)]['group']: [old.name]})['removed'])
                self.assertTrue(new.is_dir())

    def test_compiler_cache_reuses_data_and_rejects_unowned_or_linked_paths(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            legacy = root / 'mobile_build/.tools/build-manager/compiler-caches/notebook-codec'
            legacy.mkdir(parents=True)
            (legacy / COMPILER_CACHE_MARKER).touch()
            (legacy / 'compiled').write_bytes(b'legacy')
            with compiler_cache('notebook-codec', root) as path:
                self.assertEqual(path, root / 'tmp/cache/compiler/notebook-codec')
                self.assertFalse((path / 'compiled').exists())
                (path / 'compiled').write_bytes(b'reusable')
            with compiler_cache('notebook-codec', root) as reused:
                self.assertEqual(reused, path)
                self.assertEqual((reused / 'compiled').read_bytes(), b'reusable')
            self.assertEqual((legacy / 'compiled').read_bytes(), b'legacy')
            parent = path.parent
            (parent / 'unowned').mkdir()
            (parent / 'linked').symlink_to(path, target_is_directory=True)
            for name in ('../escape', '.hidden', 'unowned', 'linked'):
                with self.assertRaises(ValueError), compiler_cache(name, root):
                    self.fail('Unowned cache was accepted')
            rows = storage_inventory(root)
            self.assertTrue(any(row['group'] == 'Probe compiler caches / tmp' and row['name'] == path.name
                                for row in rows))

    def test_compiler_cache_rejects_linked_root_before_creating_output(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            outside = root / 'outside'
            outside.mkdir()
            (root / 'tmp').symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'linked paths'), compiler_cache('probe', root):
                self.fail('Linked compiler cache root was accepted')
            self.assertEqual(list(outside.iterdir()), [])

    def test_compiler_cache_retention_preserves_active_and_pinned_caches(self):
        from build_manager.retention import prune_cache_groups
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            spec = compiler_cache_group(root / 'tmp/cache/compiler')
            spec['last_used'] = lambda p: (p / COMPILER_CACHE_MARKER).stat().st_mtime

            def prune():
                return prune_cache_groups([spec], age_days=1, max_bytes=12 * 1024 ** 3,
                                          grace_days=1/24, apply=True)

            with compiler_cache('notebook-codec', root) as path:
                os.utime(path / COMPILER_CACHE_MARKER, (1, 1))
                os.utime(path, (1, 1))
                self.assertEqual(prune(), [])
            # Releasing an active cache refreshes access even after a failed run.
            self.assertEqual(prune(), [])
            (path / '.keep').touch()
            os.utime(path / COMPILER_CACHE_MARKER, (1, 1))
            os.utime(path, (1, 1))
            self.assertEqual(prune(), [])
            (path / '.keep').unlink()
            os.utime(path, (1, 1))
            self.assertEqual(prune(), [str(path)])
            self.assertFalse(path.exists())

    def test_compiler_cache_retention_budgets_both_roots_together(self):
        import time
        from build_manager.locking import workspace_lock
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            legacy = root / 'mobile_build/.tools/build-manager/compiler-caches'
            current = root / 'tmp/cache/compiler'
            old, new = legacy / 'probe', current / 'probe'
            locked, pinned, held = (legacy / name for name in ('locked', 'pinned', 'held'))
            for path in (old, new, locked, pinned, held):
                path.mkdir(parents=True)
                (path / COMPILER_CACHE_MARKER).touch()
            unknown = legacy / 'unknown'
            unknown.mkdir()
            linked_marker = legacy / 'linked-marker'
            linked_marker.mkdir()
            (linked_marker / COMPILER_CACHE_MARKER).symlink_to(old / COMPILER_CACHE_MARKER)
            (pinned / '.keep').touch()
            durable_hold(held, 'fixture')

            now = time.time()
            for path, seconds in ((old, 7200), (new, 5400), (locked, 10800), (pinned, 10800), (held, 10800)):
                stamp = now - seconds
                os.utime(path / COMPILER_CACHE_MARKER, (stamp, stamp))
            with workspace_lock(legacy / 'locked.lock'), \
                    patch('build_manager.retention.allocated_bytes',
                          side_effect=lambda p: 2 * 1024 ** 3 if p.name == 'probe' else 4096):
                rows = {row['path']: row for row in storage_inventory(root)}
                self.assertEqual(rows[str(old)]['group'], 'Probe compiler caches')
                self.assertEqual(rows[str(new)]['group'], 'Probe compiler caches / tmp')
                for protected in (locked, pinned, held):
                    self.assertTrue(rows[str(protected)]['protected'])
                self.assertNotIn(str(unknown), rows)
                self.assertNotIn(str(linked_marker), rows)
                # Each root fits alone. Pressure in the shared budget evicts only the oldest eligible entry.
                self.assertEqual(clean(root), [str(old)])
                self.assertTrue(old.exists())
                self.assertEqual(clean(root, apply=True), [str(old)])
            self.assertFalse(old.exists())
            self.assertTrue(all(path.exists() for path in (new, locked, pinned, held, unknown, linked_marker)))
            # A saved legacy selection must never resolve to the same name in the new root.
            self.assertFalse(delete_storage(root, {'Probe compiler caches': ['probe']})['removed'])
            self.assertTrue(new.exists())
            outcome = delete_storage(root, {'Probe compiler caches / tmp': ['probe']})
            self.assertEqual(outcome['removed'], [str(new)])

    def test_age_windows_for_source_snapshots_and_reviewed_legacy_outputs(self):
        import time
        for snapshots in (False, True):
            with self.subTest(snapshots=snapshots), TemporaryDirectory() as directory:
                root = Path(directory).resolve()
                parent = root / ('mobile_build/.tools/build-manager/snapshots'
                                 if snapshots else 'mobile_build/build')
                paths = []
                for index, days in enumerate((2, .5, .4, .3, .2) if snapshots else (6, 4, 3, 2, 1)):
                    path = parent / (str(index) * 64 if snapshots else f'probe-{index}')
                    path.mkdir(parents=True)
                    if snapshots:
                        (path / '.manager-source.json').write_text('{}')
                    else:
                        enroll_output(path.name, root)
                    stamp = time.time() - days * 86400
                    os.utime(path, (stamp, stamp))
                    paths.append(path)
                self.assertEqual(clean(root), [str(paths[0])])
                self.assertEqual(clean(root, apply=True), [str(paths[0])])
                self.assertFalse(paths[0].exists())
                self.assertTrue(all(path.exists() for path in paths[1:]))

    def test_legacy_snapshot_root_drains_while_tmp_root_keeps_newest(self):
        from logistics_build.locations import LEGACY_SNAPSHOTS, SNAPSHOTS
        stamp = time.time() - 2 * 86400
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            paths = {}
            for base in (LEGACY_SNAPSHOTS, SNAPSHOTS):
                for index in range(3):
                    path = root / base / (str(index) * 64)
                    path.mkdir(parents=True)
                    (path / '.manager-source.json').write_text('{}')
                    os.utime(path, (stamp + index, stamp + index))
                    paths.setdefault(base, []).append(path)
            pinned = root / LEGACY_SNAPSHOTS / ('f' * 64)
            (pinned / 'mobile_build/build/testflight/1').mkdir(parents=True)
            (pinned / '.manager-source.json').write_text('{}')
            (pinned / 'mobile_build/build/testflight/1/.keep').write_text('pending release')
            os.utime(pinned, (stamp, stamp))
            expected = sorted(map(str, paths[LEGACY_SNAPSHOTS]))
            self.assertEqual(sorted(clean(root, apply=True)), expected)
            self.assertTrue(pinned.is_dir())
            self.assertTrue(all(path.is_dir() for path in paths[SNAPSHOTS]))

    def test_open_xcode_blocks_ios_cache_cleanup_but_does_not_block_android(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            snapshot = root / 'mobile_build/.tools/build-manager/snapshots' / ('a' * 64)
            build = snapshot / 'mobile_build/build/logisticsmobile'
            android = build / 'android/gradle/app/build'
            ios = build / 'ios/xcode/build'
            intermediates = android / 'intermediates'
            debug = android / 'outputs/apk/debug'
            modules = ios / 'SwiftExplicitPrecompiledModules'
            ios_product = ios / 'Debug-iphonesimulator'
            for path in (intermediates, debug, modules, ios_product):
                path.mkdir(parents=True)
                os.utime(path, (1, 1))
            (snapshot / '.manager-source.json').touch()
            durable_hold(snapshot, 'fixture')
            with patch('logistics_build.build_retention.subprocess.check_output',
                       return_value='/Applications/Xcode.app/Contents/MacOS/Xcode\n'):
                with workspace_lock(snapshot.with_suffix('.lock')):
                    self.assertEqual(clean(root), [])
                self.assertEqual(clean(root), [str(intermediates)])
                self.assertEqual(clean(root, apply=True), [str(intermediates)])
                self.assertEqual(clean(root), [])
            with patch('logistics_build.build_retention.subprocess.check_output', return_value=''):
                self.assertEqual(clean(root, apply=True), [str(modules)])
            self.assertTrue(ios_product.is_dir())
            self.assertTrue(debug.is_dir())
            self.assertFalse(intermediates.exists())

    def test_standalone_deployment_cleans_checkout_but_not_snapshot_storage(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            snapshot = root / 'mobile_build/.tools/build-manager/snapshots' / ('a' * 64)
            snapshot.mkdir(parents=True)
            (snapshot / '.manager-source.json').touch()
            with patch.dict(os.environ, {}, clear=True), patch('logistics_build.build_retention.clean') as clean:
                clean_builds(root / 'mobile_build')
                clean.assert_called_once_with(root, apply=True, snapshots=True)
                clean.reset_mock()
                clean_builds(snapshot / 'mobile_build')
                clean.assert_called_once_with(snapshot, apply=True, snapshots=False)

    def test_snapshot_compiler_cache_discovery_stays_inside_owned_snapshot_paths(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            snapshots = root / 'mobile_build/.tools/build-manager/snapshots'
            outside = root / 'unowned'
            outside_build = outside / 'build'
            (outside_build / 'testflight/101/derived').mkdir(parents=True)
            for index, relative, target in (
                (1, 'mobile_build', outside),
                (2, 'mobile_build/build', outside_build),
                (3, 'mobile_build/build/testflight', outside_build / 'testflight'),
            ):
                snapshot = snapshots / (str(index) * 64)
                link = snapshot / relative
                link.parent.mkdir(parents=True)
                (snapshot / '.manager-source.json').write_text('{}')
                link.symlink_to(target, target_is_directory=True)

            owned = snapshots / ('4' * 64)
            (owned / 'mobile_build/build/testflight/102/derived').mkdir(parents=True)
            (owned / '.manager-source.json').write_text('{}')
            with patch.object(Path, 'iterdir', autospec=True, side_effect=Path.iterdir) as directories:
                specs = list(snapshot_intermediates(root))
            self.assertEqual([call.args[0] for call in directories.call_args_list],
                             [snapshots, owned / 'mobile_build/build/testflight'])
            cache_roots = {spec['root'] for _, spec in specs}
            self.assertIn(owned / 'mobile_build/build/testflight/102', cache_roots)
            self.assertFalse(any(path.name == '101' for path in cache_roots))

    def test_scratch_command_keeps_document_history_out_of_parent_storage(self):
        from logistics_build.build_retention import main
        from services.documents.catalog import DocumentCatalog
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            live = root / 'live'
            catalog = DocumentCatalog(live / 'Cache', recent=True)
            catalog.remember(dict(type='local', path='/personal/Note.md'), 'Note.md', {})
            before = catalog.path().read_bytes()
            evidence = root / 'probe.json'
            command = '''
import json, os, sys
from pathlib import Path
from commonUtils.filesystem.storage import cache_directory
from services.documents.catalog import DocumentCatalog
store = DocumentCatalog(cache_directory(), recent=True)
store.remember(dict(type='local', path=str(Path.cwd() / 'Welcome.md')), 'Welcome.md', {})
Path(sys.argv[1]).write_text(json.dumps(dict(storage=os.environ['COMMONUTILS_STORAGE_ROOT'],
    titles=[row['title'] for row in store.entries('recent')])))
'''
            arguments = ['retention', '--root', str(root), '--scratch', sys.executable, '-c', command, str(evidence)]
            with patch.dict(os.environ, COMMONUTILS_STORAGE_ROOT=str(live)), patch.object(sys, 'argv', arguments):
                self.assertEqual(main(), 0)
                self.assertEqual(os.environ['COMMONUTILS_STORAGE_ROOT'], str(live))
            result = json.loads(evidence.read_text())
            self.assertEqual(result['titles'], ['Welcome.md'])
            self.assertTrue(Path(result['storage']).is_relative_to(root / 'tmp/runs/scratch'))
            self.assertFalse(Path(result['storage']).exists())
            self.assertEqual(catalog.path().read_bytes(), before)

    def setUp(self):
        # Project fixtures must never inventory the developer's real Xcode caches.
        mock = patch('logistics_build.xcode_storage.storage_group', return_value=dict(
            root=Path('/__no_xcode_fixture__'), eligible=lambda p: False))
        mock.start()
        self.addCleanup(mock.stop)

    def test_reviewed_legacy_outputs_respect_age_pins_leases_and_unknown_evidence(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            parent = root / 'mobile_build/build'
            for number in range(1, 9):
                path = parent / f'probe-{number}'
                path.mkdir(parents=True)
                enroll_output(path.name, root)
                os.utime(path, (number, number))
            (parent / 'probe-1/.keep').touch()
            os.utime(parent / 'probe-1', (1, 1))
            (parent / 'old-evidence').mkdir()
            (parent / 'old-evidence/report.json').write_text('{}')
            recent = parent / 'recent'
            recent.mkdir()
            enroll_output(recent.name, root)
            # Enrollment refreshes age, even when adopting an old directory.
            with lease(parent / 'probe-2'):
                os.utime(parent / 'probe-2', (2, 2))
                preview = clean(root)
                self.assertEqual({Path(p).name for p in preview}, {'probe-3', 'probe-4', 'probe-5', 'probe-6'})
                self.assertEqual(clean(root, apply=True), preview)
            for name in ('probe-1', 'probe-2', 'probe-7', 'probe-8', 'recent', 'old-evidence'):
                self.assertTrue((parent / name).is_dir(), name)
            rows = storage_inventory(root)
            self.assertTrue(any(row['group'] == 'Reviewed build outputs' for row in rows))
            self.assertFalse(any(row['name'] == 'old-evidence' for row in rows))

    def test_snapshot_budget_can_expire_recent_snapshots_but_keeps_pins_and_locks(self):
        import time
        from build_manager.locking import workspace_lock
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            parent = root / 'tmp/build/snapshots'  # The legacy root keeps no newest entries.
            stamp = time.time() - 7200
            for i in range(7):
                path = parent / (str(i) * 64); path.mkdir(parents=True)
                (path / '.manager-source.json').write_text('{}')
                os.utime(path, (stamp + i, stamp + i))
            (parent / ('0' * 64) / '.keep').touch()
            os.utime(parent / ('0' * 64), (stamp, stamp))
            with workspace_lock((parent / ('1' * 64)).with_suffix('.lock')), \
                    patch('build_manager.retention.allocated_bytes', return_value=10 * 1024 ** 3):
                preview = clean(root)
                self.assertEqual({Path(p).name for p in preview}, {'2' * 64, '3' * 64})
                self.assertEqual(clean(root, apply=True), preview)
            self.assertTrue(all((parent / (str(i) * 64)).exists() for i in (0, 1, 4, 5, 6)))

    def test_device_workspace_cleanup_uses_recipe_identity_and_operation_lock(self):
        import json
        from build_manager.locking import workspace_lock
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            parent = root / 'mobile_build/.tools/build-manager/workspaces/devices/ios'
            for i in range(7):
                path = parent / (str(i) * 32); path.mkdir(parents=True)
                (path / 'recipe.json').write_text(json.dumps(dict(schema=1, platform='ios', workspace=str(path))))
                os.utime(path / 'recipe.json', (1000 + i, 1000 + i))
                os.utime(path, (1000 + i, 1000 + i))
            unknown = parent / ('a' * 32); unknown.mkdir()
            (parent / ('0' * 32) / '.keep').touch()
            os.utime(parent / ('0' * 32), (1000, 1000))
            with workspace_lock(parent / ('1' * 32) / 'operation.lock'):
                os.utime(parent / ('1' * 32), (1001, 1001))
                preview = clean(root)
                self.assertEqual({Path(p).name for p in preview}, {'2' * 32, '3' * 32})
                self.assertEqual(clean(root, apply=True), preview)
            self.assertTrue(unknown.exists())

    def test_enrollment_rejects_reserved_missing_and_linked_outputs(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            parent = root / 'mobile_build/build'
            parent.mkdir(parents=True)
            for name in ('testflight', 'firebase', 'physical-device', '../escape', '.hidden', 'missing'):
                with self.assertRaises(ValueError, msg=name):
                    enroll_output(name, root)
            outside = root / 'evidence'
            outside.mkdir()
            (parent / 'linked').symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                enroll_output('linked', root)
            output = parent / 'marker-link'
            output.mkdir()
            (outside / 'marker').write_text('preserve')
            (output / '.manager-build-output').symlink_to(outside / 'marker')
            with self.assertRaises(ValueError):
                enroll_output(output.name, root)
            self.assertEqual(clean(root, apply=True), [])
            self.assertEqual((outside / 'marker').read_text(), 'preserve')

    def test_preview_and_cleanup_preserve_configuration_and_unknown_outputs(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for provider in ('firebase', 'testflight'):
                for number in range(1, 6):
                    path = root / 'mobile_build/build' / provider / str(number)
                    path.mkdir(parents=True)
                    os.utime(path, (number, number))
                (path.parent / 'manual-backup').mkdir()
            private = root / 'mobile_build/.tools/build-manager'
            private.mkdir(parents=True)
            profile = private / 'profile.json'
            profile.write_text('private configuration')
            preview = clean(root)
            self.assertEqual(len(preview), 4)
            self.assertTrue(all(Path(p).exists() for p in preview))
            self.assertEqual(clean(root, apply=True), preview)
            self.assertTrue(profile.exists())
            self.assertTrue((root / 'mobile_build/build/firebase/manual-backup').exists())

    def test_provider_budget_prunes_recent_builds_outside_the_newest_three_and_grace(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            parent = root / 'mobile_build/build/firebase'
            now = time.time()
            builds = [parent / str(number) for number in range(1, 6)]
            for path, age in zip(builds, (7200, 1800, 1500, 1200, 900)):
                path.mkdir(parents=True)
                os.utime(path, (now - age, now - age))
            with patch('build_manager.retention.allocated_bytes', return_value=300 * 1024 ** 2):
                self.assertEqual(clean(root), [str(builds[0])])
                self.assertEqual(clean(root, apply=True), [str(builds[0])])
            self.assertTrue(all(path.is_dir() for path in builds[1:]))

    def test_scratch_removed_after_error_and_keep_is_explicit(self):
        with TemporaryDirectory() as directory:
            with self.assertRaises(ValueError), scratch(directory) as path:
                (path / 'big-output').touch()
                raise ValueError('failed probe')
            self.assertFalse(path.exists())
            with scratch(directory) as kept:
                (kept / '.keep').touch()
            self.assertTrue(kept.exists())

    def test_scratch_retention_keeps_legacy_group_and_respects_both_roots(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for relative, label in (('test-results/build-scratch', 'Disposable scratch'),
                                    ('tmp/runs/scratch', 'Disposable scratch / tmp')):
                with self.subTest(relative=relative):
                    parent = root / relative
                    old, active, pinned, latest = (parent / ('run-' + name)
                                                   for name in ('old', 'active', 'pinned', 'latest'))
                    for path in (old, active, pinned, latest):
                        path.mkdir(parents=True)
                        (path / '.manager-scratch').touch()
                    (pinned / '.keep').touch()
                    unknown = parent / 'historical-checkout'
                    unknown.mkdir()
                    (unknown / '.git').write_text('gitdir: elsewhere')
                    with lease(active):
                        for stamp, path in enumerate((old, active, pinned, latest, unknown), 1):
                            os.utime(path, (stamp, stamp))
                        self.assertEqual(clean(root, snapshots=False), [str(old)])
                        self.assertTrue(old.exists())
                        self.assertEqual(clean(root, snapshots=False, apply=True), [str(old)])
                        self.assertFalse(old.exists())
                    self.assertTrue(all(path.exists() for path in (active, pinned, latest, unknown)))
                    rows = {row['name'] for row in storage_inventory(root) if row['group'] == label}
                    self.assertEqual(rows, {active.name, pinned.name, latest.name})
                    outcome = delete_storage(root, {label: [latest.name]})
                    self.assertEqual(outcome['removed'], [str(latest)])

    def test_scratch_refuses_linked_output_root(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            outside = root / 'outside'
            outside.mkdir()
            (root / 'tmp').symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'linked storage'), scratch(root):
                self.fail('Linked output root was accepted')
            self.assertEqual(list(outside.iterdir()), [])

    def test_pinned_video_workspace_reuse_obeys_the_lease_in_both_roots(self):
        from mobile_build.validation.video import android_pip as pip

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with patch.object(pip, 'ROOT', root):
                for relative in ('tmp/runs/scratch', 'test-results/build-scratch'):
                    with self.subTest(relative=relative):
                        workspace = root / relative / 'run-video'
                        workspace.mkdir(parents=True)
                        (workspace / '.manager-scratch').touch()
                        pin = workspace / '.keep'
                        pin.touch()
                        with lease(workspace), self.assertRaises(RuntimeError):
                            with pip.retained_workspace(workspace):
                                self.fail('Retained workspace was reused during an active lease')
                        self.assertTrue(pin.exists())
                        with pip.retained_workspace(workspace, keep=True) as reused:
                            self.assertEqual(reused, workspace)
                        self.assertTrue(pin.exists())
                        with pip.retained_workspace(workspace):
                            pass
                        self.assertFalse(workspace.exists())


if __name__ == '__main__':
    unittest.main()
