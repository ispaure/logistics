"""Version files, platform selection, layered edits and legacy catalog migration."""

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
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from commonUtils.configuration.layered import register_settings
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.blender import register
from features.blender.installation.releases import (
    initialize_release_settings, release_config_paths,
)
from features.blender.addons.library import AddonLibrary
from features.blender.presets.manager import BlenderManager
from features.blender.desktop.settings_page import BlenderReleaseSettings
from feature_registry.settings import migration_ledger


class _ReleaseStoreFixture:
    def configure_stores(self, root):
        self.root = Path(root)
        self.directory = self.root / 'blender'; self.directory.mkdir()
        self.stores = {}
        for source in release_config_paths():
            path = self.directory / source.name
            path.write_bytes(source.read_bytes())
        def store(path):
            path = Path(path)
            if path not in self.stores:
                self.stores[path] = register_settings(path, self.root / 'configuration' / 'blender' / path.name)
            return self.stores[path]
        self.store = store
        self.enterContext(patch('feature_registry.settings.settings_store', side_effect=store))


class BlenderReleaseSettingsTests(_ReleaseStoreFixture, QtTestCase):
    def setUp(self):
        super().setUp()
        self.app = qt.QApplication.instance() or qt.QApplication([])
        temporary = self.temporary_directory()
        self.configure_stores(temporary.name)
        self.enterContext(patch('features.blender.desktop.settings_page.settings_store', side_effect=self.store))
        self.manager = BlenderManager(self.root / 'managed')
        for target, options in (
                ('features.blender.desktop.page.get_manager', {'return_value': self.manager}),
                ('features.blender.desktop.page.AddonLibrary', {'side_effect': lambda manager: AddonLibrary(
                    manager, provided_root=self.root / 'provided')})):
            mocked = patch(target, **options)
            mocked.start(); self.addCleanup(mocked.stop)

    def test_selector_layout_keeps_pending_edits_per_version_and_platform(self):
        self.panel = BlenderReleaseSettings(scope='personal', directory=self.directory)
        self.panel.resize(1000, 700); self.panel.show(); self.app.processEvents()
        latest = self.panel.editor
        self.assertFalse(latest.sections.tabBar().isHidden())
        self.assertLess(self.panel.version.mapTo(self.panel, qt.QPoint()).y(), latest.sections.mapTo(self.panel, qt.QPoint()).y())
        self.assertEqual(latest.sections.tabText(0), 'macOS · Apple Silicon')
        identity = ('windows-x64', 'url_str')
        field = latest.fields[identity]
        field.setText('https://example.org/pending.zip')
        index = next(i for i in range(latest.sections.count())
                     if latest.sections.tabBar().tabData(i) == 'windows-x64')
        latest.sections.setCurrentIndex(index)
        self.assertEqual(latest.sections.currentIndex(), index)
        self.panel.version.setCurrentIndex(1)
        self.assertIsNot(self.panel.editor, latest)
        self.panel.version.setCurrentIndex(0)
        self.assertIs(self.panel.editor, latest)
        self.assertEqual(latest.pending[identity], 'https://example.org/pending.zip')
        self.assertEqual(latest.sections.currentIndex(), index)
        self.panel.refresh()
        self.assertEqual(latest.pending[identity], 'https://example.org/pending.zip')
        latest.pending.clear()

    def test_save_validates_release_and_preserves_sparse_matching_overrides(self):
        self.panel = BlenderReleaseSettings(scope='personal', directory=self.directory)
        editor = self.panel.editor
        identity = ('windows-x64', 'url_str')
        original = editor.fields[identity].text()
        editor.fields[identity].setText('http://insecure.example/test.zip')
        self.assertFalse(editor.save())
        self.assertFalse(editor.store.personal.exists())
        editor.fields[identity].setText(original)
        self.assertTrue(editor.save())
        self.assertEqual(editor.store.overrides(), {identity: original})
        self.assertFalse(editor.resets[identity].isHidden(), 'A stored choice offers its reset')
        editor._reset(identity)
        self.assertTrue(editor.save())
        self.assertEqual(editor.store.overrides(), {})
        self.assertTrue(editor.resets[identity].isHidden(), 'A default has nothing to reset')

    def test_both_settings_scopes_have_custom_panels_without_duplicate_raw_ini(self):
        from feature_registry.contributions import RegisteredContribution
        from feature_registry.registry import FeatureState
        from desktop.settings.page import FeatureSettingsPanel
        entries = [RegisteredContribution('blender', 'Blender', entry) for entry in register().settings]
        state = FeatureState('blender', 'Blender', True, True, (), ())
        with patch('feature_registry.application.registry.get_settings', return_value=entries), \
                patch('feature_registry.application.registry.get_feature_states', return_value=[state]):
            panel = FeatureSettingsPanel(state, scope='personal')
            personal = panel.custom['blender_release_overrides']
            default = panel.custom['blender_release_defaults']
            from features.blender.desktop.settings_page import BlenderSettings
            self.assertIsInstance(personal, BlenderSettings)
            self.assertIsInstance(personal.versions, BlenderReleaseSettings)
            self.assertEqual(personal.scope, 'personal')
            self.assertEqual(default.scope, 'application')
            self.assertIs(personal.presets.manager, self.manager)
            self.assertEqual(personal.presets.library.provided_root, self.root / 'provided')
            self.assertEqual(panel.configs, {})
            self.assertIs(personal.parent(), panel.bodies['personal'])
            panel.set_scope('application')
            self.assertIs(default.parent(), panel.bodies['application'])
            self.assertTrue(personal.isHidden())


