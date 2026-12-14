"""Comics has one unified declaration consumed by the Logistics feature registry."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

# Keep public modules and runtime ownership stable; present one feature in Settings.
FEATURE_GROUP = 'books'


def register():
    """Return this feature's unified declaration."""
    from .declaration import declare
    return declare()
