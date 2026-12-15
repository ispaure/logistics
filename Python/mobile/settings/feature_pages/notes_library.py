"""Settings → Features → Notes Library: how search results open."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from toga.style import Pack

from features.notes_library.config.app_settings import SEARCH_OPENING
from mobile.ui.metrics import BUTTON_HEIGHT
from ..forms import OPTION_FONT_SIZE, SettingsLabel, resettable

CHOICES = {'Always ask': 'ask', 'Notes Library': 'notes', 'Regular viewer': 'viewer'}


def settings_controls(app, box):
    labels = {value: label for label, value in CHOICES.items()}
    opening = toga.Selection(items=list(CHOICES), value=labels[app.preferences.values[SEARCH_OPENING]],
                             style=Pack(height=BUTTON_HEIGHT, font_size=OPTION_FONT_SIZE))

    def save_opening(widget, **kwargs):
        value = CHOICES[widget.value]
        if value == app.preferences.values[SEARCH_OPENING]:
            return
        try:
            app.preferences.save(**{SEARCH_OPENING: value})
            app.settings_status.text = ''
        except (OSError, ValueError) as error:
            widget.value = labels[app.preferences.values[SEARCH_OPENING]]
            app.settings_status.text = str(error)

    opening.on_change = save_opening
    resettable(app, opening, SEARCH_OPENING, title='Open notes found by search in',
               value=lambda default: labels[default])
    app._notes_search_open_choice = opening
    box.add(SettingsLabel('Open notes found by search in'), opening,
            SettingsLabel('Notes inside a Notes Library can open there or in the regular viewer.'))
