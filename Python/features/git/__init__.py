"""Executable-backed Git workspace; no UI or executable probing at import time."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_DESCRIPTION = 'Inspect repository changes, stage files and manage commits.'


def register():
    """Return this feature's unified declaration."""
    from .declaration import declare
    return declare()
