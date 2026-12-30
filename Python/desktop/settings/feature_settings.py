"""Settings contributed by enabled desktop features."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.typography import point_size, setting_size
from desktop.shell.help_guides import open_guide as open_markdown
from commonUtils.ui.settings.settings_sections import ScopedSettings, SettingsSection
from .configuration import ConfigurationPanel
from feature_registry.application import registry


def feature_checked(state, scope):
    if scope != 'application':
        return state.enabled
    defaults = registry.default_disabled_features()
    members = getattr(state, 'members', ()) or (state.name,)
    return all(member not in defaults for member in members)


@dataclass(frozen=True)
class FeatureSettingsPlacement:
    scope: str
    inline: tuple[qt.QWidget, ...]
    config: ConfigurationPanel | None
    tabs: tuple[SettingsSection, ...]


class FeatureSettingsPanel(qt.QWidget):
    """A feature's page: its switch first, then its settings, then its sub-features.

    ``toggle(state, enabled)`` turns the feature on or off; Settings passes the
    same handler its sidebar checkboxes use, so both stay in step.
    """
    def __init__(self, state, parent=None, *, scope=None, toggle=None):
        super().__init__(parent)
        self.feature_name = state.name
        self.toggle = toggle
        self.selected_scope = scope
        self.custom = {}
        self.config = None
        self.configs = {}
        self.bodies = {}
        self.sections = ScopedSettings(self)
        self.settings_tabs = self.sections.tabs
        self.layout = qt.QVBoxLayout(self)
        self.title = qt.QLabel(state.label)
        font = self.title.font(); font.setPointSizeF(point_size(setting_size(font) + 3.75)); font.setBold(True)
        self.title.setFont(font)
        self.title.setSizePolicy(qt.QSizePolicy.Policy.Preferred, qt.QSizePolicy.Policy.Maximum)
        header = qt.QHBoxLayout()
        header.addWidget(self.title, 1)
        from desktop.shell.help_guides import feature_guide
        self.guide, self.guide_directory = feature_guide(registry.feature_root / state.name)
        self.guide_button = qt.QPushButton('User Guide')
        self.guide_button.setAccessibleName(f'{state.label} user guide')
        self.guide_button.setEnabled(self.guide.is_file())
        self.guide_button.setToolTip('Open user documentation (hold Alt to edit)' if self.guide.is_file()
                                     else 'No user guide is installed.')
        self.guide_button.clicked.connect(lambda: open_markdown(self.guide, directory=self.guide_directory, parent=self.window(), detached=True, allow_new_tabs=False))
        header.addWidget(self.guide_button)
        self.layout.addLayout(header)
        self.summary = qt.QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.summary.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
        self.summary.setSizePolicy(qt.QSizePolicy.Policy.Preferred, qt.QSizePolicy.Policy.Maximum)
        self.layout.addWidget(self.summary)
        switch_row = qt.QHBoxLayout()
        self.enabled_choice = qt.QCheckBox('Enabled')
        self.enabled_choice.setAccessibleName(f'Enable {state.label}')
        self.enabled_choice.toggled.connect(self._toggled)
        switch_row.addWidget(self.enabled_choice)
        self.enabled_reset = qt.QToolButton()
        self.enabled_reset.setText('↶')
        self.enabled_reset.setAccessibleName(f'Use the default for {state.label}')
        self.enabled_reset.setToolTip('Use the software default')
        self.enabled_reset.clicked.connect(self._use_default)
        policy = self.enabled_reset.sizePolicy(); policy.setRetainSizeWhenHidden(True)
        self.enabled_reset.setSizePolicy(policy)
        switch_row.addWidget(self.enabled_reset)
        switch_row.addStretch()
        self.layout.addLayout(switch_row)
        # Parts of the feature with their own switch (features/<id>/subfeatures/).
        self.sub_features = qt.QWidget()
        self.sub_features.setLayout(qt.QVBoxLayout())
        self.sub_features.layout().setContentsMargins(0, 0, 0, 0)
        self.sub_features_heading = qt.QLabel('Sub-features')
        heading_font = self.sub_features_heading.font(); heading_font.setBold(True)
        self.sub_features_heading.setFont(heading_font)
        self.sub_features.layout().addWidget(self.sub_features_heading)
        self.sub_feature_rows = {}
        self.sub_features.hide()
        self.status = qt.QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.status.setSizePolicy(qt.QSizePolicy.Policy.Preferred, qt.QSizePolicy.Policy.Maximum)
        self.layout.addWidget(self.status)
        self.body = None
        self.layout.addWidget(self.sections, 1)
        self.layout.addWidget(self.sub_features)
        self.refresh(state)

    def set_scope(self, scope):
        self.selected_scope = scope
        self.refresh()

    def _state(self):
        return next(state for state in registry.get_feature_states() if state.name == self.feature_name)

    def refresh(self, state=None):
        state = state or self._state()
        self._describe(state)
        self._refresh_switch(state)
        self._refresh_sub_features(state)
        members = getattr(state, 'members', ()) or (state.name,)
        # A sub-feature's settings show on its parent's page while it is on.
        owners = (*members, *(part.name for part in getattr(state, 'sub_features', ())))
        entries = [entry.contribution for entry in registry.get_settings() if entry.feature_name in owners]
        self._refresh_editor_sources(entries, members)
        self._project_feature_settings(entries)
        if not state.available:
            self.status.setText('Required feature dependencies are unavailable.')
        elif not state.enabled:
            self.status.setText(f'{state.label} is off. Its files and settings are kept.')
        elif not entries and not self.configs:
            self.status.setText('No additional settings.')
        else:
            self.status.setText('')
        self.status.setVisible(bool(self.status.text()))

    def _checked(self, state):
        return feature_checked(state, self.selected_scope)

    def _refresh_switch(self, state):
        with qt.QSignalBlocker(self.enabled_choice):
            self.enabled_choice.setChecked(self._checked(state))
        self.enabled_choice.setEnabled(bool(state.available) and self.toggle is not None)
        # ↶ appears only while this feature's choice is stored in personal settings.
        members = getattr(state, 'members', ()) or (state.name,)
        overrides = registry.feature_overrides() if self.selected_scope != 'application' else {}
        stored = any(member in overrides for member in members)
        self.enabled_reset.setVisible(stored)
        self.enabled_reset.setEnabled(stored)

    def _toggled(self, enabled):
        state = self._state()
        if self.toggle is not None and enabled != self._checked(state):
            self.toggle(state, enabled)
        self._refresh_switch(self._state())

    def _use_default(self):
        state = self._state()
        try:
            registry.reset_feature_override(state.name)
        except Exception as error:
            self.status.setText(str(error))
            self.status.show()
        self.refresh()

    def _refresh_sub_features(self, state):
        """One switch per sub-feature, usable while the feature itself is on."""
        parts = getattr(state, 'sub_features', ())
        if tuple(self.sub_feature_rows) != tuple(part.name for part in parts):
            for row in self.sub_feature_rows.values():
                row.setParent(None)
                row.deleteLater()
            self.sub_feature_rows = {part.name: self._sub_feature_row(part) for part in parts}
            for row in self.sub_feature_rows.values():
                self.sub_features.layout().addWidget(row)
        parent_on = self._checked(state) and bool(state.available)
        overrides = registry.feature_overrides() if self.selected_scope != 'application' else {}
        for part in parts:
            row = self.sub_feature_rows[part.name]
            with qt.QSignalBlocker(row.choice):
                row.choice.setChecked(self._checked(part))
            row.choice.setEnabled(parent_on and bool(part.available) and self.toggle is not None)
            row.choice.setToolTip('' if parent_on else f'Turn on {state.label} to use its sub-features.')
            stored = part.name in overrides
            row.reset.setVisible(stored)
            row.reset.setEnabled(stored)
            row.description.setText(part.error if not part.available and part.error else part.description)
            row.description.setVisible(bool(row.description.text()))
        self.sub_features.setVisible(bool(parts))

    def _sub_feature_row(self, part):
        row = qt.QWidget(self.sub_features)
        layout = qt.QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        line = qt.QHBoxLayout()
        row.choice = qt.QCheckBox(part.label)
        row.choice.setAccessibleName(f'Enable {part.label}')
        row.choice.toggled.connect(lambda enabled, name=part.name: self._sub_feature_toggled(name, enabled))
        line.addWidget(row.choice)
        row.reset = qt.QToolButton()
        row.reset.setText('↶')
        row.reset.setAccessibleName(f'Use the default for {part.label}')
        row.reset.setToolTip('Use the software default')
        row.reset.clicked.connect(lambda checked=False, name=part.name: self._sub_feature_default(name))
        policy = row.reset.sizePolicy(); policy.setRetainSizeWhenHidden(True)
        row.reset.setSizePolicy(policy)
        line.addWidget(row.reset)
        line.addStretch()
        layout.addLayout(line)
        row.description = qt.QLabel()
        row.description.setWordWrap(True)
        row.description.setTextFormat(qt.Qt.TextFormat.PlainText)
        row.description.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
        layout.addWidget(row.description)
        return row

    def _sub_feature_state(self, name):
        return next((part for part in getattr(self._state(), 'sub_features', ()) if part.name == name), None)

    def _sub_feature_toggled(self, name, enabled):
        part = self._sub_feature_state(name)
        if part is not None and self.toggle is not None and enabled != self._checked(part):
            self.toggle(part, enabled)
        self.refresh()

    def _sub_feature_default(self, name):
        try:
            registry.reset_feature_override(name)
        except Exception as error:
            self.status.setText(str(error))
            self.status.show()
        self.refresh()

    def _describe(self, state):
        labels = {item.name: item.label for item in registry.get_feature_states()}
        lines = [getattr(state, 'description', '')]
        # Feature states from older callers may not list their relationships.
        dependencies, dependents = getattr(state, 'dependencies', ()), getattr(state, 'dependents', ())
        if dependencies:
            lines.append('Requires: ' + ', '.join(labels.get(name, name) for name in dependencies))
        if dependents:
            lines.append('Used by: ' + ', '.join(labels.get(name, name) for name in dependents))
        self.summary.setText('\n'.join(line for line in lines if line))
        self.summary.setVisible(bool(self.summary.text()))

    def _refresh_editor_sources(self, entries, members):
        """Refresh contributed widgets and scoped INI editors without replacing retained buffers."""
        paths = {'application': [], 'personal': []}
        for entry in entries:
            scope = entry.config_scope or entry.scope
            paths[scope].extend(entry.config_files)
            if entry.create_widget is not None and entry.settings_id not in self.custom:
                self.custom[entry.settings_id] = entry.create_widget(self)
                central = getattr(self.custom[entry.settings_id], 'use_systemic_editor', None)
                if self.selected_scope is not None and callable(central):
                    central()
            refresh = getattr(self.custom.get(entry.settings_id), 'refresh', None)
            if callable(refresh):
                refresh()
        for member in members:
            conventional = registry.feature_root / member / 'config.ini'
            if conventional.is_file():
                paths['application'].append(conventional)
        for scope, files in paths.items():
            if files and scope not in self.configs:
                self.configs[scope] = ConfigurationPanel(files, self, scoped=False,
                    layered=self.selected_scope is not None, scope=self.selected_scope or scope)
            elif files:
                self.configs[scope].add_paths(files)
        self.config = self.configs.get('application') or self.configs.get('personal')
        if self.selected_scope is not None:
            for config in self.configs.values():
                config.set_scope(self.selected_scope)

    def _settings_placement(self, entries):
        """Plan which retained editor belongs to each scope and section."""
        scoped = self.selected_scope is not None
        for scope in ('application', 'personal'):
            if scoped and scope != self.selected_scope:
                continue
            inline, tabs = [], []
            for entry in entries:
                widget = self.custom.get(entry.settings_id)
                if entry.scope != scope or widget is None:
                    continue
                if entry.separate_tab:
                    tabs.append(SettingsSection(scope, entry.settings_id, entry.name, widget))
                else:
                    inline.append(widget)
            config = self.config if scoped else self.configs.get(scope)
            yield FeatureSettingsPlacement(scope, tuple(inline), config, tuple(tabs))

    def _project_feature_settings(self, entries):
        """Reparent retained controls into the planned sections."""
        placement = tuple(self._settings_placement(entries))
        # Keep every editor and custom widget alive during enable/disable updates.
        for body in self.bodies.values():
            content = body.layout()
            while content.count():
                item = content.takeAt(0)
                if item.widget() is not None:
                    item.widget().hide()
        for widget in self.custom.values():
            widget.hide()
        sections = []
        for group in placement:
            if group.inline or group.config is not None:
                sections.append(self._mount_inline_settings(group))
            sections.extend(group.tabs)
        self.sections.set_sections(sections)
        if self.selected_scope is not None:
            self.settings_tabs.tabBar().hide()
        # Tab pages own visibility: showing every retained custom widget would
        # overlap inactive pages when refreshing the feature registry.
        for scope in self.sections.pages.values():
            current = scope.tabs.currentWidget() if scope.tabs.count() else scope.direct
            if current is not None:
                current.show()
        self.body = self.bodies.get('application') or self.bodies.get('personal')

    def _mount_inline_settings(self, group):
        scope, config = group.scope, group.config
        if scope not in self.bodies:
            body = self.bodies[scope] = qt.QWidget(self)
            content = qt.QVBoxLayout(body)
            content.setContentsMargins(0, 0, 0, 0)
        body = self.bodies[scope]
        content = body.layout()
        expands = False
        for widget in group.inline:
            directions = widget.sizePolicy().expandingDirections()
            if widget.layout() is not None:
                directions |= widget.layout().expandingDirections()
            stretch = int(bool(directions & qt.Qt.Orientation.Vertical))
            content.addWidget(widget, stretch)
            widget.show()
            expands |= bool(stretch)
        if config is not None:
            content.addWidget(config, 1)
            config.show()
            expands = True
        content.addStretch(0 if expands else 1)
        label = 'Options' if self.selected_scope is not None else 'INI files' if config else 'Settings'
        return SettingsSection(scope, 'ini' if config else 'settings', label, body, nested=config is not None)

    def can_close(self):
        if not all(config.can_close() for config in self.configs.values()):
            return False
        return all(getattr(widget, 'can_close', lambda: True)() for widget in self.custom.values())
