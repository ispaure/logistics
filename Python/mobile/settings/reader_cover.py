"""Persistent opt-in controls for the experimental outer-display accessory."""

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
from services.mobile_features import enabled

from ..system.reader_cover_display import BOOK_COVER, COMIC_COVER, native_bridge
from .forms import SettingsLabel, save_boolean_switch, switch_row


def available(app):
    return bool(getattr(app, '_hinge_status', 0) and native_bridge(app) is not None)


def controls(app, box):
    if not available(app):
        return
    status = app.settings_status
    for feature, key, title in (
        ('books', BOOK_COVER, 'Book cover on outer display'),
        ('comics', COMIC_COVER, 'Comic cover on outer display'),
    ):
        if not enabled(app.preferences, feature):
            continue
        add_switch(app, box, status, key, title)
    display = getattr(getattr(app, 'scene_manager', None), 'external_comics', None)
    last = getattr(getattr(display, 'reader_cover', None), 'status', '')
    if last and any(app.preferences.values[key] == 'true' for key in (BOOK_COVER, COMIC_COVER)):
        box.add(SettingsLabel('Last cover attempt. ' + last))


def add_switch(app, box, status, key, title):
    switch = toga.Switch(title, value=app.preferences.values[key] == 'true', style=Pack(height=BUTTON_HEIGHT))

    def save(widget, **kwargs):
        if save_boolean_switch(app.preferences, widget, key, save, status):
            status.text = ''
            from ..system.external_display import sync
            sync(app)

    switch.on_change = save
    box.add(switch_row(app, title, switch,
        'Experimental on iPhone Duo. This keeps the camera and outer display running while you read, '
        'which can drain the battery noticeably faster. The camera needs permission and shows a green '
        'indicator. It runs without a preview or recording. Session-only and protected documents are excluded.'))
