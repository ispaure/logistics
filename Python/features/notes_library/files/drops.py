"""What a file dropped on an open Notes Library document becomes.

These are the rules; desktop (``document/desktop/drops.py``) and mobile
(``document/mobile/drops.py``) only find the document under the pointer and
put the result in place. Every drop takes the same three steps:

1. ``usable_files(target, entries)``: which files this kind of document can
   use, and a message for each one it refuses (shown in an OK dialog).
2. ``prepare_drop(...)``: off the GUI thread, copy files from outside the
   library in, then turn the files into what the document takes:

   =========== ============================ =================================
   target      document                     prepared result
   =========== ============================ =================================
   markdown    ``.md`` note                 link text, ``[[report.pdf]]``
   canvas      ``.canvas``                  vault paths for file cards
   board       ``.bettercanvas``            vault paths for file cards
   notebook    ``.rmdoc``                   picture data URLs for the page
   =========== ============================ =================================

3. The editor puts that result where the file was dropped.

Links use the shortest spelling that still names that one file
(``[[report.pdf]]``, or ``[[2024/report.pdf]]`` when another ``report.pdf``
exists); pictures are embedded (``![[photo.png]]``). Files from outside the
library, and pictures pasted from the clipboard, are saved in the note's
attachment folder (``library_settings``: the library's own setting, else the
vault's, else beside the note; see ``attachments.py``). Boards embed outside
files themselves, so the hosts leave those drops to the board page.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from services.documents.dropped_files import PastedFile
from .attachments import import_file, save_attachment

# Pictures a note shows in place (``![[...]]``).
EMBEDDED_IMAGES = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.svg', '.webp', '.avif'}
# Pictures a notebook page can decode and convert to its own PNG pictures.
NOTEBOOK_PICTURES = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'}
PICTURE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
                 '.bmp': 'image/bmp', '.webp': 'image/webp'}
# The notebook's own Add image limit.
PICTURE_LIMIT = 12 * 1024 * 1024
# The OK dialog's title for refused drops (desktop and mobile).
REFUSED_TITLE = 'File Not Added'
# Characters a wiki link cannot carry; such names get a Markdown link instead.
_WIKI_UNSAFE = set('[]|#^')


class DropRefused(ValueError):
    """The open document cannot use the dropped file; the message tells the user why."""


def drop_target(path):
    """The kind of drop an open document takes: markdown, canvas, board, notebook or None."""
    suffix = PurePosixPath(path or '').suffix.lower()
    if suffix in ('.md', '.markdown'):
        return 'markdown'
    return {'.canvas': 'canvas', '.bettercanvas': 'board', '.rmdoc': 'notebook'}.get(suffix)


def check_drop(target, name, *, directory=False):
    """Raise ``DropRefused`` when a document of kind ``target`` cannot use ``name``."""
    shown = PurePosixPath(name).name or name
    if directory:
        raise DropRefused(f'“{shown}” is a folder. Drop files to link them.')
    if target == 'notebook' and PurePosixPath(name).suffix.lower() not in NOTEBOOK_PICTURES:
        raise DropRefused(f'Notebook pages take pictures only (PNG, JPEG, GIF, BMP or WebP). '
                          f'“{shown}” was not added.')
    if target is None:
        raise DropRefused(f'This document cannot take dropped files. “{shown}” was not added.')


def usable_files(target, items):
    """Split dropped items into usable ones and refusal messages.

    Items are ``(path, directory)`` entries or ``PastedFile`` pictures; usable
    entries come back as their paths, pasted pictures as themselves.
    """
    usable, refused = [], []
    for item in items:
        if isinstance(item, PastedFile):
            name, directory, value = item.name, False, item
        else:
            (name, directory), value = item, item[0]
        try:
            check_drop(target, str(name), directory=directory)
            usable.append(value)
        except DropRefused as error:
            refused.append(str(error))
    return usable, refused


def root_relative_path(library_root, path):
    """A library path as the vault spells it: relative to the library root."""
    root = (library_root or '').strip('/')
    path = path.strip('/')
    if root and (path == root or path.startswith(root + '/')):
        return path[len(root):].lstrip('/')
    return path


def link_target(path, by_name, library_root=''):
    """The shortest trailing part of ``path`` that no other library file ends with.

    ``by_name`` maps a file name to the library paths with that name (see
    ``NotesLibrary.file_inventory``). The result is what the shared link
    resolver turns back into ``path``.
    """
    relative = root_relative_path(library_root, path)
    parts = relative.split('/')
    others = [root_relative_path(library_root, other) for other in by_name.get(parts[-1], ())]
    others = [other for other in others if other != relative]
    for count in range(1, len(parts) + 1):
        suffix = '/'.join(parts[-count:])
        if not any(other == suffix or other.endswith('/' + suffix) for other in others):
            return suffix
    return relative


def wiki_link(path, by_name, library_root=''):
    """``[[name]]`` for a library file (``![[name]]`` for pictures).

    Markdown notes drop their ``.md`` in the link. A name that
    cannot appear inside ``[[...]]`` gets a Markdown link to its vault path.
    """
    target = link_target(path, by_name, library_root)
    suffix = PurePosixPath(target).suffix.lower()
    embed = '!' if suffix in EMBEDDED_IMAGES else ''
    if _WIKI_UNSAFE & set(target):
        label = PurePosixPath(target).stem
        for char in '\\[]':
            label = label.replace(char, '\\' + char)
        return f'{embed}[{label}](<{quote(root_relative_path(library_root, path), safe="/")}>)'
    if suffix == '.md':
        target = target[:-3]
    return f'{embed}[[{target}]]'


def wiki_links(paths, by_name, library_root=''):
    """Links for several dropped files, one per line."""
    return '\n'.join(wiki_link(path, by_name, library_root) for path in paths)


def link_label(link):
    """What a link chip shows: the linked name without brackets."""
    text = link.lstrip('!')
    if text.startswith('[['):
        return text[2:-2]
    return text[1:text.index(']')] if ']' in text else text


def picture_source(name, data):
    """A data URL the notebook page decodes and converts to its own picture."""
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in PICTURE_TYPES:
        raise DropRefused(f'Notebook pages take pictures only. “{PurePosixPath(name).name}” was not added.')
    if len(data) > PICTURE_LIMIT:
        raise DropRefused(f'“{PurePosixPath(name).name}” is larger than 12 MiB. Choose a smaller picture.')
    return f'data:{PICTURE_TYPES[suffix]};base64,' + base64.b64encode(data).decode('ascii')


def read_library_picture(library, path, *, cancelled=lambda: False):
    """Bytes of a library picture, bounded like the notebook's Add image."""
    from services.documents.storage import DocumentResource
    check_drop('notebook', path)
    try:
        with DocumentResource(library.provider, path, independent=False, max_bytes=PICTURE_LIMIT) as resource:
            return resource.read(cancelled=cancelled)
    except ValueError as error:
        raise DropRefused(f'“{PurePosixPath(path).name}” could not be read: {error}') from error


