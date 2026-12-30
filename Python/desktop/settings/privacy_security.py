"""Privacy & Security settings for Qt desktop."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt

from ui_toolkit.qt.documents.protection.clipboard import CONFIG, FIELD
from feature_registry.settings import settings_store
from services.clipboard_policy import DESCRIPTION, LABEL
from .configuration import page_heading


class PrivacyPanel(qt.QWidget):
    def __init__(self, parent=None, *, scope):
        super().__init__(parent)
        self.scope = scope
        self.store = settings_store(CONFIG)
        layout = qt.QVBoxLayout(self)
        layout.addWidget(page_heading('Privacy & Security'))
        from commonUtils.ui.settings.forms import reset_button
        self.choice = qt.QCheckBox(LABEL)
        self.reset = reset_button(LABEL, stored=self.stored, reset=self.use_default,
                                  on_error=lambda error: self.status.setText(str(error)))
        description = qt.QLabel(DESCRIPTION + ' File browser transfers still work. Changes save immediately.')
        description.setWordWrap(True)
        self.status = qt.QLabel()
        self.status.setWordWrap(True)
        row = qt.QHBoxLayout()
        row.addWidget(self.choice)
        row.addWidget(self.reset)
        row.addStretch()
        layout.addLayout(row)
        layout.addWidget(description)
        layout.addWidget(self.status)
        layout.addStretch()
        self.reload()
        self.choice.toggled.connect(self.save)

    def set_scope(self, scope):
        self.scope = scope
        self.reload()

    def reload(self):
        with qt.QSignalBlocker(self.choice):
            self.choice.setChecked(self.store.safe_values(self.scope).get(FIELD, 'false').lower() == 'true')
        self.reset.refresh()

    def stored(self):
        # Personal settings store a choice as an override of the software default.
        return self.scope == 'personal' and FIELD in self.store.overrides()

    def use_default(self):
        self.store.save({FIELD: None}, scope='personal')
        self.status.clear()
        self.reload()

    def save(self, enabled):
        try:
            self.store.save({FIELD: str(enabled).lower()}, scope=self.scope)
            self.status.clear()
            self.reset.refresh()
        except (OSError, ValueError) as error:
            self.reload()
            self.status.setText(str(error))
