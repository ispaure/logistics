"""Application-session visibility of desktop workspace locations."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt


class WorkspaceVisibility(qt.QObject):
    changed = qt.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.show_legacy = False

    def set_show_legacy(self, value):
        value = bool(value)
        if self.show_legacy != value:
            self.show_legacy = value
            self.changed.emit()

    # Every desktop list of locations asks these instead of testing names itself;
    # see services.folders.legacy for the rule and its keyword names.
    def visible(self, **names):
        from services.folders import legacy
        return legacy.visible(self.show_legacy, **names)

    def filter(self, items, **keys):
        from services.folders import legacy
        return legacy.filter_visible(items, self.show_legacy, **keys)


def workspace_visibility():
    app = qt.QApplication.instance()
    state = getattr(app, '_logistics_workspace_visibility', None)
    if state is None:
        state = WorkspaceVisibility(app)
        app._logistics_workspace_visibility = state
    return state
