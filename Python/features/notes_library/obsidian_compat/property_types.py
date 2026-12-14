"""Vault property types from ``.obsidian/types.json`` for desktop and mobile.

The vault keeps one type per property name. Logistics reads that file when a
note opens and merges a changed type into the file's current text, so
assignments another app made meanwhile are preserved. A library without
types.json keeps type choices for the session only and creates no vault files.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.formats.markdown.property_editing import PropertyTypes, assign_type
from services.documents.storage import DocumentResource
from .vault_config import vault_file

MAX_TYPES_BYTES = 1024 * 1024


def property_types_path(library):
    return vault_file(library, 'types.json')


def load_property_types(library, *, writable=True, cancelled=lambda: False):
    """Return the library's PropertyTypes; never raises for a missing or bad file."""
    path = property_types_path(library)
    try:
        with DocumentResource(library.provider, path, independent=False, max_bytes=MAX_TYPES_BYTES) as resource:
            text = resource.read(cancelled=cancelled).decode('utf-8')
    except (OSError, ValueError, UnicodeDecodeError):
        return PropertyTypes()
    if not writable:
        return PropertyTypes(text)

    def save(name, kind):
        with DocumentResource(library.provider, path, independent=False, max_bytes=MAX_TYPES_BYTES) as resource:
            current = resource.read().decode('utf-8')
            updated = assign_type(current, name, kind)
            resource.save(updated.encode('utf-8'))
        return updated

    return PropertyTypes(text, save)
