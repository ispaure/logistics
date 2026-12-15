"""Query, present and edit a provider-backed Notes Library base."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import PurePosixPath

from commonUtils.formats.markdown import (
    RawYAML,
    parse_properties,
    parse_property_value,
    replace_property,
    split_frontmatter,
)
from commonUtils.persistence.text import decode_bytes
from commonUtils.runtime.operations import check_cancelled
from services.documents.storage import DocumentResource

from .config import (
    MAX_BASE,
    NEW_BASE,
    change,
    configuration,
    dump_yaml,
    filter_tree,
    matches,
    property_info,
    property_key,
    sort_keys,
)
from .expression import Evaluation, ExpressionError, Link, compile_expression, display, equal, instant
from ....core.documents import MARKDOWN, MAX_NOTE
from services.documents.storage import document_operation

PAGE = 40
FILE_KEYS = (
    "file.name",
    "file.path",
    "file.ext",
    "file.folder",
    "file.size",
    "file.mtime",
    "file.ctime",
    "file.tags",
    "file.links",
    "file.backlinks",
)


def relative(root, path):
    if root and not path.startswith(root.rstrip("/") + "/"):
        raise ValueError("File lies outside the current Notes Library.")
    return path[len(root.rstrip("/") + "/") :] if root else path


def timestamp(value):
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value)
        except (OSError, OverflowError, ValueError):
            return None
    return value


def file_fields(root, record):
    path = PurePosixPath(relative(root, record["path"]))
    fields = {
        "name": path.stem,
        "path": path.as_posix(),
        "folder": "" if len(path.parts) == 1 else str(path.parent),
        "ext": path.suffix.lstrip("."),
        "size": record.get("size"),
        "tags": record.get("tags", ()),
        "ctime": timestamp(record.get("ctime")),
        "mtime": timestamp(record.get("mtime")),
        "properties": record.get("properties", {}),
    }
    for name in ("links", "backlinks"):
        fields[name] = [Link(relative(root, p)) for p in record.get(name, ())]
    return fields


def basic(value):
    return value is None or isinstance(value, (str, bool, int, float, date))


def cell_value(row, key):
    if key.startswith("file."):
        name = key[5:]
        if name not in row.file:
            raise ExpressionError("Unsupported file property: " + name)
        return row.file[name]
    if key.startswith("formula."):
        return row.formula(key[8:])
    return row.note.get(key.removeprefix("note."))


def ordering(value):
    if value is None:
        return (4, "")
    if isinstance(value, bool):
        return (0, value)
    if isinstance(value, (int, float)):
        return (1, value)
    if isinstance(value, date):
        return (2, instant(value))
    return (3, display(value).casefold())


def column_names(view):
    columns = view.get("order", ["file.name"])
    if not isinstance(columns, list) or len(columns) > 128:
        raise ValueError("A view supports up to 128 columns.")
    return [property_key(key) for key in columns]


@dataclass
class ResultRow:
    record: dict
    values: dict
    group: object


class Projection:
    def __init__(self, data, view, records, root, context_path, cancelled):
        self.rows, self.errors = [], set()
        self.columns, self.available = column_names(view), set(FILE_KEYS)
        if "properties" in data and not isinstance(data["properties"], Mapping):
            raise ValueError("Properties configuration must be a YAML mapping.")
        sort = sort_keys(view)
        groups = view.get("groupBy")
        group_key = None
        if groups is not None:
            if not isinstance(groups, Mapping) or groups.get("direction", "ASC") not in ("ASC", "DESC"):
                raise ValueError("Unsupported grouping configuration.")
            group_key = property_key(groups.get("property"))
        order = view.get("groupOrder")
        if order is not None and (not isinstance(order, list) or len(order) > 256):
            raise ValueError("Unsupported group order.")
        if view.get("summaries"):
            self.errors.add("Column summaries are kept in the file but not shown.")
        if view.get("type", "table") not in ("table", "list", "cards"):
            self.errors.add("Showing this layout as a table. Its layout settings are preserved.")
        if view.get("type") == "cards" and view.get("image"):
            self.errors.add("Cover images are kept in the file but not shown.")
        filters = [filter_tree(scope["filters"]) for scope in (data, view) if "filters" in scope]
        formulas = {}
        if not isinstance(data.get("formulas", {}), Mapping):
            raise ValueError("Invalid formula definitions.")
        for name, expression in data.get("formulas", {}).items():
            try:
                formulas[name] = compile_expression(expression)
            except ExpressionError as error:
                formulas[name] = error
        self.available.update("formula." + str(key) for key in formulas)
        context_record = next((r for r in records if r["path"] == context_path), {"path": context_path})
        context = dict(context_record.get("properties") or {})
        context["file"] = file_fields(root, context_record)
        context["note"] = context_record.get("properties") or {}
        keys = set(self.columns).union(k for k, _ in sort)
        if group_key:
            keys.add(group_key)
        now, budget = datetime.now(), [4_000_000]
        for record in records:
            check_cancelled(cancelled)
            props = record.get("properties") or {}
            self.available.update(
                property_key("note." + k) for k in props if isinstance(k, str) and 0 < len(k) < 508
            )
            row = Evaluation(props, file_fields(root, record), context, formulas, now, budget)
            if not all(matches(f, row) for f in filters):
                continue
            values = {}
            for key in keys:
                try:
                    values[key] = cell_value(row, key)
                except ExpressionError as error:
                    if key == group_key or any(key == k for k, _ in sort) or budget[0] <= 0:
                        raise
                    self.errors.add(str(error))
                    values[key] = None
            group = values.get(group_key)
            if group_key and order is not None and not any(equal(group, entry) for entry in order):
                continue
            self.rows.append(ResultRow(record, values, group))
        self.rows.sort(key=lambda x: x.record["path"].casefold())
        for key, direction in reversed(sort):
            check_cancelled(cancelled)
            self.rows.sort(key=lambda x: ordering(x.values[key]), reverse=direction == "DESC")
        if group_key and order is not None:
            self.rows.sort(key=lambda x: next(i for i, v in enumerate(order) if equal(v, x.group)))
        elif group_key:
            self.rows.sort(key=lambda x: ordering(x.group), reverse=groups.get("direction") == "DESC")
        limit = view.get("limit")
        if limit is not None:
            if type(limit) is not int or limit < 0:
                raise ValueError("View limit must be a nonnegative integer.")
            self.rows = self.rows[:limit]
        self.grouped = bool(group_key)


def form_text(value):
    if isinstance(value, list):
        import json

        return json.dumps(value, default=display, ensure_ascii=False)
    return value if isinstance(value, str) else display(value)


class BaseSession:
    """One editor's retained base revision and detached, visibility-scoped query results."""

    def __init__(self, library, resource, snapshot, *, visible, context_path=None):
        self.library, self.resource, self.snapshot = library, resource, snapshot
        self.visible = visible
        self.context_path = context_path or resource.path
        self.records, self.projection, self.data = None, None, None
        self.generation = None
        self.index = self.page = 0
        self.error = ""
        self.configure(snapshot.text)

    def configure(self, source):
        try:
            self.data = configuration(source)
            self.index = min(self.index, len(self.data["views"]) - 1)
            self.error = ""
        except ValueError as error:
            self.data, self.error = None, str(error)
        self.projection = None

    @property
    def view(self):
        return self.data["views"][self.index]

    def refresh(self, cancelled):
        self.records = list(
            self.library.connection_index.files(self.library, visible=self.visible, cancelled=cancelled)
        )
        self.projection = None

    def refresh_base_entry(self, cancelled):
        """Changing this configuration only affects the base's own file metadata."""
        from ....links.catalog import allowed

        path = self.resource.path
        if not allowed(self.library, path, self.visible):
            return False
        for index, old in enumerate(self.records):
            if old["path"] == path:
                try:
                    with document_operation(self.library.provider, cancelled):
                        entry = self.library.entry(path)
                except (FileNotFoundError, NotADirectoryError):
                    return False
                if entry.get("directory") or entry.get("hidden"):
                    return False
                self.records[index] = dict(old, size=entry.get("size"), revision=entry.get("revision"),
                                           mtime=entry.get("modified"), ctime=entry.get("created"))
                self.projection = None
                return True
        return False

    def query(self, cancelled):
        if self.data is None:
            return
        self.error = ""
        try:
            generation, invalidated = self.library.connection_index.changes(self.generation)
            if self.records is None or invalidated is None:
                self.refresh(cancelled)
            elif invalidated and (invalidated != {self.resource.path} or not self.refresh_base_entry(cancelled)):
                self.refresh(cancelled)
            self.generation = generation
            if self.projection is None:
                self.projection = Projection(
                    self.data, self.view, self.records, self.library.root, self.context_path, cancelled
                )
        except (ValueError, RecursionError) as error:
            self.projection = None
            self.error = str(error)

    def model(self, cancelled=lambda: False):
        self.query(cancelled)
        model = {
            "source": self.snapshot.text,
            "writable": self.library.writable,
            "error": self.error,
            "views": [],
            "rows": [],
            "columns": [],
            "total": 0,
        }
        if self.data is None:
            return model
        view = self.view
        model.update(
            views=[str(v.get("name", "Untitled")) for v in self.data["views"]],
            index=self.index,
            layout=str(view.get("type", "table")),
            globalFilter=dump_yaml(self.data["filters"]) if "filters" in self.data else "",
            viewFilter=dump_yaml(view["filters"]) if "filters" in view else "",
        )
        q = self.projection
        if q is None:
            return model
        total = len(q.rows)
        self.page = max(0, min(self.page, (total - 1) // PAGE))
        start = self.page * PAGE
        sizes = view.get("columnSize") or {}
        sizes = (
            {property_key(k): v for k, v in sizes.items()
             if isinstance(k, str) and 0 < len(k) <= 512 and isinstance(v, int)}
            if isinstance(sizes, Mapping)
            else {}
        )
        columns = [
            {
                "key": k,
                "label": str(property_info(self.data, k).get("displayName", k)),
                "width": max(60, min(900, sizes[k])) if k in sizes else 150,
            }
            for k in q.columns
        ]
        rows = []
        for i, row in enumerate(q.rows[start : start + PAGE], start):
            record = row.record
            is_note = (
                PurePosixPath(record["path"]).suffix.lower() in MARKDOWN and record.get("revision") is not None
            )
            cells = []
            for k in q.columns:
                value = row.values[k]
                editable = (
                    is_note
                    and not k.startswith(("file.", "formula."))
                    and (basic(value) or isinstance(value, list) and all(basic(v) for v in value))
                )
                text = "Complex YAML" if isinstance(value, RawYAML) else display(value)[:1024]
                cells.append({"text": text, "edit": bool(editable and self.library.writable)})
            rows.append(
                {
                    "id": i,
                    "name": PurePosixPath(record["path"]).name,
                    "cells": cells,
                    "group": display(row.group),
                }
            )
        model.update(
            rows=rows,
            columns=columns,
            total=total,
            page=self.page,
            pages=max(1, (total + PAGE - 1) // PAGE),
            sort=[{"property": k, "direction": d} for k, d in sort_keys(view)],
            grouped=q.grouped,
            available=sorted(set(q.columns) | q.available, key=str.casefold),
            notice=" ".join(sorted(q.errors)),
        )
        return model

    def target(self, args):
        from ....links.catalog import allowed

        index = args.get("row")
        if type(index) is not int or self.projection is None or not 0 <= index < len(self.projection.rows):
            raise ValueError("Refresh the base and select a row.")
        row = self.projection.rows[index]
        if not allowed(self.library, row.record["path"], self.visible):
            raise ValueError("This file is no longer visible in the library. Refresh the base.")
        return row

    def property(self, args):
        row = self.target(args)
        key = args.get("column")
        if key not in self.projection.columns or key.startswith(("file.", "formula.")):
            raise ValueError("Only Markdown note properties can be edited.")
        value = row.values[key]
        if not (basic(value) or isinstance(value, list) and all(basic(v) for v in value)):
            raise ValueError("Edit this complex property in the Markdown source.")
        return row, key, value

    def write_property(self, args, cancelled):
        row, key, old_value = self.property(args)
        path, revision = row.record["path"], row.record.get("revision")
        if PurePosixPath(path).suffix.lower() not in MARKDOWN or revision is None:
            raise ValueError("This file has no editable Markdown revision.")
        with DocumentResource(self.library.provider, self.library.contained(path), max_bytes=MAX_NOTE) as note:
            snapshot = decode_bytes(note.read(cancelled=cancelled), path=self.library.provider.root / path)
            if note.revision != revision:
                raise ValueError("This note changed. Refresh the base before editing it.")
            name = key.removeprefix("note.")
            current = parse_properties(split_frontmatter(snapshot.text)).get(name)
            if current != old_value or isinstance(current, RawYAML):
                raise ValueError("This property changed or is unsupported. Refresh the base.")
            raw = args["value"]
            if not isinstance(raw, str) or len(raw) > 65536:
                raise ValueError("Property value exceeds the editing limit.")
            value = raw if args.get("valueType") == "text" else parse_property_value(raw)
            if not (basic(value) or isinstance(value, list) and all(basic(v) for v in value)):
                raise ValueError("Enter a scalar or simple list.")
            patched = replace_property(snapshot.text, name, value, remove=args.get("remove") is True)
            if patched != snapshot.text:
                note.save(snapshot.encode(patched), cancelled=cancelled)
        self.library.connection_index.invalidate(path)
        self.records = self.projection = None

    def command(self, action, args, cancelled=lambda: False):
        if action == "view":
            index = args.get("index")
            if self.data is None or type(index) is not int or not 0 <= index < len(self.data["views"]):
                raise ValueError("Unknown view.")
            self.index, self.page, self.projection = index, 0, None
        elif action == "page":
            self.page = int(args["page"])
        elif action == "refresh":
            snapshot = decode_bytes(self.resource.read(cancelled=cancelled), path=self.snapshot.path)
            self.snapshot = snapshot
            self.configure(snapshot.text)
            self.records = None
        else:
            if not self.library.writable:
                raise ValueError("This Notes Library is read-only.")
            if action == "property":
                self.write_property(args, cancelled)
            else:
                source = change(self.snapshot.text, self.index, action, args)
                data = self.snapshot.encode(source)
                self.resource.save(data, cancelled=cancelled)
                self.snapshot = decode_bytes(data, path=self.snapshot.path)
                self.configure(source)
                if action == "new_view":
                    self.index = len(self.data["views"]) - 1
                self.page = 0
                self.library.connection_index.invalidate(self.resource.path)
        return self.model(cancelled)


def base_card(library, path, *, context_path, view_name=None, visible, cancelled):
    """Bounded read-only projection of a file card, resolved relative to the embedding Canvas."""
    path = library.contained(path)
    with DocumentResource(library.provider, path, max_bytes=MAX_BASE) as resource:
        source = decode_bytes(resource.read(cancelled=cancelled), path=library.provider.root / path)
        session = BaseSession(
            library, resource, source, visible=visible, context_path=library.contained(context_path)
        )
        if view_name and session.data:
            for i, view in enumerate(session.data["views"]):
                if view.get("name") == view_name:
                    session.index = i
                    break
            else:
                return dict(view=view_name, columns=[], rows=[], total=0, diagnostic="Named view is missing.")
        model = session.model(cancelled)
        return dict(
            view=model["views"][session.index] if model["views"] else "",
            total=model["total"],
            columns=[c["label"] for c in model["columns"][:4]],
            rows=[[c["text"][:120] for c in r["cells"][:4]] for r in model["rows"][:5]],
            diagnostic=model.get("error") or model.get("notice", ""),
        )
