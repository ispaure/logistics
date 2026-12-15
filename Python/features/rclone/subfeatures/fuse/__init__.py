"""
FUSE: open rclone remotes as mounted local folders (sub-feature ``rclone.fuse``).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_LABEL = 'FUSE'
FEATURE_DESCRIPTION = 'Mount rclone remotes as local folders.'


def register():
    """Return this sub-feature's unified declaration."""
    from .declaration import declare
    return declare()
