"""Persistent desktop skin choices and their settings controls."""

from pathlib import Path

from commonUtils.ui import pyside as qt
from feature_registry.settings import settings_store
from services.skins import media


CONFIG = Path(__file__).resolve().parents[2] / 'configFile.ini'
SECTION = 'Appearance'
MEDIA_LABELS = {'thumbnail': 'Thumbnails', 'image': 'Images and pages', 'video': 'Supported video'}


def apply_saved():
    saved = settings_store(CONFIG).safe_values()
    media.configure(media.MediaPreferences.read(lambda key, default: saved.get((SECTION, key), default)))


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
        for role in media.MEDIA_ROLES:
            choice = self.fields[f'media_{role}_str']
            with qt.QSignalBlocker(choice):
                choice.setCurrentIndex(choice.findData(getattr(preferences, role)))

    def _save(self, key):
        try:
            self.store.save({(SECTION, key): self.fields[key].currentData()}, scope=self.scope)
        except (OSError, ValueError) as error:
            self.load()
            self.status.setText(str(error))
            self.status.show()
        else:
            self.status.hide()
            apply_saved()
