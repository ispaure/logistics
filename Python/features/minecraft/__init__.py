"""
Minecraft feature integration for Logistics.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_DESCRIPTION = 'Discover local Minecraft servers, launch them and open their settings.'


def register():
    """Return this feature's unified declaration."""
    from .ui_contributions import register as declaration
    return declaration()
