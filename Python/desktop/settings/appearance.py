"""Settings → Appearance & shared controls, including session theme and seasonal snow."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from commonUtils.configuration.settings import settings_path
from feature_registry.settings import settings_store
from commonUtils.configuration.ini_schema import key_type, parse_value
from commonUtils.ui.appearance.font_families import supported_font_family
from commonUtils.ui.appearance.styling import STYLE_FIELDS, validate_style
from commonUtils.ui.settings.layered_settings import LayeredSettingsEditor
from .configuration import ConfigurationPanel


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


class _AppearanceEditor(LayeredSettingsEditor):
    """Share a complete settings snapshot across on-demand section forms."""

    def __init__(self, store, parent, *, scope, validator):
        def validate(values):
            validator(values)
            self._validate_sections(values)

        app = qt.QApplication.instance()
        if not hasattr(app, '_appearance_fonts'):
            app._appearance_fonts = _FontChoices(app)
        self._fonts = app._appearance_fonts
        super().__init__(store, parent, scope=scope, validator=validate)
        self._fonts.ready.connect(self._finish_code_fonts)
        self.sections.currentChanged.connect(self._show_section)

    def _build(self):
        self.fields.clear()
        self.resets.clear()
        self.font_previews.clear()
        self._keys = {}
        for section, key in self.original:
            if (section, key) in self.defaults and not key.endswith('_choices_list-str'):
                self._keys.setdefault(section, []).append(key)

        labels = {'WheelNavigation': 'Wheel navigation', 'FileBrowser': 'File browser'}
        with qt.QSignalBlocker(self.sections):
            while self.sections.count():
                page = self.sections.widget(0)
                self.sections.removeTab(0)
                page.deleteLater()
            for section in self._keys:
                page = qt.resizable_scroll_area()
                page.setProperty('section', section)
                self.sections.addTab(page, labels.get(section, section))
        self._show_section(self.sections.currentIndex())

    def _show_section(self, index):
        page = self.sections.widget(index)
        if page is None or page.widget() is not None:
            return
        section = page.property('section')
        body = qt.QWidget()
        form = qt.QFormLayout(body)
        form.setFieldGrowthPolicy(qt.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(qt.QFormLayout.RowWrapPolicy.WrapLongRows)
        # Keep Automatic and the current family until a picker is used.
        families = []
        self.building = True
        try:
            for key in self._keys[section]:
                identity = section, key
                value = self.original[identity]
                control, label, families = self._field_control(identity, value, families)
                if section == 'Styling' and key.endswith('font_family_str'):
                    control.setSizeAdjustPolicy(qt.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                    control.setMinimumContentsLength(12)
                    control.setItemDelegate(_FamilyPreview(control))
                    control.installEventFilter(self)
                self._add_field_row(form, identity, value, label, control)
            page.setWidget(body)
        finally:
            self.building = False
        if section == 'Styling':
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
        for section, keys in self._keys.items():
            for key in keys:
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


class AppearanceSettingsPanel(ConfigurationPanel):
    """The Appearance & shared controls category."""

    layered_editor = _AppearanceEditor

    def __init__(self, parent=None, *, layered=False, scope='application'):
        super().__init__([settings_path()], parent, layered=layered, scope=scope, scoped=not layered)
        from desktop.shell.snow import CONFIG, FIELD
        self._snow_store = settings_store(CONFIG)
        from commonUtils.ui.settings.forms import reset_button
        self.snow_choice = qt.QCheckBox('Seasonal snow')
        self.snow_choice.setToolTip('Falling snow from December 15 to January 2. Off in high-contrast mode.')
        self.snow_status = qt.QLabel()
        self.snow_status.setWordWrap(True)
        self._snow_field = FIELD
        self.snow_reset = reset_button('Seasonal snow', stored=self._snow_stored, reset=self._reset_snow,
                                       on_error=lambda error: self.snow_status.setText(str(error)))
        snow_row = qt.QHBoxLayout()
        snow_row.addWidget(self.snow_choice)
        snow_row.addWidget(self.snow_reset)
        snow_row.addStretch()
        self.layout().insertWidget(0, self.snow_status)
        self.layout().insertLayout(0, snow_row)
        self._load_snow()
        self.snow_choice.toggled.connect(self._save_snow)
        if layered:
            return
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

    def _load_snow(self):
        with qt.QSignalBlocker(self.snow_choice):
            self.snow_choice.setChecked(self._snow_store.safe_values(self.scope).get(self._snow_field, 'true').lower() == 'true')
        self.snow_reset.refresh()

    def _snow_stored(self):
        # Personal settings store a choice as an override of the software default.
        return self.scope == 'personal' and self._snow_field in self._snow_store.overrides()

    def _reset_snow(self):
        self._snow_store.save({self._snow_field: None}, scope='personal')
        self.snow_status.setText('')
        self._load_snow()

    def _save_snow(self, enabled):
        try:
            self._snow_store.save({self._snow_field: str(enabled).lower()}, scope=self.scope)
            self.snow_status.setText('')
            self.snow_reset.refresh()
        except (OSError, ValueError) as error:
            self._load_snow()
            self.snow_status.setText(str(error))

    def set_scope(self, scope):
        super().set_scope(scope)
        self.scope = scope
        if hasattr(self, 'snow_choice'):
            self._load_snow()

    def _appearance_changed(self, index):
        from commonUtils.ui.appearance.theme import apply_theme
        apply_theme(mode=self.theme_mode.itemData(index))
