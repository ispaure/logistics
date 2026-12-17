"""Rooted library search, daily-note discovery and verified file commands."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath
from dataclasses import replace
from sqlite3 import Error as DatabaseError
from commonUtils.runtime.operations import OperationCancelled, check_cancelled
from commonUtils.search.names import natural_name_key
from commonUtils.search.providers import SearchResult, search_resources
from services.documents.mutations import delete_document_tree, copy_document_tree, copy_document_sibling


def focus(library, path=None):
    """Register only ordinary local scheduling hints; never persist private paths."""
    from commonUtils.filesystem.index.store import directory_index_path
    from services.directory_index import focus as hint
    from services.documents.collection_drive import ordinary_index_provider
    if library.filename_listing is None and ordinary_index_provider(library.provider):
        database = library.index_database or directory_index_path()
        path = library.root if path is None else library.contained(path)
        hint(database, library._index_hint, (library.provider.root / path,))
        library._index_hint_database = database


def clear_focus(library):
    database = library._index_hint_database
    if database is None:
        return
    from services.directory_index import focus as hint
    hint(database, library._index_hint)
    library._index_hint_database = None


def directory_index(library):
    """Admit only known ordinary filesystem providers to the shared cache."""
    from services.documents.collection_drive import ordinary_index_provider

    provider = library.provider
    if not ordinary_index_provider(provider):
        return None
    from services.directory_index import cache_for
    from commonUtils.filesystem.local_access import check_local_path
    folder = provider._locate(library.root)
    check_local_path(folder, recursive=True)
    return cache_for(library.index_database), folder


def _indexed_filename_search(library, cache, root, query, *, visible, cancelled, progress, folder_pages):
    from commonUtils.search.indexed import IndexedLocalSearch
    from services.directory_index import foreground
    searcher = IndexedLocalSearch(cache.database, eligible=lambda provider: True, cache=cache)
    allowed = {}
    def project(result):
        rows = []
        cached_files = {row['path'] for row in result.rows if not row['directory']} if result.cached else set()
        for row in result.rows:
            check_cancelled(cancelled)
            try:
                path = library.contained(row['path'])
            except ValueError:
                continue
            if visible is not None:
                if not visible(path, directory=row['directory']):
                    continue
                parent = str(PurePosixPath(path).parent)
                permitted = True
                while parent not in ('.', '', library.root):
                    if parent not in allowed:
                        allowed[parent] = visible(parent, directory=True)
                    if not allowed[parent]:
                        permitted = False
                        break
                    parent = str(PurePosixPath(parent).parent)
                if not permitted:
                    continue
            if folder_pages is not None and row['directory']:
                if result.cached:
                    page = str(PurePosixPath(path) / (PurePosixPath(path).name + '.md'))
                    folder_pages[path] = page if page in cached_files else None
                elif path not in folder_pages:
                    folder_pages[path] = library.folder_page(path, cancelled=cancelled)
            rows.append(row)
        return SearchResult(rows, result.scanned, result.complete, result.errors, cached=result.cached)
    with cache, foreground(cache.database, root):
        saved = cache.peek(root, cancelled=cancelled)
        warm = saved is not None
        if saved is not None:
            saved.close()
        if warm:
            if progress is not None:
                searcher.cached(library.provider, library.root, query, cancelled=cancelled,
                                progress=lambda result: progress(project(result)))
            # Retain saved rows while refreshing; do not replace them with the
            # smaller prefix of a second traversal. Final reconciliation wins.
            searcher.prepare(library.provider, library.root, cancelled=cancelled)
            if folder_pages is not None:
                folder_pages.clear()
        return project(searcher.search(library.provider, library.root, query, cancelled=cancelled,
            progress=(lambda result: progress(project(result))) if progress is not None and not warm else None))


def search(library, query, *, include_text, visible=None, cancelled=lambda: False, progress=None,
           collapse_folder_notes=False, use_shared_index=True):
    """Search the library boundary; hosts own scheduling and progress publication."""
    folder_pages = {}

    children = library.search_children

    def listing(folder, *, cancelled):
        try:
            rows = children(folder, cancelled=cancelled)
        except ValueError as error:
            if cancelled():
                raise OperationCancelled() from error
            # Unsupported or oversized folders make the result incomplete.
            raise OSError(str(error)) from error
        if visible is not None:
            rows = [row for row in rows if visible(row['path'], directory=row['directory'])]
        if collapse_folder_notes and folder != library.root:
            landing = PurePosixPath(folder).name + '.md'
            for row in rows:
                if not row['directory'] and row['name'] == landing:
                    folder_pages[folder] = row['path']
                    break
        return rows

    def project(result):
        pages = {row['path']: folder_pages[row['path']] for row in result.rows
                 if row['directory'] and folder_pages.get(row['path'])}
        represented = set(pages.values())
        rows = [dict(row, page=pages[row['path']]) if row['path'] in pages else row
                for row in result.rows if row['path'] not in represented]
        return SearchResult(rows, result.scanned, result.complete, result.errors, cached=result.cached)

    notify = progress
    if collapse_folder_notes and progress is not None:
        notify = lambda result: progress(project(result))
    read_text = library.read_text if include_text else None

    def run(report, *, load_match=None):
        folder_pages.clear()
        return search_resources(library.provider, library.root, query, cancelled=cancelled,
            list_children=listing, read_text=read_text, progress=report, load_match=load_match)

    if library.filename_listing is not None:
        with library.filename_listing() as cached:
            cached_only = False

            def children(folder, *, cancelled):
                return library.visible_rows(cached(library.contained(folder), cancelled=cancelled,
                                                   cached_only=cached_only))

            warm = False
            if notify is not None and not include_text and use_shared_index:
                def provisional(result):
                    if result.rows:
                        notify(replace(result, cached=True,
                                       rows=[dict(row, cached=True) for row in result.rows]))

                cached_only = True
                saved = run(provisional)
                warm = bool(saved.rows)
                if warm:
                    provisional(saved)
                cached_only = False
            result = run(None if warm else notify, load_match=library.entry)
        return project(result) if collapse_folder_notes else result

    index = directory_index(library) if not include_text and use_shared_index else None
    result = None
    if index is not None:
        cache, root = index
        try:
            result = _indexed_filename_search(library, cache, root, query, visible=visible,
                cancelled=cancelled, progress=notify,
                folder_pages=folder_pages if collapse_folder_notes else None)
        except (OSError, DatabaseError):
            pass  # Search remains available if the disposable index cannot be read or updated.
    if result is None:
        result = run(notify)
    return project(result) if collapse_folder_notes else result


def ranked_search_rows(rows):
    """Filename matches precede body matches, with natural filename/path order."""
    return sorted(rows, key=lambda row: (row.get('content_match', False),
        natural_name_key(PurePosixPath(row['path']).name), natural_name_key(row['path'])))


def daily_notes(library, *, visible=lambda path, **kw: True, cancelled=lambda: False):
    """Index names only; never read note bodies or hidden configuration."""
    from datetime import date
    result, count = {}, 0
    pending = [(library.root, 0)]
    while pending:
        folder, depth = pending.pop()
        check_cancelled(cancelled)
        if depth > 100:
            raise ValueError('Calendar exceeds 100 folder levels.')
        for row in library.folders(folder, cancelled=cancelled):
            count += 1
            if count > 10000:
                raise ValueError('Calendar exceeds 10,000 entries.')
            if not visible(row['path'], directory=row['directory']):
                continue
            if row['directory']:
                pending.append((row['path'], depth + 1))
            elif row['name'].lower().endswith('.md'):
                name = row['name'][:-3]
                try:
                    day = date.fromisoformat(name)
                except ValueError:
                    continue
                if day.isoformat() == name:
                    result.setdefault(name, []).append(row['path'])
    return {day: sorted(paths) for day, paths in result.items()}


def remove(library, path, *, cancelled=lambda: False):
    if not library.supports('delete'):
        raise PermissionError('This Notes Library cannot delete files.')
    path = library.contained(path)
    if path == library.root:
        raise ValueError('Cannot delete the Notes Library root.')
    return delete_document_tree(library.provider, path, cancelled=cancelled)


def copy(library, source, target=None, *, cancelled=lambda: False):
    """Validate the library boundary before host-owned verified publication."""
    if not all(library.supports(action) for action in ('create', 'rename', 'delete')):
        raise PermissionError('This Notes Library cannot copy files.')
    source = library.contained(source)
    target = library.contained(target) if target is not None else None
    if source == library.root or target == library.root:
        raise ValueError('Cannot copy or replace the Notes Library root.')
    if target is None:
        return copy_document_sibling(library.provider, source, cancelled=cancelled)
    return copy_document_tree(library.provider, source, target, cancelled=cancelled)


class LibraryFolderProvider:
    """The picker projection rooted at one Notes Library."""
    def __init__(self, library, *, exclude=None, files=None, visible=None):
        self.library = library
        self.root = library.provider.root / library.root
        self.exclude = library.contained(exclude) if exclude is not None else None
        self.files, self.visible = files, visible

    def __getattr__(self, name):
        return getattr(self.library.provider, name)

    def acquire(self):
        # The library owns this provider. A temporary picker borrows it; its
        # browser must not close the library's view when the picker retires.
        return lambda: None

    def relative(self, path):
        from pathlib import Path
        import posixpath
        if isinstance(path, Path) and path.is_absolute():
            full = self.library.contained(path)
        else:
            full = self.library.contained('/'.join(part for part in (self.library.root, str(path)) if part))
        if self.exclude is not None and (full == self.exclude or full.startswith(self.exclude + '/')):
            raise ValueError('Choose a folder outside the item being moved.')
        return '' if full == self.library.root else posixpath.relpath(full, self.library.root or '.')

    def library_path(self, path):
        return self.library.contained('/'.join(part for part in (self.library.root, self.relative(path)) if part))

    def entry(self, path):
        path = self.relative(path)
        entry = dict(self.library.entry(self.library_path(path)))
        entry['path'] = path
        return entry

    def list(self, path='', *, cancelled=lambda: False):
        rows = self.library.folders(self.library_path(path), cancelled=cancelled)
        result = []
        for row in rows:
            if self.visible is not None and not self.visible(row['path'], directory=row['directory']):
                continue
            if row['directory'] or (self.files is not None and self.files(row['path'])):
                try:
                    relative = self.relative(self.library.provider.root / row['path'])
                except ValueError:
                    continue
                result.append(dict(row, path=relative))
        return result


def renamed_path(source, name):
    """Rename accepts a single name; move destinations are chosen separately."""
    from commonUtils.runtime.resources.paths import resource_name
    import posixpath
    if not name.strip():
        raise ValueError('Enter a file or folder name.')
    return posixpath.join(posixpath.dirname(source), resource_name(name))
