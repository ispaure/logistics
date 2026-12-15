"""Settings a Notes Library keeps for itself, in ``.noteslibrary/settings.json``.

The library's settings folder travels with the library (synced folders, other
devices), so desktop and mobile read and edit the same file. Playlists live
beside it in ``.noteslibrary/playlists/``.

Earlier libraries were marked by an empty ``.noteslibrary`` file; it becomes
the folder the first time something is saved there
(``ensure_settings_folder``). Unknown keys in ``settings.json`` are kept when
the file is rewritten.

Settings
--------

``attachmentFolder``
    Where pasted pictures and files dropped in from outside the library are
    saved:

    * ``"attachments"`` (any folder path): that folder, from the library root;
    * ``"/"``: the library's top level;
    * ``"./"``: next to each note (``"./files"``: a folder next to each note).

    When the library has never set it, the folder's existing attachment
    setting applies (see ``core.extensions.attachment_folder_setting``), then next to the
    note.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import posixpath
from dataclasses import dataclass

# Marks a folder as a Notes Library: an empty file in older libraries, a
# folder holding settings.json and playlists/ in newer ones.
LIBRARY_MARKER = '.noteslibrary'
SETTINGS_FILE = 'settings.json'
PLAYLISTS_FOLDER = 'playlists'
MAX_SETTINGS = 256 * 1024
# The folder offered when someone switches to "one folder" for the first time.
DEFAULT_ATTACHMENT_FOLDER = 'attachments'


BESIDE_NOTE = './'
TOP_LEVEL = '/'


@dataclass(frozen=True)
class LibrarySettings:
    """``attachment_folder`` is the ``attachmentFolder`` rule (``"attachments"``,
    ``"/"``, ``"./"``), or None when the library has not chosen (the folder's
    existing attachment setting applies)."""
    attachment_folder: str = None

    @property
    def beside_note(self):
        return self.attachment_folder is not None and (self.attachment_folder + '/').startswith('./')

    @property
    def folder(self):
        """The chosen library folder (``''`` for the top level), or None for next to each note."""
        rule = self.attachment_folder
        if rule is None or self.beside_note:
            return None
        return '' if rule == TOP_LEVEL else rule

    @classmethod
    def in_folder(cls, folder):
        """Attachments in ``folder`` (as typed or chosen; empty for the top level)."""
        folder = clean_folder(folder)
        return cls(folder or TOP_LEVEL)


def marker_path(root):
    """The ``.noteslibrary`` entry of the library at ``root`` (``''`` or None for the top)."""
    return posixpath.join(root or '', LIBRARY_MARKER)


def settings_folder(library):
    return marker_path(library.root)


def playlists_folder(root):
    """The folder inside ``.noteslibrary`` that holds the library's playlists."""
    return posixpath.join(marker_path(root), PLAYLISTS_FOLDER)


def settings_path(library):
    return posixpath.join(settings_folder(library), SETTINGS_FILE)


def clean_folder(text):
    """A library-relative folder from what someone typed or chose; ``''`` is the top level.

    Raises ``ValueError`` for folders outside the library or hidden ones.
    """
    text = str(text or '').strip().replace('\\', '/')
    if text.startswith('./'):
        text = text[2:]
    folder = posixpath.normpath(text.strip('/')) if text.strip('/') else ''
    folder = '' if folder == '.' else folder
    parts = folder.split('/') if folder else []
    if any(part == '..' for part in parts):
        raise ValueError('Choose a folder inside this Notes Library.')
    if any(part.startswith('.') for part in parts):
        raise ValueError('Choose a visible folder; names starting with a dot are hidden.')
    return folder


def read_small_json(library, path, cancelled):
    """``(value, revision)`` of a small JSON file, or ``(None, None)`` when it is missing."""
    from services.documents.storage import DocumentResource
    try:
        with DocumentResource(library.provider, path, independent=False, max_bytes=MAX_SETTINGS) as resource:
            data = resource.read(cancelled=cancelled)
            revision = resource.revision
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return None, None
    try:
        value = json.loads(data.decode('utf-8-sig')) if data.strip() else {}
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError('This library\'s settings file could not be read.') from error
    return value if isinstance(value, dict) else {}, revision


