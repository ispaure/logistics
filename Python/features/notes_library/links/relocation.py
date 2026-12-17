"""Repair authored vault references after moving a library entry."""

import json
import posixpath
from collections import defaultdict
from functools import lru_cache
from pathlib import PurePosixPath
from urllib.parse import quote

from commonUtils.formats.markdown import split_frontmatter
from commonUtils.runtime.operations import OperationCancelled, check_cancelled
from services.documents.storage import DocumentResource

from ..core.documents import CANVAS, MARKDOWN, document_limit
from ..core.extensions import document_types
from .catalog import MAX_ENTRIES
from .resolution import resolve_link
from .source_spans import markdown_destinations


class Inventory:
    """A checked name snapshot, with the same lookup precedence as navigation."""

    def __init__(self, library, files, folders, cancelled):
        self.library, self.files, self.folders = library, set(files), set(folders)
        suffixes = defaultdict(list)
        for path in self.files:
            name = posixpath.relpath(path, library.root or '.')
            while name:
                suffixes[name].append(path)
                name = name.partition('/')[2]

        @lru_cache(maxsize=4096)
        def lookup(folder, spelling):
            try:
                path, _ = resolve_link(posixpath.join(folder, '_'), spelling,
                    root=library.root, contained=library.contained, exists=self.files.__contains__,
                    suffix_matches=lambda name: suffixes.get(name, ()), cancelled=cancelled)
                return path
            except ValueError:
                return None

        self.lookup = lookup


def inventory(library, *, visible, cancelled):
    from ..files.operations import search

    rows = search(library, '', include_text=False, visible=visible, cancelled=cancelled, use_shared_index=False)
    if not rows.complete or len(rows.rows) > MAX_ENTRIES:
        raise ValueError('The complete library could not be scanned for links.')
    files, folders = [], []
    for row in rows.rows:
        (folders if row['directory'] else files).append(row['path'])
    return Inventory(library, files, folders, cancelled)


class References:
    def __init__(self, before, change, *, cancelled):
        self.before, self.change, self.cancelled = before, change, cancelled
        self.root = before.library.root or '.'
        self.after = Inventory(before.library, map(change.remap, before.files),
                               map(change.remap, before.folders), cancelled)

    def markdown_path(self, old, new, raw, wiki):
        from markdown_it.common.utils import unescapeAll

        name, marker, fragment = raw.strip().partition('#')
        if not name:
            return raw
        spelling = name if wiki else unescapeAll(name)
        target = self.before.lookup(posixpath.dirname(old), spelling)
        if target is None:
            return raw
        expected = self.change.remap(target)
        if self.after.lookup(posixpath.dirname(new), spelling) == expected:
            return raw
        path = posixpath.relpath(expected, posixpath.dirname(new) or '.')
        if not path.startswith('../'):
            path = './' + path
        safe = '/ ' if wiki else '/'
        if wiki and not PurePosixPath(name).suffix and PurePosixPath(path).suffix.lower() in MARKDOWN:
            shorter = path.rsplit('.', 1)[0]
            if self.after.lookup(posixpath.dirname(new), quote(shorter, safe=safe)) == expected:
                path = shorter
        value = quote(path, safe=safe) + marker + fragment
        return raw[:len(raw) - len(raw.lstrip())] + value + raw[len(raw.rstrip()):]

    def markup(self, text, old, new):
        if '[' not in text:
            return text
        return replace_spans(text, ((left, right, self.markdown_path(old, new, text[left:right], wiki))
                                    for left, right, wiki in markdown_destinations(text)))

    def markdown(self, text, old, new):
        parts = split_frontmatter(text)
        prefix = parts.prefix
        if parts.complete and parts.yaml_text:
            start = len(prefix.splitlines(keepends=True)[0])
            end = start + len(parts.yaml_text)
            prefix = prefix[:start] + rewrite_yaml(parts.yaml_text, lambda value: self.markup(value, old, new)) + prefix[end:]
        return prefix + self.markup(parts.body, old, new)

    def literal_path(self, name, *, folder=False):
        path = posixpath.normpath(posixpath.join(self.root, name))
        if path not in (self.before.folders if folder else self.before.files):
            return name
        moved = self.change.remap(path)
        return name if moved == path else posixpath.relpath(moved, self.root)

    def vault_link(self, raw, old):
        path, marker, fragment = raw.partition('#')
        if not path:
            return raw
        target = self.before.lookup(posixpath.dirname(old), path)
        if target is None:
            return raw
        moved = self.change.remap(target)
        origin = posixpath.dirname(self.change.remap(old))
        if moved == target and self.after.lookup(origin, path) == target:
            return raw
        return posixpath.relpath(moved, self.root) + marker + fragment

    def canvas(self, text, old, new):
        from ..canvas.json_canvas import CanvasSource

        source = CanvasSource(text)
        board = source.projection()
        for card in board['nodes']:
            if card['type'] == 'file' and card.get('source') != 'board':
                card['file'] = self.literal_path(card['file'])
            elif card['type'] == 'group' and card.get('background') and card.get('backgroundSource') != 'board':
                card['background'] = self.literal_path(card['background'])
            elif card['type'] in {'text', 'heading'} and 'text' in card:
                card['text'] = self.markdown(card['text'], old, new)
            elif card['type'] == 'todo' and 'items' in card:
                card['items'] = self.markup(card['items'], old, new)
        return source.updated(board)

    def rewrite(self, data, old, new, extension):
        from codecs import BOM_UTF8
        from ..better_canvas.package import BoardArchive, is_board_archive

        def edit(data, rewrite):
            text = data.decode('utf-8-sig')
            result = rewrite(text)
            return data if result == text else (BOM_UTF8 if data.startswith(BOM_UTF8) else b'') + result.encode('utf-8')

        if is_board_archive(data) and new.lower().endswith('.bettercanvas'):
            archive = BoardArchive.from_bytes(data)
            board = edit(archive.board, lambda text: self.canvas(text, old, new))
            members = dict(archive.members)
            for name in archive.notes():
                check_cancelled(self.cancelled)
                members[name] = edit(members[name], lambda text: self.markdown(text, old, new))
            return data if board == archive.board and members == archive.members else archive.with_board(board, members).to_bytes()
        suffix = PurePosixPath(new).suffix.lower()
        if suffix in MARKDOWN:
            return edit(data, lambda text: self.markdown(text, old, new))
        if extension is not None:
            return edit(data, lambda text: extension(text, old, self))
        return edit(data, lambda text: self.canvas(text, old, new))


