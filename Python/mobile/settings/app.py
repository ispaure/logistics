"""App startup preferences and window commands."""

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
from .forms import page, SettingsLabel
from commonUtils.ui.native.appearance import accessible_name


def application(app):
    box = page('App')
    labels = {
        'home': 'Start at Home',
        'resume': 'Resume last document',
        'keep_open': 'Keep open documents',
    }
    modes = {label: mode for mode, label in labels.items()}
    choice = toga.Selection(items=list(labels.values()),
        value=labels[app.preferences.values['document_restart']], style=Pack(height=BUTTON_HEIGHT))
    accessible_name(choice, 'On restart')
    box.restart_choice = choice

    def save_restart(widget, **kwargs):
        saved = app.preferences.values['document_restart']
        mode = modes.get(widget.value)
        if mode is None or mode == saved:
            return
        try:
            app.preferences.save(document_restart=mode)
        except (OSError, ValueError) as error:
            widget.value = labels[saved]
            app.settings_status.text = str(error)
        else:
            app.settings_status.text = ''

    choice.on_change = save_restart
    box.add(SettingsLabel('On restart'), choice,
            SettingsLabel('Saved files stay where they are. Recoverable unsaved drafts stay in Documents → Recent.'))
    manager = app.scene_manager
    if manager.workspace_device:
        button = toga.Button('New window', on_press=lambda widget, **kw: manager.new_window(origin=app),
                             style=Pack(height=BUTTON_HEIGHT))
        app._new_window_button = button
        box.add(button)
        manager.refresh_command(app)
        box._settings_on_open = lambda: manager.refresh_command(app)
    if app.window_id != 'primary':
        box.add(toga.Button('Close window', on_press=lambda widget, **kw:
            manager.close_window(app), style=Pack(height=BUTTON_HEIGHT)))
    return box
