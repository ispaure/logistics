"""Settings → Features → rclone: where its connections are set up."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from ..forms import SettingsLabel


def settings_controls(app, box):
    box.add(SettingsLabel('Set up cloud remotes and SMB shares in Settings → Connections.'))
