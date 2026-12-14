"""Saving files into a Notes Library for a note: drops from outside, pasted pictures.

Every new file goes to the note's attachment folder (``library_settings``),
under a free name: an existing file is never replaced (``photo (2).png``).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import posixpath
from pathlib import PurePosixPath

from commonUtils.runtime.operations import check_cancelled

from ..config.library_folder import attachment_folder, attachment_rule

# Files copied in from outside the library are read whole; keep that bounded.
IMPORT_LIMIT = 256 * 1024 * 1024


class AttachmentRefused(ValueError):
    """The file cannot be saved into the library; the message tells the user why."""


def free_name(name, taken):
    """``name``, or ``name (2)``, ``name (3)``… when ``taken(candidate)`` says it exists."""
    path = PurePosixPath(name)
    for index in range(1, 1001):
        candidate = name if index == 1 else f'{path.stem} ({index}){path.suffix}'
        if not taken(candidate):
            return candidate
    raise AttachmentRefused('Rename the file first: too many files already use this name.')


def attachments_for(library, note, cancelled=lambda: False):
    """The library folder ``note``'s new attachments go to."""
    return library.contained(attachment_folder(library.root, note, attachment_rule(library, cancelled)))


def prepare_attachment_folder(library, note, cancelled=lambda: False):
    """``note``'s attachment folder, created when it does not exist yet."""
    from ..canvas.runtime import ensure_folders
    folder = attachments_for(library, note, cancelled)
    ensure_folders(library, folder, cancelled)
    return folder


def save_attachment(library, note, name, data, *, cancelled=lambda: False):
    """Save ``data`` as ``name`` in ``note``'s attachment folder; returns the new library path."""
    from services.documents.storage import DocumentResource
    from ..canvas.runtime import ensure_folders
    if library is None:
        raise AttachmentRefused('Open this document in a Notes Library to add files to it.')
    if not library.writable or not all(library.supports(action) for action in ('create', 'rename')):
        raise AttachmentRefused('This Notes Library cannot store new files.')
    name = PurePosixPath(str(name).replace('\\', '/')).name
    if not name or name.startswith('.'):
        raise AttachmentRefused('Hidden files cannot be saved into the library.')
    if len(data) > IMPORT_LIMIT:
        raise AttachmentRefused(f'“{name}” is larger than 256 MiB.')
    folder = attachments_for(library, note, cancelled)
    ensure_folders(library, folder, cancelled)

    def taken(candidate):
        try:
            library.provider.entry(posixpath.join(folder, candidate))
            return True
        except (FileNotFoundError, NotADirectoryError):
            return False

    for _attempt in range(3):
        check_cancelled(cancelled)
        target = library.contained(posixpath.join(folder, free_name(name, taken)))
        try:
            DocumentResource.publish(library.provider, target, data, max_bytes=IMPORT_LIMIT, cancelled=cancelled)
            return target
        except FileExistsError:
            continue
    raise AttachmentRefused('Another file took this name. Add the file again.')


def import_file(library, note, source, *, cancelled=lambda: False):
    """Copy a file from outside the library into ``note``'s attachment folder."""
    from services.documents.storage import read_local_bytes
    name = PurePosixPath(str(source).replace('\\', '/')).name
    if not name or name.startswith('.'):
        raise AttachmentRefused('Hidden files cannot be copied into the library.')
    if not library.writable or not all(library.supports(action) for action in ('create', 'rename')):
        raise AttachmentRefused('This Notes Library cannot store copied files. Add the file to the library first.')
    try:
        data = read_local_bytes(source, max_bytes=IMPORT_LIMIT, cancelled=cancelled)
    except ValueError as error:
        raise AttachmentRefused(f'“{name}” could not be copied: {error}') from error
    return save_attachment(library, note, name, data, cancelled=cancelled)
