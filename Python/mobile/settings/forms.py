"""Shared Settings page frames, preference rows and responsive form fitting."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
import sys
from collections.abc import Mapping

import toga
from mobile.ui.metrics import BUTTON_HEIGHT, SECTION_GAP
from toga.style import Pack
from toga.style.pack import COLUMN, ROW, CENTER
from services.build_version import BuildVersion, installed_build


from commonUtils.ui.native import forms as _forms
from commonUtils.ui.native.forms import wrap_text, FittedLabel as SettingsLabel
from commonUtils.ui.native.password_input import PasswordInput
from ..ui.metrics import CONTROL_TEXT, CAPTION_TEXT

OPTION_FONT_SIZE = CONTROL_TEXT
NOTE_FONT_SIZE = CAPTION_TEXT


def page(title):
    """Create the shared titled body for a lazily constructed Settings panel."""
    from .titles import page_title
    box = toga.Box(style=Pack(direction=COLUMN, margin=16))
    box.add(page_title(title))
    return box


def subsection(content, heading=None):
    """Embed a page built by ``page()`` as a headed part of another page.

    The page title becomes a smaller section heading (or ``heading``), so one
    page can hold related settings, such as Appearance → Markdown.
    """
    title = next((child for child in content.children if getattr(child, '_settings_page_title', None)), None)
    if title is not None:
        content.remove(title)
        heading = heading or title._settings_page_title
    content.style.margin = 0
    content.style.margin_top = SECTION_GAP
    if heading:
        content.insert(0, section_heading(heading))
    content._settings_subsection = True
    return content


def section_heading(text):
    label = SettingsLabel(text, style=Pack(font_size=OPTION_FONT_SIZE + 2, font_weight='bold', margin_top=8))
    label._settings_section_heading = text
    return label


def fit_text(control, width):
    if (isinstance(control.parent, PasswordInput) or getattr(control.parent, '_settings_size_row', False)
            or getattr(control, '_settings_icon', False)):
        return  # Fixed-size icons have their own fit and accessible name.
    from ..ui.appearance.controls import list_button
    return _forms.fit_text(control, width, style_button=list_button)


def _label_reserve(section):
    if getattr(section, '_settings_sync_row', False) or getattr(section, '_settings_heading_row', False):
        return sum(child.style.width + child.style.margin_left + child.style.margin_right
                   for child in section.children[1:])
    if getattr(section, '_settings_action_row', False):
        return section.children[1].style.width + 12
    if getattr(section, '_connection_switch_row', False):
        return 72
    if getattr(section, '_settings_switch_row', False):
        switch = section.children[-1]
        # A reset control sits between the title and the switch.
        icons = sum(child.style.width + child.style.margin_left + child.style.margin_right
                    for child in section.children[1:-1])
        return icons + max(64, getattr(switch.intrinsic.width, 'value', switch.intrinsic.width) or 0)
    return None


def fit_section(section, width):
    return _forms.fit_section(section, width, fit=fit_text, reserved_width=_label_reserve)


def disclosure(button):
    if getattr(button, '_settings_disclosure', False):
        return button
    from ..ui.appearance.surfaces import apple_color
    return _forms.disclosure(button, apple_color=apple_color)


def page_button(text, *, destructive=False, **kwargs):
    """Declare navigation independently of the button label or punctuation."""
    button = toga.Button(text, **kwargs)
    button._settings_opens_page = True
    button._settings_destructive = destructive
    return button


def group_rows(rows, *, icon_inset=False):
    from ..ui.appearance.surfaces import outline_card, surface
    def group_surface(widget, **kwargs):
        if isinstance(widget, toga.Selection):
            kwargs['eink_outlined'] = True
        return surface(widget, **kwargs)
    group = _forms.group_rows(rows, surface=group_surface, icon_inset=icon_inset,
                              background='settings_group', separator='settings_separator')
    return outline_card(group)


def resettable(app, control, *keys, title, status=None, **options):
    """Give ``control`` the Settings reset-to-default control (↶) for ``keys``.

    The row shows ↶ while the person has a stored choice, even one equal to
    the default, and keeps its space empty otherwise. Tapping it puts the
    control back at its default through the control's own change handler,
    then removes the stored value. See commonUtils ``PreferenceReset``; pass
    ``value``, or ``is_set`` and ``reset``, for settings stored another way.
    """
    from commonUtils.ui.native.preference_reset import bind_preference
    store = options.pop('store', None) or app.preferences

    def failed(error):
        target = status if status is not None else getattr(app, 'settings_status', None)
        if target is not None:
            target.text = str(error)
    options.setdefault('on_error', failed)
    bind_preference(control, store, *keys, **options)
    control._preference_title = title
    return control


def reset_control(binding, title):
    """The ↶ icon button for a ``PreferenceReset``; hidden with its space kept."""
    from ..ui.control_icons import icon_button
    button = icon_button('reset', f'Reset {title} to default')
    button._settings_icon = True
    return binding.attach(button)


def field_with_reset(control):
    """A field and its trailing ↶ in one row, or the field alone without a binding."""
    binding = getattr(control, '_preference_reset', None)
    if binding is None:
        return control
    control.style.flex = 1
    button = reset_control(binding, getattr(control, '_preference_title', 'this setting'))
    button.style.margin_left = 8
    row = toga.Box(children=[control, button], style=Pack(direction=ROW, align_items=CENTER))
    row._settings_reset_row = True
    return row


def settings_presentation(section):
    """Group related native controls; keep explanations outside the surface."""
    from ..ui.appearance.surfaces import surface
    children = list(section.children)
    for child in children:
        section.remove(child)
    rows = []
    def flush():
        if rows:
            section.add(group_rows(rows))
            rows.clear()
    consumed = set()
    for index, child in enumerate(children):
        if child in consumed:
            continue
        if isinstance(child, toga.Button):
            child.style.height = 52
            child._settings_row = True
            foreground = 'destructive' if getattr(child, '_settings_destructive', False) else 'accent'
            surface(child, radius=0, background='transparent', foreground=foreground,
                    outlined=False, eink_outlined=False)
            if getattr(child, '_settings_opens_page', False):
                disclosure(child)
            rows.append(child)
        elif getattr(child, '_settings_switch_row', False):
            label, *controls = child.children
            for control in controls:
                if not getattr(control, '_settings_icon', False):
                    surface(control, radius=0, background='transparent', outlined=False, eink_outlined=False)
            surface(label, radius=0, background='transparent', foreground='text', outlined=False, eink_outlined=False)
            child.style.margin_bottom = 0
            rows.append(child)
            flush()
            section.children[-1].style.margin_bottom = 6
            note = child._settings_note
            note.style.margin_left = note.style.margin_right = 16
            note.style.margin_bottom = 20
            section.add(note)
        elif isinstance(child, (toga.Selection, toga.NumberInput)):
            child.style.font_size = OPTION_FONT_SIZE
            surface(child, radius=0, background='transparent', outlined=False, eink_outlined=True)
            _forms.borderless_field(child)
            child.style.margin_top = 4
            child.style.margin_bottom = 8
            rows.append(field_with_reset(child))
        elif isinstance(child, toga.Label):
            primary = child.style.font_weight == 'bold' or (index + 1 < len(children) and isinstance(children[index + 1], toga.Selection))
            surface(child, radius=0, background='transparent', foreground='text' if primary else 'muted',
                    outlined=False, eink_outlined=False)
            if primary and child.style.font_weight != 'bold':
                child.style.font_size = OPTION_FONT_SIZE
                child.style.margin_top = 12
                choice = children[index + 1]
                choice.style.font_size = OPTION_FONT_SIZE
                surface(choice, radius=0, background='transparent', outlined=False, eink_outlined=True)
                _forms.borderless_field(choice)
                consumed.add(choice)
                choice.style.margin_top = 4
                choice.style.margin_bottom = 12
                if not hasattr(choice, '_preference_title'):
                    choice._preference_title = child.text
                rows.append(toga.Box(children=[child, field_with_reset(choice)], style=Pack(direction=COLUMN)))
            else:
                flush()
                if child.style.font_weight != 'bold':
                    child.style.font_size = NOTE_FONT_SIZE
                    if section.children and getattr(section.children[-1], '_settings_group', False):
                        section.children[-1].style.margin_bottom = 6
                child.style.margin_left = child.style.margin_right = 12
                child.style.margin_bottom = 12
                section.add(child)
        elif getattr(child, '_settings_managed_content', False):
            flush()
            section.add(child)
        elif getattr(child, '_settings_action_row', False):
            label, button = child.children
            label.style.font_size = OPTION_FONT_SIZE
            surface(label, radius=0, background='transparent', foreground='text', outlined=False, eink_outlined=False)
            surface(button, radius=0, background='transparent', foreground='accent', outlined=False, eink_outlined=False)
            rows.append(child)
        elif isinstance(child, PasswordInput):
            # Preserve the field and eye as one row, rather than recursively
            # treating the composite input as a settings section.
            rows.append(child)
        elif isinstance(child, toga.Box):
            flush()
            settings_presentation(child)
            section.add(child)
    flush()


def connection_note(text):
    from ..ui.appearance.surfaces import surface
    return surface(SettingsLabel(text, style=Pack(font_size=NOTE_FONT_SIZE, margin_bottom=12)),
                   radius=0, background='transparent', foreground='muted', outlined=False, eink_outlined=False)


def credential_package_row(name, status, on_press, *, icon='archive', opens_page=True):
    from ..ui.control_icons import button_icons
    from ..ui.appearance.controls import list_button
    from ..ui.appearance.surfaces import surface
    button = toga.Button(name, on_press=on_press, style=Pack(height=68))
    # Toga's public Button setter drops newlines; retain both lines for fitting.
    button._impl.set_text(name + '\n' + status)
    surface(list_button(button), radius=0, background='transparent', foreground='text', outlined=False)
    button_icons(button, [(icon, '')])
    if opens_page:
        disclosure(button)
    return button


def connection_heading(text):
    from ..ui.appearance.surfaces import surface
    return surface(SettingsLabel(text, style=Pack(font_size=NOTE_FONT_SIZE, font_weight='bold', margin_top=SECTION_GAP, margin_bottom=8)),
                   radius=0, background='transparent', foreground='muted', outlined=False, eink_outlined=False)


def connection_field(title, control):
    label = connection_note(title)
    label.style.margin_bottom = 4
    return toga.Box(children=[label, control], style=Pack(direction=COLUMN, margin_top=8, margin_bottom=8))


def connection_group(rows):
    from ..ui.appearance.surfaces import surface
    from ..ui.appearance.controls import list_button
    from commonUtils.ui.native.appearance import accessible_name
    result = []
    for row in rows:
        if isinstance(row, toga.Button):
            list_button(row)
            surface(row, radius=0, background='transparent', foreground='accent', outlined=False, eink_outlined=False)
        if isinstance(row, toga.Switch):
            title, row.text = row.text, ''
            accessible_name(row, title)
            row.style.flex = 0
            row.style.width = 64
            row = toga.Box(children=[SettingsLabel(title, style=Pack(flex=1, font_size=OPTION_FONT_SIZE)), row],
                           style=Pack(direction=ROW, align_items=CENTER))
            row._connection_switch_row = True
        result.append(row)
    return group_rows(result)


def connection_disclosure(title, children, *, on_toggle=None):
    """Retain form values while advanced controls are out of the layout."""
    from ..ui.appearance.surfaces import surface
    from ..ui.appearance.controls import list_button
    def changed(box):
        parent = box.parent
        while parent is not None:
            if isinstance(parent, ConnectionSettingsPage):
                parent.reflow()
                break
            parent = parent.parent
        if on_toggle is not None:
            on_toggle(box)
    def style(button):
        return surface(list_button(button), radius=0, background='transparent',
                       foreground='accent', outlined=False, eink_outlined=False)
    return _forms.collapsible(title, children, style_button=style, changed=changed)


class ConnectionSettingsPage(toga.ScrollContainer):
    """Grouped connection forms share Settings colours and fit native phone labels."""
    def __init__(self, app, title, subtitle, children):
        from ..ui.appearance.surfaces import surface
        from .titles import page_title
        self.owner = app
        header = [*([page_title(title)] if title else []), *([connection_note(subtitle)] if subtitle else [])]
        self._header = header
        content = toga.Box(children=[*header, *children], style=Pack(direction=COLUMN, margin=20))
        surface(content, radius=0, background='settings_background', outlined=False, eink_outlined=False)
        super().__init__(horizontal=False, content=content, style=Pack(flex=1))
        self.reflow()
        from ..ui.layout_participants import participants
        participants(app).register(('connection-page', title), self,
                                   lambda owner, frame: owner.reflow(), order=10)

    def reflow(self):
        fit_section(self.content, self.owner.adaptive.content_width('settings', margin=0))

    def replace(self, children):
        """Show new rows below the title without navigating (background refreshes)."""
        # iOS moves the title into the bar, so count-based slicing would
        # keep the first old row. Keep the header widgets by identity.
        content = self.content
        for child in tuple(content.children):
            if not any(child is item for item in self._header):
                content.remove(child)
        content.add(*children)
        self.reflow()


def switch_row(app, title, switch, explanation, *, key=None, **reset):
    """A titled switch with its explanation; ``key`` (or ``is_set``/``reset``
    options) adds the ↶ reset-to-default control before the switch."""
    # Keep the switch's native accessible label with a separate visible title.
    switch.text = ''
    switch.style.flex = 0
    switch.style.width = 64
    from commonUtils.ui.native.appearance import accessible_name
    accessible_name(switch, title)
    if key is not None or reset:
        resettable(app, switch, *((key,) if isinstance(key, str) else key or ()), title=title, **reset)
    binding = getattr(switch, '_preference_reset', None)
    icons = []
    if binding is not None:
        button = reset_control(binding, title)
        button.style.margin_right = 4
        icons.append(button)
    row = toga.Box(children=[
        SettingsLabel(title, style=Pack(flex=1, font_size=OPTION_FONT_SIZE)),
        *icons,
        switch,
    ], style=Pack(direction=ROW, align_items=CENTER, margin_bottom=8))
    row._settings_switch_row = True
    row._settings_note = connection_note(explanation)
    return row


class CredentialStorageContent(toga.Box):
    """Whole-card credential choices with a separate, always visible Cancel."""
    def __init__(self, package, saved, finish):
        from features.rclone.credentials.retention import (
            SESSION_TITLE, SESSION_DESCRIPTION, PERSISTENT_TITLE,
            PERSISTENT_DESCRIPTION, SAVED_COPY_NOTE, SHARED_NOTE,
        )
        from ..ui.appearance.surfaces import surface
        from ..ui.appearance.controls import list_button
        from commonUtils.ui.native.appearance import accessible_name
        self.cards = []
        for title, description, value in (
                (SESSION_TITLE, SESSION_DESCRIPTION, False),
                (PERSISTENT_TITLE, PERSISTENT_DESCRIPTION +
                 ' Saved credentials use device-protected encrypted storage.', True)):
            button = toga.Button(title, on_press=lambda widget, choice=value, **kw: finish(choice),
                                 style=Pack(margin_bottom=12, font_size=OPTION_FONT_SIZE))
            # Keep the source for the shared multiline fitting logic.
            button._impl.set_text(title + '\n' + description)
            accessible_name(button, title + '. ' + description)
            surface(list_button(button), radius=12, foreground='text', outlined=True)
            self.cards.append(button)
        self.body = toga.Box(children=[
            SettingsLabel('Keep credentials', style=Pack(font_size=OPTION_FONT_SIZE, font_weight='bold', margin_bottom=12)),
            connection_note(f'How should Logistics keep credentials from {package}? Tap a card to choose.'),
            *self.cards,
            *([connection_note(SAVED_COPY_NOTE)] if saved else []), connection_note(SHARED_NOTE)],
            style=Pack(direction=COLUMN))
        scroll = toga.ScrollContainer(content=self.body, horizontal=False, style=Pack(flex=1))
        self.cancel = surface(toga.Button('Cancel', on_press=lambda widget, **kw: finish(None),
                                         style=Pack(height=BUTTON_HEIGHT, margin_top=12)),
                              radius=8, foreground='text', outlined=True)
        super().__init__(children=[scroll, self.cancel], style=Pack(direction=COLUMN, flex=1, margin=20))
        for widget in (self, self.body, scroll):
            surface(widget, radius=0, background='settings_background', outlined=False, eink_outlined=False)
        self._fitted_width = None

    def reflow(self, width):
        if width > 0 and width != self._fitted_width:
            self._fitted_width = width
            fit_section(self.body, max(24, width - 40))


def save_boolean_switch(preferences, widget, key, handler, status):
    """Save one existing preference and restore its switch without firing a retry."""
    try:
        preferences.save(**{key: 'true' if widget.value else 'false'})
    except (OSError, ValueError) as error:
        widget.on_change = None
        try:
            widget.value = preferences.values[key] == 'true'
        finally:
            widget.on_change = handler
        status.text = str(error)
        return False
    return True
