"""rclone keeps working with its FUSE sub-feature off, hidden or removed."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

from importlib import import_module
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from feature_registry.discovery import load_sub_features
from feature_registry.registry import FeatureRegistry
from services import sub_features

RCLONE = Path(import_module('features.rclone').__file__).parent


class Settings:
    def __init__(self, disabled=()):
        self.disabled = list(disabled)

    def overrides(self):
        return {}

    def safe_values(self, scope):
        import json
        return {('FeatureDefaults', 'disabled_list-str'): json.dumps(self.disabled)}

    def save(self, changes, scope='personal'):
        pass


def registry(*, fuse=True, disabled=()):
    modules = [import_module('features.rclone')]
    if fuse:
        modules.append(import_module('features.rclone.subfeatures.fuse'))
    runtime = FeatureRegistry(feature_loader=lambda: modules, settings_provider=lambda: Settings(disabled))
    runtime.preferences.disabled.update(disabled)
    return runtime


class FuseSubFeatureTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(sub_features.reset_states)

    def folder_actions(self, runtime):
        return [entry.contribution.name for entry in runtime.get_folder_features()]

    def test_fuse_is_a_sub_feature_of_rclone(self):
        state, = registry().get_feature_states()
        self.assertEqual(state.name, 'rclone')
        self.assertEqual([(part.name, part.label) for part in state.sub_features], [('rclone.fuse', 'FUSE')])
        self.assertIn('fuse', self.folder_actions(registry()))

    def test_rclone_works_with_fuse_off(self):
        runtime = registry(disabled=('rclone.fuse',))
        self.assertTrue(runtime.is_feature_enabled('rclone'))
        self.assertFalse(runtime.is_feature_enabled('rclone.fuse'))
        self.assertNotIn('fuse', self.folder_actions(runtime))
        self.assertTrue(runtime.get_workflows(), 'rclone keeps its own workflows')

    def test_rclone_works_without_the_fuse_folder(self):
        runtime = registry(fuse=False)
        state, = runtime.get_feature_states()
        self.assertEqual(state.sub_features, ())
        self.assertTrue(runtime.is_feature_enabled('rclone'))
        self.assertNotIn('fuse', self.folder_actions(runtime))

    def test_turning_rclone_off_turns_fuse_off(self):
        runtime = registry(disabled=('rclone',))
        self.assertFalse(runtime.is_feature_enabled('rclone.fuse'))
        self.assertEqual(self.folder_actions(runtime), [])

    def test_an_underscored_or_removed_fuse_folder_is_not_loaded(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            copy = root / 'rclone' / 'subfeatures'
            shutil.copytree(RCLONE / 'subfeatures', copy, ignore=shutil.ignore_patterns('__pycache__'))
            self.assertEqual(sub_features.names(root / 'rclone'), ['fuse'])
            (copy / 'fuse').rename(copy / '_fuse')
            self.assertEqual(sub_features.names(root / 'rclone'), [])
            self.assertEqual(load_sub_features(['rclone'], root, 'features'), [])
            shutil.rmtree(copy / '_fuse')
            self.assertEqual(sub_features.names(root / 'rclone'), [])

    def test_rclone_code_never_imports_fuse(self):
        for path in RCLONE.rglob('*.py'):
            relative = path.relative_to(RCLONE)
            if relative.parts[0] in ('subfeatures', 'tests') or '__pycache__' in relative.parts:
                continue
            with self.subTest(path=str(relative)):
                self.assertNotIn('subfeatures', path.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
