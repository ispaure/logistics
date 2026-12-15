"""Stored on/off choices follow a feature when its id changes, once, in both scopes."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from commonUtils.configuration.layered import register_settings
from commonUtils.configuration.migrations import MigrationLedger
from feature_registry.migrations import RENAMED_FEATURES, migrate_feature_ids, rename_choices
from feature_registry.preferences import PreferenceState, migrate_renamed_features

RENAMES = {'old_mounts': 'cloud.mounts', 'tools': 'tools.maintenance', 'renamer': 'tools.renamer'}


class FeatureIdMigrationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.defaults = self.root / 'configFile.ini'
        self.defaults.write_text('[FeatureDefaults]\ndisabled_list-str = ["old_mounts", "games"]\n')
        self.personal = self.root / 'configuration' / 'configFile.ini'
        self.personal.parent.mkdir()
        self.store = register_settings(self.defaults, self.personal)
        self.ledger = MigrationLedger(self.root / 'state' / 'settings-migrations.ini')

    def overrides(self):
        return {key: value for (section, key), value in self.store.overrides().items() if section == 'FeatureOverrides'}

    def application_disabled(self):
        return json.loads(self.store.values('application')[('FeatureDefaults', 'disabled_list-str')])

    def test_personal_choices_and_application_defaults_move_to_the_new_ids(self):
        self.personal.write_text('[FeatureOverrides]\nold_mounts_bool = true\ntools_bool = false\n'
                                 'renamer_bool = true\ngames_bool = true\n')
        ran = migrate_feature_ids(self.store, ledger=self.ledger, renamed=(('rename-v1', RENAMES),))
        self.assertEqual(ran, ['rename-v1'])
        self.assertEqual(self.overrides(), {'cloud.mounts_bool': 'true', 'tools.maintenance_bool': 'false',
                                            'tools.renamer_bool': 'true', 'games_bool': 'true'})
        self.assertEqual(self.application_disabled(), ['cloud.mounts', 'games'])

    def test_each_rename_set_runs_once_so_a_reused_id_keeps_later_choices(self):
        self.personal.write_text('[FeatureOverrides]\ntools_bool = false\n')
        migrate_feature_ids(self.store, ledger=self.ledger, renamed=(('rename-v1', RENAMES),))
        # The bundle keeps the old feature's id; a later choice for it stays put.
        self.store.save({('FeatureOverrides', 'tools_bool'): 'false'})
        self.assertEqual(migrate_feature_ids(self.store, ledger=self.ledger, renamed=(('rename-v1', RENAMES),)), [])
        self.assertEqual(self.overrides(), {'tools.maintenance_bool': 'false', 'tools_bool': 'false'})

    def test_a_choice_already_stored_under_the_new_id_wins(self):
        self.personal.write_text('[FeatureOverrides]\nold_mounts_bool = false\ncloud.mounts_bool = true\n')
        rename_choices(self.store, RENAMES)
        self.assertEqual(self.overrides(), {'cloud.mounts_bool': 'true'})
        rename_choices(self.store, RENAMES)
        self.assertEqual(self.overrides(), {'cloud.mounts_bool': 'true'}, 'idempotent')

    def test_no_stored_choice_leaves_files_untouched(self):
        self.defaults.write_text('[FeatureDefaults]\ndisabled_list-str = ["games"]\n')
        before = self.defaults.read_bytes()
        rename_choices(self.store, RENAMES)
        self.assertEqual(self.defaults.read_bytes(), before)
        self.assertFalse(self.personal.exists())

    def test_chained_renames_are_refused(self):
        with self.assertRaises(ValueError):
            rename_choices(self.store, {'a': 'b', 'b': 'c'})

    def test_loading_preferences_applies_the_renames(self):
        self.personal.write_text('[FeatureOverrides]\nold_mounts_bool = true\n')
        state = PreferenceState(lambda: self.store)
        with patch('feature_registry.migrations.RENAMED_FEATURES', (('rename-v1', RENAMES),)), \
                patch('feature_registry.settings.preferences_path', return_value=self.root / 'preferences.ini'), \
                patch('services.personal_preferences.preferences_path', return_value=self.root / 'preferences.ini'):
            state.load_feature_preferences()
        self.assertNotIn('cloud.mounts', state.disabled)
        self.assertIn('games', state.disabled)
        self.assertEqual(self.overrides(), {'cloud.mounts_bool': 'true'})

    def test_legacy_unlayered_settings_rename_once(self):
        path = self.root / 'preferences.ini'
        path.write_text('[Features]\ndisabled = tools\n\told_mounts\n')
        renamed = (('rename-v1', RENAMES),)
        self.assertEqual(migrate_renamed_features(path, {'tools', 'old_mounts'}, renamed),
                         {'tools.maintenance', 'cloud.mounts'})
        self.assertEqual(migrate_renamed_features(path, {'tools'}, renamed), {'tools'})
        self.assertIn('rename-v1 = true', path.read_text())

    def test_declared_renames_never_chain_and_have_stable_ids(self):
        seen = set()
        for migration, renames in RENAMED_FEATURES:
            with self.subTest(migration=migration):
                self.assertNotIn(migration, seen)
                seen.add(migration)
                self.assertFalse(set(renames) & set(renames.values()))
                MigrationLedger._validate(migration)


if __name__ == '__main__':
    unittest.main()
