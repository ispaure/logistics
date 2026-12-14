"""An admitted vault inventory, with directed links shared by Bases, the Neural view and Links."""

import posixpath
import re
from collections import defaultdict
from copy import deepcopy
from pathlib import PurePosixPath
from threading import local
from time import monotonic
from urllib.parse import unquote, urlsplit

from commonUtils.formats.markdown import parse_properties, split_frontmatter
from commonUtils.formats.markdown.tokens import markdown_parser
from commonUtils.runtime.operations import check_cancelled
from services.documents.storage import DocumentResource

from ..files.operations import search
from .resolution import AmbiguousLink, resolve_link
from ..core.documents import CANVAS, MARKDOWN, MAX_NOTE, document_limit
from services.documents.storage import document_operation

TAG = re.compile(r"(?<![\w#/])#([\w/-]+)", re.UNICODE)
MAX_ENTRIES = 10000
MAX_BYTES = 64 * 1024 * 1024
_parser = local()


def markdown_tokens(body):
    if not hasattr(_parser, "markdown"):
        _parser.markdown = markdown_parser(wiki_images=True)
    return _parser.markdown.parse(body)


def markdown_scopes(text):
    """Map source line intervals for Neural view block, section and task searches."""
    parts = split_frontmatter(text)
    offset = len(parts.prefix.splitlines())
    blocks, headings, tasks = [], [0], []
    containers = []
    for token in markdown_tokens(parts.body):
        if token.nesting < 0:
            containers.pop()
        if token.map:
            start, end = (offset + n for n in token.map)
            if token.type == "heading_open":
                headings.append(start)
            if token.type in {
                "paragraph_open",
                "heading_open",
                "fence",
                "code_block",
                "math_block",
                "table_open",
                "html_block",
                "blockquote_open",
                "hr",
            }:
                blocks.append([start, end])
            if token.type == "inline" and "list_item_open" in containers:
                status = re.match(r"^\[([ xX])\][ \t]+", token.content)
                if status:
                    tasks.append([start, end, status[1] != " "])
        if token.nesting > 0:
            containers.append(token.type)
    headings.append(offset + len(parts.body.splitlines()))
    return dict(
        block=blocks,
        section=[[a, b] for a, b in zip(headings, headings[1:]) if a < b],
        task=tasks,
    )


def property_strings(source):
    """Read YAML string values without loading tags or expanding aliases."""
    if "[" not in source and "\\" not in source:
        return ()
    from ruamel.yaml import YAML, YAMLError
    from ruamel.yaml.nodes import MappingNode, ScalarNode, SequenceNode

    try:
        root = YAML(typ="safe", pure=True).compose(source)
    except (YAMLError, RecursionError, OverflowError, ValueError):
        return ()
    if not isinstance(root, MappingNode):
        return ()
    pending, visited, strings = [root], set(), []
    while pending:
        node = pending.pop()
        if id(node) in visited:
            continue
        visited.add(id(node))
        if isinstance(node, MappingNode):
            pending.extend(value for _, value in node.value)
        elif isinstance(node, SequenceNode):
            pending.extend(node.value)
        elif isinstance(node, ScalarNode) and node.tag == "tag:yaml.org,2002:str":
            strings.append(node.value)
    return strings


def markdown_metadata(text):
    parts = split_frontmatter(text)
    try:
        properties = parse_properties(parts)
    except ValueError:
        properties = {}
    declared = properties.get("tags", ())
    if not isinstance(declared, (list, tuple)):
        declared = [declared]
    tags = {s.lstrip("#") for s in declared if isinstance(s, str) and s.lstrip("#")}
    links, embeds = set(), set()

    def collect(source, *, body=False):
        for token in markdown_tokens(source):
            for child in token.children or ():
                if child.type == "link_open":
                    links.add(child.attrGet("href"))
                elif child.type == "image":
                    embeds.add(child.attrGet("src"))
                elif body and child.type == "text":
                    tags.update(
                        tag
                        for tag in TAG.findall(child.content)
                        if not tag.isdecimal() and not tag.startswith("/")
                    )

    collect(parts.body, body=True)
    if parts.complete:
        for value in property_strings(parts.yaml_text):
            if "[[" in value or "](" in value:
                collect(value)
    return dict(
        targets=frozenset(filter(None, links)),
        embeds=frozenset(filter(None, embeds)),
        tags=tuple(sorted(tags)),
        properties=properties,
        words=len(text.split()),
        characters=len(text),
    )


