"""System Tools bundles Maintenance, File Tools and Bulk Rename as sub-features."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

from importlib import import_module
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from commonUtils.configuration.layered import register_settings
from commonUtils.configuration.migrations import MigrationLedger
from feature_registry.discovery import load_sub_features
from feature_registry.migrations import RENAMED_FEATURES, migrate_feature_ids
from feature_registry.registry import FeatureRegistry
from feature_registry.settings import personal_name
from services import sub_features

BUNDLE = Path(import_module('features.system_tools').__file__).parent
SUBS = ('maintenance', 'file_tools', 'bulk_rename')


class Settings:
    def __init__(self, disabled=()):
        self.disabled = list(disabled)

    def overrides(self):
        return {}

    def safe_values(self, scope):
        return {('FeatureDefaults', 'disabled_list-str'): json.dumps(self.disabled)}

    def save(self, changes, scope='personal'):
        pass


def registry(subs=SUBS, disabled=()):
    modules = [import_module('features.system_tools')]
    modules += [import_module(f'features.system_tools.subfeatures.{name}') for name in subs]
    runtime = FeatureRegistry(feature_loader=lambda: modules, settings_provider=lambda: Settings(disabled))
    runtime.preferences.disabled.update(disabled)
    return runtime


class SystemToolsBundleTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(sub_features.reset_states)

    def debug_actions(self, runtime):
        return {entry.contribution.name for entry in runtime.get_debug_actions()}

    def test_bundle_lists_its_three_sub_features(self):
        state, = registry().get_feature_states()
        self.assertEqual((state.name, state.label), ('system_tools', 'System Tools'))
        self.assertEqual([(part.name, part.label) for part in state.sub_features],
                         [('system_tools.maintenance', 'Maintenance'), ('system_tools.file_tools', 'File Tools'),
                          ('system_tools.bulk_rename', 'Bulk Rename')])
        self.assertTrue(all(part.enabled for part in state.sub_features), 'all three are on by default')

    def test_each_sub_feature_can_be_off_or_absent_alone(self):
        self.assertIn('Bulk Rename…', self.debug_actions(registry()))
        for name in SUBS:
            for runtime in (registry(disabled=(f'system_tools.{name}',)),
                            registry(subs=tuple(sub for sub in SUBS if sub != name))):
                with self.subTest(name=name):
                    self.assertTrue(runtime.is_feature_enabled('system_tools'))
                    self.assertFalse(runtime.is_feature_enabled(f'system_tools.{name}'))
                    others = [sub for sub in SUBS if sub != name]
                    self.assertTrue(all(runtime.is_feature_enabled(f'system_tools.{sub}') for sub in others))
        self.assertNotIn('Bulk Rename…', self.debug_actions(registry(disabled=('system_tools.bulk_rename',))))

    def test_turning_system_tools_off_turns_every_helper_off(self):
        runtime = registry(disabled=('system_tools',))
        self.assertFalse(any(runtime.is_feature_enabled(f'system_tools.{name}') for name in SUBS))
        self.assertEqual(runtime.get_debug_actions(), [])

    def test_an_underscored_helper_folder_is_not_loaded(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            copy = root / 'system_tools' / 'subfeatures'
            shutil.copytree(BUNDLE / 'subfeatures', copy, ignore=shutil.ignore_patterns('__pycache__', 'tests'))
            self.assertEqual(sorted(sub_features.names(root / 'system_tools')), sorted(SUBS))
            (copy / 'bulk_rename').rename(copy / '_bulk_rename')
            self.assertEqual(sorted(sub_features.names(root / 'system_tools')), ['file_tools', 'maintenance'])
            loaded = [module.__name__.rsplit('.', 1)[-1] for module in load_sub_features(['system_tools'], root, 'features')]
            self.assertEqual(sorted(loaded), ['file_tools', 'maintenance'])

    def test_system_tools_never_imports_its_helpers(self):
        for path in BUNDLE.rglob('*.py'):
            relative = path.relative_to(BUNDLE)
            if relative.parts[0] in ('subfeatures', 'tests') or '__pycache__' in relative.parts:
                continue
            with self.subTest(path=str(relative)):
                text = path.read_text(encoding='utf-8')
                self.assertNotIn('subfeatures.', text.replace('``subfeatures/', ''))

    def test_maintenance_keeps_the_personal_drive_setting_path(self):
        from features.system_tools.config.settings import CONFIG_FILE
        definition = import_module('features.system_tools.subfeatures.maintenance').register()
        config, = definition.settings[0].config_files
        self.assertEqual(config, CONFIG_FILE)
        relative = config.relative_to(BUNDLE.parent.parent)
        self.assertEqual(personal_name(relative), Path('features/system_tools/config.ini'))


class EarlierChoicesTests(unittest.TestCase):
    """A choice stored for the former separate features carries over, in both scopes."""

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.defaults = self.root / 'configFile.ini'
        self.personal = self.root / 'configuration' / 'configFile.ini'
        self.personal.parent.mkdir()

    def migrate(self):
        store = register_settings(self.defaults, self.personal)
        ledger = MigrationLedger(self.root / 'state' / 'settings-migrations.ini')
        ran = migrate_feature_ids(store, ledger=ledger, renamed=RENAMED_FEATURES)
        again = migrate_feature_ids(store, ledger=ledger, renamed=RENAMED_FEATURES)
        overrides = {key: value for (section, key), value in store.overrides().items() if section == 'FeatureOverrides'}
        disabled = json.loads(store.values('application')[('FeatureDefaults', 'disabled_list-str')])
        return ran, again, overrides, disabled

    def test_turned_off_helpers_stay_off_and_turned_on_ones_stay_on(self):
        self.defaults.write_text('[FeatureDefaults]\ndisabled_list-str = ["file_tools", "games"]\n')
        self.personal.write_text('[FeatureOverrides]\nsystem_tools_bool = false\nbulk_rename_bool = false\n'
                                 'fuse_bool = true\n')
        ran, again, overrides, disabled = self.migrate()
        self.assertEqual(ran[:2], ['fuse-sub-feature-v1', 'system-tools-bundle-v1'])
        self.assertEqual(again, [], 'runs once')
        self.assertEqual(overrides, {'system_tools.maintenance_bool': 'false', 'system_tools.bulk_rename_bool': 'false',
                                     'rclone.fuse_bool': 'true'})
        self.assertEqual(sorted(disabled), ['games', 'system_tools.file_tools'])
        runtime = registry(disabled=['system_tools.maintenance', 'system_tools.bulk_rename', *disabled])
        self.addCleanup(sub_features.reset_states)
        self.assertTrue(runtime.is_feature_enabled('system_tools'), 'the bundle itself stays on')
        self.assertFalse(any(runtime.is_feature_enabled(f'system_tools.{name}') for name in SUBS))


if __name__ == '__main__':
    unittest.main()
