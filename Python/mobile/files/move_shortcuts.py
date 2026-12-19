"""Bind file move commands to the native listing that owns keyboard focus."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from weakref import ref

from commonUtils.ui.native.key_commands import KeyCommand, binding_for, focus, focused, install as install_commands

__all__ = ('COMMANDS', 'binding_for', 'focus', 'focused', 'install')

# ⌘X / ⌘V on iOS and Ctrl+X / Ctrl+V on Android; the action is the key.
COMMANDS = (KeyCommand('x', 'Cut files'), KeyCommand('v', 'Paste move here'))


def install(browser, invoke):
    owner = ref(browser)

    def dispatch(key):
        current = owner()
        return current is not None and not current.closed and invoke(current, key)

    browser.file_key_dispatch = dispatch
    # One iOS responder stays on the retained browser when rows, tiles or the
    # empty state replace each other. Only the listing can give it focus.
    listings = (browser.native_list, browser._tile_scroll, browser.empty_label)
    return install_commands(browser.widget, listings, COMMANDS, dispatch, click_focus=(browser.empty_label,))
