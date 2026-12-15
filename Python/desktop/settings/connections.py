"""Settings → Connections: cloud credentials, servers and reMarkable on one page."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from feature_registry.application import registry

# Tab key, title and the features of which at least one must be on.
SECTIONS = (
    ('cloud', 'Cloud credentials', ('rclone',)),
    ('servers', 'Servers', ('rclone',)),
    ('remarkable', 'reMarkable', ('notebooks',)),
)
REQUIRED_FEATURES = tuple(sorted({name for *_, names in SECTIONS for name in names}))


def available_sections(enabled=None):
    if enabled is None:
        enabled = {state.name for state in registry.get_feature_states() if state.enabled}
    return tuple((key, title) for key, title, names in SECTIONS if enabled & set(names))


class ConnectionsPanel(qt.QWidget):
    """One tab per connection type whose feature is on; tabs are built when first shown."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = qt.QTabWidget()
        self.tabs.setAccessibleName('Connections')
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs, 1)
        self.sections = {}
        self.refresh()

    def refresh(self):
        current = self.current_key()
        wanted = available_sections()
        if [key for key, _ in wanted] != list(self.sections):
            with qt.QSignalBlocker(self.tabs):
                self.tabs.clear()
                for key, title in wanted:
                    panel = self.sections.get(key) or self._create(key)
                    self.sections[key] = panel
                    self.tabs.addTab(panel, title)
                for key in set(self.sections) - {key for key, _ in wanted}:
                    self.sections.pop(key).deleteLater()
        if current in self.sections:
            self.show_section(current)
        for panel in self.sections.values():
            refresh = getattr(panel, 'refresh', None)
            if callable(refresh):
                refresh()

    def _create(self, key):
        from desktop.settings import accounts
        return {'cloud': accounts.CloudCredentialsPanel, 'servers': accounts.ServersPanel,
                'remarkable': accounts.RemarkablePanel}[key](self)

    def current_key(self):
        widget = self.tabs.currentWidget()
        return next((key for key, panel in self.sections.items() if panel is widget), None)

    def show_section(self, key):
        panel = self.sections.get(key)
        if panel is not None:
            self.tabs.setCurrentWidget(panel)
        return panel

    def can_close(self):
        return all(getattr(panel, 'can_close', lambda: True)() for panel in self.sections.values())
