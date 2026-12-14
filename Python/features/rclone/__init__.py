"""
rclone feature integration for Logistics.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_DESCRIPTION = 'Browse cloud storage and transfer files with rclone.'


def desktop_session():
    """Resolve desktop credential ownership only at the desktop host boundary."""
    from .credentials import application_session as session
    return session


def register():
    """Return this feature's unified declaration."""
    from .declaration import declare
    return declare()
