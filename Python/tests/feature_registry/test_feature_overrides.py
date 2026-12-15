"""Feature switches on feature pages and in the sidebar handle dependencies and defaults."""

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
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from commonUtils.tests.qt_test_case import QtTestCase
from types import ModuleType
from unittest.mock import patch
from commonUtils.ui import pyside as qt
from commonUtils.formats.registry import file_types
from feature_registry.application import registry
from desktop.settings.page import SettingsPage


class FeaturePageSwitchTests(QtTestCase):
    """Each feature page starts with its switch; the sidebar checkbox does the same."""
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.base = ModuleType('features.test_base')
        self.child = ModuleType('features.test_child')
        self.child.FEATURE_DEPENDENCIES = ('test_base',)
        self.missing = ModuleType('features.test_missing')
        self.missing.FEATURE_DEPENDENCIES = ('not_installed',)
        temporary = TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        from commonUtils.configuration.layered import register_settings
        defaults = Path(temporary.name) / 'defaults.ini'
        defaults.write_text('[FeatureDefaults]\ndisabled_list-str = []\n')
        self.store = register_settings(defaults, Path(temporary.name) / 'personal.ini')
        store_patch = patch.object(registry, 'feature_settings_store', return_value=self.store)
        store_patch.start(); self.addCleanup(store_patch.stop)
        for owner, attribute, value in (
            (registry.preferences, 'disabled', set()),
            (registry.preferences, 'layered', True),
            (registry.preferences, 'path', None),
            (registry.activation, 'initialized', set()),
        ):
            patcher = patch.object(owner, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.feature_patch = patch.object(registry, 'load_features', return_value=[self.base, self.child, self.missing])
        self.feature_patch.start()
        self.addCleanup(self.feature_patch.stop)
        self.addCleanup(file_types.set_owner_enabled, 'test_base', True)
        self.addCleanup(file_types.set_owner_enabled, 'test_child', True)
        self.page = SettingsPage()
        self.addCleanup(self.page.deleteLater)

    def panel(self, name):
        self.page.show_feature(name)
        self.app.processEvents()
        return self.page.panels[f'feature:{name}']

    def checkbox(self, name):
        return self.page._category_items[f'feature:{name}']

    def test_page_switch_dependency_error_and_reenable_dependencies(self):
        base = self.panel('test_base')
        base.enabled_choice.setChecked(False)
        self.app.processEvents()
        self.assertIn('Test Child', self.page.reset_status.text())
        self.assertTrue(registry.is_feature_enabled('test_base'))
        child = self.panel('test_child')
        child.enabled_choice.setChecked(False)
        self.app.processEvents()
        self.assertFalse(registry.is_feature_enabled('test_child'))
        self.assertEqual(self.checkbox('test_child').checkState(0), qt.Qt.CheckState.Unchecked,
                         'the sidebar checkbox follows the page switch')
        base = self.panel('test_base')
        base.enabled_choice.setChecked(False)
        self.app.processEvents()
        self.checkbox('test_child').setCheckState(0, qt.Qt.CheckState.Checked)
        self.app.processEvents()
        self.assertTrue(registry.is_feature_enabled('test_base'))
        self.assertTrue(registry.is_feature_enabled('test_child'))
        self.assertTrue(self.panel('test_base').enabled_choice.isChecked())

    def test_missing_dependency_cannot_be_turned_on(self):
        panel = self.panel('test_missing')
        self.assertFalse(panel.enabled_choice.isEnabled())
        self.assertIn('unavailable', panel.status.text())

    def test_default_arrow_shows_only_for_a_stored_choice(self):
        panel = self.panel('test_child')
        self.assertTrue(panel.enabled_reset.isHidden(), 'a feature that follows its default has no ↶')
        panel.enabled_choice.setChecked(False); self.app.processEvents()
        panel.enabled_choice.setChecked(True); self.app.processEvents()
        self.assertEqual(registry.feature_overrides(), {'test_child': True})
        self.assertFalse(panel.enabled_reset.isHidden(), 'a chosen default is still a stored choice')
        panel.enabled_reset.click(); self.app.processEvents()
        self.assertEqual(registry.feature_overrides(), {})
        self.assertTrue(panel.enabled_reset.isHidden())

    def test_software_scope_switch_edits_the_defaults(self):
        self.page.scope_selector.addItem('Default Software Configuration', 'application')
        self.page.scope_selector.setCurrentIndex(self.page.scope_selector.findData('application'))
        self.app.processEvents()
        panel = self.panel('test_child')
        panel.enabled_choice.setChecked(False)
        self.app.processEvents()
        self.assertEqual(registry.default_disabled_features(), {'test_child'})
        self.assertTrue(panel.enabled_reset.isHidden())
        self.page.scope_selector.setCurrentIndex(self.page.scope_selector.findData('personal'))
        self.app.processEvents()
        self.assertTrue(self.panel('test_child').enabled_choice.isChecked(),
                        'personal settings show this session, which a new default does not change')

    def test_reset_page_restores_default_features(self):
        self.panel('test_child').enabled_choice.setChecked(False)
        self.app.processEvents()
        reset = self.page.show_category('reset')
        self.app.processEvents()
        self.assertTrue(reset.default_features.isEnabled())
        reset.default_features.click()
        self.app.processEvents()
        self.assertEqual(registry.feature_overrides(), {})
        self.assertTrue(registry.is_feature_enabled('test_child'))
        self.assertFalse(reset.default_features.isEnabled())

    def test_clarified_labels_and_feature_owned_descriptions(self):
        import importlib
        expected = {'minecraft': 'Minecraft Server', 'links': 'Personal Links',
                    'images': 'Image Tools', 'video': 'Video Player',
                    'perforce': 'Perforce Server', 'flight_sim': 'X-Plane Presets'}
        for name, label in expected.items():
            module = importlib.import_module(f'features.{name}')
            with self.subTest(feature=name):
                self.assertEqual(registry._get_feature_label(module), label)
                self.assertTrue(module.FEATURE_DESCRIPTION)


if __name__ == '__main__':
    unittest.main()
