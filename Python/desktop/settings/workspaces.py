"""Application-session workspace visibility and its Settings panel."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from .appearance import InterfaceSettingsPanel
from ui_toolkit.qt.workspace_visibility import workspace_visibility


class WorkspaceSettingsPanel(InterfaceSettingsPanel):
    def __init__(self, parent=None, *, scope='personal'):
        super().__init__(parent, scope=scope, title='Workspaces & menus', sections=('Menus',),
                         description='The sidebar setting applies the next time you open a workspace.')
        self.visibility = workspace_visibility()
        session = qt.QGroupBox('This session')
        layout = qt.QVBoxLayout(session)
        self.show_legacy_choice = qt.QCheckBox('Show Legacy')
        self.show_legacy_choice.setChecked(self.visibility.show_legacy)
        self.show_legacy_choice.toggled.connect(self.visibility.set_show_legacy)
        self.visibility.changed.connect(self._sync)
        layout.addWidget(self.show_legacy_choice)
        description = qt.QLabel(
            'Show older workspaces and credentials named Legacy. Resets when the app closes.')
        description.setWordWrap(True)
        layout.addWidget(description)
        self.layout().addWidget(session)

    def _sync(self):
        with qt.QSignalBlocker(self.show_legacy_choice):
            self.show_legacy_choice.setChecked(self.visibility.show_legacy)
