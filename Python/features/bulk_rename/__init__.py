"""
Bulk Rename: preview rule-based filename changes and apply them safely.
"""

FEATURE_DESCRIPTION = 'Preview and rename files and folders.'


def register():
    """Return this feature's unified declaration."""
    from .declaration import declare
    return declare()
