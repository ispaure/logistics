"""Settings → Connections: rclone, SMB shares, reMarkable and Files on one page."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_features import enabled
from ..files.apple_drives import apple_host
from .forms import page, subsection

REQUIRED_FEATURES = ('rclone', 'notebooks')


def connections(app):
    box = page('Connections')
    parts = []
    if enabled(app.preferences, 'rclone'):
        from .rclone import rclone
        from .smb import smb
        parts += [rclone(app), smb(app)]
    if enabled(app.preferences, 'notebooks'):
        from .remarkable import remarkable
        parts.append(remarkable(app))
    if apple_host(app):
        from .external_storage import external_storage
        parts.append(external_storage(app))
    openers = [part._settings_on_open for part in parts if hasattr(part, '_settings_on_open')]
    for part in parts:
        box.add(subsection(part))
    box.connection_sections = {part.children[0].text: part for part in parts}

    def on_open():
        for opener in openers:
            opener()

    box._settings_on_open = on_open
    return box
