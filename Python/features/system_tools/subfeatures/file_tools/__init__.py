"""
File Tools: filename and bytecode checks in the File Browser (sub-feature ``system_tools.file_tools``).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_LABEL = 'File Tools'
FEATURE_DESCRIPTION = 'Inspect unusual filename characters and remove Python bytecode.'


def register():
    """Return this sub-feature's unified declaration."""
    from .declaration import declare
    return declare()