def replace_spans(text, replacements):
    changes = sorted((start, end, value) for start, end, value in replacements if value != text[start:end])
    if not changes:
        return text
    parts, last = [], 0
    for start, end, value in changes:
        if start >= last:
            parts.extend((text[last:start], value))
            last = end
    return ''.join((*parts, text[last:]))


def rewrite_yaml(source, rewrite):
    from ruamel.yaml import YAML, YAMLError
    from ruamel.yaml.nodes import MappingNode, ScalarNode, SequenceNode

    try:
        root = YAML(typ='safe', pure=True).compose(source)
    except (YAMLError, ValueError, RecursionError):
        return source
    pending, visited, changes = [root], set(), []
    while pending:
        node = pending.pop()
        if id(node) in visited:
            continue
        visited.add(id(node))
        if isinstance(node, MappingNode):
            pending.extend(value for _, value in node.value)
        elif isinstance(node, SequenceNode):
            pending.extend(node.value)
        elif isinstance(node, ScalarNode) and node.tag == 'tag:yaml.org,2002:str' and not node.anchor:
            value = rewrite(node.value)
            if value != node.value:
                start, end = node.start_mark.index, node.end_mark.index
                raw = source[start:end]
                scalar = raw.rstrip('\r\n')
                changes.append((start, end, json.dumps(value, ensure_ascii=False) + raw[len(scalar):]))
    return replace_spans(source, changes)


def repair_references(before, change, *, cancelled):
    """Use revision-bound saves. A changed or unreadable file cannot undo a completed move."""
    library = before.library
    references = References(before, change, cancelled=cancelled)
    extensions = {kind.suffix: kind.rewrite_references for kind in document_types.values()
                  if kind.suffix and kind.rewrite_references is not None}
    formats = MARKDOWN | CANVAS | extensions.keys()
    updated, skipped = [], 0
    candidates = sorted(path for path in before.files if PurePosixPath(path).suffix.lower() in formats)
    for index, old in enumerate(candidates):
        new = change.remap(old)
        try:
            with DocumentResource(library.provider, new, max_bytes=document_limit(new), independent=False) as resource:
                data = resource.read(cancelled=cancelled)
                result = references.rewrite(data, old, new, extensions.get(PurePosixPath(old).suffix.lower()))
                if result != data:
                    resource.save(result, cancelled=cancelled)
                    updated.append(new)
        except OperationCancelled:
            skipped += len(candidates) - index
            break
        except (OSError, ValueError, RecursionError):
            skipped += 1
    return tuple(updated), skipped
