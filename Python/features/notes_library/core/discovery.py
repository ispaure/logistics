"""Finding, naming and creating Notes Libraries: the folder markers, library roots and on-device check."""

import posixpath
from pathlib import PurePosixPath
from services.documents.storage import document_operation
from ..config.library_folder import LIBRARY_MARKER
from .extensions import library_markers




def library_name(provider, root='', fallback='Notes Library'):
    if root:
        return PurePosixPath(root).name
    if getattr(provider, 'remote', None):
        from services.documents.storage import display_path
        return display_path(provider, '').rstrip(':')
    connection = getattr(provider, 'connection', None)
    if getattr(connection, 'remote', None):
        return connection.remote.rstrip(':')
    return provider.root.name or fallback


def local_library(provider):
    from services.documents.storage import document_remote
    return not document_remote(provider)


def marked_library_root(provider, directory, rows):
    if not local_library(provider):
        return None
    provider = getattr(provider, 'provider', provider)
    if not callable(getattr(provider, 'relative', None)):
        return None
    directory = provider.relative(directory)
    marker = posixpath.join(directory, LIBRARY_MARKER)
    others = {posixpath.join(directory, name) for name in library_markers()}
    # .noteslibrary is a marker file in older libraries and a settings folder in newer ones.
    if any(row['path'] == marker or (row['directory'] and row['path'] in others) for row in rows):
        return directory
    return None


def find_libraries(provider, *, cancelled=lambda: False):
    """Inspect root and two folder levels; never traverse a library's contents."""
    from collections import deque
    from commonUtils.runtime.operations import check_cancelled
    pending, found, seen = deque([('', 0)]), [], set()
    with document_operation(provider, cancelled):
        while pending:
            check_cancelled(cancelled)
            folder, depth = pending.popleft()
            if folder in seen:
                continue
            seen.add(folder)
            rows = provider.list(folder, cancelled=cancelled)
            if marked_library_root(provider, folder, rows) is not None:
                found.append(folder)
                # A library owns its subtree; nested notebooks aren't libraries.
                continue
            if depth < 2:
                pending.extend((row['path'], depth + 1) for row in rows
                               if row['directory'] and not row['name'].startswith('.'))
    return found


def standalone_root(provider, path):
    """Library root used to resolve links when a document opens on its own.

    The nearest enclosing folder marked as a Notes Library (by its own marker
    or a folder a sub-feature marks libraries with) wins, so library-root
    file paths keep working; otherwise the document's own folder is the root.
    """
    folder = posixpath.dirname(provider.relative(path))
    candidate = folder
    while True:
        for marker in (LIBRARY_MARKER, *library_markers()):
            try:
                provider.entry(posixpath.join(candidate, marker))
                return candidate
            except (OSError, KeyError, ValueError):
                pass
        if not candidate:
            return folder
        candidate = posixpath.dirname(candidate)


def create_library(provider, parent, name, *, cancelled=lambda: False):
    from commonUtils.runtime.resources.paths import resource_name
    from services.documents.storage import create_marked_document_folder

    name = resource_name(name.strip())
    if name.startswith('.'):
        raise ValueError('Choose a folder name that does not start with a dot.')
    if not local_library(provider):
        raise ValueError('Choose an on-device location.')
    folder = posixpath.join(provider.relative(parent), name)
    return create_marked_document_folder(provider, folder, LIBRARY_MARKER, cancelled=cancelled)
