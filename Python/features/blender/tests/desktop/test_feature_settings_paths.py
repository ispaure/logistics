"""Packaged feature defaults keep their personal settings file names wherever they live."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from commonUtils.configuration.layered import personal_path
from feature_registry.settings import initialize_settings, settings_store

PYTHON = Path(__file__).resolve().parents[4]
FEATURES = PYTHON / 'features'

# (packaged defaults under Python/features, personal file under configuration/).
# The personal names are what people's saved settings already use: never change them.
DEFAULTS = (
    ('blender/config/config-4.5.1.ini', 'features/blender/config-4.5.1.ini'),
    ('blender/config/config-5.2.2.ini', 'features/blender/config-5.2.2.ini'),
    ('blender/config/config-5.3.0.ini', 'features/blender/config-5.3.0.ini'),
    ('flight_sim/config/config.ini', 'features/flight_sim/config.ini'),
    ('git/config/config.ini', 'features/git/config.ini'),
    ('links/config/config.ini', 'features/links/config.ini'),
    ('lm/config/config.ini', 'features/lm/config.ini'),
    ('notebooks/config/config.ini', 'features/notebooks/config.ini'),
    ('rclone/config/config.ini', 'features/rclone/config.ini'),
    # Books joined Reading; its saved settings keep the Books file.
    ('reading/config/config.ini', 'features/books/config.ini'),
    ('smart_home/config/config.ini', 'features/smart_home/config.ini'),
    ('system_tools/config/config.ini', 'features/system_tools/config.ini'),
    ('text_editor/config/config.ini', 'features/text_editor/config.ini'),
)


def packaged_defaults():
    found = set()
    for path in FEATURES.rglob('*.ini'):
        relative = path.relative_to(FEATURES)
        if relative.parts[0] == 'emulation' or path.name == 'keymaps.ini':
            continue
        if path.name == 'config.ini' or path.name.startswith('config-'):
            found.add(relative.as_posix())
    return found


class FeatureSettingsPathTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        patcher = patch('feature_registry.settings.preferences_path', return_value=self.root / 'preferences.ini')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_packaged_defaults_file_is_listed(self):
        self.assertEqual(packaged_defaults(), {defaults for defaults, _ in DEFAULTS})

    def test_personal_settings_files_keep_their_names(self):
        for defaults, personal in DEFAULTS:
            with self.subTest(defaults=defaults):
                store = settings_store(FEATURES / defaults)
                self.assertEqual(store.personal, (self.root / 'configuration' / personal).resolve())

    def test_a_config_folder_does_not_change_the_personal_name(self):
        for defaults, personal in (('example/config/config.ini', 'features/example/config.ini'),
                                   ('example/config/config-1.0.0.ini', 'features/example/config-1.0.0.ini'),
                                   ('example/config.ini', 'features/example/config.ini')):
            with self.subTest(defaults=defaults):
                store = settings_store(FEATURES / defaults)
                self.assertEqual(store.personal, (self.root / 'configuration' / personal).resolve())

    def test_validation_follows_the_owning_feature(self):
        from feature_registry.settings import validate_configuration
        for defaults in ('text_editor/config.ini', 'text_editor/config/config.ini'):
            with self.subTest(defaults=defaults), self.assertRaises(ValueError):
                validate_configuration(FEATURES / defaults, {('Editor', 'indent_width_int'): '40'})

    def test_blender_reads_old_overrides_from_the_same_personal_file(self):
        from features.blender.installation.releases import CONFIG_DIR
        store = settings_store(CONFIG_DIR / 'config.ini')
        self.assertEqual(store.personal, (self.root / 'configuration' / 'features/blender/config.ini').resolve())

    def test_reading_reads_choices_saved_when_it_was_books(self):
        personal = self.root / 'configuration' / 'features' / 'books' / 'config.ini'
        personal.parent.mkdir(parents=True, exist_ok=True)
        personal.write_text('[Reader]\nremember_position_bool = false\nline_spacing_int = 175\n')
        store = settings_store(FEATURES / 'reading/config/config.ini')
        values = store.values()
        self.assertEqual(values[('Reader', 'remember_position_bool')], 'false')
        self.assertEqual(values[('Reader', 'line_spacing_int')], '175')

    def test_startup_registers_the_same_personal_files(self):
        initialize_settings()
        for defaults, personal in DEFAULTS:
            with self.subTest(defaults=defaults):
                self.assertEqual(personal_path(FEATURES / defaults), (self.root / 'configuration' / personal).resolve())


if __name__ == '__main__':
    unittest.main()
