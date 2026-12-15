"""
Maintenance: platform repair and power commands on the Debug page (sub-feature ``system_tools.maintenance``).
"""

FEATURE_LABEL = 'Maintenance'
FEATURE_DESCRIPTION = 'Run platform-specific disk repair and power management actions.'


def register():
    """Return this sub-feature's unified declaration."""
    from .declaration import declare
    return declare()
