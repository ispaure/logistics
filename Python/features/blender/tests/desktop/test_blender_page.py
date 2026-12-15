"""Blender page discovery, worker lifecycle and saved-state inventory display."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
from threading import Event
from unittest.mock import patch
import unittest

from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.blender import register
from features.blender.presets.manager import BlenderManager
from features.blender.desktop.page import BlenderPage
from features.blender.installation.releases import load_releases


class BlenderPageTests(QtTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def setUp(self):
        self.temporary = self.temporary_directory()
        self.manager = BlenderManager(Path(self.temporary.name))
        from features.blender.addons.library import AddonLibrary
        library = patch('features.blender.desktop.page.AddonLibrary', side_effect=lambda manager: AddonLibrary(manager, provided_root=Path(self.temporary.name) / 'provided'))
        library.start(); self.addCleanup(library.stop)
        disabled = patch('features.blender.addons.bluehole.DEFAULT', {'enabled': False, 'branch': 'main'})
        disabled.start()
        self.addCleanup(disabled.stop)
        self.builds = load_releases(platform='windows-x64')
        self.patched = patch('features.blender.desktop.page.load_releases', return_value=self.builds)
        self.patched.start()
        self.addCleanup(self.patched.stop)

    def test_page_is_discoverable_and_never_downloads_on_creation(self):
        feature = register()
        self.assertEqual(feature.id, 'blender')
        self.assertEqual(feature.pages[0].navigation_icon, 'blender')
        with patch.object(self.manager, 'install') as install, \
                patch('features.blender.desktop.page.inspect_addons') as inspect, \
                patch('features.blender.addons.bluehole.update') as update:
            page = BlenderPage(manager=self.manager)
        install.assert_not_called()
        inspect.assert_not_called()
        update.assert_not_called()
        self.assertEqual(page.version.count(), len(self.builds))
        self.assertFalse(page.launch_button.isEnabled())
        self.assertFalse(self.manager.software.exists())

    def test_preset_selection_shows_installed_files_without_loading_addons(self):
        root = self.manager.create_preset(self.builds[0], 'Default')
        (root / 'scripts/addons/demo.py').write_text('bl_info={"name":"Demo","version":(1,0)}')
        with patch('features.blender.desktop.page.inspect_addons') as inspect:
            page = BlenderPage(manager=self.manager)
        inspect.assert_not_called()
        self.assertEqual(page.preset.currentText(), 'Default')
        self.assertEqual(page.table.item(0, 0).text(), 'Demo')
        self.assertEqual(page.table.item(0, 3).text(), 'Unknown')
        self.assertEqual(page.table.item(0, 4).text(), 'Preset')

    def test_console_option_saves_on_toggle_and_tracks_selected_preset(self):
        self.manager.create_preset(self.builds[0], 'Art')
        self.manager.create_preset(self.builds[0], 'Other')
        page = BlenderPage(manager=self.manager, settings_mode=True)
        self.assertFalse(page.console_window.isChecked())
        page.console_window.setChecked(True)
        self.assertTrue(self.manager.launch_settings(self.builds[0], 'Art')['console'])
        page.preset.setCurrentText('Other')
        self.assertFalse(page.console_window.isChecked())
        page.preset.setCurrentText('Art')
        self.assertTrue(page.console_window.isChecked())
        with patch.object(self.manager, 'save_launch_settings', side_effect=OSError('read only')):
            page.console_window.setChecked(False)
        self.assertTrue(page.console_window.isChecked())
        self.assertIn('Could not save launch option', page.status.text())

    def test_console_launch_uses_worker_even_without_selected_addons(self):
        self.manager.create_preset(self.builds[0], 'Art')
        self.manager.save_launch_settings(self.builds[0], 'Art', console=True)
        page = BlenderPage(manager=self.manager)
        with patch.object(self.manager, 'ready', return_value=True), patch.object(page, '_run') as run:
            page._launch()
        self.assertEqual(run.call_args.args[0], 'Launching Blender')

    def test_launch_cards_manage_and_library_are_separate(self):
        self.manager.create_preset(self.builds[0], 'Animation')
        self.manager.create_preset(self.builds[0], 'Modeling')
        page = BlenderPage(manager=self.manager)
        self.assertEqual(len(page.launch_cards), 2)
        self.assertEqual(page.stack.currentWidget(), page.home)
        requested = []
        page.feature_settings_requested.connect(requested.append)
        page._manage_configuration(self.builds[0], 'Modeling')
        self.assertEqual(requested, ['blender'])
        self.assertEqual(page.stack.currentWidget(), page.home)
        self.assertEqual(self.manager.settings_selection, (self.builds[0].version, 'Modeling'))

    def test_settings_refresh_does_not_construct_hidden_launch_cards(self):
        self.manager.create_preset(self.builds[0], 'Art')
        self.manager.create_preset(self.builds[1], 'Other')
        with patch('features.blender.desktop.page.LaunchCard') as card:
            page = BlenderPage(manager=self.manager, settings_mode=True)
            page.refresh()
        card.assert_not_called()
        self.assertEqual(page.launch_cards, [])
        self.assertEqual(page.preset_list.count(), 2)
        self.assertEqual(page.stack.currentWidget(), page.preset_splitter)

    def test_launch_cards_check_readiness_once_per_populated_version(self):
        for name in ('Art', 'Other', 'Third'):
            self.manager.create_preset(self.builds[0], name)
        page = BlenderPage(manager=self.manager)
        with patch.object(self.manager, 'ready', wraps=self.manager.ready) as ready:
            page._rebuild_cards()
        ready.assert_called_once_with(self.builds[0])
        self.assertEqual(len(page.launch_cards), 3)

    def test_settings_contains_versions_and_presets_with_default_optional_bluehole(self):
        from features.blender.desktop.settings_page import BlenderSettings
        self.manager.create_preset(self.builds[0], 'Art')
        with patch('features.blender.addons.bluehole.DEFAULT', {'enabled': True, 'branch': 'main'}):
            panel = BlenderSettings(manager=self.manager)
        self.assertEqual([panel.tabs.tabText(i) for i in range(panel.tabs.count())], ['Presets', 'Versions Definitions', 'Addon Library'])
        self.assertEqual(panel.presets.stack.currentWidget(), panel.presets.preset_splitter)
        self.assertTrue(panel.presets.bluehole_enabled.isChecked())
        self.assertTrue(panel.presets.bluehole_auto_update.isChecked())
        self.assertTrue(panel.presets.bluehole_form.isRowVisible(panel.presets.bluehole_auto_update))
        self.assertEqual([panel.presets.bluehole_branch.itemText(i) for i in range(3)], ['main', 'beta', 'alpha'])
        panel.presets.bluehole_enabled.setChecked(False)
        panel.presets.bluehole_branch.setCurrentText('beta')
        panel.presets._save_addon_selection()
        state = panel.presets.library.selection(self.manager.preset(self.builds[0], 'Art'))
        self.assertEqual(state['bluehole'], {'enabled': False, 'branch': 'beta', 'auto_update': True})
        self.assertFalse(panel.presets.bluehole_form.isRowVisible(panel.presets.bluehole_deluxe))
        self.assertIn('Keymaps & Pie Menus', panel.presets.bluehole_deluxe_note.text())
        with patch.object(BlenderPage, 'release', self.builds[-1]):
            panel.presets._project_bluehole_choice({'installed': {}}, {})
        self.assertTrue(panel.presets.bluehole_form.isRowVisible(panel.presets.bluehole_deluxe))
        self.assertFalse(self.manager.software.exists())

    def test_local_bluehole_source_picker_saves_for_this_preset(self):
        import subprocess

        root = self.manager.create_preset(self.builds[0], 'Art')
        checkout = Path(self.temporary.name) / 'checkout'
        checkout.mkdir()
        subprocess.run(['git', 'init', '-q', str(checkout)], check=True)
        (checkout / '__init__.py').write_text('bl_info={"name":"Blue Hole","version":(1,0,0),"blender":(5,2,2)}')
        (checkout / 'keymaps').mkdir()
        (checkout / 'keymaps/deluxe-defaults.json').write_text('{}')
        page = BlenderPage(manager=self.manager, settings_mode=True)
        self.assertEqual(page.bluehole_source.currentText(), 'GitHub')
        self.assertFalse(page.bluehole_form.isRowVisible(page.bluehole_checkout_row))
        page.bluehole_auto_update.setChecked(False)
        page.bluehole_source.setCurrentText('Local')
        self.assertFalse(page.bluehole_form.isRowVisible(page.bluehole_branch))
        self.assertFalse(page.bluehole_form.isRowVisible(page.bluehole_auto_update))
        self.assertTrue(page.bluehole_form.isRowVisible(page.bluehole_checkout_row))
        with patch('features.blender.desktop.page.qt.QFileDialog.getExistingDirectory', return_value=str(checkout)):
            page._browse_bluehole_checkout()
        self.manager.create_preset(self.builds[0], 'Other')
        page.refresh()
        page.preset.setCurrentText('Other')
        self.assertEqual(page.bluehole_source.currentText(), 'GitHub')
        self.assertTrue(page.bluehole_auto_update.isChecked())
        self.assertEqual(page.bluehole_checkout.text(), '')
        page.preset.setCurrentText('Art')
        page = BlenderPage(manager=self.manager, settings_mode=True)
        self.assertEqual(page.bluehole_source.currentText(), 'Local')
        self.assertFalse(page.bluehole_auto_update.isChecked())
        self.assertFalse(page.bluehole_form.isRowVisible(page.bluehole_auto_update))
        self.assertEqual(page.bluehole_checkout.text(), str(checkout))
        page.bluehole_checkout.setText(str(checkout / 'typed'))
        page.bluehole_checkout.editingFinished.emit()
        page.refresh()
        self.assertEqual(page.bluehole_checkout.text(), str(checkout / 'typed'))
        page.bluehole_checkout.setText(str(checkout))
        page.bluehole_enabled.setChecked(True)
        page._save_addon_selection()
        self.assertEqual(page.library.selection(root)['bluehole'],
                         {'enabled': True, 'branch': 'main', 'source': 'local', 'path': str(checkout.resolve()), 'auto_update': False})
        self.assertEqual(page.bluehole_source.currentText(), 'Local')
        self.assertEqual(page.bluehole_checkout.text(), str(checkout.resolve()))
        page.bluehole_source.setCurrentText('GitHub')
        self.assertTrue(page.bluehole_form.isRowVisible(page.bluehole_auto_update))
        self.assertFalse(page.bluehole_auto_update.isChecked())
        page._save_addon_selection()
        self.assertEqual(page.library.selection(root)['bluehole'],
                         {'enabled': True, 'branch': 'main', 'path': str(checkout.resolve()), 'auto_update': False})
        page.refresh()
        page.bluehole_source.setCurrentText('Local')
        self.assertEqual(page.bluehole_checkout.text(), str(checkout.resolve()))

    def test_bluehole_auto_update_saves_immediately_and_survives_reopening(self):
        root = self.manager.create_preset(self.builds[0], 'Art')
        page = BlenderPage(manager=self.manager, settings_mode=True)
        page.bluehole_auto_update.setChecked(False)
        self.assertFalse(page.library.selection(root)['bluehole']['auto_update'])
        page = BlenderPage(manager=self.manager, settings_mode=True)
        self.assertFalse(page.bluehole_auto_update.isChecked())
        page._save_addon_selection()
        self.assertFalse(page.library.selection(root)['bluehole']['auto_update'])
        page.bluehole_auto_update.setChecked(True)
        page.refresh()
        self.assertTrue(page.bluehole_auto_update.isChecked())
        self.assertTrue(page.library.selection(root)['bluehole']['auto_update'])

    def test_shared_library_groups_versions_and_preset_import_is_private(self):
        import zipfile
        from features.blender.desktop.settings_page import BlenderSettings
        self.manager.create_preset(self.builds[0], 'Art')
        self.manager.create_preset(self.builds[0], 'Other')
        panel = BlenderSettings(manager=self.manager)
        page, catalog = panel.presets, panel.library
        root = catalog.library.provided_root / 'Tool'
        root.mkdir(parents=True)
        with zipfile.ZipFile(root / 'tool-1.zip', 'w') as archive:
            archive.writestr('tool/__init__.py', 'bl_info={"name":"Tool","version":(1,0,0),"blender":(4,2,0)}')
        with zipfile.ZipFile(root / 'tool-2.zip', 'w') as archive:
            archive.writestr('blender_manifest.toml', 'id="tool"\nname="Tool"\nversion="2.0.0"\n'
                             'type="add-on"\nblender_version_min="5.3.0"\n')
            archive.writestr('__init__.py', '# extension')
        personal = Path(self.temporary.name) / 'personal.zip'
        with zipfile.ZipFile(personal, 'w') as archive:
            archive.writestr('tool/__init__.py', 'bl_info={"name":"Tool","version":(3,0,0),"blender":(4,2,0)}')
        catalog.refresh()
        self.assertEqual(catalog.tree.topLevelItemCount(), 1)
        group = catalog.tree.topLevelItem(0)
        self.assertFalse(group.isExpanded())
        self.assertEqual([group.child(i).text(0) for i in range(group.childCount())], ['2.0.0', '1.0.0'])
        self.assertEqual(group.child(0).text(5), 'Shared')
        self.assertEqual([group.child(i).text(4) for i in range(2)], ['Extension', 'Legacy addon'])
        group.setExpanded(True)
        with patch('features.blender.desktop.page.qt.QFileDialog.getOpenFileName', return_value=(str(personal), '')):
            page.add_addon.click()
        self._wait_for_operation(page)
        self.assertEqual(page.choices.item(0, 3).text(), '3.0.0')
        self.assertEqual(page.choices.item(0, 5).text(), 'Preset provided')
        self.assertEqual(page.choices.item(0, 6).text(), 'Legacy addon')
        page.preset_list.setCurrentRow(1)
        self.assertEqual(page.choices.item(0, 3).text(), '2.0.0')
        self.assertEqual(page.choices.item(0, 5).text(), 'Shared')
        self.assertEqual(page.choices.item(0, 6).text(), 'Extension')
        self.assertEqual(page.choices.rowCount(), 1)
        catalog.refresh()
        group = catalog.tree.topLevelItem(0)
        self.assertTrue(group.isExpanded())
        self.assertEqual(group.childCount(), 2)
        self.assertTrue((root / 'tool-1.zip').exists())

    def test_preset_list_selects_same_names_in_different_versions_and_adds_to_empty_version(self):
        self.manager.create_preset(self.builds[0], 'Art')
        self.manager.create_preset(self.builds[1], 'Art')
        page = BlenderPage(manager=self.manager, settings_mode=True)
        self.assertEqual(page.preset_list.count(), 2)
        page.preset_list.setCurrentRow(1)
        self.assertEqual(page.release, self.builds[1])
        self.assertEqual(page.preset.currentText(), 'Art')
        self.assertEqual(page.preset_version_label.text(), self.builds[1].version)
        self.manager.remove_preset(self.builds[1], 'Art')
        page.refresh()
        with patch.object(page, '_preset_details', return_value=(self.builds[1].version, 'New Art')):
            page.add_preset_button.click()
        self.assertEqual(self.manager.presets(self.builds[1]), ['New Art'])
        self.assertEqual(page.preset.currentText(), 'New Art')
        self.assertEqual(page.preset_list.currentItem().data(qt.Qt.ItemDataRole.UserRole), (self.builds[1].version, 'New Art'))

    def test_addon_rows_compare_installed_and_latest_and_keep_missing_selections(self):
        import json
        import zipfile
        from features.blender.addons.library import AddonLibrary
        root = self.manager.create_preset(self.builds[0], 'Art')
        library = AddonLibrary(self.manager, provided_root=Path(self.temporary.name) / 'provided').for_preset(root)
        addons = []
        for version in (1, 2):
            package = Path(self.temporary.name) / f'tool-{version}.zip'
            with zipfile.ZipFile(package, 'w') as archive:
                archive.writestr('tool/__init__.py', f'bl_info={{"name":"Tool","version":({version},0,0),"blender":(4,2,0)}}')
            addons.append(library.add(package))
        folder = root / 'scripts/addons/tool'; folder.mkdir()
        (folder / '__init__.py').write_text('bl_info={"name":"Tool","version":(1,0,0),"blender":(4,2,0)}')
        state = {'selected': ['legacy:tool', 'legacy:missing'], 'installed': {'legacy:tool': {
            'module': 'tool', 'path': 'scripts/addons/tool', 'digest': addons[0].digest, 'version': '1.0.0'}}}
        (root / '.logistics-addons.json').write_text(json.dumps(state))
        page = BlenderPage(manager=self.manager, settings_mode=True)
        rows = {page.choices.item(i, 0).data(qt.Qt.ItemDataRole.UserRole): i for i in range(page.choices.rowCount())}
        row = rows['legacy:tool']
        self.assertEqual(page.choices.item(row, 2).text(), '1.0.0')
        self.assertEqual(page.choices.item(row, 3).text(), '2.0.0')
        self.assertEqual(page.choices.item(row, 4).text(), 'Update available')
        self.assertEqual(page.choices.item(row, 5).text(), 'Preset provided')
        self.assertEqual(page.choices.item(rows['legacy:missing'], 4).text(), 'No compatible version')
        page.choices.item(row, 0).setCheckState(qt.Qt.CheckState.Unchecked)
        page._save_addon_selection()
        self.assertEqual(page.choices.item(row, 4).text(), 'Removal pending')

    def test_catalog_failure_clears_choices_and_blocks_cross_preset_save_until_refresh(self):
        import json
        import zipfile
        art = self.manager.create_preset(self.builds[0], 'Art')
        other = self.manager.create_preset(self.builds[0], 'Other')
        package = Path(self.temporary.name) / 'tool.zip'
        with zipfile.ZipFile(package, 'w') as archive:
            archive.writestr('tool/__init__.py', 'bl_info={"name":"Tool","version":(1,0,0),"blender":(3,0,0)}')
        page = BlenderPage(manager=self.manager, settings_mode=True)
        page.library.for_preset(art).add(package)
        (art / '.logistics-addons.json').write_text(json.dumps({'selected': ['legacy:tool'], 'installed': {}}))
        page.refresh()
        with patch('features.blender.addons.library.AddonLibrary.entries', side_effect=OSError('unavailable')):
            page.preset_list.setCurrentRow(1)
            self.assertEqual(page.choices.rowCount(), 0)
            self.assertFalse(bool(page._choices_context))
            page._save_addon_selection()
        self.assertFalse((other / '.logistics-addons.json').exists())
        page.refresh()
        self.assertTrue(bool(page._choices_context))
        self.assertTrue(page.controls.isEnabled())
        self.assertEqual(page.choices.rowCount(), 0)
        provided = page.library.provided_root; provided.mkdir()
        (provided / 'broken.zip').write_bytes(b'broken')
        page.preset_list.setCurrentRow(0)
        self.assertEqual(page.choices.rowCount(), 1)
        self.assertTrue(bool(page._choices_context))
        self.assertIn('broken.zip', page.catalog_warning.text())
        page._save_addon_selection()
        self.assertEqual(page.library.selection(art)['selected'], ['legacy:tool'])

    def test_changing_bluehole_branch_preserves_installed_branch_and_commit(self):
        import json
        root = self.manager.create_preset(self.builds[0], 'Art')
        folder = root / 'scripts/addons/BlueHole'; folder.mkdir()
        (folder / '__init__.py').write_text('bl_info={"version":(1,0,0)}')
        (root / '.logistics-addons.json').write_text(json.dumps({'selected': [], 'installed': {
            'legacy:BlueHole': {'module': 'BlueHole', 'path': 'scripts/addons/BlueHole', 'digest': 'fixture'}},
            'bluehole': {'enabled': True, 'branch': 'main', 'deluxe': False, 'commit': 'a' * 40}}))
        page = BlenderPage(manager=self.manager, settings_mode=True)
        self.assertIn('main · ' + 'a' * 12, page.bluehole_installed.text())
        page.bluehole_branch.setCurrentText('beta')
        page._save_addon_selection()
        state = page.library.selection(root)
        self.assertEqual(state['bluehole']['branch'], 'beta')
        self.assertEqual(state['installed_bluehole']['branch'], 'main')
        self.assertEqual(state['installed_bluehole']['commit'], 'a' * 40)
        self.assertIn('main · ' + 'a' * 12, page.bluehole_installed.text())

    def test_new_preset_dialog_collects_version_and_name_together(self):
        page = BlenderPage(manager=self.manager, settings_mode=True)
        labels = []
        def fill_dialog():
            dialog = self.app.activeModalWidget()
            form = dialog.layout()
            labels.extend(form.itemAt(row, qt.QFormLayout.ItemRole.LabelRole).widget().text() for row in range(2))
            dialog.findChild(qt.QComboBox).setCurrentText(self.builds[1].version)
            dialog.findChild(qt.QLineEdit).setText('Artist')
            dialog.accept()
        qt.QTimer.singleShot(0, fill_dialog)
        self.assertEqual(page._preset_details(), (self.builds[1].version, 'Artist'))
        self.assertEqual(labels, ['Blender version', 'Preset name'])

    def test_preset_context_menu_deletes_selected_preset_and_refreshes_list(self):
        self.manager.create_preset(self.builds[0], 'Art')
        self.manager.create_preset(self.builds[0], 'Keep')
        page = BlenderPage(manager=self.manager, settings_mode=True)
        page.resize(1000, 700)
        page.show()
        self.app.processEvents()
        item = page.preset_list.item(0)
        menu = qt.QMenu(page)
        with patch('features.blender.desktop.page.qt.QMenu', return_value=menu), patch.object(menu, 'exec'):
            page._preset_context_menu(page.preset_list.visualItemRect(item).center())
        self.assertEqual([a.text() for a in menu.actions()], ['Rename…', 'Duplicate…', 'Copy to Another Version…', 'Delete…'])
        with patch.object(page, '_confirm', return_value=True):
            menu.actions()[-1].trigger()
            self._wait_for_operation(page)
        self.assertEqual(self.manager.presets(self.builds[0]), ['Keep'])
        self.assertEqual(page.preset_list.count(), 1)
        self.assertEqual(page.preset.currentText(), 'Keep')

    def _wait_for_operation(self, page):
        self.wait_until(lambda: not page.task.busy, timeout=3,
                        message='Blender page operation did not retire')

    def test_first_launch_prompts_installs_and_launches_configuration(self):
        self.manager.create_preset(self.builds[0], 'Art')
        page = BlenderPage(manager=self.manager)
        self.assertTrue(page.launch_button.isEnabled())
        self.assertTrue(page.launch_cards[0].isEnabled())
        calls = []
        with patch.object(page, '_confirm', return_value=True) as confirm, \
                patch.object(self.manager, 'install', side_effect=lambda *args, **kwargs: calls.append('install')), \
                patch.object(self.manager, 'launch', side_effect=lambda *args: calls.append('launch')):
            page.launch_cards[0].click()
            self._wait_for_operation(page)
        self.assertEqual(calls, ['install', 'launch'])
        self.assertEqual(confirm.call_args.args[0],
                         f'Download and install Blender {self.builds[0].version}?\n\n'
                         f'Destination: {self.manager.installation(self.builds[0])}')

    def test_declining_first_launch_does_not_install_or_launch(self):
        self.manager.create_preset(self.builds[0], 'Art')
        page = BlenderPage(manager=self.manager)
        with patch.object(page, '_confirm', return_value=False), patch.object(self.manager, 'install') as install, patch.object(self.manager, 'launch') as launch:
            page._launch()
        install.assert_not_called()
        launch.assert_not_called()

    def test_failed_or_cancelled_install_does_not_launch(self):
        self.manager.create_preset(self.builds[0], 'Art')
        for cancel in (False, True):
            page = BlenderPage(manager=self.manager)
            def install(*args, **kwargs):
                if cancel:
                    page.task.cancelled.set()
                else:
                    raise ValueError('download failed')
            with patch.object(page, '_confirm', return_value=True), patch.object(self.manager, 'install', side_effect=install), patch.object(self.manager, 'launch') as launch:
                page._launch()
                self._wait_for_operation(page)
            launch.assert_not_called()
            self.assertIn('Cancelled' if cancel else 'download failed', page.status.text())

    def test_installed_version_launches_without_download_prompt(self):
        self.manager.create_preset(self.builds[0], 'Art')
        page = BlenderPage(manager=self.manager)
        with patch.object(self.manager, 'ready', return_value=True), patch.object(page, '_confirm') as confirm, patch.object(self.manager, 'install') as install, patch.object(self.manager, 'launch', return_value=42) as launch:
            page._launch()
            self._wait_for_operation(page)
        confirm.assert_not_called()
        install.assert_not_called()
        launch.assert_called_once_with(self.builds[0], 'Art')

    def test_launch_card_names_each_payload_and_keeps_the_worker_cancellable(self):
        import zipfile

        release = self.builds[0]
        self.manager.create_preset(release, 'Art')
        preset = self.manager.create_preset(release, 'Other')
        page = BlenderPage(manager=self.manager)
        page.library.provided_root.mkdir()
        for module, name in [('mesh', 'Mesh Tools'), ('paint', 'Paint Tools')]:
            with zipfile.ZipFile(page.library.provided_root / f'{module}.zip', 'w') as archive:
                archive.writestr(f'{module}.py', f'bl_info={{"name": "{name}", "version": (1, 0), "blender": (3, 0)}}')
        page.library.save_pending_selection(release, 'Other', ['legacy:mesh', 'legacy:paint'],
                                            bluehole={'enabled': False, 'branch': 'main'})
        steps = []
        page.task.progress_changed.connect(lambda done, total, message: steps.append((total, message)))
        from features.blender.addons import library
        original_copy = library.copy_stream

        def slow_copy(source, output, *, cancelled):
            if Path(output.name) == preset / 'scripts/addons/paint.py':
                while not cancelled():
                    Event().wait(.005)
            return original_copy(source, output, cancelled=cancelled)

        with patch.object(self.manager, 'ready', return_value=True), \
                patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch.object(library, 'copy_stream', side_effect=slow_copy), \
                patch.object(self.manager, 'launch') as launch:
            page.launch_cards[1].click()
            try:
                self.wait_until(lambda: page.task.message.text() == 'Syncing Paint Tools files to the preset…',
                                timeout=2, message='The active add-on did not reach the progress footer')
                self.assertEqual(page.task.bar.maximum(), 0)
                self.assertTrue((preset / 'scripts/addons/mesh.py').exists())
            finally:
                page.task.request_cancel()
                self._wait_for_operation(page)
        self.assertEqual([message for total, message in steps if 'Syncing' in message],
                         ['Syncing Mesh Tools files to the preset…', 'Syncing Paint Tools files to the preset…'])
        self.assertEqual(page.status.text(), 'Cancelled during: Syncing Paint Tools files to the preset')
        self.assertFalse((preset / 'scripts/addons/mesh.py').exists())
        self.assertFalse((preset / 'scripts/addons/paint.py').exists())
        launch.assert_not_called()

    def test_bluehole_launch_quietly_keeps_offline_channel_pending_and_retries(self):
        from dataclasses import replace
        import errno
        from urllib.error import HTTPError, URLError
        import zipfile

        from features.blender.addons import bluehole
        from features.blender.addons.packages import inspect_package

        release = self.builds[0]
        preset = self.manager.create_preset(release, 'Art')
        page = BlenderPage(manager=self.manager)
        package = Path(self.temporary.name) / 'bluehole.zip'
        with zipfile.ZipFile(package, 'w') as archive:
            archive.writestr('BlueHole/__init__.py', 'bl_info={"name":"Blue Hole","version":(1,0,0),"blender":(3,0,0)}')
        addon = inspect_package(package)
        choice = {'enabled': True, 'branch': 'main', 'auto_update': False}
        commits = {'main': 'a' * 40, 'beta': 'b' * 40, 'alpha': 'c' * 40}
        def online(channel, _version):
            return channel

        with patch.object(self.manager, 'ready', return_value=True), \
                patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'), \
                patch.object(bluehole, 'update', return_value=(replace(addon, branch='main'), commits['main'])):
            page.library.apply(release, 'Art', [], bluehole=choice)

        def assert_installed(selected, installed):
            state = page.library.selection(preset)
            self.assertEqual(state['bluehole']['branch'], selected)
            self.assertFalse(state['bluehole']['auto_update'])
            self.assertEqual(state['installed_bluehole']['branch'], installed)
            self.assertEqual(state['installed_bluehole']['commit'], commits[installed])

        with patch.object(self.manager, 'ready', return_value=True), \
                patch.object(self.manager, 'executable', return_value=Path('/fixture/blender')), \
                patch('features.blender.addons.scanning.run_blender_script'), \
                patch.object(bluehole, 'resolve_branch', side_effect=online) as resolve, \
                patch.object(bluehole, 'branch_commit', side_effect=commits.__getitem__), \
                patch.object(self.manager, 'launch', return_value=42) as launch:
            for channel, commit in commits.items():
                cache = self.manager.root / 'addons/bluehole' / channel / commit / 'addon.zip'
                cache.parent.mkdir(parents=True)
                cache.write_bytes(package.read_bytes())
            choice['branch'] = 'beta'
            page.library.save_pending_selection(release, 'Art', [], bluehole=choice)
            page._launch()
            self._wait_for_operation(page)
            assert_installed('beta', 'beta')
            resolve.assert_called_once_with('beta', release.version)

            choice['branch'] = 'alpha'
            page.library.save_pending_selection(release, 'Art', [], bluehole=choice)
            resolve.side_effect = URLError(OSError(errno.ENETUNREACH, 'network unreachable'))
            page._launch()
            self._wait_for_operation(page)
            assert_installed('alpha', 'beta')
            self.assertEqual(page.status.text(), 'Launching Blender finished.')

            resolve.side_effect = online
            page._launch()
            self._wait_for_operation(page)
            assert_installed('alpha', 'alpha')

            resolve.reset_mock()
            page._launch()
            self._wait_for_operation(page)
            resolve.assert_not_called()
            self.assertEqual(launch.call_count, 4)

            choice['branch'] = 'main'
            page.library.save_pending_selection(release, 'Art', [], bluehole=choice)
            resolve.side_effect = HTTPError('https://api.github.com/', 503, 'unavailable', {}, None)
            page._launch()
            self._wait_for_operation(page)
            assert_installed('main', 'alpha')
            self.assertIn('HTTP Error 503', page.status.text())
            self.assertEqual(launch.call_count, 4)

    def test_close_cancels_worker_and_emits_idle_after_retirement(self):
        page = BlenderPage(manager=self.manager)
        started = Event()
        idle = []
        page.idle.connect(lambda: idle.append(True))
        def work(report, cancelled):
            started.set()
            while not cancelled():
                Event().wait(.005)
        page._run('Test operation', work)
        self.wait_until(started.is_set, timeout=2,
                        message='Blender close-test worker did not start')
        self.assertFalse(page.prepare_close())
        self._wait_for_operation(page)
        self.assertTrue(page.prepare_close())
        self.assertEqual(idle, [True])
        self.assertTrue(page.controls.isEnabled())
        self.assertEqual(page.status.text(), 'Cancelled.')

    def test_inventory_refresh_displays_enabled_state(self):
        root = self.manager.create_preset(self.builds[0], 'Default')
        page = BlenderPage(manager=self.manager)
        rows = [{'name': 'Tool', 'module': 'tool', 'version': '1.0', 'kind': 'Legacy addon',
                 'enabled': True, 'path': str(root / 'scripts/addons/tool.py')}]
        with patch('features.blender.desktop.page.inspect_addons', return_value=(rows, 'Saved state')):
            page._inspect()
            self._wait_for_operation(page)
        self.assertEqual(page.table.item(0, 3).text(), 'Yes')
        self.assertEqual(page.status.text(), 'Saved state')

    def test_bluehole_selection_fields_save_without_an_apply_button(self):
        root = self.manager.create_preset(self.builds[0], 'Art')
        page = BlenderPage(manager=self.manager, settings_mode=True)
        self.assertFalse(hasattr(page, 'apply_button'))
        page.bluehole_enabled.setChecked(True)
        page.bluehole_branch.setCurrentText('alpha')
        state = page.library.selection(root)
        self.assertTrue(state['bluehole']['enabled'])
        self.assertEqual(state['bluehole']['branch'], 'alpha')
        page.bluehole_enabled.setChecked(False)
        self.assertFalse(page.library.selection(root)['bluehole']['enabled'])

    def test_addon_checkbox_saves_and_failed_save_restores_display(self):
        import zipfile
        root = self.manager.create_preset(self.builds[0], 'Art')
        package = Path(self.temporary.name) / 'autosave.zip'
        with zipfile.ZipFile(package, 'w') as archive:
            archive.writestr('autosave/__init__.py', 'bl_info={"name":"Autosave","version":(1,0,0),"blender":(3,0,0)}')
        page = BlenderPage(manager=self.manager, settings_mode=True)
        page.library.for_preset(root).add(package)
        page._show_choices()
        page.choices.item(0, 0).setCheckState(qt.Qt.CheckState.Checked)
        self.assertEqual(page.library.selection(root)['selected'], ['legacy:autosave'])
        with patch.object(page.library, 'save_pending_selection', side_effect=OSError('read only')):
            page.choices.item(0, 0).setCheckState(qt.Qt.CheckState.Unchecked)
        self.assertEqual(page.choices.item(0, 0).checkState(), qt.Qt.CheckState.Checked)
        self.assertIn('Could not save addon selection', page.status.text())


if __name__ == '__main__':
    unittest.main()
