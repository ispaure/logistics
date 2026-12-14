"""Settings → SMB shares: saved network-share connections and troubleshooting."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from toga.style import Pack
from mobile.ui.metrics import BUTTON_HEIGHT

from .forms import SettingsLabel, page, page_button


def smb(app):
    box = page('SMB shares')
    box.add(page_button('SMB connections…', on_press=app.show_smb_connections, style=Pack(height=BUTTON_HEIGHT)),
            page_button('Add SMB connection…', on_press=app.show_smb_connection, style=Pack(height=BUTTON_HEIGHT)),
            SettingsLabel('Review, browse or remove connections to a Mac, PC or NAS. '
                          'Troubleshooting options are under SMB connections.'))
    return box
