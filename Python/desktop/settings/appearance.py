"""Desktop interface preferences, lazy typography controls and seasonal effects."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import sys

from commonUtils.ui import pyside as qt
from commonUtils.configuration.settings import settings_path
from feature_registry.settings import settings_store
from commonUtils.configuration.ini_schema import key_type, parse_value
from commonUtils.ui.appearance.font_families import supported_font_family
from commonUtils.ui.appearance.styling import STYLE_FIELDS, validate_style
from .configuration import ConfigurationPanel, SectionEditor


class _FamilyPreview(qt.QStyledItemDelegate):
    """Render the visible choices in their own faces without measuring the whole font database."""

    def paint(self, painter, option, index):
        family = index.data(qt.Qt.ItemDataRole.UserRole)
        if family:
            option = qt.QStyleOptionViewItem(option)
            font = qt.QFont(option.font)
            font.setFamily(family)
            option.font = font
        super().paint(painter, option, index)


class _FontChoices(qt.QObject):
    """Share installed families across editors. Inspect pitch in short GUI-thread batches."""

    ready = qt.Signal()

    def __init__(self, app):
        super().__init__(app)
        self.timer = qt.QTimer(self)
        self.timer.timeout.connect(self.advance)
        self.invalidate()
        app.fontDatabaseChanged.connect(self.invalidate)

    def invalidate(self):
        self.timer.stop()
        self.families = None
        self.fixed = []
        self.checked = 0
        self.generation = object()

    def choices(self, fixed, *, immediate=False):
        if self.families is None:
            self.families = [f for f in qt.QFontDatabase.families() if supported_font_family(f)]
        if not fixed:
            return self.families
        if self.checked < len(self.families):
            self.advance(immediate=immediate)
        return self.fixed if self.checked == len(self.families) else None

    def advance(self, *, immediate=False):
        from time import monotonic
        deadline = monotonic() + .004
        start = self.checked
        while self.checked < len(self.families):
            family = self.families[self.checked]
            if qt.QFontDatabase.isFixedPitch(family):
                self.fixed.append(family)
            self.checked += 1
            if not immediate and (self.checked - start >= 24 or monotonic() >= deadline):
                self.timer.start(1)
                return
        if self.timer.isActive():
            self.timer.stop()
            self.ready.emit()


class _AppearanceEditor(SectionEditor):
    """Share a complete settings snapshot across on-demand section forms."""

    def __init__(self, store, parent, *, scope, validator, sections=None, labels=None):
        def validate(values):
            validator(values)
            self._validate_sections(values)

        app = qt.QApplication.instance()
        if not hasattr(app, '_appearance_fonts'):
            app._appearance_fonts = _FontChoices(app)
        self._fonts = app._appearance_fonts
        self.effects = _SnowPreferences(scope) if sections == ('Styling',) else None
        super().__init__(store, parent, scope=scope, validator=validate, sections=sections, labels=labels)
        self._fonts.ready.connect(self._finish_code_fonts)
        self.sections.currentChanged.connect(self._show_section)

    def _build(self):
        self.fields.clear()
        self.resets.clear()
        self.font_previews.clear()
        previous = self.sections.currentIndex()
        self._keys = {}
        if self.effects is not None:
            self._keys['Theme and effects'] = []
        for section, key in self.original:
            if self.only_sections and section not in self.only_sections:
                continue
            if (section, key) not in self.defaults or key.endswith('_choices_list-str'):
                continue
            if section == 'Menus' and key == 'macos_native_bool' and sys.platform != 'darwin':
                continue
            group = section
            if section == 'Styling':
                group = 'Fonts' if '_font_' in key else 'Theme and effects'
            elif section in ('FileBrowser', 'Storage'):
                group = 'File browser'
            self._keys.setdefault(group, []).append((section, key))

        with qt.QSignalBlocker(self.sections):
            while self.sections.count():
                page = self.sections.widget(0)
                self.sections.removeTab(0)
                page.deleteLater()
            for section in self._keys:
                page = qt.resizable_scroll_area()
                page.setProperty('section', section)
                self.sections.addTab(page, section)
            self.sections.tabBar().setVisible(self.sections.count() > 1)
            if 0 <= previous < self.sections.count():
                self.sections.setCurrentIndex(previous)
        if self.effects is not None:
            self._show_section(0)
            self.effects._load_snow()
        self._show_section(self.sections.currentIndex())

    def _show_section(self, index):
        page = self.sections.widget(index)
        if page is None or page.widget() is not None:
            return
        group = page.property('section')
        body = qt.QWidget()
        from commonUtils.ui.settings.forms import settings_form, GROW
        form = settings_form(body, fields=GROW)
        form.setRowWrapPolicy(qt.QFormLayout.RowWrapPolicy.WrapLongRows)
        # Keep Automatic and the current family until a picker is used.
        families = []
        self.building = True
        try:
            for identity in self._keys[group]:
                section, key = identity
                value = self.original[identity]
                control, label, families = self._field_control(identity, value, families)
                if section == 'Styling' and key.endswith('font_family_str'):
                    control.setSizeAdjustPolicy(qt.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                    control.setMinimumContentsLength(12)
                    control.setItemDelegate(_FamilyPreview(control))
                    control.installEventFilter(self)
                self._add_field_row(form, identity, value, label, control)
            if group == 'Theme and effects' and self.effects is not None:
                form.addRow(self.effects)
                self.effects.show()
            page.setWidget(body)
        finally:
            self.building = False
        if group == 'Fonts':
            self._update_font_previews()

    def eventFilter(self, watched, event):
        if event.type() in (qt.QEvent.Type.FocusIn, qt.QEvent.Type.MouseButtonPress, qt.QEvent.Type.KeyPress):
            typing = event.type() == qt.QEvent.Type.KeyPress and event.key() not in (qt.Qt.Key.Key_Tab, qt.Qt.Key.Key_Backtab)
            self._populate_fonts(watched, immediate=typing or event.type() == qt.QEvent.Type.MouseButtonPress)
        return super().eventFilter(watched, event)

    def _finish_code_fonts(self):
        picker = self.fields.get(('Styling', 'code_font_family_str'))
        if picker is not None and getattr(picker, '_waiting_for_fonts', False):
            self._populate_fonts(picker)

    def _populate_fonts(self, picker, *, immediate=False):
        if getattr(picker, '_font_generation', None) is self._fonts.generation:
            return
        choices = self._fonts.choices(picker.property('monospace_only'), immediate=immediate)
        picker._waiting_for_fonts = choices is None
        if choices is None:
            return
        picker._font_generation = self._fonts.generation
        current = picker.currentText()
        with qt.QSignalBlocker(picker):
            picker.clear()
            picker.addItem('Automatic', '')
            for family in choices:
                picker.addItem(family, family)
            if current != 'Automatic':
                self._select_font(picker, current)

    def _validate_sections(self, values):
        for keys in self._keys.values():
            for section, key in keys:
                value = values[section, key]
                try:
                    if section == 'Styling' and key in STYLE_FIELDS:
                        validate_style(key, value)
                    elif section == 'WheelNavigation' and key == 'sensitivity':
                        if not 1 <= float(value) <= 100:
                            raise ValueError('Choose a value between 1 and 100')
                    elif section == 'WheelNavigation' and key == 'cooldown_ms':
                        if not 0 <= int(value) <= 2000:
                            raise ValueError('Choose a value between 0 and 2000')
                    elif (section, key) in {('WheelNavigation', 'immediate_notches'), ('FileBrowser', 'preview_enabled')}:
                        parse_value('bool', value)
                    else:
                        parse_value(key_type(key)[1], value)
                except (ValueError, OverflowError) as error:
                    raise ValueError(f'{section} / {key}: {error}') from error


class InterfaceSettingsPanel(ConfigurationPanel):
    """Show the shared preferences owned by one category."""

    layered_editor = _AppearanceEditor
    field_labels = {
        ('WheelNavigation', 'immediate_notches'): 'One page per notch',
        ('WheelNavigation', 'sensitivity'): 'Sensitivity (1–100)',
        ('WheelNavigation', 'cooldown_ms'): 'Delay (0–2000 ms)',
        ('FileBrowser', 'preview_enabled'): 'Preview in new tabs',
        ('Storage', 'radial_animations_bool'): 'Animate radial map',
        ('Menus', 'macos_native_bool'): 'Use the macOS menu bar',
        ('Menus', 'launch_with_sidebar_bool'): 'Show sidebar on launch',
    }

    def __init__(self, parent, *, scope, title, sections, description=None, layered=True):
        path = settings_path()
        self.sections_by_file = {path.name: sections}
        super().__init__([path], parent, layered=layered, scope=scope, scoped=not layered,
                         title=title, description=description)


class _SnowPreferences(qt.QGroupBox):
    def __init__(self, scope):
        super().__init__('Visual effects')
        self.scope = scope
        from desktop.shell.snow import CONFIG, FIELD
        self._snow_store = settings_store(CONFIG)
        from commonUtils.ui.settings.forms import reset_button
        self.snow_choice = qt.QCheckBox('Show falling snow')
        self.snow_choice.setToolTip('Falling snow from December 15 to January 2. Off in high-contrast mode.')
        self.snow_status = qt.QLabel()
        self.snow_status.setWordWrap(True)
        self.snow_status.hide()
        self._snow_field = FIELD
        self.snow_reset = reset_button('Seasonal snow', stored=self._snow_stored, reset=self._reset_snow,
                                       on_error=self._show_error)
        snow_row = qt.QHBoxLayout()
        snow_row.addWidget(self.snow_choice)
        snow_row.addWidget(self.snow_reset)
        snow_row.addStretch()
        layout = qt.QVBoxLayout(self)
        layout.addLayout(snow_row)
        note = qt.QLabel('Runs from December 15 to January 2. High contrast turns snow off. '
                         'Changes save immediately.')
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addWidget(self.snow_status)
        from .skin import SkinPreferences
        self.skin = SkinPreferences(scope)
        layout.addWidget(self.skin)
        self.snow_choice.toggled.connect(self._save_snow)

    def _load_snow(self):
        with qt.QSignalBlocker(self.snow_choice):
            self.snow_choice.setChecked(self._snow_store.safe_values(self.scope).get(self._snow_field, 'true').lower() == 'true')
        self.snow_reset.refresh()
        self.skin.scope = self.scope
        self.skin.load()

    def _show_error(self, error):
        self.snow_status.setText(str(error))
        self.snow_status.show()

    def _snow_stored(self):
        # Personal settings store a choice as an override of the software default.
        return self.scope == 'personal' and self._snow_field in self._snow_store.overrides()

    def _reset_snow(self):
        self._snow_store.save({self._snow_field: None}, scope='personal')
        self.snow_status.hide()
        self._load_snow()

    def _save_snow(self, enabled):
        try:
            self._snow_store.save({self._snow_field: str(enabled).lower()}, scope=self.scope)
            self.snow_status.hide()
            self.snow_reset.refresh()
        except (OSError, ValueError) as error:
            self._load_snow()
            self._show_error(error)


class AppearanceSettingsPanel(InterfaceSettingsPanel):
    def __init__(self, parent=None, *, layered=False, scope='application'):
        super().__init__(parent, scope=scope, title='Appearance', sections=('Styling',), layered=layered)
        if layered:
            return
        self.session_effects = _SnowPreferences(scope)
        self.session_effects._load_snow()
        self.layout().insertWidget(0, self.session_effects)
        appearance = qt.QHBoxLayout()
        appearance.addWidget(qt.QLabel('Appearance (session)'))
        self.theme_mode = qt.QComboBox()
        self.theme_mode.setAccessibleName('Appearance mode')
        for label, mode in [('System', 'system'), ('Light', 'light'), ('Dark', 'dark')]:
            self.theme_mode.addItem(label, mode)
        controller = getattr(qt.QApplication.instance(), '_commonutils_theme', None)
        self.theme_mode.setCurrentIndex(self.theme_mode.findData(controller.mode if controller else 'system'))
        self.theme_mode.currentIndexChanged.connect(self._appearance_changed)
        appearance.addWidget(self.theme_mode)
        appearance.addStretch()
        self.layout().insertLayout(0, appearance)

    @property
    def effects(self):
        return self.stack.currentWidget().effects if self.layered else self.session_effects

    @property
    def snow_choice(self):
        return self.effects.snow_choice

    @property
    def snow_reset(self):
        return self.effects.snow_reset

    def show_section(self, section):
        tabs = self.stack.currentWidget().sections
        tabs.setCurrentIndex(1 if section == 'fonts' else 0)

    def set_scope(self, scope):
        previous = self.stack.currentWidget().sections.currentIndex() if self.layered else 0
        super().set_scope(scope)
        if self.layered:
            self.stack.currentWidget().sections.setCurrentIndex(previous)
        self.effects.scope = scope
        self.effects._load_snow()

    def _appearance_changed(self, index):
        from commonUtils.ui.appearance.theme import apply_theme
        apply_theme(mode=self.theme_mode.itemData(index))
