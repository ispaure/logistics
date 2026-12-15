"""
Calibre: open local Calibre libraries and export their books (sub-feature ``reading.calibre``).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_LABEL = 'Calibre'
FEATURE_DESCRIPTION = 'Open local Calibre libraries and export books.'


def register():
    """Return this sub-feature's unified declaration."""
    from .declaration import declare
    return declare()
