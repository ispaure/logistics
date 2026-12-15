"""One EPUB Settings page for the category and the reader shortcut."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import sys
from weakref import WeakSet

import toga
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack

from features.reading.epub.reader.mobile.typography import THEMES, font_families
from commonUtils.ui.native.appearance import accessible_name
from ..ui.appearance.surfaces import batch_surfaces, surface
from .forms import SettingsLabel, fit_section, resettable, save_boolean_switch, settings_presentation, switch_row
from .text import text_size


def epub(app, *, from_reader=False):
    status = SettingsLabel('') if from_reader else app.settings_status
    box = text_size(app, 'EPUB', 'epub_font_size', register=not from_reader, status=status)
    values = app.preferences.values

    def sync_category():
        if from_reader:
            # Settings → Features → Books & Comics may be open in another tab.
            for section in list(app.__dict__.get('_epub_settings_sections', ())):
                section._settings_on_open()

    def sync(control, value):
        handler = control.on_change
        control.on_change = None
        try:
            control.value = value
        finally:
            control.on_change = handler

    def add(label, key, control, decode=str, encode=str):
        accessible_name(control, label)

        def save(widget, **kwargs):
            try:
                value = encode(widget.value)
                if value != app.preferences.values[key]:
                    app.preferences.save(**{key: value})
                    sync_category()
            except (ValueError, OSError) as error:
                status.text = str(error)
                if isinstance(control, toga.Selection) or isinstance(error, OSError):
                    sync(control, decode(app.preferences.values[key]))
                return
            status.text = ''

        control.on_change = save
        resettable(app, control, key, title=label, status=status, value=decode)
        box.add(SettingsLabel(label, style=Pack(font_weight='bold')), control)
        updates[key] = (control, decode)

    def select(label, key, items):
        add(label, key, toga.Selection(items=list(items), value=values[key], style=Pack(height=BUTTON_HEIGHT)))

    def whole(value):
        if value is None or value != int(value):
            raise ValueError('Enter a whole number.')
        return str(int(value))

    updates = {'epub_font_size': (box.font_choice, str),
               'epub_justify': (box.justify_choice, lambda value: value == 'true')}
    select('Reading font', 'reading_font', sorted(set(font_families()) | {values['reading_font']}, key=str.casefold))
    add('Line spacing (%)', 'line_spacing', toga.NumberInput(min=100, max=220, step=5,
        value=int(values['line_spacing']), style=Pack(height=BUTTON_HEIGHT)), int, whole)
    def width(value):
        return 0 if value == 'auto' else int(value)
    add('Maximum width (480–1400, or 0 for automatic)', 'reading_width', toga.NumberInput(min=0, max=1400, step=20,
        value=width(values['reading_width']), style=Pack(height=BUTTON_HEIGHT)), width,
        lambda value: 'auto' if value == 0 else whole(value))
    select('Page margins', 'reading_margin', ('8', '16', '24', '32'))
    select('Theme (system follows device)', 'reading_theme', THEMES)
    box.volume_pages = None
    if sys.platform == 'android':
        key = 'epub_volume_pages'
        switch = box.volume_pages = toga.Switch('Volume buttons turn pages',
            value=values[key] == 'true', style=Pack(height=BUTTON_HEIGHT))

        def save_volume(widget, **kwargs):
            if save_boolean_switch(app.preferences, widget, key, save_volume, status):
                sync_category()
                status.text = ''

        switch.on_change = save_volume
        box.add(switch_row(app, 'Volume buttons turn pages', switch,
            'While reading, volume down turns to the next page and volume up to the previous one.',
            key=key, status=status))
        updates[key] = (switch, lambda value: value == 'true')

    def on_open():
        for key, (control, decode) in updates.items():
            value = decode(app.preferences.values[key])
            if control.value != value:
                sync(control, value)

    box.epub_controls = {key: control for key, (control, _) in updates.items()}
    box._settings_on_open = on_open
    if from_reader:
        box.add(status)
    else:
        app.__dict__.setdefault('_epub_settings_sections', WeakSet()).add(box)
    return box


def show_from_reader(owner, *, provider=False):
    app = owner.app
    if (owner.cloud_busy if provider else owner.book_busy):
        return False
    destination = owner.presentation_destination
    with batch_surfaces():
        box = epub(app, from_reader=True)
        surface(box, radius=0, background='settings_background', outlined=False, eink_outlined=False)
        settings_presentation(box)
        fit_section(box, app.adaptive.content_width(destination, full=True))
        view = toga.ScrollContainer(horizontal=False, content=box, style=Pack(flex=1))
    route = f"{'private' if provider else 'reader'}:{owner.session.id}:appearance"
    if app.show_view(view, destination=destination, route=route, title='Reading appearance',
                     retain_private=owner if provider else None):
        from ..reading.epub_resume import bridge_for
        owner._epub_return_pending = True
        bridge = bridge_for(owner, provider)
        if bridge is not None:
            bridge.suspend_input()
        return True
    return False
