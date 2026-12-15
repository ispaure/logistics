"""What the System Tools feature declares to the app."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from feature_registry.contributions import Feature


def declare() -> Feature:
    """System Tools itself declares nothing: each tool is a sub-feature."""
    return Feature(id='system_tools', label='System Tools')
