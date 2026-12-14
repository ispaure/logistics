"""Editable native-ink reMarkable notebooks, with opaque archive preservation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_DESCRIPTION = 'Create, edit and organize reMarkable notebooks, then export native ink as .rmdoc.'


def register():
    """Return this feature's unified declaration."""
    from .declaration import declare
    return declare()
