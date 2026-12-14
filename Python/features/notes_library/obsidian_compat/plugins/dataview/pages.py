"""The pages a data view sees: cheap file fields at once, note metadata on first use.

Names, paths, folders and sizes come from the bounded page index. Properties,
tags and links come from the library's shared connection catalog, which is only
scanned when a query or script first asks for them.
"""

import posixpath
import re
from datetime import date, datetime, timedelta
from pathlib import PurePosixPath

from commonUtils.formats.markdown import RawYAML

from .values import Link, parse_date

CHEAP_FILE_FIELDS = frozenset({'name', 'path', 'folder', 'ext', 'link', 'size'})
DAY_IN_NAME = re.compile(r'(\d{4})-?(\d{2})-?(\d{2})')
WIKI_LINK = re.compile(r'!?\[\[([^\[\]|#]*)(?:#([^\[\]|]*))?(?:\|([^\[\]]*))?\]\]')


def canonical_key(name):
    return re.sub(r'\s+', '-', name.strip()).casefold()


def field_lookup(mapping, name):
    """Exact field names first, then the case- and space-insensitive spelling."""
    if name in mapping:
        return mapping[name]
    wanted = canonical_key(name)
    for key, value in mapping.items():
        if canonical_key(key) == wanted:
            return value
    return None


def _timestamp(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value)
        except (OSError, OverflowError, ValueError):
            return None
    return None


class FileFields:
    """`file.*` of one page; metadata fields load the catalog on first access."""

    def __init__(self, page, file):
        self.page = page
        path = file['path']
        self.cheap = dict(name=file['name'], path=path, folder=file['folder'],
                          ext=PurePosixPath(path).suffix.lstrip('.'), size=file.get('size'), link=Link(path))

    def get(self, name):
        if name in self.cheap:
            return self.cheap[name]
        metadata = self.page.metadata()
        return metadata['file'].get(name) if metadata else None

    def fields(self):
        metadata = self.page.metadata()
        return dict(self.cheap, **(metadata['file'] if metadata else {}))

    def wire_value(self):
        return self.cheap['link']


class Page:
    def __init__(self, pages, file):
        self.pages = pages
        self.path = file['path']
        self.file = FileFields(self, file)

    def metadata(self):
        return self.pages.metadata(self.path)

    def field(self, name):
        if name == 'file':
            return self.file
        metadata = self.metadata()
        return field_lookup(metadata['fields'], name) if metadata else None

    def fields(self):
        metadata = self.metadata()
        return dict(metadata['fields'] if metadata else {}, file=self.file)

    def wire_value(self):
        return self.file.cheap['link']


