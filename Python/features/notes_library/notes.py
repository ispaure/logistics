"""Bounded provider-backed Notes Libraries with on-demand note-link lookup."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import posixpath
import os
from pathlib import PurePosixPath
from threading import RLock
from services.documents.storage import DocumentResource, DocumentSizeExceeded, document_remote
from services.documents.access import can_write

LIBRARY_MARKER = '.noteslibrary'
# Document history entry for the library graph. It cannot name a real file, so
# remaps, deletes and link resolution never match it.
GRAPH_ENTRY = '\x00graph'
GRAPH_TITLE = 'Library Graph'


def entry_name(path):
    """Display name of a document history entry: a file name or the graph."""
    return GRAPH_TITLE if path == GRAPH_ENTRY else posixpath.basename(path.rstrip('/')) or path


MARKDOWN = {'.md', '.markdown'}
TEXT = {'.json', '.jsonc', '.js', '.mjs', '.cjs', '.css', '.txt', '.csv',
        '.yaml', '.yml', '.toml', '.ini', '.xml', '.html', '.py', '.ts'}
CANVAS = {'.canvas', '.bettercanvas'}
DOCUMENTS = MARKDOWN | TEXT | CANVAS | {'.rmdoc', '.base'}
DOCUMENT_LABELS = {'md': 'Markdown', 'rmdoc': 'Remarkable Document', 'canvas': 'Canvas', 'bettercanvas': 'Better Canvas', 'base': 'Base',
                   'kanban': 'Kanban'}
# Document types stored with another type's filename suffix.
DOCUMENT_SUFFIXES = {'kanban': 'md'}


def document_suffix(kind):
    """The filename extension a creatable document type is saved with."""
    return DOCUMENT_SUFFIXES.get(kind, kind)
MAX_NOTE = 16 * 1024 * 1024


def document_limit(path):
    """Largest file the library reads for a document; board packages hold media."""
    from .better_canvas.package import MAX_FILE, SUFFIX
    return MAX_FILE if PurePosixPath(path).suffix.lower() == SUFFIX else MAX_NOTE
MAX_NOTE_IMAGES = 48 * 1024 * 1024
MAX_RENDERED_HTML = 96 * 1024 * 1024
MAX_IMAGE_HTML = 66 * 1024 * 1024  # Base64 expansion plus markup for 48 MiB.
MAX_PREVIEW_HTML = 128 * 1024 * 1024  # Room for host links, styling and scripts.


def breadcrumb_folders(root, path):
    """Ancestors below the selected library root, ordered from outermost."""
    parent = PurePosixPath(path).parent
    boundary = PurePosixPath(root or '.')
    parent.relative_to(boundary)
    folders = []
    while parent != boundary:
        folders.append(parent.as_posix())
        parent = parent.parent
    folders.reverse()
    # A notebook stored in a board shows the board as its folder.
    board = next((index for index, folder in enumerate(folders)
                  if folder.lower().endswith('.bettercanvas')), None)
    return folders if board is None else folders[:board + 1]


def fit_breadcrumbs(labels, width, measure=len, *, minimum=0, padding=0):
    """Shorten ancestors first, retaining the current filename and path order."""
    if not labels:
        return []
    def elide(text, available):
        if measure(text) <= available:
            return text
        while text and measure(text + '…') > available:
            text = text[:-1]
        return text + '…' if measure('…') <= available else ''
    separator = measure(' / ')
    current = labels[-1]
    if len(labels) == 1:
        return [elide(current, width)]
    # Keep the complete filename whenever it fits, even if that means omitting
    # the oldest ancestors. Only shorten the filename when it exceeds the row.
    current = elide(current, width)
    remaining = max(0, width - measure(current))
    count = len(labels) - 1
    while count and remaining < count * (separator + max(minimum, measure('…')) + padding):
        count -= 1
    result = [''] * (len(labels) - 1 - count)
    for i, label in enumerate(labels[len(result):-1]):
        available = max(0, (remaining - separator * (count - i)) / (count - i) - padding)
        value = elide(label, available)
        result.append(value)
        remaining -= max(minimum, measure(value)) + padding + separator
    return result + [current]


def document_kind(path):
    """The library's shared, filename-only document routing contract."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in MARKDOWN:
        return 'markdown'
    if suffix in TEXT:
        return 'text'
    if suffix in CANVAS:
        return 'canvas'
    return {'.rmdoc': 'notebook', '.base': 'base'}.get(suffix)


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


