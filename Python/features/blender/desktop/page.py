"""Feature-owned Blender manager page; all lengthy work uses shared workers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from configparser import Error as ConfigError

from commonUtils.ui import pyside as qt
from commonUtils.ui.settings.forms import settings_form
from commonUtils.runtime.operations import check_cancelled
from commonUtils.ui.tasks.operation_progress import OperationProgress
from features.blender.addons.scanning import inspect_addons, scan_preset
from features.blender.addons.library import AddonLibrary
from features.blender.addons.packages import addon_replacements, package_identity
from desktop.shell.landing import LaunchCard
from .addon_panels import PresetAddonPresentation
from .layout import build_layout
from features.blender.presets.manager import get_manager
from features.blender.addons import bluehole
from features.blender.installation.releases import load_releases, platform_key


class BlenderPage(qt.QWidget, PresetAddonPresentation):
    idle = qt.Signal()
    feature_settings_requested = qt.Signal(str)

    def __init__(self, parent=None, *, manager=None, settings_mode=False):
        super().__init__(parent)
        self.manager = manager or get_manager()
        self.settings_mode = settings_mode
        self.library = AddonLibrary(self.manager)
        self.releases = []
        self._operation = ''
        self._launch_step = ''
        self._select_preset = None
        self._choices_context = None
        self.task = OperationProgress(self)
        self.task.message.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.task.completed.connect(self._finished)
        self.task.completed.connect(lambda *args: self.idle.emit())
        build_layout(self)
        self.version.currentIndexChanged.connect(self._version_changed)
        self.preset.currentIndexChanged.connect(self._preset_changed)
        self.remove_button.clicked.connect(self._remove)
        self.launch_button.clicked.connect(self._launch)
        self.console_window.toggled.connect(self._save_console_option)
        self.create_button.clicked.connect(self._create)
        self.duplicate_button.clicked.connect(self._duplicate)
        self.copy_button.clicked.connect(self._copy)
        self.rename_button.clicked.connect(self._rename)
        self.delete_button.clicked.connect(self._delete)
        self.install_folder.clicked.connect(lambda: self._open(self.manager.installation(self.release)))
        self.preset_folder.clicked.connect(lambda: self._open(self.manager.preset(self.release, self.preset.currentText())))
        self.refresh_button.clicked.connect(self._inspect)
        self.addon_folder.clicked.connect(self._open_addon)
        if not settings_mode:
            self.add_configuration.setText('Configure Blender')
        self.refresh()
        if settings_mode:
            self.stack.setCurrentWidget(self.preset_splitter if self.settings_mode else self.manage)

    @property
    def release(self):
        index = self.version.currentIndex()
        return self.releases[index] if 0 <= index < len(self.releases) else None

    def refresh(self):
        if self.task.busy:
            return
        previous = self.version.currentText()
        self.version.blockSignals(True)
        self.version.clear()
        try:
            self.releases = load_releases()
            self.version.addItems([release.version for release in self.releases])
            if previous in [release.version for release in self.releases]:
                self.version.setCurrentText(previous)
            if not self.releases:
                self.status.setText(f'No official package is configured for {platform_key()}. '
                                    'Available platforms are listed in Settings → Blender → Release downloads.')
        except (OSError, ValueError, KeyError, ConfigError) as error:
            self.releases = []
            self.status.setText(f'Cannot read release configuration: {error}')
        finally:
            self.version.blockSignals(False)
        self.controls.setEnabled(True)
        self._version_changed()

    def _version_changed(self, *_args):
        previous = self._select_preset or self.preset.currentText()
        self._select_preset = None
        self.preset.blockSignals(True)
        self.preset.clear()
        try:
            if self.release:
                self.preset.addItems(self.manager.presets(self.release))
                if previous:
                    self.preset.setCurrentText(previous)
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
        finally:
            self.preset.blockSignals(False)
        self._preset_changed()
        self._rebuild_cards()
        self._rebuild_preset_list()

    def _update_controls(self):
        release = self.release
        ready = bool(release and self.manager.ready(release))
        has_preset = bool(release and self.preset.currentText())
        self.remove_button.setEnabled(ready)
        self.launch_button.setEnabled(has_preset)
        self.console_window.setEnabled(has_preset)
        self.install_folder.setEnabled(ready)
        self.create_button.setEnabled(bool(release))
        for button in (self.duplicate_button, self.rename_button, self.delete_button,
                       self.preset_folder, self.refresh_button):
            button.setEnabled(has_preset)
        self.copy_button.setEnabled(has_preset and len(self.releases) > 1)
        self.addon_folder.setEnabled(self.table.rowCount() > 0)
        self.add_addon.setEnabled(has_preset)
        self.bluehole_group.setEnabled(has_preset)
        self.tabs.setEnabled(has_preset)
        self.bluehole_enabled.setEnabled(has_preset)
        self.bluehole_branch.setEnabled(has_preset)
        for button in (self.duplicate_button, self.copy_button, self.rename_button, self.delete_button,
                       self.preset_folder, self.refresh_button, self.addon_folder, self.install_folder, self.remove_button):
            button._menu_action.setEnabled(button.isEnabled())
        self.install_status.setText('' if not release else
                                   f'{"Installed" if ready else "Not installed"} · {platform_key()}')

    def _preset_changed(self, *_args):
        self._invalidate_choices()
        try:
            rows = scan_preset(self.manager.preset(self.release, self.preset.currentText())) if (
                self.release and self.preset.currentText()) else []
            with qt.QSignalBlocker(self.console_window):
                self.console_window.setChecked(bool(self.release and self.preset.currentText() and
                    self.manager.launch_settings(self.release, self.preset.currentText())['console']))
            self._show_rows(rows)
            self._show_choices(rows)
            if self.release:
                self.status.setText('Choose a configuration to launch, or open Settings to adjust its addons.'
                                    if self.preset.currentText() else 'Create a preset in Settings → Blender → Presets to get started.')
                self.manage_heading.setText(f'Blender {self.release.version} · {self.preset.currentText()}'
                                            if self.preset.currentText() else f'Manage Blender {self.release.version}')
            self.preset_version_label.setText(self.release.version if self.release and self.preset.currentText() else 'Select or add a preset')
            self._mark_selected_preset()
            self.controls.setEnabled(True)
            self._update_controls()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            self.controls.setEnabled(False)

    def _save_console_option(self, checked):
        if not self.release or not self.preset.currentText():
            return
        try:
            self.manager.save_launch_settings(self.release, self.preset.currentText(), console=checked)
        except (OSError, ValueError) as error:
            with qt.QSignalBlocker(self.console_window):
                self.console_window.setChecked(not checked)
            self.status.setText(f'Could not save launch option: {error}')

    def _confirm(self, text):
        return qt.QMessageBox.question(self, 'Blender', text,
                                      qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.No,
                                      qt.QMessageBox.StandardButton.No) == qt.QMessageBox.StandardButton.Yes

    def _name(self, title, suggested):
        name, accepted = qt.QInputDialog.getText(self, title, 'Preset name:', text=suggested)
        return name if accepted else None

    def _run(self, operation, work):
        if self.task.busy:
            return
        self._operation = operation
        self._launch_step = ''
        self.stack.setEnabled(False)
        self.controls.setEnabled(False)
        self.table.setEnabled(False)
        self.task.start(work, message=f'{operation}…')

    def _finished(self, result, error):
        self.stack.setEnabled(True)
        self.controls.setEnabled(True)
        self.table.setEnabled(True)
        cancelled = self.task.cancelled.is_set() and (not error or error == 'Operation cancelled')
        if self._launch_step and result is not None and not error:
            cancelled = False  # The process started before a late cancellation could stop it.
        if self._operation == 'Refreshing addons' and not error and not cancelled:
            rows, message = result
            self._show_rows(rows)
            self.status.setText(message)
            self._update_controls()
        else:
            if isinstance(result, Path) and self._operation in ('Duplicating preset', 'Copying preset'):
                self._select_preset = result.name
                if self._operation == 'Copying preset':
                    with qt.QSignalBlocker(self.version):
                        self.version.setCurrentText(result.parent.name)
            if self._launch_step and not self.settings_mode:
                self._rebuild_cards()
                self._update_controls()
            else:
                self._version_changed()
            message = ('Cancelled.' if cancelled else
                       f'{self._operation} failed: {error}' if error else f'{self._operation} finished.')
            if self._launch_step and (cancelled or error):
                message = (f'Cancelled during: {self._launch_step}' if cancelled else
                           f'{self._launch_step} failed: {error}')
            self.status.setText(message)
            if cancelled or self._launch_step:
                self.task.message.setText(message)
            if self._launch_step and self.task.cancelled.is_set() and not error and not cancelled:
                self.task.bar.setValue(self.task.bar.maximum())

    def _remove(self):
        release = self.release
        if release and self._confirm(f'Remove Blender {release.version}? Presets and addons will be kept. '
                                     'Close any Blender instances using this installation first.'):
            self._run('Removing Blender', lambda report, cancelled: self.manager.remove(release))

    def _launch(self):
        self._start_launch(self.release, self.preset.currentText())

    def _start_launch(self, release, name):
        if self.task.busy:
            return
        if not release or not name:
            return
        try:
            needs_install = not self.manager.ready(release)
            if needs_install and not self._confirm(f'Download and install Blender {release.version}?\n\n'
                                                  f'Destination: {self.manager.installation(release)}'):
                return
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return

        def work(report, cancelled):
            def publish(done, total, message):
                stage = message.removesuffix('…')
                if stage != self._launch_step:
                    self._launch_step = stage
                    # Deliver every step transition on the existing queued channel.
                    # Only repeated byte-count updates need the worker's throttle.
                    self.task.progress_changed.emit(done, total, message)
                else:
                    report(done, total, message)

            def step(message):
                check_cancelled(cancelled)
                self._launch_step = message
                self.task.progress_changed.emit(0, 0, f'{message}…')

            step(f'Checking Blender preset “{name}”')
            state = self.library.selection(self.manager.preset(release, name))
            choice = bluehole.validate(state.get('bluehole', bluehole.DEFAULT))
            if needs_install:
                step(f'Installing Blender {release.version}')
                self.manager.install(release, report=publish, cancelled=cancelled)
            if state['selected'] or state['installed'] or choice['enabled']:
                self.library.apply(release, name, state['selected'], bluehole=choice,
                                   cancelled=cancelled, step=step)
            step(f'Starting Blender {release.version} with “{name}”')
            return self.manager.launch(release, name)

        self._run('Installing and launching Blender' if needs_install else 'Launching Blender', work)

    def _create(self, *, name=None):
        if name is None:
            name = self._name('Create Preset', 'Default')
        if name is not None:
            try:
                destination = self.manager.create_preset(self.release, name)
                self._select_preset = destination.name
                self._version_changed()
            except (OSError, ValueError) as error:
                self.status.setText(str(error))

    def _duplicate(self):
        source, release = self.preset.currentText(), self.release
        name = self._name('Duplicate Preset', source + ' Copy')
        if name is not None:
            self._run('Duplicating preset', lambda report, cancelled:
                      self.manager.duplicate_preset(release, source, name, cancelled=cancelled))

    def _rename(self):
        name = self._name('Rename Preset', self.preset.currentText())
        if name is not None:
            try:
                destination = self.manager.rename_preset(self.release, self.preset.currentText(), name)
                self._select_preset = destination.name
                self._version_changed()
            except (OSError, ValueError) as error:
                self.status.setText(str(error))

    def _copy(self):
        source, release = self.preset.currentText(), self.release
        targets = [item for item in self.releases if item != release]
        version, accepted = qt.QInputDialog.getItem(self, 'Copy Preset', 'Destination Blender version:',
                                                  [item.version for item in targets], editable=False)
        if not accepted:
            return
        name = self._name('Copy Preset', source)
        if name is not None:
            target = next(item for item in targets if item.version == version)
            if self._confirm(f'Copy “{source}” from Blender {release.version} to {version}? '
                             'Preferences and addons may need adjustments for the destination version.'):
                self._run('Copying preset', lambda report, cancelled:
                          self.manager.duplicate_preset(release, source, name, target_release=target,
                                                        cancelled=cancelled))

    def _delete(self):
        name, release = self.preset.currentText(), self.release
        if name and self._confirm(f'Permanently delete preset “{name}”, including its preferences and addons? '
                                  'Close Blender instances using it first.'):
            self._run('Deleting preset', lambda report, cancelled: self.manager.remove_preset(release, name))

    def _inspect(self):
        release, name = self.release, self.preset.currentText()
        self._run('Refreshing addons', lambda report, cancelled:
                  inspect_addons(self.manager, release, name, cancelled=cancelled))

    def _open(self, path):
        if not qt.QDesktopServices.openUrl(qt.QUrl.fromLocalFile(str(path))):
            self.status.setText(f'Could not open {path}')

    def _open_addon(self):
        row = self.table.currentRow()
        if row >= 0:
            self._open(Path(self.table.item(row, 5).text()).parent)

    def _rebuild_cards(self):
        if self.settings_mode:
            self.launch_cards = []
            return
        while self.cards.count():
            item = self.cards.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.launch_cards = []
        for release in self.releases:
            names = self.manager.presets(release)
            if not names:
                continue
            ready = self.manager.ready(release)
            for name in names:
                row = qt.QWidget()
                horizontal = qt.QHBoxLayout(row)
                horizontal.setContentsMargins(0, 0, 0, 0)
                card = LaunchCard(f'Blender {release.version} · {name}',
                                  'Click to launch' if ready else 'Click to install and launch', 'blender')
                card.clicked.connect(lambda checked=False, r=release, n=name: self._launch_card(r, n))
                manage = qt.QPushButton('Manage')
                manage.setAccessibleName(f'Manage Blender {release.version} {name}')
                manage.clicked.connect(lambda checked=False, r=release, n=name: self._manage_configuration(r, n))
                horizontal.addWidget(card, 1)
                horizontal.addWidget(manage)
                self.cards.addWidget(row)
                self.launch_cards.append(card)
        if not self.launch_cards:
            message = qt.QLabel('Create your first preset in Settings → Blender → Presets. Each preset keeps its own preferences and addon selection.')
            message.setWordWrap(True)
            self.cards.addWidget(message)
        self.cards.addStretch()

    def _manage_configuration(self, release=None, name=None):
        if not self.settings_mode:
            self.manager.settings_selection = (release.version if release else None, name)
            self.feature_settings_requested.emit('blender')
            return
        if release:
            self.version.setCurrentText(release.version)
        if name:
            self.preset.setCurrentText(name)
        self.stack.setCurrentWidget(self.preset_splitter if self.settings_mode else self.manage)

    def _launch_card(self, release, name):
        self._start_launch(release, name)

    def _mark_selected_preset(self):
        if self.preset_list is None:
            return
        selected = (self.release.version, self.preset.currentText()) if self.release else None
        with qt.QSignalBlocker(self.preset_list):
            for index in range(self.preset_list.count()):
                item = self.preset_list.item(index)
                if item.data(qt.Qt.ItemDataRole.UserRole) == selected:
                    self.preset_list.setCurrentItem(item)
                    return
            self.preset_list.setCurrentRow(-1)

    def _rebuild_preset_list(self):
        if self.preset_list is None:
            return
        with qt.QSignalBlocker(self.preset_list):
            self.preset_list.clear()
            for release in self.releases:
                for name in self.manager.presets(release):
                    item = qt.QListWidgetItem(f'{name}\nBlender {release.version}')
                    item.setData(qt.Qt.ItemDataRole.UserRole, (release.version, name))
                    self.preset_list.addItem(item)
        self._mark_selected_preset()
        if self.preset_list.currentRow() < 0 and self.preset_list.count() and not getattr(self, '_adding_preset', False):
            self.preset_list.setCurrentRow(0)
        self.add_preset_button.setEnabled(bool(self.releases))

    def _select_list_preset(self, item, previous=None):
        if item is None:
            return
        version, name = item.data(qt.Qt.ItemDataRole.UserRole)
        self.version.setCurrentText(version)
        self.preset.setCurrentText(name)

    def _preset_context_menu(self, position):
        item = self.preset_list.itemAt(position)
        if item is None or self.task.busy:
            return
        self.preset_list.setCurrentItem(item)
        menu = qt.QMenu(self.preset_list)
        for title, callback in (('Rename…', self._rename), ('Duplicate…', self._duplicate),
                                ('Copy to Another Version…', self._copy), ('Delete…', self._delete)):
            action = menu.addAction(title)
            action.triggered.connect(callback)
        menu.exec(self.preset_list.viewport().mapToGlobal(position))

    def _preset_details(self):
        dialog = qt.QDialog(self)
        dialog.setWindowTitle('New Blender Preset')
        form = settings_form(dialog)
        version = qt.QComboBox(dialog)
        version.addItems([release.version for release in self.releases])
        version.setCurrentText(self.version.currentText())
        version.setAccessibleName('Blender version')
        name = qt.QLineEdit('Default', dialog)
        name.setAccessibleName('Preset name')
        name.selectAll()
        form.addRow('Blender version', version)
        form.addRow('Preset name', name)
        buttons = qt.QDialogButtonBox(qt.QDialogButtonBox.StandardButton.Ok | qt.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        name.setFocus()
        if dialog.exec() == qt.QDialog.DialogCode.Accepted:
            return version.currentText(), name.text()
        return None

    def _add_configuration(self):
        if not self.settings_mode:
            self._manage_configuration()
            return
        if not self.releases:
            self.status.setText('Configure a Blender release in Settings first.')
            return
        details = self._preset_details()
        if details is not None:
            version, name = details
            self._adding_preset = True
            try:
                self.version.setCurrentText(version)
                self._create(name=name)
                self._manage_configuration()
            finally:
                self._adding_preset = False
                self._rebuild_preset_list()

    def _add_preset_addon(self):
        if self.task.busy or not self.release or not self.preset.currentText():
            return
        release, name = self.release, self.preset.currentText()
        try:
            self.manager._require_idle(release, name)
            library = self.library.for_preset(self.manager.preset(release, name))
            package, _ = qt.QFileDialog.getOpenFileName(self, 'Add Addon to Preset', '', 'Addon ZIP (*.zip)')
            if package:
                self._run('Adding preset addon', lambda report, cancelled: library.add(package, cancelled=cancelled))
        except (OSError, ValueError) as error:
            self.status.setText(str(error))

    def _invalidate_choices(self):
        self._choices_context = None
        self.choices.setRowCount(0)
        self.bluehole_group.setEnabled(False)

    def _show_choices(self, rows=None):
        self._invalidate_choices()
        state = {'selected': [], 'installed': {}}
        root = None
        found = {}
        if self.release and self.preset.currentText():
            root = self.manager.preset(self.release, self.preset.currentText())
            state = self.library.selection(root)
            # _preset_changed has just scanned this preset; reuse its rows.
            found = {item['module']: item for item in (scan_preset(root) if rows is None else rows)}
        catalog = self.library.for_preset(root) if root is not None else self.library
        entries = catalog.entries(shared_only=root is None)
        self.catalog_warning.setText('Some packages were skipped:\n' + '\n'.join(catalog.errors))
        self.catalog_warning.setVisible(bool(catalog.errors))
        replacements = addon_replacements(entries, state)
        groups = {}
        for addon in entries:
            if addon.identity != bluehole.IDENTITY:
                groups.setdefault(replacements.get(addon.identity, addon.identity), []).append(addon)
        selected = {replacements.get(key, key) for key in state['selected']}
        installed = {}
        managed_modules = {entry['module'] for entry in state['installed'].values()}
        for key, entry in state['installed'].items():
            installed.setdefault(replacements.get(key, key), {})[key] = entry
        unmanaged = {}
        for item in found.values():
            if item['module'] not in managed_modules:
                key = package_identity(item['kind'], item['module'])
                unmanaged.setdefault(replacements.get(key, key), item)
        identities = (set(groups) | selected | set(installed) | set(unmanaged)) - {bluehole.IDENTITY}
        identities = sorted(identities, key=lambda key: (groups[key][0].name.casefold() if key in groups else key.casefold(), key))
        self._project_bluehole_choice(state, found)
        self._project_addon_choices(identities, groups, selected, installed, found, unmanaged)
        if root is not None:
            self._choices_context = (self.release.version, self.preset.currentText())
            self.bluehole_group.setEnabled(True)

    def _save_bluehole_source(self, *_args):
        release, name = self.release, self.preset.currentText()
        if not release or self._choices_context != (release.version, name):
            return
        try:
            self.library.save_bluehole_source(
                release, name, self.bluehole_source.currentText().lower(), self.bluehole_checkout.text().strip(),
                auto_update=self.bluehole_auto_update.isChecked())
        except (OSError, ValueError) as error:
            self.status.setText(f'Could not save Blue Hole source: {error}')

    def _addon_selection_changed(self, item):
        if item.column() == 0:
            self._save_addon_selection()

    def _save_addon_selection(self, *_args):
        if not self.release or self._choices_context != (self.release.version, self.preset.currentText()):
            return
        identities = [self.choices.item(row, 0).data(qt.Qt.ItemDataRole.UserRole) for row in range(self.choices.rowCount())
                      if self.choices.item(row, 0).checkState() == qt.Qt.CheckState.Checked]
        release, name = self.release, self.preset.currentText()
        config = {'enabled': self.bluehole_enabled.isChecked(), 'branch': self.bluehole_branch.currentText(),
                  'auto_update': self.bluehole_auto_update.isChecked()}
        config.update(source=self.bluehole_source.currentText().lower(), path=self.bluehole_checkout.text().strip())
        if not bluehole.uses_runtime_deluxe(release):
            config['deluxe'] = self.bluehole_deluxe.currentText() == 'Yes'
        try:
            self.library.save_pending_selection(release, name, identities, bluehole=config)
            self._show_choices()
            self.status.setText('Addon selection saved. It will be applied on the next launch.')
        except (OSError, ValueError) as error:
            self._show_choices()
            self.status.setText(f'Could not save addon selection: {error}')

    def prepare_close(self):
        if self.task.busy:
            self.task.request_cancel()
            return False
        return True

    def closeEvent(self, event):
        if not self.prepare_close():
            event.ignore()
        else:
            super().closeEvent(event)
