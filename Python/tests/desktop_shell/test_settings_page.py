"""Settings retains custom feature layouts and protects raw configuration edits."""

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
from types import SimpleNamespace
import unittest
from commonUtils.tests.qt_test_case import QtTestCase
from unittest.mock import Mock, patch
from commonUtils.ui import pyside as qt
from feature_registry.application import registry
from feature_registry.contributions import SettingsContribution, RegisteredContribution
from desktop.settings.page import SettingsPage, ConfigurationPanel
from desktop.settings.feature_settings import FeatureSettingsPanel


class SettingsPageTests(QtTestCase):
    def test_direct_link_skips_appearance_and_license_retry_keeps_search(self):
        from services.open_source import Notice
        with patch.object(registry, 'get_feature_states', return_value=[]), patch(
                'desktop.settings.licenses.installed_notices',
                side_effect=[OSError('fixture'), [Notice('One', '', '', '', 'test'), Notice('Two', '', '', '', '')]]):
            page = SettingsPage()
            self.addCleanup(page.deleteLater)
            self.assertEqual(page.panels, {})
            panel = page.show_category('licenses')
            self.assertEqual(list(page.panels), ['licenses'])
            self.wait_until(lambda: not panel.retry.isHidden())
            panel.retry.click()
            panel.search.setText('Two')
            self.wait_until(lambda: not panel.poll.isActive())
            self.assertEqual([entry.name for entry in panel.visible], ['Two'])

    def test_license_category_search_and_read_only_notice(self):
        from services.open_source import Notice
        notices = [Notice('Example', '1.0', 'MIT', 'https://example.org', 'Copyright Example')]
        notices.extend(Notice(f'Other component {index}', '', '', '', 'Other notice') for index in range(30))
        with patch.object(registry, 'get_feature_states', return_value=[]), \
                patch('desktop.settings.licenses.installed_notices', return_value=notices):
            page = SettingsPage(); self.addCleanup(page.deleteLater)
            page.show_category('licenses')
            panel = page.panels['licenses']
            self.wait_until(lambda: not panel.poll.isActive())
            self.assertEqual(panel.components.count(), len(notices))
            self.assertTrue(panel.text.isReadOnly())
            self.assertIn('Copyright Example', panel.text.toPlainText())
            panel.components.setCurrentRow(len(notices) - 1)
            self.assertIn('Other notice', panel.text.toPlainText())
            page.show_category('features')
            page.show_category('licenses')
            self.assertEqual(panel.components.count(), len(notices))
            panel.search.setText('missing')
            self.wait_until(lambda: panel.components.count() == 0)
            self.assertEqual(panel.components.count(), 0)
            panel.search.setText('MIT')
            self.wait_until(lambda: panel.components.count() == 1)
            self.assertEqual(panel.components.count(), 1)
            self.assertIn('Copyright Example', panel.text.toPlainText())

    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])

    def state(self):
        return SimpleNamespace(name='test', label='Test', enabled=True, available=True,
                               dependencies=(), dependents=())

    def test_find_settings_routes_to_controls_without_toggling_features(self):
        with patch.object(registry, 'get_feature_states', return_value=[self.state()]), \
                patch.object(registry, 'set_feature_enabled') as enable:
            page = SettingsPage()
            self.addCleanup(page.deleteLater)
            page.search.setText('no such setting')
            self.assertEqual(page.result_hint.text(), 'No matching settings')
            self.assertFalse(page.panels)
            for query, key in (('snow', 'commonutils'), ('font size', 'commonutils'), ('wheel', 'paging'),
                               ('sidebar', 'workspaces'), ('preview', 'browser'), ('updates', 'updates'),
                               ('clipboard', 'privacy'), ('folder safety', 'configuration')):
                page.search.setText(query)
                page.refresh()
                self.assertIn(page._category_items[key].text(0), page.result_hint.text())
                if query == 'snow':
                    self.assertIn('Theme and effects', page.result_hint.text())
                self.assertFalse(page._category_items[key].isHidden())
                page.search.returnPressed.emit()
                self.assertIs(page.stack.currentWidget(), page.panels[key])
                if query == 'snow':
                    appearance = page.panels[key]
                    tabs = appearance.stack.currentWidget().sections
                    self.assertTrue(tabs.currentWidget().isAncestorOf(appearance.snow_choice))
                if query == 'font size':
                    self.assertEqual(tabs.tabText(tabs.currentIndex()), 'Fonts')
                    self.assertFalse(tabs.currentWidget().isAncestorOf(appearance.snow_choice))
            self.assertEqual(page.panels['configuration'].files.currentData().name, 'maintenance.ini')
            page.search.setText('test')
            self.assertFalse(page._category_items['feature:test'].isHidden())
            self.assertNotIn('feature:test', page.panels)
            page.show_category('indexing')
            self.assertEqual(page.search.text(), '')
            self.assertFalse(page._category_items['indexing'].isHidden())
            enable.assert_not_called()

    def test_declared_feature_search_terms_are_lazy(self):
        factory = Mock(return_value=qt.QWidget())
        contribution = RegisteredContribution('test', 'Test',
            SettingsContribution('Editor defaults', 'editor.defaults', factory, search_terms=('indentation',)))
        with patch.object(registry, 'get_feature_states', return_value=[self.state()]), \
                patch.object(registry, 'get_settings', return_value=[contribution]):
            page = SettingsPage()
            self.addCleanup(page.deleteLater)
            page.search.setText('test indentation')
            self.assertEqual(page._matches, {'feature:test': None})
            factory.assert_not_called()
            page.search.returnPressed.emit()
            self.assertIs(page.stack.currentWidget(), page.panels['feature:test'])
            factory.assert_called_once()

    def test_find_shortcut_click_and_escape_preserve_pending_appearance(self):
        from PySide6.QtTest import QTest
        with patch.object(registry, 'get_feature_states', return_value=[]):
            page = SettingsPage()
            self.addCleanup(page.deleteLater)
            page.resize(760, 556)
            page.show()
            page.activateWindow()
            page.sidebar.setFocus()
            self.wait_until(page.sidebar.hasFocus)
            editor = page.stack.currentWidget().stack.currentWidget()
            tint = editor.fields['Styling', 'dark_tint_int']
            tint.setValue(7 if tint.value() != 7 else 8)
            key = qt.QKeySequence.keyBindings(qt.QKeySequence.StandardKey.Find)[0][0]
            QTest.keyClick(page.sidebar, key.key(), key.keyboardModifiers())
            self.wait_until(page.search.hasFocus)
            QTest.keyClicks(page.search, 'font')
            item = page._category_items['commonutils']
            QTest.mouseClick(page.sidebar.viewport(), qt.Qt.MouseButton.LeftButton,
                             pos=page.sidebar.visualItemRect(item).center())
            self.assertEqual(editor.sections.currentIndex(), 1)
            self.assertFalse(page.search.text())
            page.search.setFocus()
            QTest.keyClicks(page.search, 'snow')
            QTest.keyClick(page.search, qt.Qt.Key.Key_Return)
            self.assertEqual(editor.sections.currentIndex(), 0)
            self.assertEqual(editor.pending['Styling', 'dark_tint_int'], str(tint.value()))
            page.search.setFocus()
            QTest.keyClicks(page.search, 'nonexistent')
            QTest.keyClick(page.search, qt.Qt.Key.Key_Escape)
            self.assertFalse(page.search.text())
            self.assertFalse(item.isHidden())
            editor.pending.clear()
            page.close()

    def test_general_editors_have_one_owner_per_setting(self):
        with patch.object(registry, 'get_feature_states', return_value=[]):
            page = SettingsPage()
            self.addCleanup(page.deleteLater)
            for key, expected in (('commonutils', {'Styling'}), ('workspaces', {'Menus'}),
                                  ('paging', {'WheelNavigation'}), ('browser', {'FileBrowser', 'Storage'}),
                                  ('updates', {'Updates'}), ('configuration', {'DirectoryStructure', 'Folders', 'Resources'})):
                panel = page.show_category(key)
                editor = panel.stack.currentWidget()
                for i in range(editor.sections.count()):
                    editor.sections.setCurrentIndex(i)
                self.assertEqual({section for section, _ in editor.fields}, expected, key)
            self.assertEqual(page.panels['updates'].stack.currentWidget().fields['Updates', 'branch_mode'].count(), 3)

    def test_immediate_snow_and_pending_index_rules_survive_both_saves(self):
        from desktop.shell.snow import FIELD
        with TemporaryDirectory() as folder, patch.object(registry, 'get_feature_states', return_value=[]), \
                patch('feature_registry.settings.preferences_path', return_value=Path(folder) / 'prefs.ini'):
            page = SettingsPage()
            self.addCleanup(page.deleteLater)
            index = page.show_category('indexing').editor
            rule = 'FileIndex', 'scan_on_open'
            index.fields[rule].click()
            appearance = page.show_category('commonutils')
            appearance.snow_choice.click()
            self.assertTrue(index.save(), index.status.text())
            saved = index.store.overrides()
            self.assertEqual(saved[rule], str(index.fields[rule].isChecked()).lower())
            self.assertEqual(saved[FIELD], str(appearance.snow_choice.isChecked()).lower())

    def test_section_saves_preserve_disjoint_edits_but_reject_conflicts(self):
        from commonUtils.configuration.layered import LayeredSettings
        from desktop.settings.configuration import SectionEditor
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'defaults.ini'
            path.write_text('[Updates]\nenabled_bool=true\n[Appearance]\nseasonal_snow_bool=true\n')
            store = LayeredSettings(path, path.with_name('personal.ini'))
            for scope in ('personal', 'application'):
                editor = SectionEditor(store, scope=scope, sections=('Updates',))
                self.addCleanup(editor.deleteLater)
                field = editor.fields['Updates', 'enabled_bool']
                field.setChecked(False)
                store.save({('Appearance', 'seasonal_snow_bool'): 'false'}, scope=scope)
                self.assertTrue(editor.save(), editor.status.text())
                self.assertEqual(store.values(scope)['Appearance', 'seasonal_snow_bool'], 'false')
                self.assertEqual(store.values(scope)['Updates', 'enabled_bool'], 'false')
                field.setChecked(True)
                store.save({('Updates', 'enabled_bool'): 'true'}, scope=scope)
                self.assertFalse(editor.save())
                self.assertIn('reload', editor.status.text())
                self.assertTrue(editor.pending)

    def test_workspaces_legacy_setting_is_shared_and_independent_of_configuration_scope(self):
        from ui_toolkit.qt.workspace_visibility import workspace_visibility, WorkspaceVisibility
        visibility = workspace_visibility()
        visibility.set_show_legacy(False)
        self.addCleanup(visibility.set_show_legacy, False)
        with patch.object(registry, 'get_feature_states', return_value=[]):
            first = SettingsPage(); self.addCleanup(first.deleteLater)
            first.show_category('workspaces')
            choice = first.panels['workspaces'].show_legacy_choice
            self.assertFalse(choice.isChecked())
            choice.setChecked(True)
            second = SettingsPage(); self.addCleanup(second.deleteLater)
            second.show_category('workspaces')
            other = second.panels['workspaces'].show_legacy_choice
            self.assertTrue(other.isChecked())
            for index in range(first.scope_selector.count()):
                first.scope_selector.setCurrentIndex(index)
                self.assertTrue(choice.isChecked())
            first.refresh()
            self.assertTrue(choice.isChecked())
            other.setChecked(False)
            self.assertFalse(choice.isChecked())
            self.assertFalse(visibility.show_legacy)
            self.assertFalse(WorkspaceVisibility().show_legacy)

    def test_global_personal_reset_is_available_across_categories_and_hidden_in_software_mode(self):
        with TemporaryDirectory() as temporary, patch('pathlib.Path.home', return_value=Path(temporary) / 'marca'), \
                patch.object(registry, 'get_feature_states', return_value=[]):
            page = SettingsPage(); self.addCleanup(page.deleteLater)
            for category in ('features', 'configuration', 'indexing', 'commonutils'):
                page.show_category(category)
                self.assertFalse(page.reset_personal_button.isHidden())
            page.scope_selector.setCurrentIndex(page.scope_selector.findData('application'))
            self.assertTrue(page.reset_personal_button.isHidden())
            page.scope_selector.setCurrentIndex(page.scope_selector.findData('personal'))
            self.assertFalse(page.reset_personal_button.isHidden())

    def test_reset_button_never_opens_as_its_own_window(self):
        with TemporaryDirectory() as temporary, patch('pathlib.Path.home', return_value=Path(temporary) / 'visitor'), \
                patch.object(registry, 'get_feature_states', return_value=[]):
            page = SettingsPage(); self.addCleanup(page.deleteLater)
            page.show()
            self.assertFalse(page.reset_personal_button.isWindow())
            self.assertFalse(page.reset_personal_button.isVisible())
            page.show_category('reset')
            self.assertTrue(page.reset_personal_button.isVisibleTo(page))

    def test_global_reset_confirmation_cancel_keeps_configuration(self):
        with patch.object(registry, 'get_feature_states', return_value=[]):
            page = SettingsPage(); self.addCleanup(page.deleteLater)
        with patch('desktop.settings.page.qt.QMessageBox.question', return_value=qt.QMessageBox.StandardButton.No) as question, \
                patch('desktop.settings.page.reset_personal_preferences') as reset:
            page.reset_personal_button.click()
        reset.assert_not_called()
        self.assertIn('ALL categories', question.call_args.args[2])
        self.assertIn('Blender presets will be kept', question.call_args.args[2])

    def test_reset_status_stays_compact_and_content_receives_extra_height(self):
        with patch.object(registry, 'get_feature_states', return_value=[]):
            page = SettingsPage(); self.addCleanup(page.deleteLater)
        page.resize(1100, 800)
        page.reset_status.setText('All personal settings reset to software defaults. Open tools reload their preferences automatically; launcher settings apply on the next launch.')
        page.reset_status.show()
        page.show()
        self.app.processEvents()
        self.assertLess(page.reset_status.height(), 80)
        self.assertGreater(page.stack.height(), page.height() * .75)

    def test_global_reset_reloads_personal_editors_and_preserves_unsaved_software_edits(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            personal = root / 'configuration/commonUtils/settings.ini'
            personal.parent.mkdir(parents=True)
            personal.write_text('[Styling]\ncode_font_size_int=23\n')
            with patch('pathlib.Path.home', return_value=root / 'marca'), \
                    patch('feature_registry.settings.preferences_path', return_value=root / 'preferences.ini'), \
                    patch.object(registry, 'get_feature_states', return_value=[]):
                page = SettingsPage(); self.addCleanup(page.deleteLater)
                page.show_category('commonutils')
                config = page.panels['commonutils']
                config.show_section('fonts')
                editor = config.stack.currentWidget()
                self.assertEqual(editor.fields['Styling', 'code_font_size_int'].text(), '23')
                editor.fields['Styling', 'code_font_size_int'].setValue(24)
                page.scope_selector.setCurrentIndex(page.scope_selector.findData('application'))
                defaults = config.stack.currentWidget()
                defaults.fields['Styling', 'code_font_size_int'].setValue(12)
                page.scope_selector.setCurrentIndex(page.scope_selector.findData('personal'))
                with patch('desktop.settings.page.qt.QMessageBox.question', return_value=qt.QMessageBox.StandardButton.Yes), \
                        patch.object(registry, 'reset_feature_defaults') as features_reset:
                    page.reset_personal_button.click()
                features_reset.assert_called_once()
                self.assertEqual(editor.pending, {})
                self.assertEqual(editor.store.overrides(), {})
                self.assertNotIn(editor.fields['Styling', 'code_font_size_int'].text(), ('23', '24'))
                self.assertEqual(defaults.pending['Styling', 'code_font_size_int'], '12')
                self.assertIn('All personal settings reset', page.reset_status.text())
                defaults.pending.clear()

    def test_global_reset_failure_reports_error_without_reloading_editors(self):
        with patch.object(registry, 'get_feature_states', return_value=[]):
            page = SettingsPage(); self.addCleanup(page.deleteLater)
        with patch('desktop.settings.page.qt.QMessageBox.question', return_value=qt.QMessageBox.StandardButton.Yes), \
                patch('desktop.settings.page.reset_personal_preferences', side_effect=OSError('Read only')):
            page.reset_personal_button.click()
        self.assertIn('Could not reset', page.reset_status.text())
        self.assertIn('Read only', page.reset_status.text())

    def test_software_defaults_are_available_only_for_marca_and_start_personal(self):
        with TemporaryDirectory() as temporary:
            for name in ('marca', 'visitor', 'Marca'):
                with self.subTest(home=name), patch('pathlib.Path.home', return_value=Path(temporary) / name), \
                        patch.object(registry, 'get_feature_states', return_value=[]):
                    page = SettingsPage(); self.addCleanup(page.deleteLater)
                    self.assertEqual(page.scope_selector.currentData(), 'personal')
                    page.show_category('configuration')
                    self.assertEqual(page.panels['configuration'].scope, 'personal')
                    if name == 'marca':
                        self.assertNotEqual(page.scope_selector.findData('application'), -1)
                        page.scope_selector.setCurrentIndex(page.scope_selector.findData('application'))
                        self.assertEqual(page.panels['configuration'].scope, 'application')
                        self.assertFalse(page.reset_personal_button.isVisibleTo(page))
                    else:
                        self.assertEqual(page.scope_selector.count(), 1)
                        self.assertEqual(page.scope_selector.findData('application'), -1)
                        page.show_category('configuration')
                        self.assertEqual(page.panels['configuration'].scope, 'personal')
                        self.assertEqual(page.panels['configuration'].location.text(),
                                         str(page.panels['configuration'].stack.currentWidget().store.personal))

    def test_settings_sidebar_tracks_interface_font(self):
        from commonUtils.ui.appearance.styling import styling
        controller = styling()
        with patch.object(registry, 'get_feature_states', return_value=[]):
            page = SettingsPage()
        self.addCleanup(page.deleteLater)
        values = dict(controller.values, ui_font_family_str='Courier New', ui_font_size_int=18)
        with patch('commonUtils.ui.appearance.styling.style_values', return_value=values):
            controller.reload()
            self.assertEqual(page.sidebar.font().family(), 'Courier New')
            self.assertEqual(page.sidebar.font().pointSize(), 18)
        controller.reload()

    def test_git_preferences_are_hosted_in_feature_settings(self):
        from features.git import register
        from features.git.desktop.settings_page import GitPreferencesPanel
        from time import monotonic, sleep
        contribution = register().settings[0]
        self.assertEqual(contribution.scope, 'personal')
        state = self.state(); state.name = 'git'; state.label = 'Git'
        with TemporaryDirectory() as folder:
            factory = lambda parent: GitPreferencesPanel(parent, preferences_path=Path(folder) / 'git.json')
            entry = RegisteredContribution('git', 'Git', SettingsContribution(contribution.name, contribution.settings_id, factory, scope='personal'))
            with patch.object(registry, 'get_feature_states', return_value=[state]), patch.object(registry, 'get_settings', return_value=[entry]):
                settings = SettingsPage(); self.addCleanup(settings.deleteLater)
                settings.show_feature('git')
                panel = settings.panels['feature:git'].custom['git.preferences']
                deadline = monotonic() + 10
                while panel.worker:
                    self.assertLess(monotonic(), deadline)
                    self.app.processEvents(); sleep(.005)
                self.assertIs(settings.stack.currentWidget(), settings.panels['feature:git'])
                self.assertNotIsInstance(panel, qt.QDialog)

    def test_indexing_has_boolean_rules_and_explicit_save_preserves_other_sections(self):
        from desktop.settings.indexing import IndexSettingsPanel
        from commonUtils.ui.file_browser.index_policy import index_policy
        with TemporaryDirectory() as temporary:
            path = Path(temporary)/'configFile.ini'
            path.write_text('[Other]\nvalue=kept\n[FileIndex]\nscan_on_open=true\nrecursive_on_open=false\nwatch_changes=true\n')
            panel = IndexSettingsPanel(path=path); self.addCleanup(panel.deleteLater)
            field = panel.editor.fields['FileIndex', 'scan_on_open']
            self.assertIsInstance(field, qt.QCheckBox)
            field.setChecked(False)
            self.assertTrue(index_policy(path=path).scan_on_open)
            self.assertTrue(panel.editor.save())
            self.assertFalse(index_policy(path=path).scan_on_open)
            self.assertIn('value=kept', path.read_text())

    def test_indexing_dependencies_keep_saved_values_and_independent_triggers(self):
        from desktop.settings.indexing import IndexSettingsPanel
        from commonUtils.ui.file_browser.index_policy import index_policy
        with TemporaryDirectory() as temporary:
            path = Path(temporary)/'config.ini'
            path.write_text('[FileIndex]\nscan_on_open=true\nrecursive_on_open=true\n'
                            'refresh_cached_on_startup=true\nwatch_changes=true\nrefresh_on_revisit=true\n')
            panel = IndexSettingsPanel(path=path); self.addCleanup(panel.deleteLater)
            fields = panel.editor.fields
            scan = fields['FileIndex', 'scan_on_open']
            startup = fields['FileIndex', 'refresh_cached_on_startup']
            scan.setChecked(False)
            self.assertFalse(startup.isEnabled())
            self.assertTrue(startup.isChecked())
            self.assertIn('saved value is retained', startup.toolTip())
            for name in ('watch_changes', 'refresh_on_revisit', 'recursive_on_open'):
                self.assertTrue(fields['FileIndex', name].isEnabled())
                self.assertTrue(fields['FileIndex', name].toolTip())
            self.assertTrue(panel.editor.save())
            self.assertTrue(index_policy(path=path).refresh_cached_on_startup)
            fields = panel.editor.fields
            fields['FileIndex', 'scan_on_open'].setChecked(True)
            self.assertTrue(fields['FileIndex', 'refresh_cached_on_startup'].isEnabled())

    def test_custom_layout_is_lazy_and_retained_across_feature_toggles(self):
        state = self.state()
        factory = Mock(side_effect=lambda parent: qt.QWidget(parent))
        contribution = RegisteredContribution('test', 'Test', SettingsContribution('Custom', 'custom', factory))
        with patch.object(registry, 'get_feature_states', return_value=[state]), patch.object(registry, 'get_settings', return_value=[contribution]) as settings:
            page = SettingsPage(); self.addCleanup(page.deleteLater)
            factory.assert_not_called()
            item = page._category_items['feature:test']
            page.sidebar.setCurrentItem(item)
            factory.assert_called_once()
            panel = page.panels['feature:test']
            custom = panel.custom['custom']
            state.enabled = False; settings.return_value = []
            page.refresh()
            self.assertTrue(custom.isHidden())
            state.enabled = True; settings.return_value = [contribution]
            page.refresh()
            self.assertIs(panel.custom['custom'], custom)
            factory.assert_called_once()

    def test_appearance_builds_once_per_visit_and_validates_unopened_sections(self):
        from commonUtils.configuration.layered import register_settings
        from desktop.settings.appearance import InterfaceSettingsPanel
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'settings.ini'
            personal = path.with_name('personal.ini')
            path.write_text('[Styling]\ndark_tint_int=6\n[WheelNavigation]\nsensitivity=200\n[Menus]\nlaunch_with_sidebar_bool=true\n')
            store = register_settings(path, personal)
            with patch('desktop.settings.appearance.settings_path', return_value=path), \
                    patch('desktop.settings.appearance.settings_store', return_value=store), \
                    patch('desktop.settings.configuration.settings_store', return_value=store):
                panel = InterfaceSettingsPanel(None, scope='personal', title='Test',
                                               sections=('Styling', 'WheelNavigation', 'Menus'))
                self.addCleanup(panel.deleteLater)
                editor = panel.editors[path]
                self.assertEqual(editor.sections.count(), 3)
                self.assertEqual(set(editor.fields), {('Styling', 'dark_tint_int')})
                tint = editor.fields['Styling', 'dark_tint_int']
                tint.setValue(7)
                self.assertFalse(editor.save())
                self.assertIn('sensitivity', editor.status.text())
                self.assertFalse(personal.exists())
                editor.sections.setCurrentIndex(1)
                wheel = editor.fields['WheelNavigation', 'sensitivity']
                wheel.setText('30')
                panel.set_scope('application')
                panel.set_scope('personal')
                self.assertIs(panel.editors[path], editor)
                self.assertTrue(editor.save())
                editor.sections.setCurrentIndex(0)
                self.assertIs(tint, editor.fields['Styling', 'dark_tint_int'])
                self.assertNotIn(('Menus', 'launch_with_sidebar_bool'), editor.fields)
                tint.setValue(8)
                with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Cancel):
                    self.assertFalse(editor.reload())
                    self.assertFalse(panel.can_close())
                    self.assertEqual(tint.value(), 8)
                with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Discard):
                    self.assertTrue(panel.can_close())
                self.assertEqual(editor.fields['Styling', 'dark_tint_int'].value(), 7)
                self.assertTrue(editor.reload())
                editor.sections.setCurrentIndex(1)
                self.assertEqual(editor.fields['WheelNavigation', 'sensitivity'].text(), '30')

    def test_font_pickers_populate_on_focus_without_changing_the_selection(self):
        from commonUtils.configuration.layered import register_settings
        from desktop.settings.appearance import _AppearanceEditor
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'settings.ini'
            path.write_text('[Styling]\nui_font_family_str=\ncode_font_family_str=\n')
            editor = _AppearanceEditor(register_settings(path, path.with_name('personal.ini')), None,
                                       scope='personal', validator=lambda values: None)
            self.addCleanup(editor.deleteLater)
            self.app.fontDatabaseChanged.emit()
            self.addCleanup(self.app.fontDatabaseChanged.emit)
            for key in ('ui_font_family_str', 'code_font_family_str'):
                picker = editor.fields['Styling', key]
                self.assertEqual(picker.count(), 1)
                with patch.object(qt.QFontDatabase, 'families', return_value=['Text', 'Mono']), \
                        patch.object(qt.QFontDatabase, 'isFixedPitch', side_effect=lambda name: name == 'Mono'), \
                        patch('desktop.settings.appearance.supported_font_family', return_value=True):
                    self.app.sendEvent(picker, qt.QFocusEvent(qt.QEvent.Type.FocusIn))
                    self.app.sendEvent(picker, qt.QFocusEvent(qt.QEvent.Type.FocusIn))
                self.assertEqual(picker.count(), 2 if key == 'code_font_family_str' else 3)
                self.assertEqual(picker.currentData(), '')
                self.assertFalse(editor.pending)

    def test_code_font_tab_batches_metadata_and_invalidates_installed_families(self):
        from commonUtils.configuration.layered import register_settings
        from desktop.settings.appearance import _AppearanceEditor
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'settings.ini'
            path.write_text('[Styling]\nui_font_family_str=\ncode_font_family_str=\n')
            store = register_settings(path, path.with_name('personal.ini'))
            families = [f'Font {i}' for i in range(300)]
            with patch.object(qt.QFontDatabase, 'families', return_value=families), \
                    patch.object(qt.QFontDatabase, 'isFixedPitch', return_value=True) as pitch, \
                    patch('desktop.settings.appearance.supported_font_family', return_value=True):
                def focused():
                    editor = _AppearanceEditor(store, None, scope='personal', validator=lambda values: None)
                    self.addCleanup(editor.deleteLater)
                    picker = editor.fields['Styling', 'code_font_family_str']
                    self.app.sendEvent(picker, qt.QFocusEvent(qt.QEvent.Type.FocusIn, qt.Qt.FocusReason.TabFocusReason))
                    return picker

                self.app.fontDatabaseChanged.emit()
                first = focused()
                self.assertLess(pitch.call_count, 300)
                self.wait_until(lambda: first.count() == 301)
                self.assertEqual(first.currentData(), '')
                pitch.reset_mock()
                second = focused()
                self.assertEqual(second.count(), 301)
                pitch.assert_not_called()
                second.setCurrentIndex(2)
                selected = second.currentText()
                families[:] = ['Fresh', selected]
                self.app.fontDatabaseChanged.emit()
                self.app.sendEvent(second, qt.QFocusEvent(qt.QEvent.Type.FocusIn))
                self.wait_until(lambda: second.findData('Fresh') > 0)
                self.assertEqual(second.currentText(), selected)
                self.assertEqual(second.findData('Font 299'), -1)
            self.app.fontDatabaseChanged.emit()

    def test_page_turning_preserves_personal_and_default_edits(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'settings.ini'
            path.write_text('[WheelNavigation]\nsensitivity=20\n')
            from commonUtils.configuration.layered import register_settings
            store = register_settings(path, Path(temporary) / 'personal.ini')
            with patch('desktop.settings.appearance.settings_path', return_value=path), \
                    patch('desktop.settings.appearance.settings_store', return_value=store), \
                    patch('desktop.settings.configuration.settings_store', return_value=store), \
                    patch('pathlib.Path.home', return_value=Path(temporary) / 'marca'):
                page = SettingsPage(); self.addCleanup(page.deleteLater)
                item = page._category_items['paging']
                self.assertEqual(item.text(0), 'Page turning')
                page.show_category('paging')
                editor = page.panels['paging'].editors[path]
                editor.fields['WheelNavigation', 'sensitivity'].setText('10')
                page.sidebar.setCurrentItem(page._category_items['workspaces'])
                page.sidebar.setCurrentItem(item)
                self.assertIs(page.stack.currentWidget().stack.currentWidget(), editor)
                self.assertTrue(editor.save())
                self.assertIn('sensitivity=20', path.read_text())
                from commonUtils.configuration.settings import get_wheel_navigation_settings
                self.assertEqual(get_wheel_navigation_settings(path=path).sensitivity, 10)
                page.scope_selector.setCurrentIndex(0)
                defaults = page.panels['paging'].editors[path]
                self.assertIsNot(defaults, editor)
                self.assertEqual(defaults.fields['WheelNavigation', 'sensitivity'].text(), '20')
                defaults.fields['WheelNavigation', 'sensitivity'].setText('25')
                page.scope_selector.setCurrentIndex(1)
                self.assertIs(page.panels['paging'].editors[path], editor)
                page.scope_selector.setCurrentIndex(0)
                self.assertIs(page.panels['paging'].editors[path], defaults)
                self.assertEqual(defaults.pending['WheelNavigation', 'sensitivity'], '25')
                defaults.pending.clear()

    def test_configuration_file_switch_retains_unsaved_edits(self):
        with TemporaryDirectory() as temporary:
            paths = [Path(temporary) / name for name in ('one.ini', 'two.ini')]
            for path in paths: path.write_text('[Section]\nkey=value\n')
            panel = ConfigurationPanel(paths); self.addCleanup(panel.deleteLater)
            first = panel.editors[paths[0]]
            first.text.insertPlainText('# pending\n')
            panel.files.setCurrentIndex(1)
            panel.files.setCurrentIndex(0)
            self.assertIs(panel.stack.currentWidget(), first)
            self.assertTrue(first.is_modified)
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Cancel):
                self.assertFalse(panel.can_close())
            first.text.document().setModified(False)

    def test_rclone_contributes_settings_instead_of_navigation_page(self):
        from features.rclone.declaration import declare
        contributions = declare()
        self.assertEqual(contributions.pages, [])
        # Credential packages moved to Settings › Accounts & connections.
        from feature_registry.contributions import RemoteFolderSourceContribution
        self.assertEqual([entry.settings_id for entry in contributions.settings],
                         ['push_exclusions', 'software_downloads'])
        self.assertTrue(all(isinstance(entry, RemoteFolderSourceContribution)
                            for entry in contributions.remote_folder_sources))
        self.assertEqual(len(contributions.remote_folder_sources), 1)
        self.assertEqual(contributions.settings[0].scope, 'personal')

    def test_feature_guide_is_in_header_and_available_when_disabled(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            guide = root / 'test' / 'user_docs' / 'index.md'
            guide.parent.mkdir(parents=True); guide.write_text('# Test\n')
            state = self.state(); state.enabled = False
            with patch.object(registry, '_features_path', return_value=root), \
                    patch.object(registry, 'get_settings', return_value=[]):
                panel = FeatureSettingsPanel(state); self.addCleanup(panel.deleteLater)
                panel.resize(850, 600); panel.show(); self.app.processEvents()
                self.assertTrue(panel.guide_button.isEnabled())
                self.assertGreater(panel.guide_button.x(), panel.width() / 2)
                self.assertLess(panel.guide_button.y(), 60)
                with patch('desktop.settings.feature_settings.open_markdown') as opened:
                    panel.guide_button.click()
                opened.assert_called_once_with(guide, directory=guide.parent, parent=panel.window(), detached=True, allow_new_tabs=False)
                self.assertIn('Alt', panel.guide_button.toolTip())
                panel.close()

    def test_feature_guide_opens_owned_wiki_scope(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            guide = root / 'test/docs/user/user.md'
            guide.parent.mkdir(parents=True)
            guide.write_text('# Usage')
            with patch.object(registry, '_features_path', return_value=root), \
                    patch.object(registry, 'get_settings', return_value=[]):
                panel = FeatureSettingsPanel(self.state())
                self.addCleanup(panel.deleteLater)
                with patch('desktop.settings.feature_settings.open_markdown') as opened:
                    panel.guide_button.click()
                opened.assert_called_once_with(guide, directory=root / 'test/docs',
                                              parent=panel.window(), detached=True, allow_new_tabs=False)
                panel.close()

    def test_tabbed_settings_retain_custom_state_and_unsaved_ini_edits(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.ini'; path.write_text('[Test]\nkey=value\n')
            factory = Mock(side_effect=lambda parent: qt.QLineEdit('credential state', parent))
            tab = RegisteredContribution('test', 'Test', SettingsContribution(
                'Credential packages', 'credentials', factory, separate_tab=True, scope='personal'))
            ini = RegisteredContribution('test', 'Test', SettingsContribution(
                'INI', 'ini', lambda parent: qt.QLabel('Configuration', parent), config_files=(path,)))
            state = self.state()
            with patch.object(registry, 'get_settings', return_value=[tab, ini]) as entries:
                panel = FeatureSettingsPanel(state); self.addCleanup(panel.deleteLater)
                panel.show(); self.app.processEvents()
                self.assertEqual([panel.settings_tabs.tabText(i) for i in range(2)], ['Application Settings', 'Personal'])
                widget = panel.custom['credentials']
                self.assertFalse(widget.isVisible())
                editor = panel.config.editors[path]
                editor.text.insertPlainText('# unsaved\n')
                panel.settings_tabs.setCurrentIndex(1)
                widget.setText('retained')
                panel.refresh(state)
                self.assertIs(panel.sections.pages['personal'].direct, widget)
                self.assertTrue(widget.isVisible())
                self.assertFalse(panel.body.isVisible())
                state.enabled = False; entries.return_value = []
                panel.refresh(state)
                self.assertEqual(panel.settings_tabs.count(), 1)
                state.enabled = True; entries.return_value = [tab, ini]
                panel.refresh(state)
                self.assertIs(panel.custom['credentials'], widget)
                self.assertEqual(widget.text(), 'retained')
                self.assertTrue(editor.is_modified)
                factory.assert_called_once()
                with patch.object(editor, 'can_close', return_value=False):
                    self.assertFalse(panel.can_close())
                editor.text.document().setModified(False)
                panel.close()


    def test_ini_files_are_combined_once_per_scope_with_retained_buffers(self):
        with TemporaryDirectory() as temporary:
            paths = [Path(temporary) / name for name in ('app.ini', 'another.ini', 'personal.ini')]
            for path in paths:
                path.write_text('[Section]\nkey=value\n')
            contributions = [RegisteredContribution('test', 'Test', SettingsContribution(
                str(index), str(index), config_files=(path,), scope='personal' if index == 2 else 'application'))
                for index, path in enumerate(paths)]
            with patch.object(registry, 'get_settings', return_value=contributions):
                panel = FeatureSettingsPanel(self.state()); self.addCleanup(panel.deleteLater)
                self.assertEqual([panel.settings_tabs.tabText(i) for i in range(2)], ['Application Settings', 'Personal'])
                for scope in ('application', 'personal'):
                    inner = panel.sections.pages[scope].tabs
                    self.assertEqual(inner.count(), 1)
                    self.assertEqual(inner.tabText(0), 'INI files')
                app = panel.configs['application']
                self.assertEqual(app.files.count(), 2)
                editor = app.editors[paths[0]]
                editor.text.insertPlainText('# pending\n')
                panel.refresh(self.state())
                self.assertIs(app.editors[paths[0]], editor)
                self.assertTrue(editor.is_modified)
                editor.text.document().setModified(False)

    def test_settings_api_rejects_duplicate_identity(self):
        contribution = RegisteredContribution('test', 'Test', SettingsContribution('Custom', 'custom', lambda parent: None))
        with patch.object(registry, '_collect_contributions', return_value=[contribution, contribution]):
            with self.assertRaisesRegex(ValueError, 'Duplicate settings ID'):
                registry.get_settings()

    def test_config_addition_keeps_existing_dirty_editor(self):
        with TemporaryDirectory() as temporary:
            first, second = [Path(temporary) / name for name in ('one.ini', 'two.ini')]
            first.write_text('one'); second.write_text('two')
            panel = ConfigurationPanel([first]); self.addCleanup(panel.deleteLater)
            editor = panel.editors[first]
            editor.text.insertPlainText('pending')
            panel.add_paths([first, second])
            self.assertEqual(panel.files.count(), 2)
            self.assertIs(panel.editors[first], editor)
            self.assertTrue(editor.is_modified)
            editor.text.document().setModified(False)

    def test_feature_page_starts_with_its_switch_and_reports_missing_dependencies(self):
        state = self.state()
        state.enabled = False
        toggled = []
        with patch.object(registry, 'get_settings', return_value=[]), \
                patch.object(registry, 'get_feature_states', return_value=[state]), \
                patch.object(registry, 'feature_overrides', return_value={}):
            panel = FeatureSettingsPanel(state, toggle=lambda state, enabled: toggled.append(enabled))
            self.addCleanup(panel.deleteLater)
            self.assertEqual(panel.findChildren(qt.QCheckBox), [panel.enabled_choice])
            self.assertFalse(panel.enabled_choice.isChecked())
            self.assertIn('is off', panel.status.text())
            self.assertTrue(panel.enabled_reset.isHidden())
            self.assertTrue(panel.sub_features.isHidden(), 'this feature has no sub-features')
            panel.enabled_choice.setChecked(True)
            self.assertEqual(toggled, [True])
            state.available = False
            panel.refresh(state)
            self.assertIn('dependencies are unavailable', panel.status.text())

    def test_feature_page_lists_sub_features_with_one_switch_each(self):
        part = SimpleNamespace(name='test.part', label='Part', enabled=True, available=True, error='',
                               description='An optional part.', members=('test.part',))
        state = SimpleNamespace(**vars(self.state()), sub_features=(part,))
        toggled, overrides = [], {}
        with patch.object(registry, 'get_settings', return_value=[]), \
                patch.object(registry, 'get_feature_states', return_value=[state]), \
                patch.object(registry, 'feature_overrides', side_effect=lambda: dict(overrides)), \
                patch.object(registry, 'reset_feature_override') as reset:
            panel = FeatureSettingsPanel(state, toggle=lambda item, enabled: toggled.append((item.name, enabled)))
            self.addCleanup(panel.deleteLater)
            self.assertFalse(panel.sub_features.isHidden())
            self.assertEqual(panel.sub_features_heading.text(), 'Sub-features')
            row = panel.sub_feature_rows['test.part']
            self.assertTrue(row.choice.isChecked())
            self.assertTrue(row.choice.isEnabled())
            self.assertEqual(row.description.text(), 'An optional part.')
            self.assertTrue(row.reset.isHidden(), 'the default needs no reset')
            row.choice.setChecked(False)
            self.assertEqual(toggled, [('test.part', False)])
            part.enabled = False
            overrides['test.part'] = False
            panel.refresh(state)
            self.assertFalse(row.choice.isChecked())
            self.assertFalse(row.reset.isHidden(), 'a stored choice can go back to the default')
            row.reset.click()
            reset.assert_called_once_with('test.part')
            state.enabled = False
            panel.refresh(state)
            self.assertFalse(row.choice.isEnabled(), 'sub-features follow their feature')
            self.assertIn('Turn on Test', row.choice.toolTip())

    def test_empty_feature_settings_keep_heading_and_status_at_top(self):
        with patch.object(registry, 'get_settings', return_value=[]):
            panel = FeatureSettingsPanel(self.state()); self.addCleanup(panel.deleteLater)
            panel.resize(850, 800); panel.show(); self.app.processEvents()
            self.assertLess(panel.title.height(), 50)
            self.assertLess(panel.status.geometry().bottom(), 140)
            panel.close()

    def test_description_is_compact_and_configuration_editor_fills_page(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.ini'; path.write_text('[Test]\nkey=value\n')
            contribution = RegisteredContribution('test', 'Test', SettingsContribution(
                'Configuration', 'config', lambda parent: qt.QLabel('Edit configuration below.', parent),
                config_files=(path,)))
            with patch.object(registry, 'get_settings', return_value=[contribution]):
                panel = FeatureSettingsPanel(self.state()); self.addCleanup(panel.deleteLater)
                panel.resize(850, 800); panel.show(); self.app.processEvents()
                self.assertLess(panel.custom['config'].height(), 50)
                self.assertGreater(panel.config.height(), 500)
                self.assertTrue(panel.status.isHidden())
                panel.close()

    def test_custom_expanding_layout_fills_available_space(self):
        def factory(parent):
            widget = qt.QWidget(parent)
            layout = qt.QVBoxLayout(widget)
            layout.addWidget(qt.QListWidget())
            return widget
        contribution = RegisteredContribution('test', 'Test', SettingsContribution('Custom', 'custom', factory))
        with patch.object(registry, 'get_settings', return_value=[contribution]):
            panel = FeatureSettingsPanel(self.state()); self.addCleanup(panel.deleteLater)
            panel.resize(850, 800); panel.show(); self.app.processEvents()
            self.assertGreater(panel.custom['custom'].height(), 650)
            panel.close()

    def test_runtime_refresh_keeps_category_items_scroll_and_selection(self):
        states = [self.state() for _ in range(30)]
        for index, state in enumerate(states):
            state.name = f'test_{index}'
            state.label = f'Test {index:02}'
            state.description = 'A feature description.'
        with patch.object(registry, 'get_feature_states', return_value=states):
            page = SettingsPage(); self.addCleanup(page.deleteLater)
            page.resize(900, 400); page.show(); self.app.processEvents()
            page.sidebar.verticalScrollBar().setValue(page.sidebar.verticalScrollBar().maximum())
            position = page.sidebar.verticalScrollBar().value()
            selected = page.sidebar.currentItem()
            item = page._category_items['feature:test_29']
            states[-1].label = 'Updated title'
            page.refresh(); self.app.processEvents()
            self.assertIs(page.sidebar.currentItem(), selected)
            self.assertIs(page._category_items['feature:test_29'], item)
            self.assertEqual(page.sidebar.verticalScrollBar().value(), position)
            self.assertEqual(item.text(0), 'Updated title')
            self.assertEqual(item.toolTip(0), 'A feature description.')
            page.close()

    def test_disabled_features_stay_listed_unchecked_with_their_settings(self):
        state = self.state()
        with patch.object(registry, 'get_feature_states', return_value=[state]), \
                patch.object(registry, 'get_settings', return_value=[]):
            page = SettingsPage(); self.addCleanup(page.deleteLater)
            page.show_feature('test')
            retained = page.panels['feature:test']
            item = page._category_items['feature:test']
            self.assertEqual(item.checkState(0), qt.Qt.CheckState.Checked)
            state.enabled = False
            page.refresh()
            self.assertIs(page._category_items['feature:test'], item)
            self.assertEqual(item.checkState(0), qt.Qt.CheckState.Unchecked)
            self.assertIs(page.sidebar.currentItem(), item)
            self.assertIs(page.stack.currentWidget(), retained)

    def test_sidebar_checkbox_toggles_the_feature(self):
        state = self.state()
        with patch.object(registry, 'get_feature_states', return_value=[state]), \
                patch.object(registry, 'get_settings', return_value=[]), \
                patch.object(registry, 'set_feature_enabled') as toggle:
            page = SettingsPage(); self.addCleanup(page.deleteLater)
            page._category_items['feature:test'].setCheckState(0, qt.Qt.CheckState.Unchecked)
            toggle.assert_called_once_with('test', False)

    def test_removed_cloud_tab_stays_alive_until_discovery_stops(self):
        from threading import Event
        from desktop.settings.connections import ConnectionsPanel
        from features.rclone.desktop.page import credentials
        started, release, destroyed = Event(), Event(), Event()

        def discover(**kwargs):
            started.set()
            release.wait(5)
            return []

        with patch('desktop.settings.connections.available_sections',
                   return_value=(('cloud', 'Cloud credentials'),)) as available, \
                patch.object(credentials, 'get_logistics_remote_credentials_zip_lst', side_effect=discover):
            panel = ConnectionsPanel()
            self.addCleanup(release.set)
            cloud = panel.sections['cloud']
            cloud.destroyed.connect(lambda *_: destroyed.set())
            self.wait_until(started.is_set)
            available.return_value = ()
            panel.refresh()
            self.assertEqual(panel.tabs.count(), 0)
            self.assertFalse(panel.can_close())
            self.assertTrue(cloud.page.load_operation.cancelled.is_set())
            self.assertFalse(destroyed.is_set())
            release.set()
            self.wait_until(destroyed.is_set, drain_deferred=True)
            self.assertTrue(panel.can_close())

    def test_reenabled_cloud_tab_restarts_cancelled_discovery_once(self):
        from threading import Event
        from desktop.settings.connections import ConnectionsPanel
        from features.rclone.desktop.page import credentials
        started, release = Event(), Event()

        def discover(**kwargs):
            started.set()
            release.wait(5)
            return []

        cloud_only = (('cloud', 'Cloud credentials'),)
        with patch('desktop.settings.connections.available_sections', return_value=cloud_only) as available, \
                patch.object(credentials, 'get_logistics_remote_credentials_zip_lst', side_effect=discover) as scan:
            panel = ConnectionsPanel()
            self.addCleanup(release.set)
            cloud = panel.sections['cloud']
            self.wait_until(started.is_set)
            available.return_value = ()
            panel.refresh()
            available.return_value = cloud_only
            panel.refresh()
            self.assertIs(panel.sections['cloud'], cloud)
            self.assertEqual(scan.call_count, 1)
            release.set()
            self.wait_until(lambda: scan.call_count == 2 and not cloud.page.load_operation.busy)
            self.assertFalse(cloud.page.load_operation.cancelled.is_set())
            self.assertTrue(panel.can_close())

    def test_sidebar_groups_and_accounts_follow_features(self):
        rclone, notebooks = self.state(), self.state()
        rclone.name, rclone.label = 'rclone', 'rclone'
        notebooks.name, notebooks.label = 'notebooks', 'Notebooks'
        with patch.object(registry, 'get_feature_states', return_value=[rclone, notebooks]), \
                patch.object(registry, 'get_settings', return_value=[]):
            page = SettingsPage()
            headings = [page.sidebar.topLevelItem(i).data(0, qt.Qt.ItemDataRole.AccessibleTextRole)
                        for i in range(page.sidebar.topLevelItemCount())]
            self.assertEqual(headings, ['General', 'Features', None, None, None])
            rows = [page.sidebar.topLevelItem(i).text(0) for i in range(2, page.sidebar.topLevelItemCount())]
            self.assertEqual(rows, ['Connections', 'About', 'Reset'], 'Reset is last')
            self.assertEqual(page.sidebar.currentItem().data(0, qt.Qt.ItemDataRole.UserRole), 'commonutils')
            connections = page.show_category('accounts:remarkable')
            self.assertEqual(list(connections.sections), ['cloud', 'servers', 'remarkable'])
            self.assertEqual(connections.current_key(), 'remarkable')
            rclone.enabled = False
            page.refresh()
            connections.refresh()
            self.assertEqual(list(connections.sections), ['remarkable'])
            notebooks.enabled = False
            page.refresh()
            self.assertNotIn('connections', page._category_items)
