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
        self._retiring = {}
        self.refresh()

    def refresh(self):
        current = self.current_key()
        wanted = available_sections()
        if [key for key, _ in wanted] != list(self.sections):
            with qt.QSignalBlocker(self.tabs):
                self.tabs.clear()
                previous, self.sections = self.sections, {}
                for key, title in wanted:
                    panel = previous.pop(key, None) or self._retiring.pop(key, None) or self._create(key)
                    self.sections[key] = panel
                    self.tabs.addTab(panel, title)
                # Removing a tab must not destroy a credential scan's running QThread.
                self._retiring.update(previous)
                self._release_idle_sections()
        if current in self.sections:
            self.show_section(current)
        for panel in self.sections.values():
            refresh = getattr(panel, 'refresh', None)
            if callable(refresh):
                refresh()

    def _create(self, key):
        from desktop.settings import accounts
        panel = {'cloud': accounts.CloudCredentialsPanel, 'servers': accounts.ServersPanel,
                 'remarkable': accounts.RemarkablePanel}[key](self)
        if key == 'cloud':
            panel.idle.connect(self._release_idle_sections)
        return panel

    def current_key(self):
        widget = self.tabs.currentWidget()
        return next((key for key, panel in self.sections.items() if panel is widget), None)

    def show_section(self, key):
        panel = self.sections.get(key)
        if panel is not None:
            self.tabs.setCurrentWidget(panel)
        return panel

    def _release_idle_sections(self):
        for key, panel in tuple(self._retiring.items()):
            if getattr(panel, 'can_close', lambda: True)():
                self._retiring.pop(key).deleteLater()

    def can_close(self):
        self._release_idle_sections()
        return not self._retiring and all(getattr(panel, 'can_close', lambda: True)()
                                          for panel in self.sections.values())
