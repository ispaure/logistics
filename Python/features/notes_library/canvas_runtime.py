"""Provider queries and revision-bound snapshots used by both canvas hosts."""

from codecs import BOM_UTF8
from pathlib import Path
import json

from commonUtils.persistence.text import TextSnapshot
from commonUtils.runtime.operations import check_cancelled
from .canvas_surface import external_url, files_in, preview_card
from .json_canvas import CanvasSource, canvas_file


def canvas_snapshot(data, path):
    # U+2028 and U+2029 are legal characters inside JSON strings.
    raw = data.decode("utf-8-sig")
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    newline = "\r\n" if "\r\n" in raw else "\r" if "\r" in raw else "\n"
    return TextSnapshot(
        Path(path),
        data,
        text,
        "utf-8",
        BOM_UTF8 if data.startswith(BOM_UTF8) else b"",
        newline,
        raw,
    )


def serialize(source, snapshot, raw):
    if not raw:
        raise ValueError("The canvas is still loading.")
    value = json.loads(raw)
    text = source.updated(value["data"])
    return snapshot.encode(text), value["version"]


def query(library, path, request, *, visible, cancelled):
    """Return a host action or a call on the originating canvas surface."""
    op = request["op"]
    check_cancelled(cancelled)
    if op == "list":
        rows = files_in(library, request["path"], visible=visible, cancelled=cancelled)
        return "files", (request["serial"], rows)
    if op == "preview":
        try:
            value = preview_card(
                library,
                path,
                request["name"],
                request["subpath"],
                visible=visible,
                cancelled=cancelled,
            )
        except (OSError, ValueError) as error:
            value = {"text": str(error)}
        check_cancelled(cancelled)
        return "receivePreview", (request["key"], value)
    if op == "open":
        return "open", (
            canvas_file(library, request["name"], visible=visible, cancelled=cancelled),
            request["subpath"].lstrip("#"),
        )
    if op == "url":
        return "url", (external_url(request["url"]),)
    raise ValueError("Unknown canvas action.")


def validate_canvas(data):
    CanvasSource(data.decode("utf-8-sig"))
