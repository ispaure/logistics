"""
Bulk Rename: preview rule-based filename changes and apply them safely (sub-feature ``system_tools.bulk_rename``).
"""

FEATURE_LABEL = 'Bulk Rename'
FEATURE_DESCRIPTION = 'Preview and rename files and folders.'


def register():
    """Return this sub-feature's unified declaration."""
    from .declaration import declare
    return declare()