def canvas_content(library, path, cancelled):
    from ..canvas.json_canvas import canvas_index

    with DocumentResource(
        library.provider, path, max_bytes=document_limit(path), independent=False
    ) as resource:
        data = resource.read(cancelled=cancelled)
    try:
        text, targets = canvas_index(data)
    except ValueError:
        # Keep a malformed board in the inventory. Its file references and
        # searchable text become available again after a valid edit.
        return None, (), len(data)
    return text, tuple(targets), len(data)


def allowed(library, path, visible):
    """Apply the same visibility to ancestors, resolved links and pending targets."""
    try:
        path = library.contained(path)
    except ValueError:
        return False
    if not visible(path, directory=False):
        return False
    folder = posixpath.dirname(path)
    while folder and folder != library.root:
        if not visible(folder, directory=True):
            return False
        folder = posixpath.dirname(folder)
    return True


def pending_target(library, source, target, visible):
    try:
        url = urlsplit(target)
        name = unquote(url.path)
        if (
            not name
            or url.scheme
            or url.netloc
            or url.query
            or name.startswith("/")
            or "\\" in name
            or "\x00" in name
        ):
            return None
        base = (
            posixpath.dirname(source)
            if name.startswith(("./", "../"))
            else library.root
        )
        path = library.contained(posixpath.normpath(posixpath.join(base, name)))
        if allowed(library, path, visible):
            return path
    except ValueError:
        pass
    return None