def prepare_links(library, paths, *, cancelled=lambda: False):
    """The text a Markdown note gets for dropped library files."""
    inventory = library.file_inventory(cancelled=cancelled)
    for path in paths:
        names = inventory.setdefault(PurePosixPath(path).name, [])
        if path not in names:
            names.append(path)
    return wiki_links(paths, inventory, library.root)


@dataclass(frozen=True)
class PreparedDrop:
    """Step 2's result: what the document takes, and files copied into the library for it."""
    content: object
    copied: tuple = ()
    interruption: 'InterruptedImport | None' = None


@dataclass(frozen=True)
class InterruptedImport:
    """Paths already resolved, in input order. Never retain the caller's file bytes."""
    paths: tuple
    message: str


def _interrupted(paths, copied, remaining, failure):
    names = [item.name if isinstance(item, PastedFile) else PurePosixPath(str(item)).name for item in remaining]
    lines = []
    if copied:
        lines.append('Saved in Files\n' + '\n'.join(copied))
    if names:
        lines.append(f'Could not add “{names[0]}”. {failure}')
        if len(names) > 1:
            lines.append('Still waiting\n' + '\n'.join(names[1:]))
    else:
        lines.append(f'Could not create links. {failure}')
    lines.append('Retry skips files already saved. Cancel leaves the note unchanged.')
    return InterruptedImport(tuple(paths), '\n\n'.join(lines))