def operation(provider, cancelled):
    from services.documents.storage import document_operation
    return document_operation(provider, cancelled)


def local_library(provider):
    from services.documents.storage import document_remote
    return not document_remote(provider)


def vault_root(provider, directory, rows):
    if not local_library(provider):
        return None
    provider = getattr(provider, 'provider', provider)
    if not callable(getattr(provider, 'relative', None)):
        return None
    directory = provider.relative(directory)
    marker = posixpath.join(directory, LIBRARY_MARKER)
    obsidian = posixpath.join(directory, '.obsidian')
    # .noteslibrary is a marker file in older libraries and a settings folder in newer ones.
    if any(row['path'] == marker or (row['directory'] and row['path'] == obsidian) for row in rows):
        return directory
    return None


def find_libraries(provider, *, cancelled=lambda: False):
    """Inspect root and two folder levels; never traverse a library's contents."""
    from collections import deque
    from commonUtils.runtime.operations import check_cancelled
    pending, found, seen = deque([('', 0)]), [], set()
    with operation(provider, cancelled):
        while pending:
            check_cancelled(cancelled)
            folder, depth = pending.popleft()
            if folder in seen:
                continue
            seen.add(folder)
            rows = provider.list(folder, cancelled=cancelled)
            if vault_root(provider, folder, rows) is not None:
                found.append(folder)
                # A library owns its subtree; nested notebooks aren't libraries.
                continue
            if depth < 2:
                pending.extend((row['path'], depth + 1) for row in rows
                               if row['directory'] and not row['name'].startswith('.'))
    return found


def new_document_data(extension):
    """Initial bytes of a new library document of the given type."""
    if extension == 'canvas':
        from .canvas.json_canvas import NEW_CANVAS
        return NEW_CANVAS
    if extension == 'bettercanvas':
        from .better_canvas.package import new_board
        return new_board()
    if extension == 'base':
        from .bases.query import NEW_BASE
        return NEW_BASE
    if extension == 'kanban':
        from .kanban.board import NEW_KANBAN
        return NEW_KANBAN
    return b''


# Documents that open in a structured editor, in or outside a library window.
STANDALONE = CANVAS | {'.base'}


def standalone_root(provider, path):
    """Library root used to resolve links when a document opens on its own.

    The nearest enclosing folder marked as a Notes Library (or an Obsidian
    vault) wins, so vault-root file paths keep working; otherwise the
    document's own folder is the root.
    """
    folder = posixpath.dirname(provider.relative(path))
    candidate = folder
    while True:
        for marker in (LIBRARY_MARKER, '.obsidian'):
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


