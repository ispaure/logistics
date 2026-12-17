"""Self-contained canvas surface and bounded previews for admitted vault files."""

from base64 import b64encode
from functools import lru_cache
from pathlib import PurePosixPath
from pkgutil import get_data
from urllib.parse import urlsplit
import json

from commonUtils.runtime.operations import check_cancelled
from commonUtils.ui.card_graph.web import canvas_script
from .json_canvas import canvas_file


def board_file_actions(run):
    from services.editor_controls import Control
    return [Control('import', 'Import Files into Board…', run=run('import'), group='board'),
            Control('promote', 'Move to Library…', run=run('promote'), group='board')]


@lru_cache(maxsize=1)
def _canvas_template():
    def asset(name):
        # Package resources also work under mobile import loaders.
        data = get_data(__package__, "assets/" + name)
        if data is None:
            raise ValueError("The packaged canvas editor could not be loaded.")
        return data.decode("utf-8")

    scripts = ("model.js", "drawing.js", "cards.js", "editor.js", "media.js", "gestures.js", "ink.js",
               "markdown_input.js", "inplace.js", "kanban.js", "actions.js")
    from services.web_assets import (
        action_toolbar_script, editor_chrome_css, editor_panels_script, live_markdown_script, smooth_zoom_script,
        view_controls_script,
    )
    from services.documents.keymap import web_keys

    # Markdown cards edit with the live Markdown grammar the other editors share.
    code = "\n".join((web_keys(__package__), smooth_zoom_script(), view_controls_script(), action_toolbar_script(),
                      editor_panels_script(), live_markdown_script(), canvas_script(),
                      *(asset(name) for name in scripts))).replace(
        "/*INK_PROFILES*/null", _ink_profiles(), 1).replace("/*INK_ICONS*/null", _ink_icons(), 1)
    return (asset("editor.html").replace("/*CANVAS_STYLE*/", "/*PALETTE*/" + editor_chrome_css() + asset("editor.css"))
            .replace("/*CANVAS_SCRIPT*/", code))


def _ink_profiles():
    """The notebook brushes' width rules and colors, for freehand board ink."""
    from features.notebooks.ink import brushes

    return json.dumps({
        "brushes": {str(tool): dict(brush, colors=list(brush["colors"])) for tool, brush in brushes.BRUSHES.items()},
        "palette": {str(k): v for k, v in brushes.PALETTE.items()},
        "highlights": {str(k): list(v) for k, v in brushes.HIGHLIGHTS.items()},
        "shaders": {str(k): list(v) for k, v in brushes.SHADERS.items()},
        "dark_ink_colors": {k: list(v) for k, v in brushes.DARK_INK_COLORS.items()},
    })


def _ink_icons():
    """The notebook editor's brush nibs and eraser glyphs, so board pens look the same."""
    import re
    from features.notebooks.ink.icons import ICON_SCRIPT

    def block(name):
        found = re.search(r"const " + name + r"=(\{.*?\});", ICON_SCRIPT, re.S)
        if found is None:
            raise ValueError("The notebook icons changed shape; update the board's pen icons.")
        return found.group(1)

    return "{nibs:" + block("nibs") + ",glyphs:" + block("glyphs") + "}"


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


def files_in(library, relative, *, visible, cancelled, images_only=False):
    from posixpath import join, relpath
    from services.documents.raster.pipeline import IMAGE_EXTENSIONS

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
        and (not images_only or row["directory"] or PurePosixPath(row["name"]).suffix.lower() in IMAGE_EXTENSIONS)
    ]


MAX_NOTEBOOK_PREVIEW = 32 * 1024 * 1024
MAX_CARD_TEXT = 24 * 1024
MAX_BACKGROUND = 64 * 1024 * 1024


def read_file(library, path, limit, *, cancelled):
    """Read any library file a card shows, within ``limit`` bytes."""
    from services.documents.storage import DocumentResource

    with DocumentResource(library.provider, library.contained(path), max_bytes=limit, independent=False) as resource:
        return resource.read(cancelled=cancelled)


