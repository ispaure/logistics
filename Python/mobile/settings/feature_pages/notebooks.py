"""Settings → Features → Notebooks: notebook colors."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from toga.style import Pack

from mobile.ui.metrics import BUTTON_HEIGHT
from ..forms import save_boolean_switch, switch_row

KEY = 'notebook_paper_preview'


def settings_controls(app, box):
    title = 'Muted Paper Pro colors'
    preview = toga.Switch(title, value=app.preferences.values[KEY] == 'true', style=Pack(height=BUTTON_HEIGHT))
    box.paper_preview_choice = preview

    def changed(widget, **kwargs):
        if save_boolean_switch(app.preferences, widget, KEY, changed, app.settings_status):
            app.settings_status.text = ''

    preview.on_change = changed
    box.add(switch_row(app, title, preview,
        'Show notebooks, their PDF backgrounds and thumbnails in Paper Pro colors. Turn off for vivid colors.'))
