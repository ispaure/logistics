"""Settings → Features → Video Player: playback options on iPhone and iPad."""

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

from ..forms import save_boolean_switch, switch_row


def settings_controls(app, box):
    if not type(app._impl).__module__.startswith('toga_iOS.'):
        return  # AirPlay is offered on iPhone and iPad only.
    key = 'native_video_airplay'
    title = 'Native AirPlay video'
    switch = toga.Switch(title, value=app.preferences.values[key] == 'true', style=Pack(height=BUTTON_HEIGHT))
    box.airplay_choice = switch

    def changed(widget, *args, **kwargs):
        if save_boolean_switch(app.preferences, widget, key, changed, app.settings_status):
            app.settings_status.text = ''

    switch.on_change = changed
    box.add(switch_row(app, title, switch,
        'Show an AirPlay picker for local MP4, MOV, M4V and MKV videos. Applies when you reopen a video.'))
