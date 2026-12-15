"""
System Tools: small desktop helpers, each a sub-feature with its own switch.

``subfeatures/maintenance`` (repair and power commands on the Debug page),
``subfeatures/file_tools`` (filename and bytecode checks in the File Browser)
and ``subfeatures/bulk_rename`` (the Bulk Rename page).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_DESCRIPTION = 'Small desktop helpers for system maintenance, file checks and renaming.'


def register():
    """Return this feature's unified declaration."""
    from .declaration import declare
    return declare()
