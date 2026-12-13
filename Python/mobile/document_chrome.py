"""Native bar buttons and the ⋯ menu from an editor's declared document controls.

An editor declares ``services.editor_controls.Control`` values; ``DocumentChrome``
places them with the shared rules and feeds the existing native reader chrome
(``workspace_navigation.sync_reader_toolbar``): Close leads, Save is the
checkmark, up to three document buttons follow, and the rest go to ⋯. The same
declarations become desktop menu commands through ``commands_from``. See
docs/development/architecture/editor-controls.md.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import inspect

from services.editor_controls import MAX_TRAILING, place


class DocumentChrome:
    """Keep a view's native bar buttons and ⋯ menu in step with its controls.

    ``fallback`` opens the menu where the platform cannot attach it natively.
    Buttons are retained per control id, so a native bar keeps its items while
    the controls change; the ⋯ menu is rebuilt only when its entries change.
    """

    def __init__(self, view, app, controls, *, more_label='Document actions', fallback=None,
                 max_trailing=MAX_TRAILING, icon_button=None, menu=None):
        if icon_button is None:
            from .control_icons import icon_button
        if menu is None:
            from .action_menu import FeatureCommands as menu
        self.view, self.app, self.fallback = view, app, fallback or (lambda: None)
        self.max_trailing, self.more_label = max_trailing, more_label
        self._icon_button, self._menu_type = icon_button, menu
        self.buttons, self.menu, self._overflow, self.more = {}, None, None, None
        self.placement, self.trailing = None, []
        self.update(controls)

    def button(self, control):
        button = self.buttons.get(control.id)
        if button is None:
            button = self.buttons[control.id] = self._icon_button(
                control.icon or control.id, control.label, on_press=self._press(control))
        button.enabled = control.enabled
        if control.group:
            button._toolbar_group = control.group
        return button

    @staticmethod
    def _press(control):
        # Toga runs an async handler on its loop; a plain action simply runs inside it.
        async def press(widget=None, **kwargs):
            if control.run is not None:
                result = control.run()
                if inspect.isawaitable(result):
                    await result
        return press

    def update(self, controls):
        """Place ``controls`` again; return whether the native bar's buttons changed."""
        placement = place(tuple(controls), touch=True, max_trailing=self.max_trailing)
        before = list(self.trailing), getattr(self.view, '_reader_close_button', None)
        self.placement = placement
        # Buttons are made in bar order: Close, the trailing buttons, then ⋯.
        if placement.leading:
            self.view._reader_close_button = self.button(placement.leading[0])
        self.trailing = [self.button(control) for control in placement.trailing]
        entries = tuple((control.id, control.label) for control in placement.overflow)
        if entries != self._overflow:
            self._overflow = entries
            if self.menu is not None:
                self.menu.dispose()
            if placement.overflow and self.more is None:
                self.more = self._icon_button('more', self.more_label)
            self.menu = (self._menu_type(self.more, self.app, [(c.label, c.run) for c in placement.overflow],
                                         self.fallback) if placement.overflow else None)
        if self.menu is not None:
            self.trailing.append(self.more)
        self.view._native_reader_buttons = lambda: list(self.trailing)
        return (list(self.trailing), getattr(self.view, '_reader_close_button', None)) != before

    def dispose(self):
        if self.menu is not None:
            self.menu.dispose()
            self.menu = None
