"""Where Notes Library's sub-features plug in (see ``services.sub_features``).

Notes Library works with every slot empty: Markdown, text, canvases, boards
and notebooks need none of them. A sub-feature that is present and on fills
the slots from its ``install()``; one that is off or absent adds nothing, so
its document types open as what they are stored as (a board kept in a
Markdown note opens as that note).
"""

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Callable

from services.sub_features import ExtensionSlot

FEATURE = 'notes_library'


@dataclass(frozen=True)
class DocumentType:
    """A document type a sub-feature adds to libraries and to New document.

    ``suffix`` is the type's own filename extension (``.base``). A type kept in
    Markdown notes has none, and ``detect(text)`` recognises its notes instead.
    The editor and canvas hooks are loaded only when used.
    """
    kind: str
    label: str
    new_data: Callable[[], bytes]
    suffix: str = ''
    detect: Callable | None = None
    description: str = ''
    desktop_editor: Callable[[], type] | None = None
    mobile_editor: Callable[[], type] | None = None
    # A canvas card for a file of this type: (library, path, *, context_path, view_name, visible, cancelled) -> dict.
    canvas_card: Callable | None = None
    # A note of this type edited in place on a canvas: (library, resource, snapshot) -> session with
    # ``model(cancelled)`` and ``command(action, args, cancelled)``.
    canvas_session: Callable | None = None
    # A small drawing of a note of this type on its canvas card: (text) -> dict.
    canvas_preview: Callable | None = None
    # Rewrite static references in a standalone document: (text, path, references) -> text.
    rewrite_references: Callable | None = None

    @property
    def extension(self):
        """The filename extension New document saves this type with."""
        return self.suffix.lstrip('.') or 'md'


@dataclass(frozen=True)
class LibrarySettings:
    """Settings another app keeps inside a library, honoured while its sub-feature is on.

    ``marker`` is a folder whose presence marks a library. The callables take
    the library and a ``cancelled`` callback and return None (or an empty
    value) when they have nothing to say.
    """
    marker: str = ''
    attachment_folder: Callable | None = None
    excluded_patterns: Callable | None = None
    property_types: Callable | None = None


@dataclass(frozen=True)
class NoteViews:
    """Views a sub-feature generates inside notes from the rest of the library.

    ``plan(text)`` returns an object with ``source``, ``blocks`` and
    ``render(results=None)``; ``desktop(viewer, text)`` returns what the desktop
    viewer shows; ``page_views(web, library, plan)`` runs them on a mobile
    reader page and ``page_policy(html)`` admits that page's runtime.
    """
    plan: Callable
    desktop: Callable
    page_views: Callable
    page_policy: Callable


document_types = ExtensionSlot(FEATURE, 'document_types')
library_settings = ExtensionSlot(FEATURE, 'library_settings')
note_views = ExtensionSlot(FEATURE, 'note_views')


def document_type(kind):
    """The sub-feature document type for ``kind``, or None."""
    return next((value for value in document_types.values() if value.kind == kind), None)


def suffix_type(path):
    """The sub-feature document type that owns ``path``'s filename suffix, or None."""
    suffix = PurePosixPath(str(path)).suffix.lower()
    return next((value for value in document_types.values() if value.suffix and value.suffix == suffix), None)


def note_type(text):
    """The sub-feature document type a Markdown note is stored as, or None."""
    for value in document_types.values():
        if value.detect is not None and value.detect(text):
            return value
    return None


def standalone_suffixes():
    """Suffixes of sub-feature types that open in a structured editor of their own."""
    return {value.suffix for value in document_types.values() if value.suffix}


def library_markers(*, include_off=False):
    """Folder names that mark a library besides its own marker.

    ``include_off`` also lists markers of present sub-features that are off,
    for storage moves that must keep such a folder whole.
    """
    return tuple(value.marker for value in library_settings.values(include_off=include_off) if value.marker)


def attachment_folder_setting(library, cancelled=lambda: False):
    """The attachment folder another app keeps for this library, or None."""
    for value in library_settings.values():
        if value.attachment_folder is not None:
            setting = value.attachment_folder(library, cancelled)
            if setting is not None:
                return setting
    return None


def excluded_patterns(library, cancelled):
    """Paths another app's settings leave out of the library's views."""
    patterns = []
    for value in library_settings.values():
        if value.excluded_patterns is not None:
            patterns.extend(value.excluded_patterns(library, cancelled) or ())
    return patterns


def property_types(library, *, writable=True, cancelled=lambda: False):
    """The property types kept for this library; session-only types when none are kept."""
    for value in library_settings.values():
        if value.property_types is not None:
            return value.property_types(library, writable=writable, cancelled=cancelled)
    from commonUtils.formats.markdown.property_editing import PropertyTypes
    return PropertyTypes()
