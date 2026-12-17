"""Retained text, actions and Save As name policy for the native destination forms.

Folder paths remain provider-owned.
"""

from pathlib import PurePosixPath
from weakref import ref

import toga
from toga.style import Pack
from toga.style.pack import COLUMN, END, NONE, ROW

from commonUtils.formats.code_syntax import SOURCE_EXTENSIONS
from commonUtils.runtime.resources.paths import resource_name
from commonUtils.ui.native.adaptive import allocated_width
from commonUtils.ui.native.forms import FittedLabel, fit_text, wrap_text

from ...ui.appearance.controls import action_button
from ...ui.appearance.surfaces import surface
from ...ui.control_icons import icon_button
from ...ui.metrics import (BODY_TEXT, CAPTION_TEXT, CONTROL_TEXT, DESTINATION_GAP,
                         DESTINATION_PADDING, DESTINATION_TITLE_TEXT, TOUCH_TARGET)


def save_filename(name, source_name, *, extensions=SOURCE_EXTENSIONS):
    """Validate one Save As child name, inheriting or defaulting its suffix."""
    name = resource_name(name)
    if not name.strip() or name.endswith('.'):
        raise ValueError('Choose a nonblank name without a trailing dot.')
    suffix = PurePosixPath(name).suffix
    if not suffix:
        source_suffix = PurePosixPath(source_name).suffix
        name += source_suffix if source_suffix.lower() in extensions else '.txt'
    elif suffix.lower() not in extensions:
        if extensions == ('.rmdoc',):
            raise ValueError('Choose a notebook filename ending in .rmdoc.')
        raise ValueError('Choose a supported text, source or configuration extension.')
    return name


def destination_label(text='', *, title=False, status=False):
    size = DESTINATION_TITLE_TEXT if title else CAPTION_TEXT if status else BODY_TEXT
    return surface(FittedLabel(text, style=Pack(font_size=size)), radius=0,
                   background='transparent', foreground='muted' if status else 'text')


def destination_button(text, on_press, *, primary=False, enabled=True, flex=0):
    return action_button(toga.Button(text, on_press=on_press, enabled=enabled,
        style=Pack(font_size=CONTROL_TEXT, height=TOUCH_TARGET, flex=flex)), secondary=not primary)


def drawer_prompt_content(dialog, finish, width):
    from services.mobile_prompts import Role

    content = toga.Box(style=Pack(direction=COLUMN, gap=DESTINATION_GAP, margin=DESTINATION_PADDING))
    content.add(destination_label(dialog.title, title=True), destination_label(dialog.message))
    for action in dialog.actions:
        def select(widget, value=action.id, **kwargs):
            finish(value)
        control = toga.Button(action.label, on_press=select, style=Pack(font_size=CONTROL_TEXT, height=TOUCH_TARGET))
        if action.role is Role.DESTRUCTIVE or action.role is Role.CANCEL or action.id == dialog.preferred:
            action_button(control, destructive=action.role is Role.DESTRUCTIVE, secondary=action.role is Role.CANCEL)
        else:
            surface(control, radius=8, background='transparent', foreground='text')
        content.add(control)
    for control in content.children:
        fit_destination_text(control, width - 2 * DESTINATION_PADDING)
    return content


def fit_destination_text(control, width):
    impl = control._impl
    android = type(impl).__module__.startswith('toga_android.')
    if android and isinstance(control, toga.Button):
        fit_android_action(control, width)
        return
    if android:
        # Toga's Android SP size can grow independently of the Pack viewport.
        text_size = impl.scale_out(impl.native.getTextSize())
        width /= max(1, text_size / control.style.font_size)
    fit_text(control, width)


def fit_android_action(control, width):
    impl, current = control._impl, control.text
    native = impl.native
    if current != getattr(control, '_destination_rendered', None):
        control._destination_text = current
    source = control._destination_text
    width = max(24, impl.scale_in(width) - native.getCompoundPaddingLeft() - native.getCompoundPaddingRight())
    line_height = native.getLineHeight()
    key = (source, width, native.getTextSize(), line_height)
    if getattr(control, '_destination_fit', None) == key and current == control._destination_rendered:
        return
    rendered = wrap_text(source, width, native.getPaint().measureText)
    rendered_lines = len(rendered.split('\n'))
    native.setSingleLine(False)
    native.setMaxLines(rendered_lines)
    if rendered != current:
        impl.set_text(rendered)
        control.refresh()
    control.style.height = max(TOUCH_TARGET, int(impl.scale_out(line_height) * rendered_lines) + 20)
    control._destination_fit, control._destination_rendered = key, rendered


class DestinationActions(toga.Box):
    """Lay out the same controls again when the available width changes."""

    def __init__(self, *buttons, inset=0):
        super().__init__(children=buttons, style=Pack(direction=ROW,
            gap=DESTINATION_GAP, margin_left=inset, margin_right=inset, margin_bottom=inset))

    def fit(self, width):
        buttons = [button for button in self.children if button.style.display != 'none']
        if not buttons:
            return
        width -= self.style.margin_left + self.style.margin_right
        if self.style.direction == ROW:
            width = (width - DESTINATION_GAP * (len(buttons) - 1)) / len(buttons)
        for button in buttons:
            fit_destination_text(button, width)


