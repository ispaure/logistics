"""Settings → Reset: personal settings, feature choices and saved data & caches."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.typography import point_size, setting_size
from feature_registry.application import registry

def destructive_color(widget):
    """The palette's red for actions that discard choices or data."""
    from services.appearance_palette import DARK, LIGHT
    dark = widget.palette().color(qt.QPalette.ColorRole.Window).lightness() < 128
    return qt.QColor((DARK if dark else LIGHT)['destructive'])


class ResetPanel(qt.QWidget):
    """Tabs for settings and for saved data, so each reset says what it removes."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = qt.QTabWidget()
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs, 1)

        settings = qt.QWidget()
        column = qt.QVBoxLayout(settings)
        title = qt.QLabel('Reset')
        font = title.font(); font.setPointSizeF(point_size(setting_size(font) + 3.75)); font.setBold(True)
        title.setFont(font)
        column.addWidget(title)
        column.addWidget(self._note('Your documents, accounts, workspaces and reading history are kept.'))
        column.addSpacing(8)
        page.reset_personal_button.setStyleSheet(f'color: {destructive_color(self).name()};')
        column.addWidget(page.reset_personal_button, alignment=qt.Qt.AlignmentFlag.AlignLeft)
        column.addWidget(self._note('Every category returns to the software defaults, including which features '
                                    'are on.'))
        self.default_features = qt.QPushButton('Use Default Features')
        self.default_features.clicked.connect(self._default_features)
        column.addSpacing(8)
        column.addWidget(self.default_features, alignment=qt.Qt.AlignmentFlag.AlignLeft)
        column.addWidget(self._note('Only which features are on returns to the software defaults.'))
        self.status = qt.QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(qt.Qt.TextFormat.PlainText)
        column.addWidget(self.status)
        column.addStretch()
        self.tabs.addTab(settings, 'Settings')
        self.saved_data = None
        self.tabs.addTab(qt.QWidget(), 'Saved data && caches')
        self.tabs.currentChanged.connect(self._tab_changed)
        self._unsubscribe = registry.subscribe(lambda: qt.QTimer.singleShot(0, self.refresh))
        self.destroyed.connect(self._unsubscribe)
        self.refresh()

    @staticmethod
    def _note(text):
        label = qt.QLabel(text)
        label.setWordWrap(True)
        label.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
        return label

    def refresh(self):
        personal = self.page.scope_selector.currentData() == 'personal'
        self.default_features.setVisible(personal)
        self.default_features.setEnabled(bool(registry.feature_overrides()))

    def set_scope(self, scope):
        self.refresh()

    def _default_features(self):
        try:
            registry.reset_feature_defaults()
        except Exception as error:
            self.status.setText(str(error))
        else:
            self.status.setText('Features use the software defaults.')
        self.refresh()

    def _tab_changed(self, index):
        if index == 1:
            self.show_saved_data()

    def show_saved_data(self):
        """Build Saved data & caches when first shown; it reads every location."""
        if self.saved_data is None:
            from desktop.settings.saved_data import SavedDataPanel
            self.saved_data = SavedDataPanel(self)
            with qt.QSignalBlocker(self.tabs):
                self.tabs.removeTab(1)
                self.tabs.insertTab(1, self.saved_data, 'Saved data && caches')
        self.tabs.setCurrentWidget(self.saved_data)
        return self.saved_data

    def can_close(self):
        return getattr(self.saved_data, 'can_close', lambda: True)()