class Catalog:
    """Owned by one reader session. Only immutable detached rows cross into a view."""

    def __init__(self, library, visible, *, include_embeds=True):
        self.library, self.visible = library, visible
        self.include_embeds = include_embeds
        self.rows = {}
        self.suffixes = defaultdict(set)
        self.incoming = defaultdict(set)
        self.total_bytes = 0
        self.inventory = None

    def scan(self, cancelled, *, max_notes=None, progress=None):
        library = self.library
        def discovered(result):
            progress("folders", nodes=sum(not row["directory"] for row in result.rows))

        with document_operation(library.provider, cancelled):
            if progress:
                progress("folders", nodes=0)
            inventory = search(
                library,
                "",
                include_text=False,
                visible=self.visible,
                cancelled=cancelled,
                progress=discovered if progress else None,
                # The Neural view already has its own session index. A foreground
                # open should never wait behind shared filesystem index jobs.
                use_shared_index=progress is None,
            )
            if not inventory.complete:
                raise ValueError(
                    "Some library folders could not be indexed. Refresh to try again."
                )
            if len(inventory.rows) > MAX_ENTRIES:
                raise ValueError("Library exceeds the 10,000-entry Neural view limit.")
            entries = {
                row["path"]: row for row in inventory.rows if not row["directory"]
            }
            if (
                max_notes is not None
                and sum(PurePosixPath(p).suffix.lower() in MARKDOWN for p in entries)
                > max_notes
            ):
                raise ValueError(
                    "Library exceeds the 5,000-note connection scan limit."
                )
            self.rows = dict.fromkeys(entries)
            self.inventory = library.connection_index.inventory(library.root, entries)
            self.suffixes.clear()
            self.incoming.clear()
            self.total_bytes = 0
            for path in entries:
                parts = PurePosixPath(path).relative_to(library.root or ".").parts
                for i in range(len(parts)):
                    self.suffixes["/".join(parts[i:])].add(path)
            count, links, tags = len(entries), 0, set()
            last_report = monotonic()
            if progress:
                progress("links", done=0, total=count, nodes=count, links=0, tags=0)
            for done, (path, entry) in enumerate(entries.items(), 1):
                check_cancelled(cancelled)
                self._replace(path, entry, cancelled)
                if progress:
                    row = self.rows[path]
                    links += len(row["links"])
                    tags.update(tag.casefold() for tag in row["tags"])
                    now = monotonic()
                    if done == count or now - last_report >= 0.25:
                        progress("links", done=done, total=count, nodes=count, links=links, tags=len(tags))
                        last_report = now
            library.connection_index.prune(entries.keys())
        return self

    def update(self, paths, cancelled):
        """Update existing file contents and just their affected inbound edges."""
        changed = set()
        for path in paths:
            if path not in self.rows:
                return None
            try:
                entry = self.library.entry(path)
            except FileNotFoundError:
                return None
            if entry["directory"]:
                return None
            changed.update(self._replace(path, entry, cancelled))
        return changed

    def _lookup(self, path, target, cancelled):
        library = self.library
        try:
            dest, _ = resolve_link(
                path,
                target,
                root=library.root,
                contained=library.contained,
                exists=self.rows.__contains__,
                suffix_matches=lambda name: self.suffixes.get(name, ()),
                cancelled=cancelled,
            )
            return dest, False
        except ValueError as error:
            return None, isinstance(error, AmbiguousLink)

    def _replace(self, path, entry, cancelled):
        library = self.library
        suffix = PurePosixPath(path).suffix.lower()
        note = {}
        if suffix in MARKDOWN or (self.include_embeds and suffix in CANVAS):
            note = library.connection_index.note(
                library, path, entry=entry, cancelled=cancelled
            )
        current = self.rows[path]
        outgoing, unresolved = set(), set()
        targets = note.get("targets", frozenset())
        if self.include_embeds:
            targets |= note.get("embeds", frozenset())
        for target in targets:
            # Section and block links within this file add no graph edge.
            if target.startswith("#"):
                continue
            dest, ambiguous = library.connection_index.resolve(
                self.inventory, path, target,
                lambda: self._lookup(path, target, cancelled), cancelled,
            )
            if dest is not None:
                if dest != path:
                    outgoing.add(dest)
            else:
                missing = (
                    None
                    if ambiguous
                    else pending_target(library, path, target, self.visible)
                )
                # Links displays the unresolved spelling authored in this note.
                # Only admitted, unambiguous paths can become graph nodes.
                if missing is not None or (
                    not self.include_embeds and not urlsplit(target).scheme
                ):
                    unresolved.add((target, missing))
        for target in note.get("file_targets", ()):
            try:
                if (
                    not isinstance(target, str)
                    or target.startswith("/")
                    or "\\" in target
                ):
                    continue
                dest = library.contained(
                    posixpath.normpath(posixpath.join(library.root, target))
                )
                if dest != path and dest in self.rows:
                    outgoing.add(dest)
                elif dest != path and allowed(library, dest, self.visible):
                    unresolved.add((target, dest))
            except ValueError:
                continue
        self.total_bytes += note.get("size", 0) - (current or {}).get("parsed_size", 0)
        if self.total_bytes > MAX_BYTES:
            raise ValueError(
                "The Neural view exceeds the 64 MiB note and Canvas source limit."
            )
        old = set(current["links"]) if current else set()
        for target in old - outgoing:
            self.incoming[target].discard(path)
        for target in outgoing - old:
            self.incoming[target].add(path)
        self.rows[path] = dict(
            path=path,
            size=note.get("size", entry.get("size")),
            revision=note.get("revision", entry.get("revision")),
            mtime=entry.get("modified"),
            ctime=entry.get("created"),
            kind="note"
            if suffix in MARKDOWN
            else "canvas"
            if suffix in CANVAS
            else "attachment",
            links=tuple(sorted(outgoing)),
            unresolved=tuple(sorted(unresolved)),
            tags=note.get("tags", ()),
            properties=note.get("properties", {}),
            parsed_size=note.get("size", 0),
            unreadable_text=note.get("unreadable_text", False),
            words=note.get("words", 0),
            characters=note.get("characters", 0),
        )
        return {path} | (old ^ outgoing)

    def file(self, path):
        row = self.rows[path]
        return dict(
            row,
            backlinks=tuple(sorted(self.incoming.get(path, ()))),
            properties=deepcopy(row["properties"]),
        )
