"""JSON Canvas documents and their projection into a Notes Library editor."""

import json
import posixpath
from decimal import Decimal
from pathlib import PurePosixPath
from urllib.parse import quote

NEW_CANVAS = b'{\n  "nodes": [],\n  "edges": []\n}\n'
# "styleAttributes": the card look Obsidian's Advanced Canvas stores, such as
# {"shape": "circle"}; other canvas readers ignore it and draw a rectangle.
NODE_FIELDS = {"id", "type", "x", "y", "width", "height", "color", "styleAttributes"}
CARD_FIELDS = {
    "text": {"text"},
    # "source": "board" marks a Better Canvas card whose file is in the package.
    # "page": the page a notebook or PDF card was left on (0-based).
    "file": {"file", "subpath", "source", "page"},
    "link": {"url"},
    "group": {"label", "background", "backgroundStyle"},
    # Better Canvas freehand ink; see validate_drawing for the stroke layout.
    "drawing": {"strokes", "viewBox"},
    # Better Canvas card types; every field is a string (see assets/cards.js).
    "heading": {"text"},
    "todo": {"label", "items"},
    "table": {"table"},
    "swatch": {"label"},
    "column": {"label"},
}
# Card fields whose values are not strings.
STRUCTURED_FIELDS = {"strokes", "viewBox", "page", "styleAttributes"}
MAX_STROKES = 4096
MAX_STROKE_POINTS = 3 * 20000
EDGE_FIELDS = {
    "id",
    "fromNode",
    "fromSide",
    "fromEnd",
    "toNode",
    "toSide",
    "toEnd",
    "color",
    "label",
    # Line look: "dashed" or "dotted"; solid when absent. Other canvas
    # readers ignore it and draw a plain line.
    "style",
}


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Canvas JSON contains duplicate property names.")
    return result


def _invalid_number(value):
    raise ValueError("Invalid JSON number in canvas.")


def _encode(value):
    """Keep decimal extension values exact, including values outside binary64."""
    if isinstance(value, dict):
        return (
            "{"
            + ", ".join(json.dumps(k) + ": " + _encode(v) for k, v in value.items())
            + "}"
        )
    if isinstance(value, list):
        return "[" + ", ".join(_encode(v) for v in value) + "]"
    if isinstance(value, Decimal):
        return str(value)
    return json.dumps(value, ensure_ascii=True, allow_nan=False)


def _style_attributes(value):
    """A card look this editor can show and save: a short map of strings."""
    return isinstance(value, dict) and len(value) <= 32 and all(
        isinstance(item, str) or item is None for item in value.values()
    )


def _fields(collection, row):
    if collection == "edges":
        return EDGE_FIELDS
    fields = NODE_FIELDS | CARD_FIELDS.get(row["type"], set())
    # Style attributes written by a newer plugin stay in the file untouched.
    if "styleAttributes" in row and not _style_attributes(row["styleAttributes"]):
        fields = fields - {"styleAttributes"}
    return fields


def _validate(collection, rows):
    if not isinstance(rows, list):
        raise ValueError(f"Canvas {collection} must be a list.")
    ids = set()
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("id"), str)
            or row["id"] in ids
        ):
            raise ValueError(f"Canvas {collection} need unique string IDs.")
        ids.add(row["id"])
        if collection == "nodes":
            if not isinstance(row.get("type"), str):
                raise ValueError("A canvas card is missing its type.")
            for key in ("x", "y", "width", "height"):
                if type(row.get(key)) is not int or abs(row[key]) > 2**53 - 1:
                    raise ValueError(
                        "Canvas geometry exceeds the supported integer range."
                    )
            required = {"text": ("text",), "file": ("file",), "link": ("url",)}.get(
                row["type"], ()
            )
        else:
            required = ("fromNode", "toNode")
        strings = _fields(collection, row) - {"x", "y", "width", "height"} - STRUCTURED_FIELDS
        if any(key not in row for key in required) or any(
            not isinstance(row[key], str) for key in row.keys() & strings
        ):
            raise ValueError(f"Invalid field in canvas {collection}.")
        if collection == "nodes" and row["type"] == "drawing":
            validate_drawing(row)
        if collection == "nodes" and "page" in row and not _integers([row["page"]], 0, 100000):
            raise ValueError("Invalid page in canvas card.")



def _integers(values, low, high):
    return isinstance(values, list) and all(type(v) is int and low <= v <= high for v in values)


