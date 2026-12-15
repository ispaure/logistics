"""Settings → Features → LM Chat: the server and generation settings."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from toga.style import Pack

from mobile.ui.metrics import BUTTON_HEIGHT
from ..forms import page_button


def settings_controls(app, box):
    box.add(page_button('Server & generation settings…', style=Pack(height=BUTTON_HEIGHT), on_press=lambda widget=None, **kw:
                        app.show_chat_configuration(destination='settings')))