def background_picture(data, *, cancelled):
    """Downsample a background into a browser-ready still before sending it to the board."""
    from io import BytesIO
    from commonUtils.formats.image_frames import pillow_frame

    check_cancelled(cancelled)
    with pillow_frame(data, target=(1200, 1200), pixel_limit=64_000_000) as frame, BytesIO() as output:
        with frame.convert('RGBA') as rgba:
            rgba.save(output, 'PNG')
        check_cancelled(cancelled)
        return {"image": "data:image/png;base64," + b64encode(output.getvalue()).decode('ascii')}


# Paged cards (notebooks, PDFs) are drawn at the size they appear on screen,
# rounded up to one of these edges, so zooming in shows a sharper page.
PAGE_EDGES = (320, 800, 1600, 2400)
MAX_PDF_PREVIEW = 32 * 1024 * 1024


def page_edge(edge):
    try:
        edge = int(edge)
    except (TypeError, ValueError):
        return PAGE_EDGES[0]
    return next((value for value in PAGE_EDGES if edge <= value), PAGE_EDGES[-1])


def notebook_picture(data, *, dark, cancelled, page=0, edge=320):
    """One page of a notebook, drawn for the board's light or dark theme."""
    from features.notebooks.documents.notebook import Notebook
    from features.notebooks.documents.thumbnail import notebook_thumbnail
    from services.documents.pdf.document import MAX_PDF

    book = Notebook.read(data, max_bytes=MAX_PDF)
    page = min(max(0, int(page)), len(book.pages) - 1)
    image = notebook_thumbnail(data, page_edge(edge), cancelled=cancelled, dark=dark, page=page, book=book)
    return {"image": "data:image/png;base64," + b64encode(image).decode("ascii"),
            "page": page, "pages": len(book.pages)}


def pdf_picture(data, *, cancelled, page=0, edge=320):
    """One page of a PDF and the page count."""
    from services.documents.pdf.document import PDFDocument

    PDFDocument.check_size(data, MAX_PDF_PREVIEW)
    with PDFDocument.backend(data) as document:
        if document.count < 1:
            raise ValueError("This PDF has no pages.")
        page = min(max(0, int(page)), document.count - 1)
        check_cancelled(cancelled)
        image = document.render(page, edge=page_edge(edge))
        return {"image": "data:image/png;base64," + b64encode(image).decode("ascii"),
                "page": page, "pages": document.count}


def preview_card(library, canvas_path, name, subpath, *, visible, cancelled, dark=False, page=0, edge=320):
    from features.notes_library.files.previews import FilePreview
    from services.documents.raster.document import IMAGE_EXTENSIONS

    path = canvas_file(library, name, visible=visible, cancelled=cancelled)
    check_cancelled(cancelled)
    suffix = PurePosixPath(path).suffix.lower()
    from ..core.extensions import note_type, suffix_type
    added = suffix_type(path)
    if added is not None and added.canvas_card is not None:
        card = added.canvas_card(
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
        stored = note_type(text)
        if stored is not None and stored.canvas_preview is not None:
            try:
                return {"kanban": stored.canvas_preview(text)}
            except ValueError:
                pass
        # Enough for a selected card to scroll through.
        return {"text": text[:MAX_CARD_TEXT]}
    if suffix == ".bettercanvas":
        from ..better_canvas.sub_boards import board_card

        return board_card(library, path, cancelled=cancelled)
    size = library.entry(path)["size"]
    if suffix == ".rmdoc" and size <= MAX_NOTEBOOK_PREVIEW:
        data = read_file(library, path, MAX_NOTEBOOK_PREVIEW, cancelled=cancelled)
        return notebook_picture(data, dark=dark, cancelled=cancelled, page=page, edge=edge)
    if suffix == ".pdf" and size <= MAX_PDF_PREVIEW:
        data = read_file(library, path, MAX_PDF_PREVIEW, cancelled=cancelled)
        return pdf_picture(data, cancelled=cancelled, page=page, edge=edge)
    if suffix in IMAGE_EXTENSIONS | {".pdf"} and size <= 2 * 1024 * 1024:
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
