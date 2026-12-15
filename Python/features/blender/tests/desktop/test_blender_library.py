"""Archive metadata, release resolution and preset publication/rollback contracts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from dataclasses import replace
import errno
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from features.blender.addons.library import AddonLibrary
from features.blender.addons.packages import inspect_package
from features.blender.presets.manager import BlenderManager
from features.blender.installation.releases import load_releases


class BlenderLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.manager = BlenderManager(self.root / 'managed')
        self.library = AddonLibrary(self.manager, provided_root=self.root / 'provided')
        self.release = load_releases(platform='windows-x64')[0]
        self.preset = self.manager.create_preset(self.release, 'Art')

    def package(self, filename, version=(1, 0, 0), minimum=(3, 2, 0), body='', module='tool'):
        path = self.root / filename
        with zipfile.ZipFile(path, 'w') as archive:
            info = {'name': 'Blue Hole' if module == 'BlueHole' else 'Artist Tool', 'version': version}
            if minimum:
                info['blender'] = minimum
            archive.writestr(f'{module}/__init__.py', f'bl_info={info!r}\n' + body)
            archive.writestr(f'{module}/helper.py', '# companion module')
        return path

    def extension(self, filename, *, module='tool', version='2.0.0', minimum='5.3.0'):
        path = self.root / filename
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('blender_manifest.toml', f'id="{module}"\nname="Artist Tool"\n'
                             f'version="{version}"\ntype="add-on"\nblender_version_min="{minimum}"\n'
                             'platforms=["windows-x64"]\n')
            archive.writestr('__init__.py', '# extension')
        return path

    def test_selection_switches_formats_and_survives_removal_of_one_archive(self):
        from shutil import copyfile

        self.library.provided_root.mkdir()
        legacy = self.library.provided_root / 'legacy.zip'
        copyfile(self.package('tool.zip', module='Tool'), legacy)
        self.library.save_pending_selection(self.release, 'Art', ['legacy:Tool'],
                                            bluehole={'enabled': False, 'branch': 'main'})
        with patch.object(self.manager, 'executable', return_value=Path('/unused/blender')), \
                patch('features.blender.addons.scanning.run_blender_script') as run:
            self.library.apply(self.release, 'Art', ['legacy:Tool'])
            self.assertTrue((self.preset / 'scripts/addons/Tool/__init__.py').is_file())
            copyfile(self.extension('replacement.zip'), self.library.provided_root / 'extension.zip')
            copyfile(self.extension('unrelated.zip', module='unrelated'), self.library.provided_root / 'unrelated.zip')
            older = replace(self.release, version='5.2.2')
            other_platform = replace(self.release, platform='macos-arm64')
            self.assertEqual(self.library.resolve('extension:tool', older).identity, 'legacy:Tool')
            self.assertEqual(self.library.resolve('legacy:Tool', other_platform).identity, 'legacy:Tool')
            self.assertIsNone(self.library.resolve('extension:unrelated', older))
            self.assertEqual(self.library.resolve('legacy:Tool', self.release).identity, 'extension:tool')
            run.side_effect = lambda exe, env, script, request, **kwargs: requests.append(json.loads(request.read_text()))
            requests = []
            self.library.apply(self.release, 'Art', ['legacy:Tool', 'extension:tool'])
            self.assertEqual(requests[-1]['enable'], ['bl_ext.logistics.tool'])
            self.assertEqual(requests[-1]['disable'], ['Tool'])
            self.assertFalse((self.preset / 'scripts/addons/Tool').exists())
            self.assertTrue((self.preset / 'extensions/logistics/tool/__init__.py').is_file())
            state = self.library.selection(self.preset)
            self.assertEqual(state['selected'], ['legacy:Tool'])
            self.assertEqual(list(state['installed']), ['extension:tool'])
            self.assertEqual(state['replacements'], {'extension:tool': 'legacy:Tool'})
            copied = self.manager.duplicate_preset(self.release, 'Art', 'Art', target_release=older)
            self.library.apply(older, 'Art', state['selected'])
            self.assertTrue((copied / 'scripts/addons/Tool/__init__.py').is_file())
            self.assertFalse((copied / 'extensions/logistics/tool').exists())
            legacy.unlink()
            self.library.apply(self.release, 'Art', state['selected'])
            self.assertEqual(self.library.selection(self.preset), state)

    def test_replacement_refuses_an_unmanaged_legacy_copy(self):
        self.library.add(self.package('legacy.zip'))
        self.library.for_preset(self.preset).add(self.extension('extension.zip'))
        unmanaged = self.preset / 'scripts/addons/tool'
        unmanaged.mkdir()
        (unmanaged / '__init__.py').write_text('# unmanaged')
        with patch.object(self.manager, 'executable', return_value=Path('/unused/blender')), \
                patch('features.blender.addons.scanning.run_blender_script') as run:
            with self.assertRaisesRegex(ValueError, 'installed outside the addon library'):
                self.library.apply(self.release, 'Art', ['legacy:tool'])
        run.assert_not_called()
        self.assertEqual((unmanaged / '__init__.py').read_text(), '# unmanaged')

    def test_local_bluehole_link_rolls_back_and_github_replaces_only_the_link(self):
        from commonUtils.filesystem.links import is_junction

        checkout = self.root / 'checkout'
        checkout.mkdir()
        subprocess.run(['git', 'init', '-q', str(checkout)], check=True)
        source = checkout / '__init__.py'
        original = 'bl_info={"name":"Blue Hole","version":(1,0,0),"blender":(5,2,2)}\n'
        source.write_text(original)
        profile = checkout / 'keymaps/deluxe-defaults.json'
        profile.parent.mkdir()
        profile.write_text('{}')
        config = {'enabled': True, 'branch': 'alpha', 'source': 'local', 'path': str(checkout)}
        self.library.save_pending_selection(self.release, 'Art', [], bluehole=config)
        destination = self.preset / 'scripts/addons/BlueHole'
        remote_package = inspect_package(self.package('remote.zip', body='# from GitHub', module='BlueHole'))
        with patch.object(self.manager, 'executable', return_value=Path('/unused/blender')), \
                patch('features.blender.addons.bluehole.update', return_value=(remote_package, 'a' * 40)) as update, \
                patch('features.blender.addons.scanning.run_blender_script') as run:
            self.library.apply(self.release, 'Art', [])
            self.assertTrue(destination.is_symlink() or is_junction(destination))
            self.assertEqual(destination.resolve(), checkout.resolve())
            source.write_text(original + '# unstaged edit')
            self.assertEqual((destination / '__init__.py').read_text(), original + '# unstaged edit')
            (destination / 'keymaps/deluxe-defaults.json').write_text('{"edited": true}')
            self.assertEqual(profile.read_text(), '{"edited": true}')
            self.assertEqual(self.library.selection(self.preset)['installed_bluehole'],
                             {'source': 'local', 'path': str(checkout.resolve()), 'version': '1.0.0'})
            update.assert_not_called()
            copied = self.manager.duplicate_preset(self.release, 'Art', 'Copy')
            self.assertFalse((copied / 'scripts/addons/BlueHole').exists())
            self.library.apply(self.release, 'Copy', [])
            self.manager.remove_preset(self.release, 'Copy')
            self.assertTrue(source.is_file())
            state = self.library.selection(self.preset)
            github = {'enabled': True, 'branch': 'alpha', 'auto_update': False}
            run.side_effect = OSError('prepare failed')
            with self.assertRaisesRegex(OSError, 'prepare failed'):
                self.library.apply(self.release, 'Art', [], bluehole=github)
            self.assertEqual(self.library.selection(self.preset), state)
            self.assertEqual(destination.resolve(), checkout.resolve())
            run.side_effect = None
            self.library.apply(self.release, 'Art', [], bluehole=github)
            self.assertFalse(destination.is_symlink() or is_junction(destination))
            self.assertIn('# from GitHub', (destination / '__init__.py').read_text())
            self.assertEqual(source.read_text(), original + '# unstaged edit')
            self.assertEqual(profile.read_text(), '{"edited": true}')
            self.assertEqual(self.library.selection(self.preset)['installed_bluehole']['commit'], 'a' * 40)
            entry = destination / '__init__.py'
            downloaded = entry.read_text()
            entry.write_text(downloaded + '# edited installed copy')
            github['auto_update'] = True
            update.return_value = (remote_package, 'b' * 40)
            self.library.apply(self.release, 'Art', [], bluehole=github)
            self.assertEqual(entry.read_text(), downloaded)
            self.assertEqual(profile.read_text(), '{"edited": true}')

    def test_failed_bluehole_restore_keeps_previous_install_until_recovery(self):
        import shutil

        from features.blender.addons.library import RECOVERY_DIRECTORY, SELECTION_FILE

        release = replace(self.release, version='5.2.2')
        preset = self.manager.create_preset(release, 'Rollback Fault')
        choice = {'enabled': True, 'source': 'github', 'branch': 'alpha', 'auto_update': True}
        one, two = [(replace(inspect_package(self.package(f'{version}.zip', (version, 0, 0), (5, 2, 2),
                                                         module='BlueHole')), branch='blender-5.2.2/alpha'),
                     f'{version:040x}') for version in (1, 2)]
        manifest = Path(SELECTION_FILE)
        prefs = Path('config/userpref.blend')
        profile = Path('config/bluehole/keymaps.json')
        payload = Path('scripts/addons/BlueHole/__init__.py')
        recovery = preset / RECOVERY_DIRECTORY
        copytree = shutil.copytree

        def fail_restore(source, destination, *args, **kwargs):
            if source == recovery / 'config':
                raise OSError('Injected rollback restore failure')
            return copytree(source, destination, *args, **kwargs)

        with patch.object(self.manager, 'executable', return_value=Path('/unused/blender')), \
                patch('features.blender.addons.bluehole.update', return_value=one) as update, \
                patch('features.blender.addons.scanning.run_blender_script') as provision:
            self.library.apply(release, 'Rollback Fault', [], bluehole=choice)
            (preset / profile).parent.mkdir()
            (preset / profile).write_bytes(b'fixture personal edits')
            (preset / prefs).write_bytes(b'fixture Blender preferences')
            previous = {path: (preset / path).read_bytes() for path in (manifest, prefs, profile, payload)}
            self.assertFalse(recovery.exists())
            update.return_value = two
            provision.side_effect = OSError('Injected Blender provisioning failure')
            with self.assertRaisesRegex(OSError, 'Injected Blender provisioning failure'):
                self.library.apply(release, 'Rollback Fault', [], bluehole=choice)
            self.assertEqual({path: (preset / path).read_bytes() for path in previous}, previous)
            self.assertFalse(recovery.exists())

            with patch.object(shutil, 'copytree', side_effect=fail_restore), self.assertRaises(OSError) as failure:
                self.library.apply(release, 'Rollback Fault', [], bluehole=choice)
            self.assertEqual(str(failure.exception).splitlines(), [
                'Blender addon update failed: Injected Blender provisioning failure',
                'Rollback failed: Injected rollback restore failure',
                f'Recovery folder: {recovery}',
            ])
            self.assertEqual({path: (recovery / path).read_bytes() for path in previous}, previous)
            self.assertEqual((preset / manifest).read_bytes(), previous[manifest])
            self.assertNotEqual((preset / payload).read_bytes(), previous[payload])
            self.assertFalse((preset / profile).exists())

            reopened = AddonLibrary(BlenderManager(self.manager.root), provided_root=self.library.provided_root)
            with self.assertRaisesRegex(OSError, 'Blender preset needs recovery'):
                reopened.selection(preset)
            with self.assertRaisesRegex(OSError, 'Blender preset needs recovery'):
                self.manager.launch(release, 'Rollback Fault')
            calls = update.call_count
            with self.assertRaisesRegex(OSError, 'Blender preset needs recovery'):
                self.library.apply(release, 'Rollback Fault', [], bluehole=choice)
            self.assertEqual(update.call_count, calls)

            # Restore from copies while the guard remains in place. Retire it only after verification.
            for folder in ('config', 'scripts', 'extensions', 'addon-data'):
                live = preset / folder
                if live.exists():
                    live.rename(self.root / f'candidate-{folder}')
                if (recovery / folder).exists():
                    copytree(recovery / folder, live, symlinks=True)
            shutil.copy2(recovery / manifest, preset / manifest)
            self.assertEqual({path: (preset / path).read_bytes() for path in previous}, previous)
            recovery.rename(self.root / 'recovered')
            self.assertEqual(reopened.selection(preset)['installed_bluehole']['version'], '1.0.0')
            provision.side_effect = None
            self.library.apply(release, 'Rollback Fault', [], bluehole=choice)
            self.assertEqual(reopened.selection(preset)['installed_bluehole']['version'], '2.0.0')
            self.assertEqual((preset / profile).read_bytes(), previous[profile])
            self.assertEqual((preset / prefs).read_bytes(), previous[prefs])
            self.assertFalse(recovery.exists())

    def test_failed_local_restore_removes_candidate_link_and_keeps_original_link(self):
        import shutil

        from commonUtils.filesystem.links import is_junction
        from features.blender.addons.library import RECOVERY_DIRECTORY

        checkouts = [self.root / name for name in ('original', 'candidate')]
        for version, checkout in enumerate(checkouts, 1):
            subprocess.run(['git', 'init', '-q', str(checkout)], check=True)
            (checkout / '__init__.py').write_text(
                f'bl_info={{"name":"Blue Hole","version":({version},0,0),"blender":(5,2,2)}}')
            (checkout / 'keymaps').mkdir()
            (checkout / 'keymaps/deluxe-defaults.json').write_text('{}')
            (checkout / 'personal.bin').write_bytes(bytes([version]))

        def snapshot():
            return {path: path.read_bytes() for checkout in checkouts
                    for path in checkout.rglob('*') if path.is_file()}

        original = snapshot()
        recovery = self.preset / RECOVERY_DIRECTORY
        live_link = self.preset / 'scripts/addons/BlueHole'
        saved_link = recovery / 'BlueHole-link'
        copytree = shutil.copytree

        def fail_restore(source, destination, *args, **kwargs):
            if source == recovery / 'config':
                raise OSError('Injected rollback restore failure')
            return copytree(source, destination, *args, **kwargs)

        choice = {'enabled': True, 'source': 'local', 'branch': 'alpha'}
        with patch.object(self.manager, 'executable', return_value=Path('/unused/blender')), \
                patch('features.blender.addons.scanning.run_blender_script') as provision:
            self.library.apply(self.release, 'Art', [], bluehole={**choice, 'path': str(checkouts[0])})
            provision.side_effect = OSError('Injected Blender provisioning failure')
            with patch.object(shutil, 'copytree', side_effect=fail_restore), \
                    self.assertRaisesRegex(OSError, 'Rollback failed'):
                self.library.apply(self.release, 'Art', [], bluehole={**choice, 'path': str(checkouts[1])})
            self.assertFalse(live_link.exists())
            self.assertTrue(saved_link.is_symlink() or is_junction(saved_link))
            self.assertEqual(saved_link.resolve(), checkouts[0].resolve())
            self.assertEqual(snapshot(), original)

            copytree(recovery / 'config', self.preset / 'config', symlinks=True)
            saved_link.rename(live_link)
            recovery.rename(self.root / 'verified-link-backup')
            self.assertEqual(live_link.resolve(), checkouts[0].resolve())
            provision.side_effect = None
            self.library.apply(self.release, 'Art', [], bluehole={**choice, 'path': str(checkouts[1])})
            self.assertEqual(live_link.resolve(), checkouts[1].resolve())
            self.assertFalse(recovery.exists())
            self.assertEqual(snapshot(), original)


    def test_import_refuses_destination_created_during_copy(self):
        from features.blender.addons import library
        package = self.package('racing.zip')
        addon = inspect_package(package)
        destination = self.library.root / addon.identity.replace(':', '-') / addon.version
        copy = library.copy_stream
        def copy_and_race(*args, **kwargs):
            copy(*args, **kwargs)
            destination.mkdir()
        with patch.object(library, 'copy_stream', side_effect=copy_and_race):
            with self.assertRaises(FileExistsError):
                self.library.add(package)
        self.assertEqual(list(destination.iterdir()), [])
        self.assertEqual(list(destination.parent.iterdir()), [destination])
        self.assertEqual(inspect_package(package).digest, addon.digest)

    def test_grouping_and_numeric_latest_compatible_resolution(self):
        self.library.add(self.package('old.zip', (1, 9, 0)))
        self.library.add(self.package('new.zip', (1, 10, 0)))
        self.library.add(self.package('future.zip', (2, 0, 0), (99, 0, 0)))
        entries = self.library.entries()
        self.assertEqual(len(entries), 3)
        self.assertEqual({entry.identity for entry in entries}, {'legacy:tool'})
        self.assertEqual(self.library.resolve('legacy:tool', self.release).version, '1.10.0')
        self.assertEqual(len(list(self.library.root.iterdir())), 1)

    def test_preset_packages_are_isolated_apply_and_follow_duplicate(self):
        other = self.manager.create_preset(self.release, 'Other')
        scoped = self.library.for_preset(self.preset)
        addon = scoped.add(self.package('private.zip'))
        self.assertEqual(addon.source, 'Preset')
        self.assertEqual(len(scoped.entries()), 1)
        self.assertEqual(self.library.for_preset(other).entries(), [])
        self.assertEqual(self.library.entries(shared_only=True), [])
        with patch.object(self.manager, 'executable', return_value=Path('/unused/blender')), patch('features.blender.addons.scanning.run_blender_script'):
            self.library.apply(self.release, 'Art', [addon.identity], bluehole={'enabled': False, 'branch': 'main'})
        self.assertTrue((self.preset / 'scripts/addons/tool/__init__.py').exists())
        copied = self.manager.duplicate_preset(self.release, 'Art', 'Copy')
        self.assertEqual(self.library.for_preset(copied).entries()[0].digest, addon.digest)

    def test_legacy_personal_packages_remain_visible_only_where_selected(self):
        import json
        self.library.add(self.package('legacy.zip'))
        other = self.manager.create_preset(self.release, 'Other')
        (self.preset / '.logistics-addons.json').write_text(json.dumps({'selected': ['legacy:tool'], 'installed': {}}))
        self.assertEqual(self.library.for_preset(self.preset).entries()[0].source, 'Personal')
        self.assertEqual(self.library.for_preset(other).entries(), [])

    def test_pending_selection_respects_preset_lock_and_retains_installation(self):
        import json
        from features.blender.installation.install import installation_lock

        release = next(item for item in load_releases(platform='windows-x64') if item.version == '4.5.1')
        preset = self.manager.create_preset(release, 'Legacy')
        installed = {'legacy:tool': {'module': 'tool', 'path': 'scripts/addons/tool', 'digest': 'fixture'}}
        selection_file = preset / '.logistics-addons.json'
        selection_file.write_text(json.dumps({
            'selected': ['legacy:tool'], 'installed': installed,
            'bluehole': {'enabled': True, 'branch': 'main', 'commit': 'a' * 40, 'deluxe_stamp': 'fixture'},
        }), encoding='utf-8')
        original = selection_file.read_bytes()
        config = {'enabled': True, 'branch': 'beta', 'deluxe': True}
        with installation_lock(preset):
            with self.assertRaisesRegex(ValueError, 'Another operation'):
                self.library.save_pending_selection(release, 'Legacy', [], bluehole=config)
        self.assertEqual(selection_file.read_bytes(), original)
        # Pending choices are metadata only; the running Blender files stay put.
        with patch.object(self.manager, 'running', return_value=True):
            self.library.save_pending_selection(release, 'Legacy', [], bluehole=config)
        self.assertEqual(self.library.selection(preset), {
            'selected': [], 'installed': installed,
            'installed_bluehole': {'branch': 'main', 'commit': 'a' * 40},
            'bluehole': {**config, 'deluxe_stamp': 'fixture', 'auto_update': True},
        })

    def test_import_does_not_execute_code_unknown_is_not_auto_resolved_and_conflicts_refused(self):
        path = self.package('unknown.zip', minimum=None, body='raise RuntimeError("must never execute")')
        self.library.add(path)
        self.assertIsNone(self.library.resolve('legacy:tool', self.release))
        self.library.add(path)  # exact duplicate is idempotent
        with self.assertRaisesRegex(ValueError, 'different contents'):
            self.library.add(self.package('different.zip', minimum=None, body='different=True'))

    def test_dated_revisions_keep_same_version_and_choose_latest_compatible(self):
        early = self.package('Tool_1.0.0_2026_10_01.zip', body='revision="first"')
        later = self.package('Tool_1.0.0_2026_10_12.zip', body='revision="second"')
        self.library.add(early)
        imported = self.library.add(later)
        self.assertEqual(imported.published, '2026-10-12')
        self.assertEqual(len(self.library.entries()), 2)
        self.assertEqual(self.library.resolve('legacy:tool', self.release).published, '2026-10-12')
        self.assertEqual(self.library.resolve('legacy:tool', self.release).package_name, later.name)
        self.library.add(self.package('Tool_2.0.0_2026_10_13.zip', version=(2, 0, 0), minimum=(99, 0, 0)))
        self.assertEqual(self.library.resolve('legacy:tool', self.release).version, '1.0.0')

    def test_provided_dated_revisions_and_support_archives_are_discovered_separately(self):
        provided = self.root / 'provided'
        (provided / 'Tool').mkdir(parents=True)
        for day in ('01', '12'):
            path = self.package(f'Tool_1.0.0_2026_10_{day}.zip', body=f'revision={int(day)}')
            import shutil
            shutil.copy2(path, provided / 'Tool' / path.name)
        (provided / '_support').mkdir()
        (provided / '_support/backups.zip').write_bytes(b'not an addon')
        entries = self.library.entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual(self.library.resolve('legacy:tool', self.release).published, '2026-10-12')

    def test_invalid_and_conflicting_packages_are_reported_without_hiding_healthy_addons(self):
        import shutil
        provided = self.library.provided_root; provided.mkdir()
        (provided / 'broken.zip').write_bytes(b'broken')
        shutil.copy2(self.package('first.zip'), provided / 'first.zip')
        shutil.copy2(self.package('conflict.zip', body='different=True'), provided / 'conflict.zip')
        shutil.copy2(self.package('healthy.zip', module='healthy'), provided / 'healthy.zip')
        entries = self.library.entries(shared_only=True)
        self.assertEqual([entry.identity for entry in entries], ['legacy:healthy'])
        self.assertEqual(len(self.library.errors), 3)
        self.assertTrue(any('broken.zip' in error for error in self.library.errors))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')):
            with self.assertRaisesRegex(ValueError, 'No declared-compatible'):
                self.library.apply(self.release, 'Art', ['legacy:tool'], bluehole={'enabled': False, 'branch': 'main'})
        self.assertFalse((self.preset / 'scripts/addons/tool').exists())
        (provided / 'conflict.zip').unlink(); (provided / 'broken.zip').unlink()
        self.assertEqual(len(self.library.entries()), 2)
        self.assertEqual(self.library.errors, [])

    def test_metadata_cache_invalidates_modified_zip_and_accepts_legacy_nickname(self):
        from features.blender.addons import packages
        path = self.package('named.zip', version=(1, 13, 2, 'DeusEx'))
        with patch.object(packages, '_inspect_package', wraps=packages._inspect_package) as inspect:
            first = inspect_package(path)
            self.assertEqual(first.version, '1.13.2')
            self.assertEqual(inspect_package(path), first)
            self.assertEqual(inspect.call_count, 1)
            self.package('named.zip', version=(2, 0, 0))
            self.assertEqual(inspect_package(path).version, '2.0.0')
            self.assertEqual(inspect.call_count, 2)

    def test_repeated_catalog_refresh_reuses_metadata_and_discovers_new_packages(self):
        import shutil
        from features.blender.addons import packages
        provided = self.library.provided_root
        provided.mkdir()
        shutil.copyfile(self.package('first.zip'), provided / 'first.zip')
        with patch.object(packages, '_inspect_package', wraps=packages._inspect_package) as inspect:
            first = self.library.entries(shared_only=True)
            self.assertEqual(len(first), 1)
            self.assertEqual(self.library.entries(shared_only=True), first)
            self.assertEqual(inspect.call_count, 1)
            shutil.copyfile(self.package('second.zip', module='other'), provided / 'second.zip')
            self.assertEqual(len(self.library.entries(shared_only=True)), 2)
            self.assertEqual(inspect.call_count, 2)

    def test_extension_minimum_exclusive_maximum_and_platform(self):
        path = self.root / 'extension.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('blender_manifest.toml', 'id="tool"\nname="Tool"\nversion="1.0.0"\ntype="add-on"\nblender_version_min="4.2.0"\nblender_version_max="5.0.0"\nplatforms=["windows-x64"]\n')
            archive.writestr('__init__.py', '# extension')
        addon = self.library.add(path)
        from dataclasses import replace
        self.assertFalse(addon.compatible(replace(self.release, version='4.1.9')))
        self.assertTrue(addon.compatible(replace(self.release, version='4.2.0')))
        self.assertTrue(addon.compatible(replace(self.release, version='4.5.1')))
        self.assertFalse(addon.compatible(replace(self.release, version='5.0.0')))
        self.assertFalse(addon.compatible(replace(self.release, version='4.5.1', platform='macos-arm64')))

    def test_unsafe_or_ambiguous_packages_are_rejected(self):
        for extra in ('../outside.py', 'C:/outside.py', 'tool/../outside.py', 'TOOL/__init__.py'):
            path = self.package('unsafe.zip')
            with zipfile.ZipFile(path, 'a') as archive:
                archive.writestr(extra, '# bad')
            with self.assertRaises(ValueError):
                inspect_package(path)
        path = self.package('ambiguous.zip')
        with zipfile.ZipFile(path, 'a') as archive:
            archive.writestr('other/__init__.py', 'bl_info={"version":(1,0)}')
        with self.assertRaises(ValueError):
            inspect_package(path)

    def test_apply_update_remove_and_independent_presets(self):
        self.library.add(self.package('old.zip'))
        other = self.manager.create_preset(self.release, 'Other')
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), patch('features.blender.addons.scanning.run_blender_script') as run:
            self.library.apply(self.release, 'Art', ['legacy:tool'])
            run.assert_called_once()
            self.assertTrue((self.preset / 'scripts/addons/tool/helper.py').exists())
            self.assertFalse((other / 'scripts/addons/tool').exists())
            self.library.add(self.package('new.zip', (2, 0, 0), body='updated=True'))
            self.library.apply(self.release, 'Art', ['legacy:tool'])
            self.assertIn('updated=True', (self.preset / 'scripts/addons/tool/__init__.py').read_text())
            self.library.apply(self.release, 'Art', [])
            self.assertFalse((self.preset / 'scripts/addons/tool').exists())
            self.assertEqual(self.library.selection(self.preset)['selected'], [])

    def test_unchanged_launch_preserves_addon_local_files_and_repairs_missing_package(self):
        self.library.add(self.package('tool.zip'))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), patch('features.blender.addons.scanning.run_blender_script'):
            self.library.apply(self.release, 'Art', ['legacy:tool'], bluehole={'enabled': False, 'branch': 'main'})
            folder = self.preset / 'scripts/addons/tool'
            settings = folder / 'artist-settings.json'
            settings.write_text('{"artist":true}')
            helper = folder / 'helper.py'
            helper.write_text('# local edit')
            self.library.apply(self.release, 'Art', ['legacy:tool'], bluehole={'enabled': False, 'branch': 'main'})
            self.assertEqual(settings.read_text(), '{"artist":true}')
            self.assertEqual(helper.read_text(), '# local edit')
            (folder / '__init__.py').unlink()
            self.library.apply(self.release, 'Art', ['legacy:tool'], bluehole={'enabled': False, 'branch': 'main'})
            self.assertTrue((folder / '__init__.py').is_file())
            self.library.apply(self.release, 'Art', [], bluehole={'enabled': False, 'branch': 'main'})
            self.assertFalse(folder.exists())

    def test_failed_enable_restores_files_preferences_and_selection(self):
        self.library.add(self.package('old.zip'))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), patch('features.blender.addons.scanning.run_blender_script'):
            self.library.apply(self.release, 'Art', ['legacy:tool'])
        prefs = self.preset / 'config/userpref.blend'
        prefs.write_bytes(b'original preferences')
        state = (self.preset / '.logistics-addons.json').read_bytes()
        self.library.add(self.package('new.zip', (2, 0, 0), body='updated=True'))
        def fail(*args, **kwargs):
            prefs.write_bytes(b'failed preferences')
            raise ValueError('enable failed')
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), patch('features.blender.addons.scanning.run_blender_script', side_effect=fail):
            with self.assertRaisesRegex(ValueError, 'enable failed'):
                self.library.apply(self.release, 'Art', ['legacy:tool'])
        self.assertEqual(prefs.read_bytes(), b'original preferences')
        self.assertEqual((self.preset / '.logistics-addons.json').read_bytes(), state)
        self.assertNotIn('updated=True', (self.preset / 'scripts/addons/tool/__init__.py').read_text())

    def test_failed_publication_restores_missing_resources_and_pending_selection(self):
        self.library.add(self.package('tool.zip'))
        self.library.save_pending_selection(self.release, 'Art', ['legacy:tool'],
                                            bluehole={'enabled': False, 'branch': 'main'})
        selection = self.preset / '.logistics-addons.json'
        pending = selection.read_bytes()
        missing = [self.preset / folder for folder in ('config', 'datafiles')]
        for path in missing:
            path.rmdir()
        preferences = self.preset / 'config/userpref.blend'
        installed = self.preset / 'scripts/addons/tool'

        def prepare(*args, **kwargs):
            self.assertTrue((installed / '__init__.py').is_file())
            self.assertEqual(selection.read_bytes(), pending)
            preferences.write_bytes(b'prepared preferences')

        def fail_publication(*args):
            self.assertEqual(preferences.read_bytes(), b'prepared preferences')
            raise OSError('selection publication failed')

        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script', side_effect=prepare), \
                patch.object(self.library, '_publish_selection', side_effect=fail_publication):
            with self.assertRaisesRegex(OSError, 'selection publication failed'):
                self.library.apply(self.release, 'Art', ['legacy:tool'])
        self.assertEqual(selection.read_bytes(), pending)
        self.assertFalse(installed.exists())
        self.assertEqual([path.name for path in missing if path.exists()], [])

    def test_cancel_during_extraction_restores_resources_and_selection(self):
        from commonUtils.runtime.operations import OperationCancelled
        from features.blender.addons import library as module
        self.library.add(self.package('old.zip'))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'):
            self.library.apply(self.release, 'Art', ['legacy:tool'])
        (self.preset / 'config/userpref.blend').write_bytes(b'artist preferences')
        data = self.preset / 'addon-data/bluehole/envFiles/artist/settings.ini'
        data.parent.mkdir(parents=True)
        data.write_bytes(b'artist environment')
        resources = ('config', 'scripts', 'extensions', 'addon-data')
        def snapshot():
            return {path.relative_to(self.preset): path.read_bytes()
                    for folder in resources for path in (self.preset / folder).rglob('*') if path.is_file()}
        before = snapshot()
        selection = (self.preset / '.logistics-addons.json').read_bytes()
        self.library.add(self.package('new.zip', (2, 0, 0), body='updated=True'))
        cancelled = False
        copy = module.copy_stream
        def cancel_after_extract(source, output, **kwargs):
            nonlocal cancelled
            copy(source, output, **kwargs)
            if Path(output.name) == self.preset / 'scripts/addons/tool/__init__.py':
                cancelled = True
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(module, 'copy_stream', side_effect=cancel_after_extract), \
                patch('features.blender.addons.scanning.run_blender_script') as run:
            with self.assertRaises(OperationCancelled):
                self.library.apply(self.release, 'Art', ['legacy:tool'], cancelled=lambda: cancelled)
        self.assertTrue(cancelled)
        run.assert_not_called()
        self.assertEqual(snapshot(), before)
        self.assertEqual((self.preset / '.logistics-addons.json').read_bytes(), selection)
        self.assertEqual(list(self.preset.parent.glob('.addon-update-*')), [])

    def test_zip_replaced_after_resolution_aborts_before_mutating_preset(self):
        package = self.package('tool.zip')
        self.library.add(package)
        scoped = self.library.for_preset(self.preset)
        scoped.add(self.package('private.zip', (2, 0, 0)))
        original_resolve = self.library.resolve
        datafiles = self.preset / 'datafiles'
        datafiles.rmdir()
        before = self.preset / 'config/userpref.blend'; before.write_bytes(b'artist preferences')
        def race(*args, **kwargs):
            addon = original_resolve(*args, **kwargs)
            with zipfile.ZipFile(addon.package, 'w') as archive:
                archive.writestr('tool/__init__.py', 'bl_info={"name":"Tool","version":(9,0,0),"blender":(3,0,0)}')
            return addon
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(self.library, 'resolve', side_effect=race), \
                patch('features.blender.addons.scanning.run_blender_script') as run:
            with self.assertRaisesRegex(ValueError, 'ZIP changed before installation'):
                self.library.apply(self.release, 'Art', ['legacy:tool'], bluehole={'enabled': False, 'branch': 'main'})
        run.assert_not_called()
        self.assertEqual(before.read_bytes(), b'artist preferences')
        self.assertFalse(datafiles.exists())
        self.assertFalse((self.preset / 'scripts/addons/tool').exists())
        self.assertFalse((self.preset / '.logistics-addons.json').exists())

    def test_extraction_uses_verified_snapshot_when_source_changes_later(self):
        from features.blender.addons import library as module
        addon = self.library.for_preset(self.preset).add(self.package('tool.zip'))
        inspect = module.inspect_package
        def race(path):
            parsed = inspect(path)
            if Path(path).parent.name == 'packages':
                with zipfile.ZipFile(addon.package, 'w') as archive:
                    archive.writestr('tool/__init__.py', 'bl_info={"name":"Tool","version":(9,0,0),"blender":(3,0,0)}')
            return parsed
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(module, 'inspect_package', side_effect=race), \
                patch('features.blender.addons.scanning.run_blender_script'):
            self.library.apply(self.release, 'Art', ['legacy:tool'], bluehole={'enabled': False, 'branch': 'main'})
        self.assertEqual(inspect(addon.package).version, '9.0.0')
        self.assertIn('(1, 0, 0)', (self.preset / 'scripts/addons/tool/__init__.py').read_text())
        self.assertEqual(self.library.selection(self.preset)['installed']['legacy:tool']['digest'], addon.digest)

    def test_apply_preserves_executable_permission_for_bundled_helpers(self):
        import os
        path = self.package('engine.zip')
        with zipfile.ZipFile(path, 'a') as archive:
            engine = zipfile.ZipInfo('tool/bin/engine')
            engine.create_system = 3
            engine.external_attr = 0o100755 << 16
            archive.writestr(engine, b'engine fixture')
        self.library.add(path)
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'):
            self.library.apply(self.release, 'Art', ['legacy:tool'])
        installed = self.preset / 'scripts/addons/tool/bin/engine'
        self.assertEqual(installed.read_bytes(), b'engine fixture')
        if os.name != 'nt':
            self.assertEqual(installed.stat().st_mode & 0o777, 0o755)

    def test_runtime_deluxe_ignores_old_stamping_choice_and_preserves_preset(self):
        from features.blender.addons import bluehole

        release = next(item for item in load_releases(platform='windows-x64') if item.version == '5.2.2')
        preset = self.manager.create_preset(release, 'Runtime')
        preferences = preset / 'config/userpref.blend'
        preferences.write_bytes(b'artist preferences')
        keymap = preset / 'scripts/presets/keyconfig/BH_Keymaps.py'
        keymap.parent.mkdir(parents=True)
        keymap.write_bytes(b'artist keymap')
        overlay = preset / 'config/blue-hole-deluxe-keymaps.json'
        overlay.write_bytes(b'artist overlay')
        config = {'enabled': True, 'branch': 'alpha', 'deluxe': True}
        self.library._publish_selection(preset, {
            'selected': [], 'installed': {}, 'bluehole': {**config, 'deluxe_stamp': 'old stamp'},
        })
        addon = inspect_package(self.package('runtime.zip', minimum=(5, 2, 2), module='BlueHole'))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(bluehole, 'update', return_value=(addon, 'a' * 40)), \
                patch.object(bluehole, 'apply_deluxe') as stamp, \
                patch('features.blender.addons.scanning.run_blender_script'):
            self.library.apply(release, 'Runtime', [])
        stamp.assert_not_called()
        self.assertTrue((preset / 'scripts/addons/BlueHole/__init__.py').is_file())
        self.assertEqual(preferences.read_bytes(), b'artist preferences')
        self.assertEqual(keymap.read_bytes(), b'artist keymap')
        self.assertEqual(overlay.read_bytes(), b'artist overlay')
        self.assertFalse((preset / 'config/userpref.before-bluehole-deluxe.blend').exists())
        self.assertEqual(self.library.selection(preset)['bluehole'],
                         {'enabled': True, 'branch': 'alpha', 'commit': 'a' * 40, 'auto_update': True})
        self.library.save_pending_selection(release, 'Runtime', [], bluehole=config)
        self.assertEqual(self.library.selection(preset)['bluehole'], {'enabled': True, 'branch': 'alpha', 'auto_update': True})

    def test_bluehole_auto_update_off_installs_once_and_keeps_copy_without_cache(self):
        from features.blender.addons import bluehole

        config = {'enabled': True, 'branch': 'main', 'auto_update': False}
        path = self.package('bluehole.zip', module='BlueHole')
        addon = replace(inspect_package(path), branch='blender-4.5.1/main')
        self.library.save_pending_selection(self.release, 'Art', [], bluehole=config)
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'), \
                patch.object(bluehole, 'update', return_value=(addon, 'a' * 40)) as update:
            self.library.apply(self.release, 'Art', [])
            update.assert_called_once()
            update.reset_mock()
            path.unlink()
            installed = self.preset / 'scripts/addons/BlueHole/helper.py'
            installed.write_text('# artist customization')
            self.library.apply(self.release, 'Art', [])
        update.assert_not_called()
        self.assertEqual(installed.read_text(), '# artist customization')
        state = self.library.selection(self.preset)
        self.assertEqual(state['installed_bluehole']['branch'], 'blender-4.5.1/main')
        self.assertEqual(state['installed_bluehole']['commit'], 'a' * 40)
        self.assertFalse(state['bluehole']['auto_update'])

    def test_bluehole_auto_update_off_allows_branch_changes_and_reenabling_updates(self):
        from features.blender.addons import bluehole

        config = {'enabled': True, 'branch': 'main', 'auto_update': False}
        addon = inspect_package(self.package('bluehole.zip', module='BlueHole'))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'), \
                patch.object(bluehole, 'update', return_value=(replace(addon, branch='blender-4.5.1/main'), 'a' * 40)) as update:
            self.library.apply(self.release, 'Art', [], bluehole=config)
            update.return_value = (replace(addon, branch='blender-4.5.1/beta'), 'b' * 40)
            self.library.save_pending_selection(self.release, 'Art', [], bluehole={**config, 'branch': 'beta'})
            self.library.apply(self.release, 'Art', [])
            self.assertEqual(update.call_args.args[2], 'beta')
            self.assertEqual(self.library.selection(self.preset)['installed_bluehole']['commit'], 'b' * 40)
            self.library.apply(self.release, 'Art', [])
            self.assertEqual(update.call_count, 2)
            self.library.save_bluehole_source(self.release, 'Art', 'github', '', auto_update=True)
            update.return_value = (replace(addon, branch='blender-4.5.1/beta'), 'c' * 40)
            self.library.apply(self.release, 'Art', [])
        self.assertEqual(update.call_count, 3)
        self.assertEqual(self.library.selection(self.preset)['installed_bluehole']['commit'], 'c' * 40)

    def test_bluehole_auto_update_off_does_not_replace_a_broken_installed_copy(self):
        from features.blender.addons import bluehole

        config = {'enabled': True, 'branch': 'main', 'auto_update': False}
        addon = inspect_package(self.package('bluehole.zip', module='BlueHole'))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'), \
                patch.object(bluehole, 'update', return_value=(addon, 'a' * 40)) as update:
            self.library.apply(self.release, 'Art', [], bluehole=config)
            update.reset_mock()
            (self.preset / 'scripts/addons/BlueHole/__init__.py').unlink()
            with self.assertRaisesRegex(ValueError, 'entrypoint is missing'):
                self.library.apply(self.release, 'Art', [])
        update.assert_not_called()

    def test_bluehole_auto_update_off_can_enable_legacy_deluxe_without_cache(self):
        from features.blender.addons import bluehole

        release = replace(self.release, version='4.5.1')
        preset = self.manager.create_preset(release, 'Legacy')
        config = {'enabled': True, 'branch': 'main', 'auto_update': False}
        path = self.package('deluxe.zip', module='BlueHole')
        with zipfile.ZipFile(path, 'a') as archive:
            archive.writestr('BlueHole/overlays/deluxe/payload/userpref.blend', b'Deluxe preferences')
            archive.writestr('BlueHole/overlays/deluxe/payload/keyconfig/BH_Keymaps.py', b'# Deluxe keymaps')
        preferences = preset / 'config/userpref.blend'
        preferences.write_bytes(b'artist preferences')
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'), \
                patch.object(bluehole, 'update', return_value=(inspect_package(path), 'a' * 40)) as update:
            self.library.apply(release, 'Legacy', [], bluehole=config)
            path.unlink()
            update.reset_mock()
            self.library.save_pending_selection(release, 'Legacy', [], bluehole={**config, 'deluxe': True})
            self.library.apply(release, 'Legacy', [])
            self.assertEqual(preferences.read_bytes(), b'Deluxe preferences')
            self.assertEqual((preset / 'config/userpref.before-bluehole-deluxe.blend').read_bytes(), b'artist preferences')
            self.assertEqual((preset / 'scripts/presets/keyconfig/BH_Keymaps.py').read_bytes(), b'# Deluxe keymaps')
            preferences.write_bytes(b'customized Deluxe preferences')
            self.library.apply(release, 'Legacy', [])
            self.assertEqual(preferences.read_bytes(), b'customized Deluxe preferences')
        update.assert_not_called()

    def test_bluehole_update_preserves_custom_environments_and_failed_apply_rolls_back(self):
        from features.blender.addons import bluehole
        config = {'enabled': True, 'branch': 'main', 'deluxe': False}
        packages = []
        for index in (1, 2):
            path = self.package(f'bluehole-{index}.zip', module='BlueHole', body=f'revision={index}')
            with zipfile.ZipFile(path, 'a') as archive:
                archive.writestr('BlueHole/envFiles/default/settings.ini', f'default {index}')
                archive.writestr('BlueHole/envFiles/artist/settings.ini', f'example {index}')
            packages.append(inspect_package(path))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(bluehole, 'update', return_value=(packages[0], 'a' * 40)), \
                patch('features.blender.addons.scanning.run_blender_script'):
            self.library.apply(self.release, 'Art', [], bluehole=config)
        addon = self.preset / 'scripts/addons/BlueHole'
        (addon / 'envFiles/artist/settings.ini').write_text('artist customization')
        before = (self.preset / '.logistics-addons.json').read_bytes()
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(bluehole, 'update', return_value=(packages[1], 'b' * 40)), \
                patch('features.blender.addons.scanning.run_blender_script', side_effect=OSError('enable failed')):
            with self.assertRaises(OSError):
                self.library.apply(self.release, 'Art', [], bluehole=config)
        self.assertEqual((self.preset / '.logistics-addons.json').read_bytes(), before)
        self.assertEqual((addon / 'envFiles/default/settings.ini').read_text(), 'default 1')
        self.assertEqual((addon / 'envFiles/artist/settings.ini').read_text(), 'artist customization')
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(bluehole, 'update', return_value=(packages[1], 'b' * 40)), \
                patch('features.blender.addons.scanning.run_blender_script'):
            self.library.apply(self.release, 'Art', [], bluehole=config)
        self.assertEqual((addon / 'envFiles/default/settings.ini').read_text(), 'default 2')
        self.assertEqual((addon / 'envFiles/artist/settings.ini').read_text(), 'artist customization')
        self.assertEqual(self.library.selection(self.preset)['installed_bluehole']['commit'], 'b' * 40)

    def test_bluehole_disable_reenable_preserves_environments_and_failed_disable_rolls_back(self):
        from features.blender.addons import bluehole
        enabled = {'enabled': True, 'branch': 'main', 'deluxe': False}
        path = self.package('bluehole.zip', module='BlueHole')
        with zipfile.ZipFile(path, 'a') as archive:
            archive.writestr('BlueHole/envFiles/default/settings.ini', 'publisher default')
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(bluehole, 'update', return_value=(inspect_package(path), 'a' * 40)), \
                patch('features.blender.addons.scanning.run_blender_script') as run:
            self.library.apply(self.release, 'Art', [], bluehole=enabled)
            addon = self.preset / 'scripts/addons/BlueHole'
            artist = addon / 'envFiles/artist/settings.ini'
            artist.parent.mkdir(); artist.write_text('artist preferences')
            disabled = {**enabled, 'enabled': False}
            run.side_effect = OSError('enable failed')
            with self.assertRaises(OSError):
                self.library.apply(self.release, 'Art', [], bluehole=disabled)
            self.assertEqual(artist.read_text(), 'artist preferences')
            self.assertFalse((self.preset / 'addon-data').exists())
            run.side_effect = None
            self.library.apply(self.release, 'Art', [], bluehole=disabled)
            self.assertFalse(addon.exists())
            saved = self.preset / 'addon-data/bluehole/envFiles'
            self.assertEqual((saved / 'artist/settings.ini').read_text(), 'artist preferences')
            self.assertFalse((saved / 'default').exists())
            copied = self.manager.duplicate_preset(self.release, 'Art', 'Copy')
            self.assertTrue((copied / 'addon-data/bluehole/envFiles/artist/settings.ini').exists())
            self.library.apply(self.release, 'Art', [], bluehole=enabled)
            self.assertEqual(artist.read_text(), 'artist preferences')
            self.assertEqual((addon / 'envFiles/default/settings.ini').read_text(), 'publisher default')

    def test_offline_bluehole_retains_installed_copy_without_cached_zip(self):
        from features.blender.addons import bluehole
        path = self.package('bluehole.zip', module='BlueHole')
        config = {'enabled': True, 'branch': 'main', 'deluxe': False}
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'), \
                patch.object(bluehole, 'update', return_value=(inspect_package(path), 'a' * 40)):
            self.library.apply(self.release, 'Art', [], bluehole=config)
        path.unlink()
        prefs = self.preset / 'config/userpref.blend'; prefs.write_bytes(b'artist preferences')
        artist = self.preset / 'scripts/addons/BlueHole/artist.json'; artist.write_text('preserve me')
        self.library.for_preset(self.preset).add(self.package('tool.zip'))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'), \
                patch.object(bluehole, 'resolve_branch', side_effect=OSError(errno.ENETUNREACH, 'network unreachable')):
            self.library.apply(self.release, 'Art', ['legacy:tool'], bluehole={**config, 'branch': 'beta', 'deluxe': True})
        state = self.library.selection(self.preset)
        self.assertEqual(state['bluehole']['branch'], 'beta')
        self.assertEqual(state['installed_bluehole']['branch'], 'main')
        self.assertEqual(state['installed_bluehole']['commit'], 'a' * 40)
        self.assertEqual(artist.read_text(), 'preserve me')
        self.assertEqual(prefs.read_bytes(), b'artist preferences')
        self.assertTrue((self.preset / 'scripts/addons/tool/__init__.py').exists())
        (self.preset / 'scripts/addons/BlueHole/__init__.py').unlink()
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(bluehole, 'resolve_branch', side_effect=OSError(errno.ENETUNREACH, 'network unreachable')):
            with self.assertRaisesRegex(ValueError, 'entrypoint is missing'):
                self.library.apply(self.release, 'Art', [], bluehole=config)
        self.assertEqual(self.library.selection(self.preset), state)

        entrypoint = self.preset / 'scripts/addons/BlueHole/__init__.py'
        for info, message in (
            ({'name': 'Other Addon', 'version': (1, 0, 0), 'blender': (4, 2, 0)}, 'not Blue Hole'),
            ({'name': 'Blue Hole', 'blender': (4, 2, 0)}, 'version is missing'),
            ({'name': 'Blue Hole', 'version': (1, 0, 0), 'blender': (99, 0, 0)}, 'not declared compatible'),
        ):
            with self.subTest(info=info), \
                    patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                    patch.object(bluehole, 'resolve_branch', side_effect=OSError(errno.ENETUNREACH, 'network unreachable')):
                entrypoint.write_text(f'bl_info={info!r}')
                with self.assertRaisesRegex(ValueError, message):
                    self.library.apply(self.release, 'Art', [], bluehole=config)
                self.assertEqual(self.library.selection(self.preset), state)

    def test_offline_bluehole_first_install_still_reports_failure(self):
        from features.blender.addons import bluehole
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(bluehole, 'resolve_branch', side_effect=OSError(errno.ENETUNREACH, 'network unreachable')):
            with self.assertRaisesRegex(ValueError, 'No recorded installed Blue Hole'):
                self.library.apply(self.release, 'Art', [], bluehole={'enabled': True, 'branch': 'main'})
        self.assertFalse((self.preset / '.logistics-addons.json').exists())

    def test_provided_and_personal_layers_choose_latest_with_personal_tie_priority(self):
        import shutil
        provided = self.root / 'provided'
        provided.mkdir()
        shared = provided / 'tool.zip'
        shutil.copyfile(self.package('shared.zip', (2, 0, 0)), shared)
        original = shared.read_bytes()
        library = AddonLibrary(self.manager, provided_root=provided)
        self.assertEqual(library.resolve('legacy:tool', self.release).source, 'Provided')
        library.add(self.package('personal-old.zip', (1, 0, 0)))
        self.assertEqual(library.resolve('legacy:tool', self.release).source, 'Provided')
        library.add(self.package('personal-same.zip', (2, 0, 0), body='personal=True'))
        resolved = library.resolve('legacy:tool', self.release)
        self.assertEqual(resolved.source, 'Personal')
        self.assertEqual(len(library.entries()), 2)
        self.assertEqual(shared.read_bytes(), original)
        self.assertEqual(list(provided.iterdir()), [shared])

    def test_provided_zip_discovery_requires_no_manifest_and_does_not_create_missing_root(self):
        library = AddonLibrary(self.manager, provided_root=self.root / 'absent')
        self.assertEqual(library.entries(), [])
        self.assertFalse(library.provided_root.exists())
        library.add(self.package('artist.zip'))
        self.assertFalse(library.provided_root.exists())
        self.assertEqual(library.entries()[0].source, 'Personal')

    def test_apply_enables_by_display_name_not_identity_or_extension_prefix(self):
        import json
        legacy = self.package('z-module.zip', module='z_module')
        self.library.add(legacy)
        extension = self.root / 'a-extension.zip'
        with zipfile.ZipFile(extension, 'w') as archive:
            archive.writestr('blender_manifest.toml', 'id="a_extension"\nname="Zebra Tool"\nversion="1.0.0"\ntype="add-on"\nblender_version_min="4.2.0"\n')
            archive.writestr('__init__.py', '# extension')
        self.library.add(extension)
        def check(executable, env, script, request, **kwargs):
            value = json.loads(request.read_text())
            self.assertEqual(value['enable'], ['z_module', 'bl_ext.logistics.a_extension'])
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), patch('features.blender.addons.scanning.run_blender_script', side_effect=check):
            self.library.apply(self.release, 'Art', ['extension:a_extension', 'legacy:z_module'])

    def test_launch_command_passes_alphabetical_modules_and_controlled_startup(self):
        import json
        state = {'selected': ['legacy:z_module', 'extension:a_extension'], 'installed': {
            'extension:a_extension': {'module': 'bl_ext.logistics.a_extension', 'name': 'Zebra', 'path': 'extensions/logistics/a_extension', 'digest': 'fixture'},
            'legacy:z_module': {'module': 'z_module', 'name': 'Artist', 'path': 'scripts/addons/z_module', 'digest': 'fixture'}}}
        (self.preset / '.logistics-addons.json').write_text(json.dumps(state))
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), patch('features.blender.presets.manager.subprocess.Popen') as popen:
            self.manager.launch(self.release, 'Art')
        args, kwargs = popen.call_args
        self.assertEqual(args[0][:3], [str(Path('/fixture/blender')), '--addons', 'z_module,bl_ext.logistics.a_extension'])
        self.assertEqual(args[0][3], '--python')
        self.assertTrue(args[0][4].endswith('launch_addons.py'))
        self.assertEqual(json.loads(kwargs['env']['LOGISTICS_BLENDER_ADDONS']), ['z_module', 'bl_ext.logistics.a_extension'])

    def test_startup_reenables_in_requested_order_without_removing_saved_preferences(self):
        import json
        import os
        import runpy
        from types import SimpleNamespace
        calls = []
        addon_utils = SimpleNamespace(
            disable=lambda module, **kwargs: calls.append(('disable', module, kwargs)),
            enable=lambda module, **kwargs: calls.append(('enable', module, kwargs)),
            check=lambda module: (True, True))
        with patch.dict('sys.modules', {'addon_utils': addon_utils}), patch.dict(os.environ, {'LOGISTICS_BLENDER_ADDONS': json.dumps(['z_module', 'a_module'])}):
            runpy.run_module('features.blender.addons.launch_addons', run_name='__main__')
        self.assertEqual([(op, module) for op, module, kwargs in calls],
                         [('disable', 'a_module'), ('disable', 'z_module'), ('enable', 'z_module'), ('enable', 'a_module')])
        self.assertTrue(all(not kwargs['default_set'] for op, module, kwargs in calls))

    def test_running_and_unmanaged_addons_are_not_overwritten(self):
        self.library.add(self.package('addon.zip'))
        existing = self.preset / 'scripts/addons/tool'
        existing.mkdir()
        with patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')):
            with self.assertRaisesRegex(ValueError, 'outside the addon library'):
                self.library.apply(self.release, 'Art', ['legacy:tool'])
        with patch.object(self.manager, 'running', return_value=True):
            with self.assertRaisesRegex(ValueError, 'Close the Blender instance'):
                self.library.apply(self.release, 'Art', ['legacy:tool'])


if __name__ == '__main__':
    unittest.main()
