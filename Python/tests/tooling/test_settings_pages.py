"""Every feature's settings page lives in one named place per platform (features.md, Settings pages)."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import ast
from pathlib import Path
import unittest

PYTHON = Path(__file__).resolve().parents[2]
FEATURES = PYTHON / 'features'
MOBILE_PAGES = PYTHON / 'mobile/settings/feature_pages'
SETTINGS_PAGE = 'desktop/settings_page.py'


def declarations():
    """Each feature's and sub-feature's declaration.py, without importing it."""
    for path in sorted(FEATURES.glob('*/declaration.py')) + sorted(FEATURES.glob('*/subfeatures/*/declaration.py')):
        if not path.parent.is_symlink() and not path.parents[1].is_symlink():
            yield path


def settings_factories(tree):
    """Functions named ``create_settings`` or ``create_<name>_settings``."""
    return [node for node in tree.body if isinstance(node, ast.FunctionDef)
            and node.name.startswith('create_') and node.name.endswith('settings')]


def widget_factory(call):
    """The ``create_widget`` argument of a ``SettingsContribution(...)`` call, if any."""
    if len(call.args) >= 3:
        return call.args[2]
    return next((keyword.value for keyword in call.keywords if keyword.arg == 'create_widget'), None)


class SettingsPageTests(unittest.TestCase):
    def test_desktop_settings_widgets_come_from_the_feature_settings_page(self):
        checked = 0
        for path in declarations():
            tree = ast.parse(path.read_text(encoding='utf-8'))
            factories = {node.name: node for node in settings_factories(tree)}
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and getattr(node.func, 'id', None) == 'SettingsContribution'):
                    continue
                factory = widget_factory(node)
                if factory is None or (isinstance(factory, ast.Constant) and factory.value is None):
                    continue  # An INI-only section: the host builds its editor.
                names = {name.id for name in ast.walk(factory) if isinstance(name, ast.Name)}
                with self.subTest(declaration=str(path.relative_to(PYTHON))):
                    self.assertTrue(names & set(factories), 'a settings widget comes from a create_*settings factory')
            for name, factory in factories.items():
                checked += 1
                with self.subTest(declaration=str(path.relative_to(PYTHON)), factory=name):
                    imports = [node for node in ast.walk(factory) if isinstance(node, ast.ImportFrom)]
                    self.assertTrue(imports, 'the factory imports its widget lazily')
                    for imported in imports:
                        self.assertEqual((imported.level, imported.module), (1, 'desktop.settings_page'),
                                         'the declaration builds no widgets; its settings page does')
                    self.assertTrue((path.parent / SETTINGS_PAGE).is_file())
        self.assertGreaterEqual(checked, 4)

    def test_settings_page_modules_are_named_the_same_in_every_feature(self):
        for folder in sorted(FEATURES.glob('*/desktop')) + sorted(FEATURES.glob('*/subfeatures/*/desktop')):
            with self.subTest(folder=str(folder.relative_to(PYTHON))):
                self.assertFalse((folder / 'settings.py').exists(), 'name it settings_page.py')
                self.assertFalse((folder / 'application_settings.py').exists(), 'name it settings_page.py')

    def test_mobile_feature_pages_are_one_host_module_per_feature(self):
        tree = ast.parse((MOBILE_PAGES / '__init__.py').read_text(encoding='utf-8'))
        modules = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                       and getattr(node.targets[0], 'id', None) == 'SETTINGS_MODULES')
        catalogue = ast.parse((PYTHON / 'services/mobile_features.py').read_text(encoding='utf-8'))
        features = {node.args[0].value for node in ast.walk(catalogue) if isinstance(node, ast.Call)
                    and getattr(node.func, 'id', None) == 'MobileFeature' and node.args
                    and isinstance(node.args[0], ast.Constant)}
        self.assertEqual({name: module for name, module in modules.items() if name != module}, {},
                         'each page module is named after its feature')
        self.assertLessEqual(set(modules), features)
        present = {path.stem for path in MOBILE_PAGES.glob('*.py')} - {'__init__', 'pages'}
        self.assertEqual(present, set(modules.values()))
        for module in modules.values():
            with self.subTest(module=module):
                source = ast.parse((MOBILE_PAGES / f'{module}.py').read_text(encoding='utf-8'))
                self.assertIn('settings_controls', {node.name for node in source.body
                                                    if isinstance(node, ast.FunctionDef)})


if __name__ == '__main__':
    unittest.main()
