"""
Detection helpers for the Logistics Flight Simulator feature.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from commonUtils.filesystem import files


def get_xp12_dir() -> Path:
    """Return the expected X-Plane 12 Steam installation directory."""

    from ..config.settings import configured_installation_path
    configured = configured_installation_path()
    if configured:
        return Path(configured).expanduser()
    return Path(files.get_user_application_support(), 'Steam', 'steamapps', 'common', 'X-Plane 12')


def get_xp12_preferences_path() -> Path:
    """Return the X-Plane 12 preferences file path."""

    return get_xp12_dir() / 'Output' / 'Preferences' / 'X-Plane.prf'


def get_xp12_window_positions_path() -> Path:
    """Return the X-Plane 12 window positions preferences file path."""

    return get_xp12_dir() / 'Output' / 'Preferences' / 'X-Plane Window Positions.prf'
