"""Document types a Notes Library opens: suffixes, routing kinds, size limits, new-document bytes and history entries."""

import posixpath
from pathlib import PurePosixPath


# Document history entry for the Neural view. It cannot name a real file, so
# remaps, deletes and link resolution never match it.
NEURAL_VIEW_ENTRY = '\x00graph'


NEURAL_VIEW_TITLE = 'Neural view'


def entry_name(path):
    """Display name of a document history entry: a file name or the Neural view."""
    return NEURAL_VIEW_TITLE if path == NEURAL_VIEW_ENTRY else posixpath.basename(path.rstrip('/')) or path


MARKDOWN = {'.md', '.markdown'}


TEXT = {'.json', '.jsonc', '.js', '.mjs', '.cjs', '.css', '.txt', '.csv',
        '.yaml', '.yml', '.toml', '.ini', '.xml', '.html', '.py', '.ts'}


CANVAS = {'.canvas', '.bettercanvas'}


DOCUMENTS = MARKDOWN | TEXT | CANVAS | {'.rmdoc'}


DOCUMENT_LABELS = {'md': 'Markdown', 'rmdoc': 'Remarkable Document', 'canvas': 'Canvas', 'bettercanvas': 'Better Canvas'}


def document_labels():
    """Creatable document types and their names, with those sub-features add."""
    from .extensions import document_types
    return {**DOCUMENT_LABELS, **{value.kind: value.label for value in document_types.values()}}


def document_suffix(kind):
    """The filename extension a creatable document type is saved with."""
    from .extensions import document_type
    added = document_type(kind) if kind not in DOCUMENT_LABELS else None
    return added.extension if added is not None else kind


MAX_NOTE = 16 * 1024 * 1024


def document_limit(path):
    """Largest file the library reads for a document; board packages hold media."""
    from ..better_canvas.package import MAX_FILE, SUFFIX
    return MAX_FILE if PurePosixPath(path).suffix.lower() == SUFFIX else MAX_NOTE


MAX_NOTE_IMAGES = 48 * 1024 * 1024


MAX_RENDERED_HTML = 96 * 1024 * 1024


MAX_IMAGE_HTML = 66 * 1024 * 1024  # Base64 expansion plus markup for 48 MiB.


MAX_PREVIEW_HTML = 128 * 1024 * 1024  # Room for host links, styling and scripts.


def document_kind(path):
    """The library's shared, filename-only document routing contract."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in MARKDOWN:
        return 'markdown'
    if suffix in TEXT:
        return 'text'
    if suffix in CANVAS:
        return 'canvas'
    if suffix == '.rmdoc':
        return 'notebook'
    from .extensions import suffix_type
    added = suffix_type(path)
    return added.kind if added is not None else None


def new_document_data(extension):
    """Initial bytes of a new library document of the given type."""
    if extension == 'canvas':
        from ..canvas.json_canvas import NEW_CANVAS
        return NEW_CANVAS
    if extension == 'bettercanvas':
        from ..better_canvas.package import new_board
        return new_board()
    from .extensions import document_type
    added = document_type(extension) if extension not in DOCUMENT_LABELS else None
    return added.new_data() if added is not None else b''


# Documents that open in a structured editor, in or outside a library window.
STANDALONE = CANVAS


def standalone_suffixes():
    """Suffixes that open in a structured editor, with those sub-features add."""
    from .extensions import standalone_suffixes as added
    return STANDALONE | added()
