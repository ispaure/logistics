"""Bounded, cancellable local connection scans; no persistent plaintext index."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from urllib.parse import urlsplit
from pathlib import PurePosixPath
from commonUtils.runtime.operations import check_cancelled
from ..core.documents import MARKDOWN, CANVAS


def outgoing_connections(library, current, *, cancelled=lambda: False, visible=lambda path, **kw: True):
    """Resolve only this note's targets; never read other document bodies."""
    suffix = PurePosixPath(current).suffix.lower()
    if suffix not in MARKDOWN and suffix not in CANVAS:
        return dict(outgoing=[], unresolved=[], words=0, characters=0)
    note = library.connection_index.note(library, current, cancelled=cancelled)
    outgoing, unresolved = set(), set()
    for target in note['targets']:
        check_cancelled(cancelled)
        try:
            resolved = library.link(current, target, cancelled=cancelled)[0]
            if resolved != current and visible(resolved, directory=False):
                outgoing.add(resolved)
        except ValueError:
            if not urlsplit(target).scheme:
                unresolved.add(target)
    if note.get('file_targets'):
        from ..canvas.json_canvas import canvas_file
        from .catalog import allowed
        for target in note['file_targets']:
            check_cancelled(cancelled)
            try:
                resolved = canvas_file(library, target, visible=lambda path, **_: allowed(library, path, visible),
                                       cancelled=cancelled)
            except ValueError:
                continue
            if resolved != current:
                outgoing.add(resolved)
    return dict(outgoing=sorted(outgoing), unresolved=sorted(unresolved),
                words=note['words'], characters=note['characters'])


def connections(library, current, *, cancelled=lambda: False, visible=lambda path, **kw: True):
    """Read a detached backlink projection with the caller's visibility scope."""
    from .catalog import Catalog
    catalog = Catalog(library, visible, include_embeds=False).scan(cancelled, max_notes=5000)
    if current not in catalog.rows:
        return dict(incoming=[], outgoing=[], unresolved=[], words=0, characters=0)
    row = catalog.file(current)
    return dict(incoming=list(row['backlinks']), outgoing=list(row['links']),
                unresolved=sorted({raw for raw, path in row['unresolved']}),
                words=row['words'], characters=row['characters'])
