"""Sub-features: discovery, hiding with "_", on/off with their parent and slot behaviour."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.SMOKE

import importlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch
import unittest

from feature_registry.contributions import Feature, SettingsContribution, WorkflowContribution
from feature_registry.discovery import load_sub_features
from feature_registry.registry import FeatureRegistry
from services import sub_features


def module(name, declaration=None, **attributes):
    feature = ModuleType(name)
    for key, value in attributes.items():
        setattr(feature, key, value)
    if declaration is not None:
        feature.register = lambda: declaration()
    return feature


def parent_and_part(part_id='library.boards', **part):
    parent = module('features.library', lambda: Feature(id='library', label='Library'),
                    FEATURE_DESCRIPTION='Notes')
    sub = module('features.library.subfeatures.' + part_id.split('.')[1], lambda: Feature(
        id=part_id, label='Boards', workflows=[WorkflowContribution('boards.open', Mock())],
        settings=[SettingsContribution('Boards', 'boards')], **part), FEATURE_DESCRIPTION='Board files')
    return parent, sub


class StoredSettings:
    """A personal store for FeatureOverrides, like the layered settings file."""

    def __init__(self):
        self.values = {}

    def overrides(self):
        return dict(self.values)

    def safe_values(self, scope):
        return {}

    def save(self, changes, scope='personal'):
        for key, value in changes.items():
            if value is None:
                self.values.pop(key, None)
            else:
                self.values[key] = value


class SubFeatureRegistryTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(sub_features.reset_states)
        self.parent, self.sub = parent_and_part()
        self.store = StoredSettings()
        self.registry = FeatureRegistry(feature_loader=lambda: [self.parent, self.sub],
                                        settings_provider=lambda: self.store)
        self.registry.preferences.layered = True

    def test_states_nest_sub_features_under_their_parent(self):
        states = self.registry.get_feature_states()
        self.assertEqual([state.name for state in states], ['library'])
        library = states[0]
        self.assertEqual([part.name for part in library.sub_features], ['library.boards'])
        part = library.sub_features[0]
        self.assertEqual((part.label, part.description, part.parent), ('Boards', 'Board files', 'library'))
        self.assertEqual(part.dependencies, ())
        self.assertEqual(library.dependents, (), 'its own sub-features never block turning a feature off')
        self.assertTrue(part.enabled)

    def test_turning_the_parent_off_turns_its_sub_features_off_and_keeps_their_choice(self):
        self.registry.initialize_features()
        self.assertEqual(len(self.registry.get_workflows()), 1)
        self.registry.set_feature_enabled('library', False)
        self.assertFalse(self.registry.is_feature_enabled('library.boards'))
        self.assertEqual(self.registry.get_workflows(), [])
        self.assertEqual(self.registry.get_settings(), [])
        self.assertFalse(sub_features.enabled('library.boards'))
        self.assertNotIn('library.boards', self.registry.feature_overrides(), 'its own choice is untouched')
        self.registry.set_feature_enabled('library', True)
        self.assertTrue(self.registry.is_feature_enabled('library.boards'))
        self.assertTrue(sub_features.enabled('library.boards'))
        self.assertEqual(len(self.registry.get_workflows()), 1)

    def test_a_sub_feature_switch_is_stored_like_a_feature_switch(self):
        self.registry.initialize_features()
        self.registry.set_feature_enabled('library.boards', False)
        self.assertEqual(self.store.values, {('FeatureOverrides', 'library.boards_bool'): 'false'})
        self.assertTrue(self.registry.is_feature_enabled('library'))
        self.assertEqual(self.registry.get_workflows(), [])
        self.assertFalse(sub_features.enabled('library.boards'))
        # Off while the parent goes off and on again: still off.
        self.registry.set_feature_enabled('library', False)
        self.registry.set_feature_enabled('library', True)
        self.assertFalse(self.registry.is_feature_enabled('library.boards'))
        self.registry.reset_feature_override('library.boards')
        self.assertTrue(self.registry.is_feature_enabled('library.boards'))
        self.assertNotIn(('FeatureOverrides', 'library.boards_bool'), self.store.values)

    def test_packaged_defaults_can_turn_a_sub_feature_off(self):
        self.store.safe_values = lambda scope: {('FeatureDefaults', 'disabled_list-str'): '["library.boards"]'}
        self.registry.preferences.disabled.update(self.registry.default_disabled_features())
        self.registry.initialize_features()
        self.assertTrue(self.registry.is_feature_enabled('library'))
        self.assertFalse(self.registry.is_feature_enabled('library.boards'))
        self.assertFalse(sub_features.enabled('library.boards'))

    def test_an_absent_sub_feature_leaves_its_parent_working(self):
        registry = FeatureRegistry(feature_loader=lambda: [self.parent], settings_provider=lambda: self.store)
        registry.initialize_features()
        self.assertTrue(registry.is_feature_enabled('library'))
        self.assertEqual(registry.get_feature_states()[0].sub_features, ())
        self.assertEqual(registry.get_workflows(), [])

    def test_a_broken_sub_feature_is_reported_and_its_parent_still_works(self):
        broken = module('features.library.subfeatures.boards', FEATURE_LOAD_ERROR='ImportError: missing')
        registry = FeatureRegistry(feature_loader=lambda: [self.parent, broken], settings_provider=lambda: self.store)
        registry.initialize_features()
        part = registry.get_feature_states()[0].sub_features[0]
        self.assertEqual(part.name, 'library.boards')
        self.assertFalse(part.available)
        self.assertIn('missing', part.error)
        self.assertTrue(registry.is_feature_enabled('library'))

    def test_a_sub_feature_must_declare_its_stable_id(self):
        _, wrong = parent_and_part()
        wrong.register = lambda: Feature(id='boards', label='Boards')
        registry = FeatureRegistry(feature_loader=lambda: [self.parent, wrong], settings_provider=lambda: self.store)
        with self.assertRaisesRegex(ValueError, "library.boards"):
            registry.get_feature_states()

    def test_enabling_a_sub_feature_also_enables_its_parent(self):
        self.registry.initialize_features()
        self.registry.set_feature_enabled('library', False)
        self.registry.set_feature_enabled('library.boards', True)
        self.assertTrue(self.registry.is_feature_enabled('library'))
        self.assertTrue(self.registry.is_feature_enabled('library.boards'))

    def test_application_defaults_follow_the_same_rules(self):
        saved = {}
        self.store.save = lambda changes, scope='personal': saved.update(changes)
        self.registry.set_feature_default('library', False)
        self.assertEqual(json.loads(saved[('FeatureDefaults', 'disabled_list-str')]), ['library'])

    def test_feature_path_resolves_sub_features(self):
        registry = FeatureRegistry(features_path=lambda: Path('/root/features'))
        self.assertEqual(registry.feature_path('rclone.fuse'), Path('/root/features/rclone/subfeatures/fuse'))
        self.assertEqual(registry.feature_path('rclone'), Path('/root/features/rclone'))


class SubFeatureDiscoveryTests(unittest.TestCase):
    """Real folders: a package root on sys.path, removed and renamed sub-features."""

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.package = 'subfeature_fixture_' + Path(temporary.name).name.replace('-', '_').lower()
        self.root = Path(temporary.name) / self.package
        sys.path.insert(0, temporary.name)
        self.addCleanup(sys.path.remove, temporary.name)
        self.addCleanup(lambda: [sys.modules.pop(name) for name in list(sys.modules)
                                 if name.startswith(self.package)])
        self.root.mkdir()
        (self.root / '__init__.py').write_text('')
        parent = self.root / 'library'
        (parent / 'subfeatures').mkdir(parents=True)
        (parent / '__init__.py').write_text('')
        (parent / 'subfeatures' / '__init__.py').write_text('')
        for name in ('boards', 'tables'):
            folder = parent / 'subfeatures' / name
            folder.mkdir()
            (folder / '__init__.py').write_text(
                "FEATURE_LABEL = 'Part'\n"
                "def install():\n"
                f"    from services.sub_features import ExtensionSlot\n"
                f"    import {self.package}.library as parent\n"
                f"    parent.SLOT.provide('library.{name}', '{name}')\n")
        (parent / '__init__.py').write_text("from services.sub_features import ExtensionSlot\n"
                                            "SLOT = ExtensionSlot('library', 'parts')\n")
        patcher = patch.multiple(sub_features, FEATURES_PATH=self.root, FEATURES_PACKAGE=self.package)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(sub_features.reset_states)
        self.addCleanup(sub_features._installed.clear)

    def slot(self):
        return importlib.import_module(self.package + '.library').SLOT

    def test_discovery_skips_hidden_folders_without_importing(self):
        folder = self.root / 'library' / 'subfeatures'
        (folder / '_retired').mkdir()
        (folder / '_retired' / '__init__.py').write_text('raise AssertionError("not imported")\n')
        (folder / 'notes').mkdir()  # no __init__.py: not a sub-feature
        self.assertEqual(sub_features.names(self.root / 'library'), ['boards', 'tables'])
        self.assertEqual(sub_features.discover('library'), ['library.boards', 'library.tables'])
        modules = load_sub_features(['library'], self.root, self.package)
        self.assertEqual([item.__name__ for item in modules],
                         [f'{self.package}.library.subfeatures.boards', f'{self.package}.library.subfeatures.tables'])

    def test_discovery_reads_packages_with_only_bytecode_in_an_archive(self):
        from io import BytesIO
        from zipfile import Path as ArchivePath, ZipFile

        with ZipFile(BytesIO(), 'w') as archive:
            for name in ('boards/__init__.pyc', '_retired/__init__.pyc', 'notes/README.md'):
                archive.writestr('library/subfeatures/' + name, b'')
            with patch.object(sub_features, 'files', return_value=ArchivePath(archive)):
                self.assertEqual(sub_features.discover('library'), ['library.boards'])
                self.assertEqual(sub_features.discover('unpackaged'), [])

    def test_an_underscored_sub_feature_contributes_nothing(self):
        folder = self.root / 'library' / 'subfeatures'
        (folder / 'tables').rename(folder / '_tables')
        self.assertEqual(self.slot().values(), ('boards',))

    def test_a_removed_sub_feature_contributes_nothing(self):
        import shutil
        shutil.rmtree(self.root / 'library' / 'subfeatures' / 'boards')
        self.assertEqual(self.slot().values(), ('tables',))
        shutil.rmtree(self.root / 'library' / 'subfeatures')
        self.assertEqual(self.slot().values(), ('tables',), 'installed values stay until the next start')

    def test_slots_skip_sub_features_that_are_off_and_install_them_when_turned_on(self):
        sub_features.set_enabled('library.tables', False)
        self.assertEqual(self.slot().values(), ('boards',))
        self.assertNotIn(f'{self.package}.library.subfeatures.tables', sys.modules,
                         'a sub-feature that is off is never imported')
        sub_features.set_enabled('library.tables', True)
        self.assertEqual(self.slot().values(), ('boards', 'tables'))
        sub_features.set_enabled('library.boards', False)
        self.assertEqual(self.slot().first(), 'tables')

    def test_data_keeping_checks_can_list_values_of_sub_features_that_are_off(self):
        sub_features.set_enabled('library.tables', False)
        self.assertEqual(self.slot().values(include_off=True), ('boards', 'tables'))
        self.assertEqual(self.slot().values(), ('boards',), 'ordinary use still skips it')

    def test_a_failing_install_leaves_the_parent_working(self):
        (self.root / 'library' / 'subfeatures' / 'boards' / '__init__.py').write_text('raise ImportError("gone")\n')
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.slot().values(), ('tables',))

    def test_slots_refuse_values_from_other_features(self):
        with self.assertRaises(ValueError):
            self.slot().provide('other.part', 'value')

    def test_packaged_defaults_list_only_sub_feature_ids(self):
        path = self.root / 'configFile.ini'
        path.write_text('[FeatureDefaults]\ndisabled_list-str = ["fuse", "rclone.fuse", "bad."]\n')
        self.assertEqual(sub_features.packaged_default_disabled(path), {'rclone.fuse'})


class SubFeatureSettingsPathTests(unittest.TestCase):
    def test_a_sub_feature_config_folder_keeps_the_personal_name_pattern(self):
        from feature_registry.settings import personal_name
        self.assertEqual(personal_name(Path('features/rclone/subfeatures/fuse/config/config.ini')),
                         Path('features/rclone/subfeatures/fuse/config.ini'))
        self.assertEqual(personal_name(Path('features/rclone/config/config.ini')), Path('features/rclone/config.ini'))


class MobileSubFeatureChoiceTests(unittest.TestCase):
    def preferences(self, **values):
        return SimpleNamespace(values={'disabled_features': '[]', 'sub_features': '{}', **values})

    def setUp(self):
        self.addCleanup(sub_features.reset_states)

    def test_choices_follow_the_parent_and_stored_values(self):
        from services.mobile_features import sub_feature_enabled, sub_feature_stored
        preferences = self.preferences()
        with patch.object(sub_features, 'packaged_default_disabled', return_value=set()):
            self.assertTrue(sub_feature_enabled(preferences, 'notes_library.part'))
            self.assertFalse(sub_feature_stored(preferences, 'notes_library.part'))
            preferences.values['sub_features'] = '{"notes_library.part": false}'
            self.assertFalse(sub_feature_enabled(preferences, 'notes_library.part'))
            self.assertTrue(sub_feature_stored(preferences, 'notes_library.part'))
            preferences.values.update(sub_features='{}', disabled_features='["notes_library"]')
            self.assertFalse(sub_feature_enabled(preferences, 'notes_library.part'))

    def test_packaged_defaults_apply_until_a_choice_is_stored(self):
        from services.mobile_features import sub_feature_enabled
        with patch.object(sub_features, 'packaged_default_disabled', return_value={'notes_library.part'}):
            self.assertFalse(sub_feature_enabled(self.preferences(), 'notes_library.part'))
            self.assertTrue(sub_feature_enabled(self.preferences(sub_features='{"notes_library.part": true}'),
                                                'notes_library.part'))

    def test_invalid_stored_choices_are_rejected(self):
        from services.mobile_features import sub_feature_choices
        for value in ('[]', '{"notes_library": true}', '{"notes_library.part": 1}'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                sub_feature_choices(value)


if __name__ == '__main__':
    unittest.main()
