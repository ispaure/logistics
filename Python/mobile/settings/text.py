"""Shared font-size and justification panel for Markdown, Text and EPUB."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import ROW, CENTER
from commonUtils.ui.native.forms import borderless_field, show_reset
from .forms import page, SettingsLabel, switch_row, group_rows, OPTION_FONT_SIZE


def text_size(app, title, key, *, register=True, status=None):
    box = page(title)
    if status is None:
        status = app.settings_status
    from ..ui.control_icons import icon_button
    box.add(SettingsLabel('Text size', style=Pack(font_weight='bold')))
    choice = toga.Selection(items=[str(size) for size in range(12, 33)],
        value=app.preferences.values[key], style=Pack(height=BUTTON_HEIGHT))
    if register:
        setattr(app, key + '_choice', choice)
    box.font_choice = choice
    def save_size(widget, **kwargs):
        from ..reading.font_scaling import refresh
        if choice.value == app.preferences.values[key]:
            return
        try:
            app.preferences.save(**{key: choice.value})
        except (OSError, ValueError) as error:
            choice.on_change = None
            try:
                choice.value = app.preferences.values[key]
            finally:
                choice.on_change = save_size
            status.text = str(error)
            return
        refresh(app)
        sync()
        status.text = ''
    choice.on_change = save_size

    def sync():
        # The reader's own Appearance page is not registered with the app.
        if choice.value != app.preferences.values[key]:
            choice.on_change = None
            try:
                choice.value = app.preferences.values[key]
            finally:
                choice.on_change = save_size
        show_reset(reset_button, app.preferences.is_set(key))

    def reset(widget, **kwargs):
        from ..reading.font_scaling import refresh
        try:
            app.preferences.reset(key)
        except (OSError, ValueError) as error:
            status.text = str(error)
            return
        refresh(app)
        sync()
        status.text = ''

    choice.style.flex = 1
    choice.style.font_size = OPTION_FONT_SIZE
    borderless_field(choice)
    reset_button = icon_button('reset', f'Reset {title} font size to default', on_press=reset)
    reset_button.style.margin_left = 8
    choice._settings_reset = reset_button
    show_reset(reset_button, app.preferences.is_set(key))
    row = toga.Box(children=[choice, reset_button], style=Pack(direction=ROW, align_items=CENTER))
    row._settings_size_row = True
    group = group_rows([row])
    group._settings_managed_content = True
    box.add(group)
    box.add(SettingsLabel('Pinch while reading to change this size.'))
    if title in {'Markdown', 'EPUB'}:
        justify_key = title.lower() + '_justify'
        justify = toga.Switch('Justify text', value=app.preferences.values[justify_key] == 'true', style=Pack(height=BUTTON_HEIGHT))
        if register:
            setattr(app, justify_key + '_choice', justify)
        box.justify_choice = justify
        box.add(switch_row(app, 'Justify text', justify,
            'Align text to both the left and right edges.'))
        from .forms import save_boolean_switch

        def save_justify(widget, **kwargs):
            from ..reading.font_scaling import refresh
            if save_boolean_switch(app.preferences, widget, justify_key, save_justify, status):
                refresh(app)
                status.text = ''

        justify.on_change = save_justify
    return box