class BlenderReleaseMigrationTests(_ReleaseStoreFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        temporary = self.enterContext(TemporaryDirectory())
        self.configure_stores(temporary)

    def test_legacy_overrides_migrate_once_without_overwriting_new_values(self):
        legacy = self.store(self.directory / 'config.ini')
        legacy.save({('4.5.1-windows-x64', 'url_str'): 'https://example.org/legacy.zip',
                     ('5.2.2-macos-arm64', 'bundle_str'): '.', ('Other', 'keep'): 'original'})
        original = legacy.personal.read_bytes()
        older = self.store(self.directory / 'config-4.5.1.ini')
        older.save({('windows-x64', 'url_str'): 'https://example.org/new.zip'})
        initialize_release_settings(self.directory)
        self.assertEqual(older.overrides()['windows-x64', 'url_str'], 'https://example.org/new.zip')
        newer = self.store(self.directory / 'config-5.2.2.ini')
        self.assertEqual(newer.overrides(), {('macos-arm64', 'bundle_str'): '.'})
        self.assertEqual(legacy.personal.read_bytes(), original)
        newer.save({('macos-arm64', 'bundle_str'): None})
        initialize_release_settings(self.directory)
        self.assertEqual(newer.overrides(), {})
        self.assertEqual(migration_ledger(legacy).state('blender-release-files-v1'), 'done')

    def test_failed_migration_keeps_source_and_retries(self):
        legacy = self.store(self.directory / 'config.ini')
        legacy.save({('4.5.1-windows-x64', 'url_str'): 'https://example.org/legacy.zip'})
        original = legacy.personal.read_bytes()
        target = self.store(self.directory / 'config-4.5.1.ini')
        with patch.object(target, 'save', side_effect=OSError('Read only')):
            initialize_release_settings(self.directory)
        self.assertEqual(legacy.personal.read_bytes(), original)
        self.assertEqual(migration_ledger(legacy).state('blender-release-files-v1'), 'pending')
        initialize_release_settings(self.directory)
        self.assertEqual(target.overrides()['windows-x64', 'url_str'], 'https://example.org/legacy.zip')

    def test_fresh_catalog_registration_does_not_write_migration_state(self):
        legacy = self.store(self.directory / 'config.ini')
        initialize_release_settings(self.directory)
        self.assertFalse(legacy.personal.exists())
        self.assertFalse(migration_ledger(legacy).path.exists())
