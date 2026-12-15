"""Settings → Privacy & Security controls; access policy remains with its owners."""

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
from .forms import page, SettingsLabel, switch_row


def privacy(app):
    box = page('Privacy & Security')
    box.add(SettingsLabel('Session-only access', style=Pack(font_weight='bold')))
    box.add(SettingsLabel(
        'Session-only credentials stay in memory until you quit or choose Lock session. '
        'Unlock the saved credential ZIP to reconnect.'))
    box.add(SettingsLabel(
        'Protected content hides when the screen sleeps or you leave the app. '
        'Enter your password when you return.'))
    from mobile.privacy.clipboard import controller, KEY
    from services.clipboard_policy import DESCRIPTION, LABEL
    policy = controller(app)
    if policy is not None:
        from .forms import save_boolean_switch

        def change(widget, **kwargs):
            if save_boolean_switch(policy.preferences, widget, KEY, change, app.settings_status):
                policy.publish()
                app.settings_status.text = ''

        choice = toga.Switch(LABEL, value=policy.preferences.values[KEY] == 'true',
                             on_change=change, style=Pack(height=BUTTON_HEIGHT))
        def refresh():
            choice.on_change = None
            try:
                choice.value = policy.preferences.values[KEY] == 'true'
            finally:
                choice.on_change = change

        box._settings_on_open = refresh
        limits = (' The keyboard’s clipboard tools and File Browser moves are separate.'
                  if policy.android else ' Web previews, keyboard tools and File Browser moves are separate.')
        box.add(switch_row(app, LABEL, choice, DESCRIPTION + limits, key=KEY, store=policy.preferences))
    box.add(SettingsLabel('Trusted Wi-Fi', style=Pack(font_weight='bold')))
    from .trusted_wifi import controls as trusted_wifi_controls
    trusted_wifi_controls(app, box)
    box.add(SettingsLabel('Playback while locked', style=Pack(font_weight='bold')))
    app.playlist_speech_choice = toga.Switch('Playlist speech while locked',
        value=app.preferences.values['playlist_speech_when_locked'] == 'true',
        on_change=app.change_playlist_speech, style=Pack(height=BUTTON_HEIGHT))
    box.add(switch_row(app, 'Playlist speech while locked', app.playlist_speech_choice,
        'Keep a playing Notes Library playlist going when the screen locks.', key='playlist_speech_when_locked'))
    app.session_speech_choice = toga.Switch('Session-only speech while locked',
        value=app.preferences.values['session_speech_when_locked'] == 'true',
        on_change=app.change_session_speech, style=Pack(height=BUTTON_HEIGHT))
    box.add(switch_row(app, 'Session-only speech while locked', app.session_speech_choice,
        'Keep read-aloud playing when a protected session locks; use the system controls to pause. '
        'Protected video pauses, and new protected files need unlocking.', key='session_speech_when_locked'))
    box.add(SettingsLabel('Protected audio outputs', style=Pack(font_weight='bold')))
    from .audio import controls as audio_controls
    audio_controls(app, box)
    return box
