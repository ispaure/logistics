"""Settings → App: what opens at launch, and closing a secondary window."""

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
from .forms import page, SettingsLabel, resettable
from commonUtils.ui.native.appearance import accessible_name


# Each choice says what you see at launch and what happens to open documents.
RESTART_CHOICES = {
    'home': ('Start at Home', 'Documents close. Unsaved drafts stay in Documents → Recent.'),
    'resume': ('Reopen last document', 'Reopens the document you were using, of any kind.'),
    'keep_open': ('Start at Home, keep documents open',
                  'Documents stay open and marked Open in Documents → Recent.'),
}


def application(app):
    box = page('App')
    labels = {mode: label for mode, (label, _) in RESTART_CHOICES.items()}
    modes = {label: mode for mode, label in labels.items()}
    choice = toga.Selection(items=list(labels.values()),
        value=labels[app.preferences.values['document_restart']], style=Pack(height=BUTTON_HEIGHT))
    accessible_name(choice, 'On restart')
    box.restart_choice = choice
    note = box.restart_note = SettingsLabel(RESTART_CHOICES[app.preferences.values['document_restart']][1])

    def describe(mode):
        note.text = RESTART_CHOICES[mode][1]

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
            describe(mode)
            app.settings_status.text = ''

    def refresh():
        mode = app.preferences.values['document_restart']
        if choice.value != labels[mode]:
            choice.on_change = None
            try:
                choice.value = labels[mode]
            finally:
                choice.on_change = save_restart
        describe(mode)

    choice.on_change = save_restart
    resettable(app, choice, 'document_restart', title='On restart', value=lambda default: labels[default])
    box._settings_on_open = refresh
    box.add(SettingsLabel('On restart'), choice, note)
    if app.window_id != 'primary':
        manager = app.scene_manager
        box.add(toga.Button('Close window', on_press=lambda widget, **kw:
            manager.close_window(app), style=Pack(height=BUTTON_HEIGHT)))
    return box
