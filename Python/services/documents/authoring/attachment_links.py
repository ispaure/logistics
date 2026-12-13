"""Links from a Markdown file outside a Notes Library to files beside it.

Without a library there is no vault to search for ``[[name]]``, so a note
links files the way every Markdown reader understands: a relative path from
the note's folder (``![photo](images/photo.png)``, ``[Report.pdf](../Report.pdf)``).

A relative path needs both files on the same drive. A file elsewhere (another
Windows drive, a network share) or a pasted picture has to be saved somewhere
the note can reach first; the editor asks where.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from commonUtils.runtime.operations import check_cancelled

# Pictures Markdown readers show in place (``![...](...)``).
LINKED_PICTURES = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.svg', '.webp', '.avif'}
COPY_LIMIT = 256 * 1024 * 1024


class LinkRefused(ValueError):
    """The note cannot link this file; the message tells the user why."""


def relative_target(note, file):
    """The link target for ``file`` from ``note``: a quoted relative path, or
    None when no relative path reaches it (another drive or share)."""
    # Resolved, so a folder reached through a link (/var and /private/var on
    # macOS) gives the same short path as the folder itself.
    note, file = Path(note).resolve(), Path(file).resolve()
    try:
        if file.anchor.casefold() != note.anchor.casefold():
            return None
        relative = os.path.relpath(file, note.parent)
    except ValueError:  # Windows: a different drive
        return None
    return quote(Path(relative).as_posix(), safe='/')


def markdown_link(name, target):
    """``![photo](target)`` for pictures, ``[Report.pdf](target)`` for other files."""
    path = PurePosixPath(name)
    picture = path.suffix.lower() in LINKED_PICTURES
    label = path.stem if picture else path.name
    for char in '\\[]':
        label = label.replace(char, '\\' + char)
    return f'{"!" if picture else ""}[{label}]({target})'


@dataclass(frozen=True)
class LinkPlan:
    """One file for the note: link ``path`` as it is, or first save ``source``
    (a local path or bytes) at ``path``."""
    path: Path
    source: object = None


def carry_out(note, plans, *, cancelled=lambda: False):
    """Save the copies the plans ask for, then return the links, one per line."""
    links = []
    for plan in plans:
        check_cancelled(cancelled)
        if plan.source is not None:
            save_copy(plan.source, plan.path, cancelled=cancelled)
        target = relative_target(note, plan.path)
        if target is None:
            raise LinkRefused(unreachable_message(plan.path.name))
        links.append(markdown_link(plan.path.name, target))
    return '\n'.join(links)


def save_copy(source, destination, *, cancelled=lambda: False):
    """Write ``source`` (bytes, or a local file) at ``destination``.

    The save dialog that chose ``destination`` already asked before replacing
    a file; the copy is written next to it first, then moved into place.
    """
    from services.documents.storage import read_local_bytes
    data = source if isinstance(source, bytes) else read_local_bytes(source, max_bytes=COPY_LIMIT,
                                                                      cancelled=cancelled)
    destination = Path(destination)
    if not isinstance(source, bytes) and Path(source).resolve() == destination.resolve():
        return destination
    temporary = destination.with_name(f'.{destination.name}.logistics-copy')
    check_cancelled(cancelled)
    try:
        temporary.write_bytes(data)
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return destination


def unreachable_message(name):
    return (f'“{name}” is on another drive, so this note cannot link to it with a relative path. '
            'Save a copy on the same drive as the note, or move the note.')