class Pages:
    """One render's page set, shared by every block in the note."""

    def __init__(self, library, index, *, cancelled=lambda: False):
        self.library, self.cancelled = library, cancelled
        self.pages = [Page(self, row['file']) for row in index['pages']]
        self.by_path = {page.path: page for page in self.pages}
        current = index['current']['file']
        self.current = self.by_path.get(current['path']) or Page(self, current)
        self._metadata = None
        self._names = None

    # Link lookup -----------------------------------------------------------------
    def resolve(self, target, origin=None):
        """The library-relative path a link names, or its own spelling if missing."""
        if isinstance(target, Link):
            return target.path
        target = target.strip()
        match = WIKI_LINK.fullmatch(target)
        if match:
            target = match[1]
        target = target.split('#', 1)[0].strip().lstrip('/')
        if not target:
            return origin or self.current.path
        candidates = [target, target + '.md', target + '.markdown']
        base = posixpath.dirname(origin or self.current.path)
        if base:
            candidates += [posixpath.normpath(posixpath.join(base, name)) for name in candidates[:3]]
        for candidate in candidates:
            if candidate in self.by_path:
                return candidate
        if self._names is None:
            self._names = {}
            for page in self.pages:
                parts = PurePosixPath(page.path).with_suffix('').parts
                for index in range(len(parts)):
                    self._names.setdefault('/'.join(parts[index:]).casefold(), []).append(page.path)
        key = re.sub(r'\.(?:md|markdown)$', '', target, flags=re.IGNORECASE).casefold()
        matches = self._names.get(key, ())
        if len(matches) >= 1:
            return sorted(matches, key=lambda path: (path.count('/'), path))[0]
        return target if PurePosixPath(target).suffix else target + '.md'

    def link(self, target, display=None, origin=None):
        return Link(self.resolve(target, origin), display)

    def page(self, target, origin=None):
        return self.by_path.get(self.resolve(target, origin))

    # Metadata ----------------------------------------------------------------------
    def metadata(self, path):
        if self._metadata is None:
            self._load_metadata()
        return self._metadata.get(path)

    def _load_metadata(self):
        library = self.library
        root = (library.root or '').rstrip('/')
        rows = library.connection_index.files(library, visible=lambda path, **kwargs: True,
                                               cancelled=self.cancelled)

        def relative(path):
            return path[len(root) + 1:] if root and path.startswith(root + '/') else path

        wanted = set(self.by_path) | {self.current.path}
        metadata = {}
        for row in rows:
            path = relative(row['path'])
            if path in wanted:
                metadata[path] = row
        self._metadata = {}
        self._metadata = {path: self._fields(path, row, relative) for path, row in metadata.items()}

    def _value(self, value, origin, depth=0):
        if depth > 16:
            return None
        if isinstance(value, RawYAML):
            return value.text
        if isinstance(value, str):
            match = WIKI_LINK.fullmatch(value.strip())
            if match:
                return Link(self.resolve(match[1] or origin, origin), match[3] or None,
                            embed=value.strip().startswith('!'), subpath=match[2] or None)
            return value
        if isinstance(value, (list, tuple)):
            return [self._value(item, origin, depth + 1) for item in value]
        if isinstance(value, dict):
            return {str(key): self._value(item, origin, depth + 1) for key, item in value.items()}
        return value

    def _fields(self, path, row, relative):
        properties = row.get('properties') or {}
        frontmatter = {str(key): self._value(value, path) for key, value in properties.items()}
        declared = sorted({tag.lstrip('#') for tag in row.get('tags', ()) if isinstance(tag, str)}, key=str.casefold)
        etags = ['#' + tag for tag in declared]
        expanded = []
        for tag in declared:
            parts = tag.split('/')
            for index in range(1, len(parts) + 1):
                value = '#' + '/'.join(parts[:index])
                if value not in expanded:
                    expanded.append(value)
        aliases = field_lookup(frontmatter, 'aliases') or field_lookup(frontmatter, 'alias') or []
        if not isinstance(aliases, list):
            aliases = [aliases]
        name = PurePosixPath(path).stem
        day = None
        match = DAY_IN_NAME.search(name)
        if match:
            day = parse_date(f'{match[1]}-{match[2]}-{match[3]}')
        if day is None:
            declared_date = field_lookup(frontmatter, 'date')
            if isinstance(declared_date, (date, datetime)):
                day = declared_date
            elif isinstance(declared_date, str):
                day = parse_date(declared_date)
        mtime, ctime = _timestamp(row.get('mtime')), _timestamp(row.get('ctime'))
        file = dict(
            tags=expanded, etags=etags,
            outlinks=[Link(relative(target)) for target in row.get('links', ())],
            inlinks=[Link(relative(source)) for source in row.get('backlinks', ())],
            frontmatter=frontmatter, aliases=aliases, day=day,
            mtime=mtime, ctime=ctime,
            mday=mtime.date() if mtime else None, cday=ctime.date() if ctime else None,
            starred=False,
        )
        fields = {key: value for key, value in frontmatter.items() if key != 'file'}
        return dict(file=file, fields=fields)

    # Worker index --------------------------------------------------------------------
    def wire_index(self):
        """Every page with its metadata, as the dataviewjs worker decodes it."""
        def page(item):
            value = dict(item.fields())
            value['file'] = item.file.fields()
            return wire_value(value)
        return dict(current=page(self.current), pages=[page(item) for item in self.pages], content=True)


def wire_value(value, depth=0):
    if depth > 32:
        return None
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float('inf'), float('-inf')) else None
    if isinstance(value, Link):
        return {'$link': value.path, 'display': value.display, 'embed': value.embed, 'subpath': value.subpath}
    if isinstance(value, datetime):
        return {'$date': value.isoformat()}
    if isinstance(value, date):
        return {'$date': value.isoformat()}
    if isinstance(value, timedelta):
        return {'$duration': value.total_seconds()}
    if isinstance(value, (list, tuple)):
        return [wire_value(item, depth + 1) for item in value]
    if isinstance(value, dict):
        return {str(key): wire_value(item, depth + 1) for key, item in value.items()
                if not str(key).startswith('$')}
    return str(value)
