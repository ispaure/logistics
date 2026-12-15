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
from .configuration import ConfigurationPanel


class AppearanceSettingsPanel(ConfigurationPanel):
    """The Appearance & shared controls category."""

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
