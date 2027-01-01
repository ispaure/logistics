"""Persistent desktop skin choices and their settings controls."""

from pathlib import Path

from commonUtils.ui import pyside as qt
from feature_registry.settings import settings_store
from services.skins import media
from services.skins.profile import CONTRAST, GHOST, REFRESH, SIMULATE


CONFIG = Path(__file__).resolve().parents[2] / 'configFile.ini'
SECTION = 'Appearance'
MEDIA_LABELS = {'thumbnail': 'Thumbnails', 'image': 'Images and pages', 'video': 'Supported video'}


def apply_saved():
    saved = settings_store(CONFIG).safe_values()
    media.configure(media.MediaPreferences.read(lambda key, default: saved.get((SECTION, key), default)))
    from ui_toolkit.qt.skin_appearance import apply
    apply()


class SkinPreferences(qt.QWidget):
    def __init__(self, scope):
        super().__init__()
        self.scope = scope
        self.store = settings_store(CONFIG)
        self.fields = {}
        self.status = qt.QLabel()
        self.status.setWordWrap(True)
        self.status.hide()
        self.form = qt.QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        controls = {CONTRAST: ('High Contrast', 'Use strong outlines and readable selection colors.'),
                    SIMULATE: ('Simulate E Ink', 'Use gray paper and simulated color media.'),
                    REFRESH: ('Simulate refresh', 'Show a subtle pulse after scrolling or turning pages.'),
                    GHOST: ('Simulate ghosting in web views', 'Leave a faint edge after moving document content.')}
        for key, (label, help_text) in controls.items():
            switch = qt.QCheckBox(label)
            switch.setToolTip(help_text)
            self.fields[key] = switch
            self.form.addRow(switch)
            switch.toggled.connect(lambda _, field=key: self._save(field))
        for role in media.MEDIA_ROLES:
            key = f'media_{role}_str'
            choice = qt.QComboBox()
            choice.setAccessibleName(MEDIA_LABELS[role])
            for value, label in media.TREATMENT_LABELS.items():
                choice.addItem(label, value)
            self.fields[key] = choice
            self.form.addRow(MEDIA_LABELS[role], choice)
            choice.currentIndexChanged.connect(lambda _, field=key: self._save(field))
        self.form.addRow(self.status)
        self.load()

    def load(self):
        saved = self.store.safe_values(self.scope)
        preferences = media.MediaPreferences.read(lambda key, default: saved.get((SECTION, key), default))
        profile = preferences.profile
        for key, value in ((CONTRAST, profile.high_contrast), (SIMULATE, profile.simulation_requested),
                           (REFRESH, profile.refresh_requested), (GHOST, profile.ghost_requested)):
            with qt.QSignalBlocker(self.fields[key]):
                self.fields[key].setChecked(value)
        self.fields[SIMULATE].setEnabled(profile.high_contrast)
        self.fields[REFRESH].setEnabled(profile.simulate)
        self.fields[GHOST].setEnabled(profile.simulate)
        for role in media.MEDIA_ROLES:
            choice = self.fields[f'media_{role}_str']
            with qt.QSignalBlocker(choice):
                choice.setCurrentIndex(choice.findData(getattr(preferences, role)))

    def _save(self, key):
        control = self.fields[key]
        if key == CONTRAST:
            value = 'high-contrast' if control.isChecked() else 'standard'
        elif key in (SIMULATE, REFRESH, GHOST):
            value = str(control.isChecked()).lower()
        else:
            value = control.currentData()
        try:
            self.store.save({(SECTION, key): value}, scope=self.scope)
        except (OSError, ValueError) as error:
            self.load()
            self.status.setText(str(error))
            self.status.show()
        else:
            self.status.hide()
            self.load()
            apply_saved()