class NotesLibrary:
    def __init__(self, provider, root='', *, connection_index=None, index_database=None, filename_listing=None):
        if not local_library(provider):
            raise ValueError('Notes Library requires a local copy. Download or sync this folder first.')
        self.provider, self.root = provider, provider.relative(root)
        self.index_database = index_database
        self.filename_listing = filename_listing
        self._index_hint = object()
        self._index_hint_database = None
        self._link_folders = {}
        self._resolved_links = {}
        self._link_lock = RLock()
        self._links_closed = False
        self._media = {}
        from .connection_index import ConnectionIndex
        self.connection_index = connection_index if connection_index is not None else ConnectionIndex(provider)
        self._owns_connection_index = connection_index is None

    def close(self):
        """Retire in-memory names, including work completing after revocation."""
        from .library_files import clear_focus
        clear_focus(self)
        with self._link_lock:
            self._links_closed = True
            self._link_folders.clear()
            self._resolved_links.clear()
            media, self._media = self._media, {}
        if self._owns_connection_index:
            self.connection_index.close()
        for source in media.values():
            source.close()

    def _link_stamp(self, folder, *, cancelled=lambda: False):
        info = self.provider.transfer_location(folder, directory=True).stat()
        stamp = info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns
        if os.name == 'nt':
            # Windows can defer directory timestamp changes across rapid
            # create/delete operations. Both listing and resolution caches
            # validate names without reading document content or metadata.
            scan = getattr(self.provider, 'list_names', self.provider.list)
            rows = scan(folder, cancelled=cancelled)
            if len(rows) > 10000:
                raise ValueError('Note lookup exceeds the 10,000-entry limit. Use an explicit note path.')
            stamp += (tuple(sorted((row['name'], row['path'], row['directory']) for row in rows)),)
        return stamp

    def _link_listing(self, folder, cancelled):
        """Reuse names only while the validated local directory is unchanged."""
        from commonUtils.runtime.operations import check_cancelled
        check_cancelled(lambda: self._links_closed or cancelled())
        locate = getattr(self.provider, 'transfer_location', None)
        if document_remote(self.provider) or not callable(locate):
            return self.provider.list(folder, cancelled=cancelled)

        def revision():
            return self._link_stamp(folder, cancelled=cancelled)

        before = revision()
        with self._link_lock:
            check_cancelled(lambda: self._links_closed or cancelled())
            cached = self._link_folders.get(folder)
        if cached is not None and cached[0] == before:
            return cached[1]
        rows = self.provider.list(folder, cancelled=cancelled)
        check_cancelled(cancelled)
        # Do not keep stale size, content revision or modification metadata.
        names = [dict(name=row['name'], path=row['path'], directory=row['directory']) for row in rows]
        if revision() == before and len(names) <= 10000:
            with self._link_lock:
                check_cancelled(lambda: self._links_closed or cancelled())
                if sum(len(value[1]) for value in self._link_folders.values()) + len(names) > 10000:
                    self._link_folders.clear()
                self._link_folders[folder] = before, names
        return names

    @property
    def writable(self):
        return can_write(provider=self.provider)

    def contained(self, path):
        path = self.provider.relative(path)
        if self.root and path != self.root and not path.startswith(self.root + '/'):
            raise ValueError('That note is outside this Notes Library.')
        parts = PurePosixPath(path).relative_to(self.root or '.').parts
        if any(part.startswith('.') for part in parts):
            raise ValueError('Hidden configuration is not a note.')
        return path

    def folders(self, path, *, cancelled=lambda: False):
        path = self.contained(path)
        with operation(self.provider, cancelled):
            # Browsing, calendar and link inventories use names/types/sizes;
            # document admission obtains its own fresh revision through entry().
            listing = (getattr(self.provider, 'indexed_list', None)
                       or getattr(self.provider, 'list_names', None) or self.provider.list)
            rows = listing(path, cancelled=cancelled)
        if len(rows) > 10000:
            raise ValueError('Folder exceeds the 10,000-entry limit.')
        return self.visible_rows(rows)

    @staticmethod
    def visible_rows(rows):
        if len(rows) > 10000:
            raise ValueError('Folder exceeds the 10,000-entry limit.')
        return sorted((row for row in rows if not row['name'].startswith('.')),
            key=lambda row: (not row['directory'], row['name'].casefold()))

    def search_children(self, path, *, cancelled=lambda: False):
        indexed = getattr(self.provider, 'indexed_list', None)
        if indexed is None:
            return self.folders(path, cancelled=cancelled)
        return self.visible_rows(indexed(self.contained(path), cancelled=cancelled))

    def entry(self, path):
        if hasattr(self.provider, 'stat') and not hasattr(self.provider, 'entry'):
            info = self.provider.stat(path)
            return dict(size=info['Size'], directory=info['IsDir'], revision=self.provider._revision(info))
        return self.provider.entry(path)

    def folder_pages(self, rows, *, cancelled=lambda: False):
        """Resolve landing notes in one bounded provider batch when available."""
        folders = [self.contained(row['path']) for row in rows if row['directory']]
        paths = [self.contained(posixpath.join(folder, PurePosixPath(folder).name + '.md'))
                 for folder in folders]
        probe = getattr(self.provider, 'existing_files', None)
        if callable(probe):
            with operation(self.provider, cancelled):
                existing = probe(paths, cancelled=cancelled)
            return {folder: path if path in existing else None for folder, path in zip(folders, paths)}
        return {folder: self.folder_page(folder, cancelled=cancelled) for folder in folders}

    def folder_page(self, folder, *, cancelled=lambda: False, strict=False):
        """Probe only the conventional landing note, without listing descendants."""
        folder = self.contained(folder)
        path = self.contained(posixpath.join(folder, PurePosixPath(folder).name + '.md'))
        try:
            with operation(self.provider, cancelled):
                info = self.entry(path)
            return None if info.get('directory', False) else path
        except (FileNotFoundError, NotADirectoryError):
            return None
        except (OSError, ValueError):
            if strict:
                raise
            return None

    def playlist_note(self, path):
        """Resolve a file action to one Markdown note, including folder landings."""
        path = self.contained(path)
        if self.entry(path)['directory']:
            return self.folder_page(path)
        return path if document_kind(path) == 'markdown' else None

    def read(self, path, *, cancelled=lambda: False, limit=None):
        path = self.contained(path)
        if PurePosixPath(path).suffix.lower() not in MARKDOWN:
            raise ValueError('Choose a Markdown note.')
        before = self.entry(path)
        limit = MAX_NOTE if limit is None else min(limit, MAX_NOTE)
        limit_error = f'Markdown source is too large. This read has a {limit / (1024 * 1024):g} MiB source limit.'
        if before['directory'] or not 0 <= before['size'] <= limit + 4096:
            raise DocumentSizeExceeded(limit_error)
        try:
            with DocumentResource(self.provider, path, max_bytes=limit, independent=False) as resource:
                data = resource.read(cancelled=cancelled)
        except DocumentSizeExceeded as error:
            raise DocumentSizeExceeded(limit_error) from error
        data.decode('utf-8-sig')
        return data

    def load_note(self, path, *, current='', resolve_link=False, cancelled=lambda: False,
                  stage=lambda message: None):
        """Shared finding/reading stages; platform hosts own rendering/publication."""
        from commonUtils.runtime.operations import check_cancelled
        fragment = ''
        if resolve_link:
            stage('Finding file…')
            path, fragment = self.link(current, path, cancelled=cancelled)
        else:
            path = self.contained(path)
        check_cancelled(cancelled)
        stage('Reading ' + PurePosixPath(path).name + '…')
        data = self.read(path, cancelled=cancelled) if document_kind(path) == 'markdown' else None
        check_cancelled(cancelled)
        return path, fragment, data

    def read_text(self, path, *, cancelled=lambda: False):
        """Bounded content search for the same source types shown in Files."""
        from commonUtils.persistence.text import decode_bytes
        path = self.contained(path)
        kind = document_kind(path)
        if kind not in ('markdown', 'text', 'canvas', 'base'):
            return ''
        with DocumentResource(self.provider, path, max_bytes=document_limit(path), independent=False) as resource:
            data = resource.read(cancelled=cancelled)
            if kind == 'canvas':
                from .canvas.json_canvas import canvas_index
                return canvas_index(data)[0]
            return decode_bytes(data).text

    def create(self, name, parent=None, *, extension='md', notebook_max_bytes=None, cancelled=lambda: False):
        from services.documents.names import document_name
        if not self.writable:
            raise ValueError('This Notes Library is read-only.')
        name = document_name(name)
        if extension not in DOCUMENT_LABELS:
            raise ValueError('Choose a supported Notes Library document type.')
        suffix = document_suffix(extension)
        suffixes = MARKDOWN if suffix == 'md' else {'.' + suffix}
        if PurePosixPath(name).suffix.lower() not in suffixes:
            name += '.' + suffix
        path = self.contained(posixpath.join(self.root if parent is None else parent, name))
        data, limit = new_document_data(extension), MAX_NOTE
        if extension == 'rmdoc':
            from features.notebooks.notebook import Notebook, MAX_ARCHIVE
            limit = MAX_ARCHIVE if notebook_max_bytes is None else notebook_max_bytes
            data = Notebook.new(PurePosixPath(name).stem, max_bytes=limit).to_bytes()
        DocumentResource.publish(self.provider, path, data, max_bytes=limit, cancelled=cancelled)
        return path

    def supports(self, action):
        from commonUtils.runtime.resources.provider import capabilities
        return self.writable and getattr(capabilities(self.provider), action)

    def create_folder(self, name, parent=None, *, cancelled=lambda: False):
        from services.documents.names import document_name
        if not self.supports('create'):
            raise ValueError('This Notes Library cannot create folders.')
        path = self.contained(posixpath.join(self.root if parent is None else parent, document_name(name)))
        from services.documents.storage import create_document_folder
        create_document_folder(self.provider, path, cancelled=cancelled)
        return path

    def move(self, source, destination, *, cancelled=lambda: False):
        return self.move_with_change(source, destination, cancelled=cancelled).destination

    def move_with_change(self, source, destination, *, cancelled=lambda: False):
        """Publish the move and return the paths needed to reconcile open notes."""
        from commonUtils.persistence.publication import mutation_lock
        from services.documents.storage import move_document_resource
        from .navigation import PathChange

        if not self.supports('rename'):
            raise ValueError('This Notes Library cannot move notes.')
        source, destination = self.contained(source), self.contained(destination)
        if source == self.root or destination == self.root:
            raise ValueError('Cannot move or replace the Notes Library root.')
        if destination == source or destination.startswith(source + '/'):
            raise ValueError('Choose a different destination outside the selected folder.')
        old_name, new_name = PurePosixPath(source).name, PurePosixPath(destination).name
        with mutation_lock:
            with operation(self.provider, cancelled):
                directory = self.entry(source)['directory']
                if not directory and PurePosixPath(destination).suffix.lower() != PurePosixPath(source).suffix.lower():
                    raise ValueError('Keep the document filename extension.')
                note = (self.folder_page(source, cancelled=cancelled, strict=True)
                        if directory and old_name != new_name else None)
                if note is None:
                    move_document_resource(self.provider, source, destination, cancelled=cancelled)
                    return PathChange(source, destination)
                renamed_note = posixpath.join(source, new_name + '.md')
                move_document_resource(self.provider, note, renamed_note, cancelled=cancelled)

            # The note rename has committed. Finish or restore it even if the
            # caller cancels while the pair is being published.
            try:
                move_document_resource(self.provider, source, destination)
            except Exception:
                try:
                    move_document_resource(self.provider, renamed_note, note)
                except Exception as error:
                    raise OSError('Folder rename failed and its landing note could not be restored. Refresh the folder to check its contents.') from error
                raise
        return PathChange(source, destination, landing_note=(note, posixpath.join(destination, new_name + '.md')))

    def _document_media(self, path, *, cancelled=lambda: False):
        from commonUtils.runtime.operations import check_cancelled
        from services.documents.markdown_media import MarkdownMedia
        path = self.contained(path)
        with self._link_lock:
            check_cancelled(cancelled)
            if self._links_closed:
                raise ValueError('Notes Library closed.')
            if path not in self._media:
                self._media[path] = MarkdownMedia(self.provider, path, root=self.root, entry=self.entry,
                                                 max_image_bytes=MAX_NOTE_IMAGES,
                                                 resolve=lambda target: self.link(path, target)[0])
            return self._media[path]

    def open_embedded_video(self, path, target, *, cancelled=lambda: False):
        """Resolve one requested embed and prepare its revocable range stream."""
        from commonUtils.runtime.operations import check_cancelled
        from services.documents.markdown_media import video_reference
        if not video_reference(target):
            return None
        requested_cancelled = cancelled
        cancelled = lambda: self._links_closed or requested_cancelled()
        check_cancelled(cancelled)
        with operation(self.provider, cancelled):
            media = self._document_media(path, cancelled=cancelled)
            result = media(target, cancelled=cancelled, replace_oldest=True,
                resolve=lambda reference: self.link(path, reference, cancelled=cancelled)[0])
        return result[1] if result is not None else None

    def stream_video(self, document, path, *, cancelled=lambda: False):
        """Stream a library video that ``document`` shows by exact path, such as a canvas card."""
        from commonUtils.runtime.operations import check_cancelled
        check_cancelled(cancelled)
        with operation(self.provider, cancelled):
            media = self._document_media(document, cancelled=cancelled)
            # The name only carries the suffix; the resolver supplies the checked path.
            result = media('video' + PurePosixPath(path).suffix.lower(), cancelled=cancelled,
                           replace_oldest=True, resolve=lambda _target: path)
        return result[1] if result is not None else None

    def stream_document_video(self, document, key, open_content, *, cancelled=lambda: False):
        """Stream a video that ``document`` stores itself (a board's embedded file)."""
        return self._document_media(document, cancelled=cancelled).stream(key, open_content)

    def image_source(self, path, *, cancelled=lambda: False, on_video=None, batch=False):
        source = self._document_media(path, cancelled=cancelled)
        inventory = None

        def matches(name, _lookup):
            nonlocal inventory
            if inventory is None:
                inventory = self._media_paths(cancelled)
            return [candidate for candidate in inventory.get(PurePosixPath(name).name, ())
                    if candidate == name or candidate.endswith('/' + name)]

        return source.render_source(resolve=lambda target:
            self.link(path, target, cancelled=cancelled, media_matches=matches if batch else None)[0],
            on_video=on_video)

    def file_inventory(self, *, cancelled=lambda: False):
        """Visible library files by name ({name: [paths]}), bounded like link lookups."""
        return self._media_paths(cancelled)

    def _media_paths(self, cancelled):
        """Build one bounded, render-local inventory for multiple fallback links."""
        from commonUtils.runtime.operations import check_cancelled
        requested_cancelled = cancelled
        cancelled = lambda: self._links_closed or requested_cancelled()
        recursive = getattr(self.provider, 'search_entries', None)
        if recursive is not None:
            names = {}
            boundary = PurePosixPath(self.root or '.')
            try:
                for row in recursive(self.root, cancelled=cancelled, max_entries=10000):
                    path = PurePosixPath(row['path'])
                    if not row['directory'] and not any(part.startswith('.') for part in path.relative_to(boundary).parts):
                        names.setdefault(row['name'], []).append(self.contained(row['path']))
                return names
            except (OSError, ValueError):
                # The per-folder fallback prunes hidden subtrees before listing.
                check_cancelled(cancelled)
        pending, names, count = [self.root], {}, 0
        while pending:
            check_cancelled(cancelled)
            folder = pending.pop()
            rows = self.search_children(folder, cancelled=cancelled)
            count += len(rows)
            if count > 10000:
                raise ValueError('Note lookup exceeds the 10,000-entry limit. Use an explicit note path.')
            for row in rows:
                check_cancelled(cancelled)
                child = self.contained(row['path'])
                if row['directory']:
                    pending.append(child)
                else:
                    names.setdefault(row['name'], []).append(child)
        return names

    def release_media(self, current, *, active=lambda: True):
        with self._link_lock:
            if not active():
                return
            retired = [self._media.pop(path) for path in tuple(self._media) if path != current]
        for source in retired:
            source.close()

    def discard_media(self, path, *, active=lambda: True):
        """Retire one abandoned attempt without touching a newer document."""
        with self._link_lock:
            source = self._media.pop(path, None) if active() else None
        if source is not None:
            source.close()

    def link(self, current, target, *, cancelled=lambda: False, media_matches=None):
        from .link_policy import resolve_link
        from commonUtils.runtime.operations import check_cancelled
        requested_cancelled = cancelled
        cancelled = lambda: self._links_closed or requested_cancelled()
        with operation(self.provider, cancelled):
            check_cancelled(cancelled)
            cacheable = (media_matches is None and not document_remote(self.provider)
                         and callable(getattr(self.provider, 'transfer_location', None))
                         and not callable(getattr(self.provider, 'find_note_paths', None)))
            key = current, target
            with self._link_lock:
                cached = self._resolved_links.get(key) if cacheable else None
            if cached is not None:
                result, dependencies = cached
                try:
                    reusable = all(self._link_stamp(folder, cancelled=cancelled) == stamp for folder, stamp in dependencies.items())
                    if reusable:
                        self.entry(result[0])  # Validate provider access even on a cache hit.
                        return result
                except (FileNotFoundError, NotADirectoryError):
                    pass
            listings, dependencies = {}, {}
            def depend(folder):
                if not cacheable:
                    return
                while True:
                    try:
                        dependencies.setdefault(folder, self._link_stamp(folder, cancelled=cancelled))
                        return
                    except (FileNotFoundError, NotADirectoryError):
                        if folder == self.root:
                            raise
                        folder = posixpath.dirname(folder)
            count = 0
            def listing(folder):
                nonlocal count
                check_cancelled(cancelled)
                if folder not in listings:
                    depend(folder)
                    rows = self._link_listing(folder, cancelled)
                    count += len(rows)
                    if count > 10000:
                        raise ValueError('Note lookup exceeds the 10,000-entry limit. Use an explicit note path.')
                    listings[folder] = rows
                return listings[folder]

            def exists(candidate):
                check_cancelled(cancelled)
                try:
                    depend(posixpath.dirname(candidate))
                    return not self.entry(candidate)['directory']
                except (FileNotFoundError, NotADirectoryError):
                    return False

            def suffix_matches(name):
                find = getattr(self.provider, 'find_note_paths', None)
                if callable(find):
                    return [self.contained(match) for match in find(name, self.root, cancelled=cancelled)]
                matches, pending, seen = [], [self.root], set()
                while pending:
                    check_cancelled(cancelled)
                    folder = pending.pop()
                    if folder in seen:
                        continue
                    seen.add(folder)
                    for row in listing(folder):
                        check_cancelled(cancelled)
                        if row['name'].startswith('.'):
                            continue
                        child = self.contained(row['path'])
                        if row['directory']:
                            pending.append(child)
                        elif child.endswith('/' + name) or child == name:
                            matches.append(child)
                return matches

            lookup = suffix_matches if media_matches is None else lambda name: media_matches(name, suffix_matches)
            result = resolve_link(current, target, root=self.root, contained=self.contained,
                                  exists=exists, suffix_matches=lookup, cancelled=cancelled)
            # Providers with indexed lookup own its invalidation; do not cache
            # those results without directory dependencies from the lookup.
            if dependencies and cacheable and all(self._link_stamp(folder, cancelled=cancelled) == stamp for folder, stamp in dependencies.items()):
                with self._link_lock:
                    check_cancelled(cancelled)
                    if (len(self._resolved_links) >= 128
                            or sum(len(value[1]) for value in self._resolved_links.values()) + len(dependencies) > 10000):
                        self._resolved_links.clear()
                    self._resolved_links[key] = result, dependencies
            return result