def _resolve_file(library, document, item, local, cancelled):
    if isinstance(item, PastedFile):
        return save_attachment(library, document, item.name, item.data, cancelled=cancelled), True
    if local:
        linked = local_link(library, item)
        if linked is None:
            return import_file(library, document, item, cancelled=cancelled), True
        return linked, False
    return library.contained(item), False


def local_link(library, physical):
    """Only an exact ordinary file inside the receiving library can be linked in place."""
    provider = library.provider
    if getattr(provider, 'private', False) or getattr(provider, 'storage_namespace', None) != 'local':
        return None
    physical = Path(physical)
    if not physical.is_absolute():
        return None
    try:
        relative = physical.relative_to(provider.root) if physical.is_relative_to(provider.root) else (
            physical.relative_to(provider.root.resolve()))
        target = library.contained(relative.as_posix())
        if provider.transfer_location(target) == physical.resolve() and not library.entry(target)['directory']:
            return target
    except (OSError, ValueError):
        pass
    return None


def prepare_drop(library, target, document, items, *, local=False, embed=None, cancelled=lambda: False, resume=None):
    """Step 2: what the open ``document`` (a library path) gets for usable ``items``.

    Items are paths (``local`` ones come from a file manager) and pasted
    pictures; anything new is saved in the note's attachment folder first.
    """
    if target == 'notebook':
        return PreparedDrop([picture_source(*_picture(library, item, local, cancelled)) for item in items])
    paths = list(resume.interruption.paths) if resume else []
    copied = list(resume.copied) if resume else []
    cards, interruption = [], None
    items = tuple(items)
    for index in range(len(paths), len(items)):
        item = items[index]
        if isinstance(item, PastedFile) and target == 'board' and embed is not None:
            cards.append(dict(file=embed(item.name, item.data), source='board'))
            continue
        try:
            path, saved = _resolve_file(library, document, item, local, cancelled)
        except (OSError, ValueError) as failure:
            if target != 'markdown' or len(items) == 1:
                raise
            interruption = _interrupted(paths, copied, items[index:], failure)
            break
        if saved:
            copied.append(path)
        paths.append(path)
        if target != 'markdown':
            cards.append(root_relative_path(library.root, path))
    if target == 'markdown':
        try:
            content = prepare_links(library, paths, cancelled=cancelled) if paths else ''
        except (OSError, ValueError) as failure:
            if not copied:
                raise
            # A failed inventory read must never cause a second publication.
            content = ''
            interruption = interruption or _interrupted(paths, copied, (), failure)
        return PreparedDrop(content, tuple(copied), interruption)
    return PreparedDrop(cards, tuple(copied))


def _picture(library, item, local, cancelled):
    """``(name, bytes)`` of a picture for a notebook page."""
    if isinstance(item, PastedFile):
        return item.name, item.data
    return str(item), _read_picture(library, item, local, cancelled)


def _read_picture(library, path, local, cancelled):
    if not local:
        return read_library_picture(library, library.contained(path), cancelled=cancelled)
    from services.documents.storage import read_local_bytes
    try:
        return read_local_bytes(path, max_bytes=PICTURE_LIMIT, cancelled=cancelled)
    except ValueError as error:
        raise DropRefused(f'“{PurePosixPath(str(path)).name}” could not be read: {error}') from error
