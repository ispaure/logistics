"""Shared offline XHTML parsing for desktop and mobile book renderers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from .package import parse_xhtml


def chapter_document(data):
    """Resolve standard named entities without fetching an external DTD."""
    return parse_xhtml(data)
