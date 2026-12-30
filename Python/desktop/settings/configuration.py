"""Settings → Configuration: retained file editors and application/personal scopes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from configparser import Error
from pathlib import Path
from commonUtils.ui import pyside as qt
from commonUtils.ui.text_editor import TextFileEditor
from commonUtils.ui.settings.ini_editor import INISettingsEditor
from commonUtils.ui.settings.settings_sections import ScopedSettings, SettingsSection
from commonUtils.ui.settings.layered_settings import LayeredSettingsEditor
from feature_registry.settings import settings_store, validate_configuration


def page_heading(title):
    heading = qt.QLabel(title)
    font = heading.font()
    font.setBold(True)
    font.setPointSizeF(font.pointSizeF() * 1.25)
    heading.setFont(font)
    return heading


class SectionEditor(LayeredSettingsEditor):
    """Independent General pages can share an INI without invalidating each other's edits."""

    def _add_field_row(self, form, identity, value, label, control):
        super()._add_field_row(form, identity, value, label, control, inline_check=bool(self.only_sections))

    def _section_snapshot(self, path, snapshot, previous):
        from commonUtils.configuration.layered import read_values

        def selected(values):
            return {field: value for field, value in values.items() if field[0] in self.only_sections}

        current = self._bytes(path)
        if current == snapshot or selected(read_values(path)) == selected(previous):
            return current
        # Keep the original guard. The normal save will report the conflict.
        return snapshot

    def save(self):
        if self.pending and self.only_sections:
            try:
                self.default_snapshot = self._section_snapshot(
                    self.store.defaults, self.default_snapshot, self.defaults)
                if self.scope == 'application':
                    self.snapshot = self.default_snapshot
                else:
                    self.snapshot = self._section_snapshot(self.path, self.snapshot, self.overrides)
            except (OSError, UnicodeError, Error) as error:
                self.status.setText(f'Could not save settings: {error}')
                return False
        return super().save()


class _ResponsiveEditor(SectionEditor):
    """Adjust the presentation on every reload while retaining the INI section keys."""

    def _build(self):
        super()._build()
        labels = {'WheelNavigation': 'Wheel navigation', 'FileBrowser': 'File browser',
                  'DirectoryStructure': 'Folder paths', 'Folders': 'Exclusions', 'Resources': 'Resources',
                  'FolderSafety': 'Folder safety', 'Launch': 'Launcher'}
        if self.only_sections:
            self.sections.tabBar().setVisible(self.sections.count() > 1)
        for index in range(self.sections.count()):
            name = self.sections.tabText(index)
            self.sections.widget(index).setProperty('section', name)
            self.sections.setTabText(index, labels.get(name, name))
            body = self.sections.widget(index).widget()
            body.layout().setRowWrapPolicy(qt.QFormLayout.RowWrapPolicy.WrapLongRows)