class DestinationMessage(toga.Box):
    """An empty status takes no space in the destination form."""

    def __init__(self, width):
        self.label = destination_label(status=True)
        self.label.style.margin_top = DESTINATION_GAP
        super().__init__(style=Pack(direction=COLUMN))
        self.on_change = None
        self.fit(width)

    def fit(self, width):
        fit_destination_text(self.label, max(24, width - 2 * DESTINATION_PADDING))

    @property
    def value(self):
        return getattr(self.label, '_settings_source_text', self.label.text)

    @value.setter
    def value(self, message):
        self.label.text = message
        if message and not self.children:
            self.add(self.label)
        elif not message and self.children:
            self.remove(self.label)
        else:
            return
        if self.on_change is not None:
            # Owners may collapse the surrounding form while it is empty.
            self.on_change()


class FolderDestinationPanel(toga.Box):
    """Compose a pane around an already-owned folder browser."""

    def __init__(self, title, browser, *, primary, submit, parent, cancel, back=None, file_choice=False):
        self.heading = destination_label(title, title=True)
        self.location = destination_label()
        self.location.style.flex = 1
        self.parent_button = icon_button('up', 'Parent folder', on_press=parent, enabled=False)
        browser.navigation_controls.remove(browser.search_button)
        browser.widget.remove(browser.navigation_controls)
        location_row = toga.Box(children=[self.parent_button, self.location, browser.search_button],
                                style=Pack(direction=ROW, align_items='center', gap=DESTINATION_GAP))
        surface(browser.empty_label, radius=0, background='transparent', foreground='muted')
        self.status = DestinationMessage(0)
        self.file_choice = file_choice
        self._native_bounds = None
        listing = browser.scroll_container()
        if file_choice:
            from ...ui.scroll_edges import fill_bottom

            self.heading.style.flex = 1
            self.primary = destination_button(primary, submit, primary=True, enabled=False)
            self.cancel = icon_button('close', 'Cancel', on_press=cancel)
            self.back = None
            self.actions = toga.Box(children=[self.cancel, self.heading, self.primary],
                                    style=Pack(direction=ROW, align_items='center', gap=8))
            self.toolbar = toga.Box(children=[self.actions, location_row, self.status],
                                     style=Pack(direction=COLUMN, gap=DESTINATION_GAP, margin=8, margin_bottom=0))
            super().__init__(children=[self.toolbar, listing], style=Pack(direction=COLUMN, flex=1))
            surface(self, radius=0, background='window')
            # The title/actions stay above the list, so its rows reach the home indicator.
            fill_bottom(self, browser.native_list)
            if type(self._impl).__module__.startswith(('toga_android.', 'toga_iOS.')):
                self._watch_allocation()
            return
        self.primary = destination_button(primary, submit, primary=True, enabled=False, flex=1)
        self.cancel = destination_button('Cancel', cancel, flex=1)
        self.back = destination_button('Back to name', back, flex=1) if back else None
        self.actions = (DestinationActions(self.cancel, self.primary) if self.back is None
                        else DestinationActions(self.cancel, self.back))
        footer = (self.actions,) if self.back is None else (self.primary, self.actions)
        if self.back is not None:
            self.primary.style.flex = 0
        self.body = toga.Box(children=[self.heading, location_row, listing],
                             style=Pack(direction=COLUMN, flex=1, gap=DESTINATION_GAP))
        self.footer = toga.Box(children=[self.status, *footer],
                               style=Pack(direction=COLUMN, justify_content=END, gap=DESTINATION_GAP))
        super().__init__(children=[self.body, self.footer],
            style=Pack(direction=COLUMN, flex=1, gap=DESTINATION_GAP, margin=DESTINATION_PADDING))
        surface(self, radius=0, background='window')
        if type(self._impl).__module__.startswith(('toga_android.', 'toga_iOS.')):
            self._watch_allocation()

    def _watch_allocation(self):
        implementation = self._impl
        set_bounds = type(implementation).set_bounds
        panel, target = ref(self), ref(implementation)

        def resize(x, y, width, height):
            set_bounds(target(), x, y, width, height)
            owner = panel()
            bounds = width, height
            if (owner is not None and owner.app is not None and width > 0 and height > 0
                    and bounds != owner._native_bounds):
                owner._native_bounds = bounds
                owner.app.loop.call_soon(owner.fit, width)

        implementation.set_bounds = resize

    def fit(self, width, height=None):
        if height is None and self._native_bounds is not None:
            width, height = self._native_bounds
        elif height is None:
            width = allocated_width(self, width) - 2 * DESTINATION_PADDING
        if self.window is not None:
            window_height = self.window.size.height
            height = min(height, window_height) if height is not None else window_height
        available = max(24, width)
        if self.file_choice:
            available = max(24, available - 16)
            action_width = min(max(84, int(available * .35)), 144)
            self.primary.style.width = action_width
            fit_destination_text(self.primary, action_width)
            fit_destination_text(self.heading, max(24, available - action_width - TOUCH_TARGET - 16))
            fit_destination_text(self.location, max(24, available - 2 * (TOUCH_TARGET + DESTINATION_GAP)))
            self.status.fit(available)
            return
        compact = height is not None and height < 360 and available >= 340
        actions_width = int(available * .4) if compact else available
        body_width = available - actions_width - DESTINATION_GAP if compact else available
        direction, footer_width = (ROW, actions_width) if compact else (COLUMN, NONE)
        if self.style.direction != direction:
            self.style.direction = direction
        if self.footer.style.width != footer_width:
            self.footer.style.width = footer_width
        fit_destination_text(self.heading, body_width)
        fit_destination_text(self.location, body_width - 2 * (TOUCH_TARGET + DESTINATION_GAP))
        self.status.fit(actions_width + 2 * DESTINATION_PADDING)
        if self.back is not None:
            fit_destination_text(self.primary, actions_width)
        self.actions.fit(actions_width)
