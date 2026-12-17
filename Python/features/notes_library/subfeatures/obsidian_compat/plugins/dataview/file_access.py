"""One render's bounded, read-only file access for data view blocks."""

import json
import posixpath
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from commonUtils.runtime.operations import check_cancelled
from services.documents.storage import DocumentResource, DocumentSizeExceeded
from .....core.documents import MARKDOWN
from services.documents.storage import document_operation
from .dql.evaluate import run_query
from .pages import Pages


MAX_FILE = 2 * 1024 * 1024


MAX_TOTAL = 8 * 1024 * 1024


MAX_REQUESTS = 128


class ViewFiles:
    """One render's bounded read lease, without a persistent cleartext cache."""
    def __init__(self, library, note):
        self.library, self.note = library, library.contained(note)
        self.requests = self.total = 0
        self._pages = self._sized_index = None

    def page_index(self, cancelled, *, metadata=False, vault=False):
        """Discover pages and, for scripts, the visible vault file tree."""
        def page(path, size=None):
            relative = PurePosixPath(path).relative_to(self.library.root or '.').as_posix()
            file = dict(path=relative, folder=posixpath.dirname(relative),
                        name=PurePosixPath(relative).stem)
            if size is not None:
                file['size'] = size
            return dict(file=file)
        pages, folders, visited, entries = [], [self.library.root], set(), []
        count = 0
        with document_operation(self.library.provider, cancelled):
            discover_metadata = getattr(self.library.provider, 'note_file_entries', None)
            discover = getattr(self.library.provider, 'note_file_paths', None)
            if not vault and metadata and callable(discover_metadata):
                entries = discover_metadata(self.library.root, cancelled=cancelled)
                if len(entries) > 10000:
                    raise ValueError('Data view page discovery exceeds 10,000 entries.')
                pages = [page(self.library.contained(row['path']), row['size']) for row in entries]
                folders = []
            elif not vault and callable(discover) and not metadata:
                paths = discover(self.library.root, cancelled=cancelled)
                if len(paths) > 10000:
                    raise ValueError('Data view page discovery exceeds 10,000 entries.')
                pages = [page(self.library.contained(path)) for path in paths]
                folders = []
            while folders:
                check_cancelled(cancelled)
                folder = folders.pop()
                if folder in visited:
                    continue
                visited.add(folder)
                listing = getattr(self.library.provider, 'list_names', self.library.provider.list)
                rows = listing(folder, cancelled=cancelled)
                count += len(rows)
                if count > 10000:
                    raise ValueError('Data view page discovery exceeds 10,000 entries.')
                for row in rows:
                    check_cancelled(cancelled)
                    if row['name'].startswith('.'):
                        continue
                    path = self.library.contained(row['path'])
                    if posixpath.dirname(path) != folder:
                        raise ValueError('Invalid data view folder entry.')
                    if vault:
                        relative = PurePosixPath(path).relative_to(self.library.root or '.').as_posix()
                        entries.append(dict(path=relative, directory=row['directory'], size=row.get('size')))
                    if row['directory']:
                        folders.append(path)
                    elif PurePosixPath(path).suffix.lower() in MARKDOWN:
                        pages.append(page(path, row['size'] if metadata else None))
        value = dict(current=page(self.note), pages=sorted(pages, key=lambda row: row['file']['path']))
        if vault:
            value['entries'] = sorted(entries, key=lambda row: row['path'])
        self.counted(value)
        if metadata:
            self._sized_index = {key: value[key] for key in ('current', 'pages')}
        return value

    def counted(self, value):
        """Charge a reply to the worker against the render's 8 MiB budget."""
        size = len(json.dumps(value).encode('utf-8'))
        if self.total + size > MAX_TOTAL:
            raise ValueError('Data view reads exceed the 8 MiB limit.')
        self.total += size
        return value

    def pages(self, cancelled):
        """This render's pages, shared by every block; metadata loads on first use."""
        if self._pages is None:
            index = self._sized_index or self.page_index(cancelled, metadata=True)
            self._pages = Pages(self.library, index, cancelled=cancelled)
        self._pages.cancelled = cancelled
        return self._pages

    def resolve(self, path, origin=None, *, view=False):
        if not isinstance(path, str) or not path or len(path) > 4096:
            raise ValueError('Data view paths must be nonempty library paths.')
        parsed = urlsplit(path)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or '\\' in path or '\x00' in path:
            raise ValueError('Data views require paths inside this Notes Library.')
        if path.startswith('/'):
            path = path.lstrip('/')
        elif not view and (origin is not None or path.startswith(('./', '../'))):
            base = self.note
            if origin is not None:
                base = self.resolve(origin, view=True)
            relative = PurePosixPath(base).relative_to(self.library.root or '.').as_posix()
            path = posixpath.join(posixpath.dirname(relative), path)
        # Check hidden components before normalizing, too.
        if any(part.startswith('.') and part not in ('.', '..') for part in path.split('/')):
            raise ValueError('Hidden configuration is not available to data views.')
        path = posixpath.normpath(path)
        if path == '..' or path.startswith('../'):
            raise ValueError('Data view path is outside this Notes Library.')
        return self.library.contained(posixpath.join(self.library.root, path))

    def read(self, path, cancelled):
        check_cancelled(cancelled)
        with document_operation(self.library.provider, cancelled):
            try:
                info = self.library.entry(path)
            except FileNotFoundError:
                return None
            if info['directory']:
                return None
            if not 0 <= info['size'] <= MAX_FILE:
                raise ValueError('Data view file exceeds the 2 MiB limit.')
            remaining = MAX_TOTAL - self.total
            if info['size'] > remaining:
                raise ValueError('Data view reads exceed the 8 MiB limit.')
            try:
                with DocumentResource(self.library.provider, path, max_bytes=min(MAX_FILE, remaining), independent=False) as resource:
                    data = resource.read(cancelled=cancelled)
            except DocumentSizeExceeded as error:
                message = ('Data view reads exceed the 8 MiB limit.' if remaining < MAX_FILE
                           else 'Data view file exceeds the 2 MiB limit.')
                raise DocumentSizeExceeded(message) from error
        self.total += len(data)
        if self.total > MAX_TOTAL:
            raise ValueError('Data view reads exceed the 8 MiB limit.')
        return data.decode('utf-8-sig')

    def matching_case(self, path, cancelled):
        """Match explicit path components only; never scan descendants."""
        folder, visited = self.library.root, 0
        parts = PurePosixPath(path).relative_to(folder or '.').parts
        with document_operation(self.library.provider, cancelled):
            for index, name in enumerate(parts):
                check_cancelled(cancelled)
                try:
                    rows = self.library.provider.list(folder, cancelled=cancelled)
                except (FileNotFoundError, NotADirectoryError, ValueError):
                    return None
                visited += len(rows)
                if visited > 10000:
                    raise ValueError('Custom view path lookup exceeds 10,000 entries. Use the exact filename case.')
                matches = [row for row in rows if row['name'] == name]
                if not matches:
                    matches = [row for row in rows if row['name'].casefold() == name.casefold()]
                if len(matches) > 1:
                    raise ValueError('Several files match this custom view path. Use the exact filename case.')
                if not matches or (index < len(parts) - 1 and not matches[0]['directory']):
                    return None
                folder = self.library.contained(matches[0]['path'])
        return folder

    def request(self, message, *, cancelled=lambda: False):
        """Return a JSON reply; cancellation must propagate to the owning host."""
        check_cancelled(cancelled)
        identity = message.get('id')
        try:
            self.requests += 1
            if self.requests > MAX_REQUESTS:
                raise ValueError('Data views exceed the 128-request limit.')
            kind = message.get('kind')
            if kind == 'index':
                return dict(id=identity, value=self.page_index(cancelled, metadata=bool(message.get('metadata'))))
            if kind == 'vault':
                return dict(id=identity, value=self.page_index(cancelled, metadata=True, vault=True))
            if kind == 'pages':
                return dict(id=identity, value=self.counted(self.pages(cancelled).wire_index()))
            if kind == 'query':
                query = message.get('query')
                if not isinstance(query, str):
                    raise ValueError('Data view queries must be text.')
                return dict(id=identity, value=self.counted(run_query(query, self.pages(cancelled), cancelled=cancelled)))
            path = self.resolve(message.get('path'), message.get('origin'), view=kind == 'view')
            if kind == 'load':
                candidates = [path]
                if not PurePosixPath(path).suffix:
                    candidates.append(path + '.json')
                if message.get('origin') is None and not message['path'].startswith(('/', './', '../')):
                    relative = self.resolve('./' + message['path'])
                    if relative != path:
                        candidates.append(relative)
                        if not PurePosixPath(relative).suffix:
                            candidates.append(relative + '.json')
                value = None
                for candidate in candidates:
                    value = self.read(candidate, cancelled)
                    if value is not None:
                        break
            elif kind == 'view':
                candidates = [path] if path.endswith('.js') else [path + '.js', posixpath.join(path, 'view.js')]
                value = None
                for candidate in candidates:
                    code = self.read(candidate, cancelled)
                    if code is not None:
                        value = dict(code=code)
                        break
                if value is None:
                    for candidate in candidates:
                        matched = self.matching_case(candidate, cancelled)
                        code = self.read(matched, cancelled) if matched is not None else None
                        if code is not None:
                            value = dict(code=code)
                            break
                if value is None:
                    tried = [PurePosixPath(candidate).relative_to(self.library.root or '.').as_posix()
                             for candidate in candidates]
                    raise ValueError('Custom view not found. Looked inside this Notes Library for: ' + ' or '.join(tried))
            else:
                raise ValueError('Unsupported data view file operation.')
            return dict(id=identity, value=value)
        except (OSError, ValueError, UnicodeError) as error:
            return dict(id=identity, error=str(error)[:500])
