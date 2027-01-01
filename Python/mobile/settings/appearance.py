"""Settings → Appearance: skin, media, accent and seasonal snow."""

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
from commonUtils.ui.native.appearance import accessible_name
from services.skins import media
from services.skins.profile import CONTRAST, GHOST, REFRESH, SIMULATE
from .forms import SettingsLabel, page, resettable, save_boolean_switch, section_heading, subsection, switch_row


def appearance(app):
    box = page('Appearance')
    from .accent import AccentControls
    app.accent_controls = AccentControls(app)
    box.add(app.accent_controls)
    app.snow_choice = toga.Switch('Seasonal snow',
        value=app.preferences.values['seasonal_snow'] == 'true', style=Pack(height=BUTTON_HEIGHT))
    box.add(switch_row(app, 'Seasonal snow', app.snow_choice,
        'Show falling snow from December 15 to January 2. Hidden in high-contrast / E Ink mode.',
        key='seasonal_snow'))
    app.snow_choice.on_change = app.change_seasonal_snow
    backend = type(app._impl).__module__
    box.skin_controls = skin_appearance(app, box)
    media_appearance(app, box)
    if backend.startswith(('toga_iOS.', 'toga_android.')):
        box.add(section_heading('Image compatibility'))
        box.add(image_switch(app, 'platform_image_decoder', 'Use platform image decoder'))
        if backend.startswith('toga_iOS.'):
            box.add(image_switch(app, 'uikit_image_view', 'Use UIKit image view'))
    document_text(app, box)
    return box


def media_appearance(app, box):
    box.add(section_heading('Media appearance'))
    labels = media.TREATMENT_LABELS
    choices = {label: value for value, label in labels.items()}
    for role, title in zip(media.MEDIA_ROLES, ('Thumbnails', 'Images and pages', 'Supported video')):
        key = f'media_{role}_str'
        original = app.preferences.values.get(key, 'skin')
        picker = toga.Selection(items=list(choices), value=labels[original], style=Pack(height=BUTTON_HEIGHT))
        accessible_name(picker, title)

        def changed(widget, *args, field=key, **kwargs):
            value = choices.get(widget.value)
            saved = app.preferences.values.get(field, 'skin')
            if value is None or value == saved:
                return
            try:
                app.preferences.save(**{field: value})
            except (OSError, ValueError) as error:
                widget.value = labels[saved]
                app.settings_status.text = str(error)
            else:
                media.configure(media.MediaPreferences.mobile(app.preferences.values))
                app.settings_status.text = ''

        picker.on_change = changed
        resettable(app, picker, key, title=title, value=lambda default: labels[default])
        box.add(SettingsLabel(title), picker)


def document_text(app, box):
    """Markdown and Text are built into the app, so their text options live here."""
    from services.mobile_features import enabled
    if not any(enabled(app.preferences, name) for name in ('text_editor', 'notes_library')):
        return
    from .text import text_size
    for title, key in (('Markdown', 'markdown_font_size'), ('Text', 'text_font_size')):
        box.add(subsection(text_size(app, title, key)))


def skin_appearance(app, box):
    box.add(section_heading('Skin'))
    controls = {}
    loading = False
    descriptions = (
        (CONTRAST, 'High Contrast', 'Use strong outlines, dark text, and clear selection states.'),
        (SIMULATE, 'Simulate E Ink', 'Use gray paper and a subtle texture with muted media.'),
        (REFRESH, 'Simulate refresh', 'Show a short, subtle pulse after moving content.'),
        (GHOST, 'Simulate ghosting in web views', 'Leave a faint edge after moving document content.'),
    )

    def load():
        nonlocal loading
        profile = media.MediaPreferences.mobile(app.preferences.values).profile
        loading = True
        try:
            for key, value in ((CONTRAST, profile.high_contrast), (SIMULATE, profile.simulation_requested),
                               (REFRESH, profile.refresh_requested), (GHOST, profile.ghost_requested)):
                if controls[key].value != value:
                    controls[key].value = value
        finally:
            loading = False
        controls[SIMULATE].enabled = profile.high_contrast
        controls[REFRESH].enabled = profile.simulate
        controls[GHOST].enabled = profile.simulate

    def apply():
        from ..ui.appearance.theme import configure_android_eink
        configure_android_eink(app)
        app.refresh_native_theme()
        app.settings_status.text = ''
        load()

    for key, title, note in descriptions:
        control = controls[key] = toga.Switch(title, style=Pack(height=BUTTON_HEIGHT))

        def restore(field=key):
            app.preferences.reset(field)
            apply()

        def changed(widget, *args, field=key, **kwargs):
            if loading:
                return
            value = str(widget.value).lower()
            if field == CONTRAST:
                value = 'high-contrast' if widget.value else 'standard'
            try:
                app.preferences.save(**{field: value})
            except (OSError, ValueError) as error:
                app.settings_status.text = str(error)
                load()
            else:
                apply()

        control.on_change = changed
        box.add(switch_row(app, title, control, note, key=key, reset=restore))
    load()
    return controls


def image_switch(app, key, title):
    switch = toga.Switch(title, value=app.preferences.values[key] == 'true', style=Pack(height=BUTTON_HEIGHT))

    def changed(widget, *args, **kwargs):
        if save_boolean_switch(app.preferences, widget, key, changed, app.settings_status):
            app.settings_status.text = 'Restart Logistics to apply this image setting.'

    switch.on_change = changed
    return switch_row(app, title, switch, 'Applies after you restart Logistics.', key=key)
