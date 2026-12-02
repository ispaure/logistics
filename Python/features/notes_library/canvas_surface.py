"""Self-contained canvas surface and bounded previews for admitted vault files."""

from base64 import b64encode
from functools import lru_cache
from pathlib import PurePosixPath
from pkgutil import get_data
from urllib.parse import urlsplit
import json

from commonUtils.runtime.operations import check_cancelled
from .json_canvas import canvas_file


@lru_cache(maxsize=1)
def _canvas_template():
    def asset(name):
        # Package resources also work under mobile import loaders.
        data = get_data(__package__, "canvas_assets/" + name)
        if data is None:
            raise ValueError("The packaged canvas editor could not be loaded.")
        return data.decode("utf-8")

    scripts = ("model.js", "drawing.js", "editor.js", "gestures.js")
    return (asset("editor.html").replace("/*CANVAS_STYLE*/", "/*PALETTE*/" + asset("editor.css"))
            .replace("/*CANVAS_SCRIPT*/", "\n".join(asset(name) for name in scripts)))


def canvas_html(stylesheet=None):
    if stylesheet is None:
        from services.appearance_palette import css_variables
        stylesheet = css_variables()
    return _canvas_template().replace("/*PALETTE*/", stylesheet, 1)


def script(method, *args):
    return (
        "window.board?."
        + method
        + "("
        + ",".join(json.dumps(arg, ensure_ascii=True) for arg in args)
        + ")"
    )


def external_url(value):
    url = urlsplit(value)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError("Enter an HTTP or HTTPS web address.")
    return value


def files_in(library, relative, *, visible, cancelled):
    from posixpath import join, relpath

    path = library.contained(join(library.root, relative))
    if relative and not visible(path, directory=True):
        raise ValueError("This folder is unavailable in this Notes Library.")
    return [
        {
            "name": row["name"],
            "path": relpath(row["path"], library.root or "."),
            "directory": row["directory"],
        }
        for row in library.folders(path, cancelled=cancelled)
        if visible(row["path"], directory=row["directory"])
    ]


def preview_card(library, canvas_path, name, subpath, *, visible, cancelled):
    from services.documents.file_preview import FilePreview
    from features.images.document import IMAGE_EXTENSIONS

    path = canvas_file(library, name, visible=visible, cancelled=cancelled)
    check_cancelled(cancelled)
    suffix = PurePosixPath(path).suffix.lower()
    if suffix == ".base":
        from .bases import base_card

        card = base_card(
            library,
            path,
            context_path=canvas_path,
            view_name=subpath.lstrip("#") or None,
            visible=visible,
            cancelled=cancelled,
        )
        lines = [card["view"], "  ·  ".join(card["columns"])]
        lines.extend("  ·  ".join(str(cell) for cell in row) for row in card["rows"])
        total = card["total"]
        lines.append(card.get("diagnostic") or f"{total} {'file' if total == 1 else 'files'}")
        return {"text": "\n".join(lines)}
    if suffix in (".md", ".markdown"):
        text = library.read(path, cancelled=cancelled).decode("utf-8-sig")
        if subpath.startswith("#") and len(subpath) > 1:
            anchor = subpath[1:].strip().casefold()
            for index, line in enumerate(lines := text.splitlines()):
                if (
                    line.startswith("#")
                    and line.lstrip("#").strip().casefold() == anchor
                    or anchor.startswith("^")
                    and line.rstrip().casefold().endswith(anchor)
                ):
                    if (
                        anchor.startswith("^")
                        and line.strip().casefold() == anchor
                        and index
                    ):
                        index -= 1
                    text = "\n".join(lines[index : index + 16])
                    break
            else:
                return {"text": "Heading or block unavailable"}
        return {"text": text[:1200]}
    size = library.entry(path)["size"]
    if suffix in IMAGE_EXTENSIONS | {".gif", ".pdf"} and size <= 2 * 1024 * 1024:
        preview = FilePreview.open(library.provider, path, cancelled=cancelled)
        try:
            content = preview.content()
            if content.image and len(content.image) <= 384 * 1024:
                return {
                    "image": "data:"
                    + content.mime
                    + ";base64,"
                    + b64encode(content.image).decode("ascii")
                }
            if preview.document:
                return {"text": f"{preview.count} pages"}
        finally:
            preview.close()
    return {"text": f"{suffix.lstrip('.').upper() or 'File'}  ·  {size:,} bytes"}
