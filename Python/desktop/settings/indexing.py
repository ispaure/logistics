"""An explicit-save home for browser refresh rules in Logistics' existing INI."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.ui import pyside as qt
from commonUtils.ui.settings.ini_editor import INISettingsEditor

INDEX_FIELDS = {
    'scan_on_open': ('Build an index when opening an unindexed folder',
        'Scan a folder that has no saved index when you open it. '
        'When off, Refresh index and change updates still work.'),
    'recursive_on_open': ('Include subfolders in automatic scans',
        'Automatic scans also cover subfolders. When off, search and sizes below the folder may be partial; '
        'Refresh index always scans everything.'),
    'refresh_cached_on_startup': ('Recheck saved indexes on first use',
        'Check each saved index once per session instead of only reading it. Needs indexing on open.'),
    'refresh_on_revisit': ('Recheck the current folder when reopened',
        'Check the current folder again when you reopen it, even if indexing on open is off.'),
    'watch_changes': ('Update the index after filesystem notifications',
        'Update the index shortly after watched files or folders change, without full rescans.'),
    'background_priority': ('Run index jobs at background priority',
        'Index at lower priority so other work stays responsive.'),
}


class IndexSettingsEditor(INISettingsEditor):
    def _key_type(self, key):
        return (INDEX_FIELDS[key][0], 'bool') if key in INDEX_FIELDS else super()._key_type(key)

    def _build_fields(self):
        super()._build_fields()
        for index in range(self.sections.count()-1, -1, -1):
            if self.sections.tabText(index) != 'FileIndex':
                widget = self.sections.widget(index)
                self.sections.removeTab(index)
                widget.deleteLater()
        self.fields = {key: value for key, value in self.fields.items() if key[0] == 'FileIndex'}
        for (_, key), control in self.fields.items():
            if key in INDEX_FIELDS:
                control.setToolTip(INDEX_FIELDS[key][1])
        scan = self.fields.get(('FileIndex', 'scan_on_open'))
        if isinstance(scan, qt.QCheckBox):
            scan.toggled.connect(self._dependencies)
        self._dependencies()

    def _dependencies(self, *args):
        scan = self.fields.get(('FileIndex', 'scan_on_open'))
        startup = self.fields.get(('FileIndex', 'refresh_cached_on_startup'))
        if isinstance(scan, qt.QCheckBox) and startup is not None:
            startup.setEnabled(scan.isChecked())
            startup.setToolTip(INDEX_FIELDS['refresh_cached_on_startup'][1] +
                              ('' if scan.isChecked() else '\nNeeds indexing on open. Its saved value is retained.'))


class IndexSettingsPanel(qt.QWidget):
    def __init__(self, parent=None, *, path=None, scope=None):
        super().__init__(parent)
        layout = qt.QVBoxLayout(self)
        title = qt.QLabel('File indexing')
        layout.addWidget(title)
        note = qt.QLabel('Save to apply changes to the next index request. Hover over an option for details.')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.path = path or Path(__file__).resolve().parents[2]/'configFile.ini'
        self._editors = {}
        if scope is not None:
            self.set_scope(scope)
            self._content = layout
            layout.addWidget(self.editor, 1)
            return
        self.editor = IndexSettingsEditor(self.path, self, typed_keys=True)
        from commonUtils.ui.settings.settings_sections import ScopedSettings, SettingsSection
        self.sections = ScopedSettings(self)
        self.sections.set_sections([SettingsSection('application', 'ini', 'INI files', self.editor, nested=True)])
        layout.addWidget(self.sections, 1)

    def can_close(self):
        return all(editor.can_close() for editor in self._editors.values()) if self._editors else self.editor.can_close()

    def set_scope(self, scope):
        from commonUtils.ui.settings.layered_settings import LayeredSettingsEditor
        from feature_registry.settings import settings_store
        if scope not in self._editors:
            class LayeredIndexEditor(LayeredSettingsEditor):
                def _build(self):
                    super()._build()
                    for (_, key), control in self.fields.items():
                        if key in INDEX_FIELDS:
                            control.setToolTip(INDEX_FIELDS[key][1])
                    scan = self.fields.get(('FileIndex', 'scan_on_open'))
                    if isinstance(scan, qt.QCheckBox):
                        scan.toggled.connect(self._dependencies)
                    self._dependencies()

                _dependencies = IndexSettingsEditor._dependencies

            self._editors[scope] = LayeredIndexEditor(settings_store(self.path), self, scope=scope,
                sections=('FileIndex',), labels={('FileIndex', key): label for key, (label, _) in INDEX_FIELDS.items()})
            for (_, key), control in self._editors[scope].fields.items():
                if key in INDEX_FIELDS:
                    control.setToolTip(INDEX_FIELDS[key][1])
        if hasattr(self, '_content'):
            self._content.removeWidget(self.editor)
            self.editor.hide()
            self._content.addWidget(self._editors[scope], 1)
            self._editors[scope].show()
        self.editor = self._editors[scope]