def clean_rule(rule):
    """``attachmentFolder`` in its stored spelling; raises ``ValueError`` when unusable."""
    rule = str(rule).strip().replace('\\', '/')
    if rule in ('.', './'):
        return BESIDE_NOTE
    if rule.startswith('./'):
        inner = clean_folder(rule[2:])
        return './' + inner if inner else BESIDE_NOTE
    return clean_folder(rule) or TOP_LEVEL


def read_settings(library, cancelled=lambda: False):
    """The library's own settings (without the folder's existing attachment setting); defaults when it has none."""
    try:
        value, _revision = read_small_json(library, settings_path(library), cancelled)
    except (OSError, ValueError):
        value = None
    rule = (value or {}).get('attachmentFolder')
    try:
        rule = clean_rule(rule) if isinstance(rule, str) else None
    except ValueError:
        rule = None
    return LibrarySettings(attachment_folder=rule)


def save_settings(library, settings, cancelled=lambda: False):
    """Write ``settings`` into ``.noteslibrary/settings.json``, keeping other keys."""
    from services.documents.storage import DocumentResource
    if not library.writable:
        raise PermissionError('This Notes Library is read-only.')
    ensure_settings_folder(library.provider, settings_folder(library))
    value, revision = read_small_json(library, settings_path(library), cancelled)
    value = dict(value or {})
    if settings.attachment_folder is None:
        value.pop('attachmentFolder', None)
    else:
        value['attachmentFolder'] = clean_rule(settings.attachment_folder)
    data = (json.dumps(value, indent=2, sort_keys=True) + '\n').encode('utf-8')
    DocumentResource.publish(library.provider, settings_path(library), data, max_bytes=MAX_SETTINGS,
                             expected_revision=revision, cancelled=cancelled)
    return settings


def attachment_rule(library, cancelled=lambda: False):
    """Where new attachments go, in the stored spelling (see ``attachment_folder``)."""
    from ..core.extensions import attachment_folder_setting
    rule = read_settings(library, cancelled).attachment_folder
    return attachment_folder_setting(library, cancelled) if rule is None else rule


def attachment_folder(library_root, note, rule):
    """The library folder new attachments of ``note`` go to.

    ``rule`` uses the stored spelling: ``/`` for the library root, ``./`` or
    ``./sub`` for the note's folder (or a folder inside it), another value for
    that folder from the library root. ``None`` keeps attachments beside the
    note, as Add image or video does.
    """
    root = (library_root or '').strip('/')
    here = posixpath.dirname(note.strip('/'))
    if rule is None:
        return here
    rule = str(rule).strip()
    if rule in ('', '/'):
        return root
    if rule == '.' or rule.startswith('./'):
        folder = posixpath.normpath(posixpath.join(here, rule))
    else:
        folder = posixpath.normpath(posixpath.join(root, rule.strip('/')))
    folder = '' if folder == '.' else folder
    if folder.startswith('..') or (root and folder != root and not folder.startswith(root + '/')):
        return here
    return folder


def ensure_settings_folder(provider, folder):
    """Make ``.noteslibrary`` a folder (an empty marker file becomes one).

    A marker file with content is left alone and saving stops with an error.
    """
    from services.documents.mutations import delete_document_tree
    from services.documents.storage import create_document_folder
    try:
        marker = provider.entry(folder)
    except FileNotFoundError:
        marker = None
    if marker is not None and not marker['directory']:
        if not _empty_marker(provider, folder, marker):
            raise ValueError('This library\'s .noteslibrary file is not empty, so library settings and playlists cannot be saved.')
        # Another device may have made the folder meanwhile.
        again = provider.entry(folder)
        if again['directory']:
            marker = again
        elif again.get('revision') != marker.get('revision'):
            raise ValueError('This library changed while saving; try again.')
        else:
            delete_document_tree(provider, folder)
            marker = None
    if marker is None:
        create_document_folder(provider, folder)


def _empty_marker(provider, path, marker):
    """Whether the marker file holds nothing; a provider without sizes is asked for its bytes."""
    from services.documents.storage import DocumentResource
    if type(marker.get('size')) is int:
        return marker['size'] == 0
    try:
        with DocumentResource(provider, path, max_bytes=1, independent=False) as resource:
            return not resource.read()
    except (OSError, ValueError):
        return False