class ConfigurationPanel(qt.QWidget):
    layered_editor = _ResponsiveEditor
    file_labels = {}
    field_labels = {}
    sections_by_file = {}

    def __init__(self, paths, parent=None, *, title=None, description=None, scoped=True, scope="application", layered=False):
        super().__init__(parent)
        self.editors = {}
        self.layered, self.scope = layered, scope
        self._scope_editors = {}
        layout = qt.QVBoxLayout(self)
        body = qt.QWidget(self)
        content = qt.QVBoxLayout(body)
        if title:
            content.setContentsMargins(0, 0, 0, 0)
            content.addWidget(page_heading(title))
        else:
            content.setContentsMargins(12, 10, 12, 10)
        self.files = qt.QComboBox()
        self.files.setAccessibleName('Configuration file')
        self.stack = qt.QStackedWidget()
        if description:
            note = qt.QLabel(description)
            note.setWordWrap(True)
            content.addWidget(note)
        content.addWidget(self.files)
        content.addWidget(self.stack, 1)
        self.sections = None
        if scoped:
            self.sections = ScopedSettings(self)
            self.sections.set_sections([SettingsSection(scope, 'ini', 'INI files', body, nested=True)])
            layout.addWidget(self.sections)
        else:
            layout.addWidget(body)
        self.add_paths(paths)
        self.files.currentIndexChanged.connect(self._select)
        if self.files.count():
            self._select(0)

    def add_paths(self, paths):
        known = {self.files.itemData(index) for index in range(self.files.count())}
        for path in dict.fromkeys(Path(path) for path in paths):
            if path not in known:
                self.files.addItem(self.file_labels.get(path.name, path.name), path)
                self.files.setItemData(self.files.count() - 1, path.name, qt.Qt.ItemDataRole.ToolTipRole)
        self.files.setVisible(self.files.count() > 1)

    def _select(self, index):
        path = self.files.itemData(index)
        if path is None:
            return
        identity = path, self.scope
        if self.layered:
            if identity not in self._scope_editors:
                editor = self.layered_editor(settings_store(path), self, scope=self.scope,
                    sections=self.sections_by_file.get(path.name), labels=self.field_labels,
                    validator=lambda values, path=path: validate_configuration(path, values))
                self._scope_editors[identity] = editor
                self.stack.addWidget(editor)
            self.editors[path] = self._scope_editors[identity]
        elif path not in self.editors:
            if path.suffix.lower() == '.ini':
                self.editors[path] = INISettingsEditor(path, self, typed_keys=True)
            else:
                self.editors[path] = TextFileEditor(path, self)
            self.stack.addWidget(self.editors[path])
        self.location = self.editors[path].path_label
        self.location.setToolTip(str(path.absolute()))
        self.stack.setCurrentWidget(self.editors[path])

    def set_scope(self, scope):
        if self.layered and self.scope != scope:
            self.scope = scope
            self._select(self.files.currentIndex())

    def can_close(self):
        return all(editor.can_close() for editor in (self._scope_editors.values() if self.layered else self.editors.values()))


_SOURCE = Path(__file__).resolve().parents[2]


class UpdatesPanel(ConfigurationPanel):
    sections_by_file = {'configFile.ini': ('Updates',)}
    field_labels = {('Updates', 'enabled_bool'): 'Check for updates',
                    ('Updates', 'branch_mode'): 'Release channel'}

    def __init__(self, parent, *, scope):
        super().__init__([_SOURCE / 'configFile.ini'], parent, layered=True, scoped=False, scope=scope,
                         title='Updates', description='Show available updates on the home screen. '
                         'Choose Main for stable releases, Beta for previews or Alpha for development builds.')


class AdvancedPanel(ConfigurationPanel):
    sections_by_file = {'configFile.ini': ('DirectoryStructure', 'Folders', 'Resources'),
                        'maintenance.ini': ('FolderSafety',), 'launch_config.ini': ('Launch',)}
    file_labels = {'configFile.ini': 'Paths and exclusions', 'maintenance.ini': 'Folder safety',
                   'launch_config.ini': 'Launcher'}
    field_labels = {
        ('DirectoryStructure', 'server_path_win32'): 'Server folder on Windows',
        ('DirectoryStructure', 'server_path_macos'): 'Server folder on macOS',
        ('DirectoryStructure', 'server_path_linux'): 'Server folder on Linux',
        ('DirectoryStructure', 'remote_network_mount_sub_path'): 'Network mount subfolder',
        ('DirectoryStructure', 'remote_local_sub_path'): 'Local copies subfolder',
        ('Resources', 'blender_addons_path'): 'Blender add-on library',
        ('FolderSafety', 'protect_system_folders'): 'Protect system folders',
        ('Launch', 'commonutils_root'): 'Shared library folder',
        ('Launch', 'source_dir'): 'Source folder',
        ('Launch', 'ensure_user_dir'): 'User folder to create',
        ('Launch', 'pause_after_completed'): 'Pause after exit',
    }

    def __init__(self, parent, *, scope):
        super().__init__([_SOURCE / name for name in ('configFile.ini', 'maintenance.ini')] +
                         [_SOURCE.parent / 'launch_config.ini'], parent, layered=True, scoped=False,
                         scope=scope, title='Advanced',
                         description='Manage folder locations, exclusions and safety rules. '
                         'Launcher changes apply the next time you start Logistics.')

    def show_section(self, section):
        for index in range(self.files.count()):
            name = self.files.itemData(index).name
            if section in self.sections_by_file[name]:
                self.files.setCurrentIndex(index)
                tabs = self.stack.currentWidget().sections
                for tab in range(tabs.count()):
                    if tabs.widget(tab).property('section') == section:
                        tabs.setCurrentIndex(tab)
                        return