def validate_drawing(row):
    """Check a drawing card's ink.

    ``viewBox`` is the [width, height] the strokes were drawn at; the card's own
    size scales them. Each stroke is ``{"tool", "color", "width", "points"}``
    where ``points`` is a flat list of x, y and line width in quarter units.
    """
    view = row.get("viewBox")
    strokes = row.get("strokes", [])
    if view is not None and not (_integers(view, 1, 2**31) and len(view) == 2):
        raise ValueError("Invalid drawing size in canvas.")
    if not isinstance(strokes, list) or len(strokes) > MAX_STROKES:
        raise ValueError("Invalid drawing in canvas.")
    for stroke in strokes:
        if (not isinstance(stroke, dict) or stroke.keys() != {"tool", "color", "width", "points"}
                or not _integers([stroke["tool"], stroke["width"]], 0, 255)
                or not _integers([stroke["color"]], -1, 255)
                or not _integers(stroke["points"], -2**31, 2**31)
                or len(stroke["points"]) % 3 or len(stroke["points"]) > MAX_STROKE_POINTS):
            raise ValueError("Invalid drawing stroke in canvas.")


class CanvasSource:
    """Keep the original JSON tree, including fields the renderer cannot interpret."""

    def __init__(self, text):
        self.text = text
        try:
            self.root = json.loads(
                text,
                parse_float=Decimal,
                parse_constant=_invalid_number,
                object_pairs_hook=_object,
            )
        except RecursionError as error:
            raise ValueError("Canvas JSON is nested too deeply.") from error
        if not isinstance(self.root, dict):
            raise ValueError("Expected a JSON Canvas object.")
        self.original = {}
        for key in ("nodes", "edges"):
            rows = self.root.get(key, [])
            _validate(key, rows)
            self.original[key] = {row["id"]: row for row in rows}

    def projection(self):
        return {
            key: [
                {k: v for k, v in row.items() if k in _fields(key, row)}
                for row in rows.values()
            ]
            for key, rows in self.original.items()
        }

    def updated(self, projection):
        result = dict(self.root)
        for key in ("nodes", "edges"):
            rows = projection[key]
            _validate(key, rows)
            merged = []
            for row in rows:
                original = self.original[key].get(row["id"], {})
                fields = _fields(key, row)
                if original:
                    fields &= _fields(key, original)
                if row.keys() - fields or (
                    key == "nodes" and original and original["type"] != row["type"]
                ):
                    raise ValueError("Unexpected canvas edit.")
                restored = {
                    k: v for k, v in original.items() if k not in fields or k in row
                }
                restored.update(row)
                merged.append(restored)
            if rows or key in result:
                result[key] = merged
        if result == self.root:
            return self.text

        # Keep the short, line-per-record convention used by other canvas editors.
        def field(key, value):
            if key in self.original and value:
                return (
                    "[\n    " + ",\n    ".join(_encode(row) for row in value) + "\n  ]"
                )
            return _encode(value)

        return (
            "{\n  "
            + ",\n  ".join(
                json.dumps(k) + ": " + field(k, v) for k, v in result.items()
            )
            + "\n}\n"
        )


def canvas_index(data):
    from ..better_canvas.package import BoardArchive, is_board_archive
    notes = []
    if is_board_archive(data):
        package = BoardArchive.from_bytes(data)
        board = package.board.decode("utf-8-sig")
        # Notes stored in the board are searchable with its cards.
        notes = [package.members[name].decode("utf-8-sig", errors="replace") for name in package.notes()]
    else:
        board = data.decode("utf-8-sig")
    source = CanvasSource(board)
    text, targets = [], []
    for row in source.original["nodes"].values():
        kind = row["type"]
        for key in CARD_FIELDS.get(kind, ()):
            if key in ("text", "label", "file", "url", "items", "table") and row.get(key):
                text.append(row[key])
        target = (
            row.get("file")
            if kind == "file" and row.get("source") != "board"
            else row.get("background")
            if kind == "group"
            else None
        )
        if target:
            targets.append(target)
    text.extend(
        edge["label"] for edge in source.original["edges"].values() if edge.get("label")
    )
    text.extend(notes)
    return "\n".join(text), tuple(dict.fromkeys(targets))


def canvas_file(library, name, *, visible, cancelled=lambda: False):
    """File nodes store literal vault-root paths, including literal '#' and '%'."""
    path = PurePosixPath(name)
    if (
        not name
        or path.is_absolute()
        or "\\" in name
        or "\0" in name
        or ".." in path.parts
    ):
        raise ValueError("Choose a file inside this Notes Library.")
    target = library.contained(posixpath.join(library.root, name))
    if not visible(target, directory=False):
        raise ValueError("This file is unavailable in this Notes Library.")
    # Anchor the shared resolver at the vault root. The explicit spelling
    # disables suffix fallback and quotes literal fragment/escape characters.
    anchor = posixpath.join(library.root, "Canvas")
    resolved, _ = library.link(
        anchor, "./" + quote(name, safe="/"), cancelled=cancelled
    )
    if resolved != target:
        raise ValueError("This file is unavailable in this Notes Library.")
    return target
