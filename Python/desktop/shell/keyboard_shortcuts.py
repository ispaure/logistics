"""Route application-wide macOS hardware aliases through normal Qt shortcuts."""

import sys

from commonUtils.ui import pyside as qt
from services.documents.keymap import qt_aliases


class MacKeyboardAliases(qt.QObject):
    def __init__(self, app):
        super().__init__(app)
        self.aliases = {qt.QKeySequence(original)[0].toCombined(): qt.QKeySequence(target)[0]
                        for original, target in qt_aliases('desktop')}

    def eventFilter(self, receiver, event):
        if event.type() != qt.QEvent.Type.KeyPress:
            return False
        binding = self.aliases.get(event.keyCombination().toCombined())
        if binding is None:
            return False
        substitute = qt.QKeyEvent(event.type(), binding.key(), binding.keyboardModifiers(), event.text(),
                                  event.isAutoRepeat(), event.count())
        qt.QCoreApplication.sendEvent(receiver, substitute)
        # Qt can dispatch the replacement to a shortcut without accepting the
        # key event itself. Consume the original so parent widgets never replay it.
        return True


def install(app):
    if sys.platform == 'darwin' and not hasattr(app, '_logistics_mac_keyboard_aliases'):
        app._logistics_mac_keyboard_aliases = MacKeyboardAliases(app)
        app.installEventFilter(app._logistics_mac_keyboard_aliases)
