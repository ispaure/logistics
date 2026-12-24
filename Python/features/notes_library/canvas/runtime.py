"""Provider queries and revision-bound snapshots used by both canvas hosts."""

from codecs import BOM_UTF8
from pathlib import Path, PurePosixPath
import json

from commonUtils.persistence.text import TextSnapshot
from commonUtils.runtime.operations import check_cancelled
from .surface import MAX_BACKGROUND, background_picture, external_url, files_in, preview_card, read_file
from .json_canvas import CanvasSource, canvas_file


def canvas_snapshot(data, path, previous=None):
    """Text snapshot of a board; Better Canvas archives expose their board.json.

    Pass the snapshot being replaced after a save so files detached from the
    board during this session stay available to undo.
    """
    from ..better_canvas.package import SUFFIX, BoardArchive, BoardSnapshot
    if Path(path).suffix.lower() == SUFFIX:
        archive = BoardArchive.from_bytes(data)
        return BoardSnapshot(archive, _text_snapshot(archive.board, path), Path(path),
                             pool=getattr(previous, "pool", None))
    return _text_snapshot(data, path)


def preview_failure(error, cancelled):
    """What a card shows when its picture cannot be made. Every preview request
    is answered, because the page waits for answers before asking for more."""
    from commonUtils.runtime.operations import OperationCancelled
    if isinstance(error, OperationCancelled):
        raise error
    check_cancelled(cancelled)
    if isinstance(error, (OSError, ValueError)):
        return {"text": str(error)}
    import logging
    logging.getLogger(__name__).debug("Card preview failed", exc_info=error)  # log-privacy: debug only; protected processes withhold error text
    return {"text": "No preview for this file."}


def editor_options(snapshot, library=None, path=""):
    """Extra start options for the shared canvas editor.

    ``folder`` is the board's folder relative to the library root; it seeds
    the destination offered when an embedded file moves into the library.
    """
    from posixpath import dirname, relpath
    from services.documents.raster.pipeline import IMAGE_EXTENSIONS
    options = getattr(snapshot, "editor_options", None)
    value = options() if options else {"container": False}
    value["backgroundImageTypes"] = ",".join(sorted(IMAGE_EXTENSIONS))
    if library is not None and path:
        folder = relpath(dirname(path) or ".", library.root or ".")
        value["folder"] = "" if folder == "." else folder
        if value["container"]:
            from ..better_canvas.sub_boards import board_trail
            # Parent boards, outermost first, for the breadcrumb.
            value["trail"] = board_trail(library, path)
    return value


def _text_snapshot(data, path):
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


def save_canvas(resource, snapshot, data, *, cancelled=lambda: False):
    """Publish a canvas; Better Canvas packages go through their single writer.

    Returns the bytes actually written: a board saved over attachment changes
    made elsewhere is rebuilt on the current file first.
    """
    if getattr(snapshot, "container", False):
        from ..better_canvas.members import save_board
        return save_board(resource, snapshot, data, validate=validate_canvas, cancelled=cancelled)
    resource.save(data, validate=validate_canvas, cancelled=cancelled)
    return data


def serialize(source, snapshot, raw):
    if not raw:
        raise ValueError("The canvas is still loading.")
    value = json.loads(raw)
    if value.get("notes"):
        if not getattr(snapshot, "container", False):
            raise ValueError("Only Better Canvas boards store notes.")
        snapshot.update_notes(value["notes"])
    if value.get("thumbnail") and getattr(snapshot, "container", False):
        from ..better_canvas.sub_boards import THUMBNAIL, decode_thumbnail
        snapshot.pool[THUMBNAIL] = decode_thumbnail(value["thumbnail"])
    if "pens" in value and getattr(snapshot, "container", False):
        snapshot.update_pens(value["pens"])
    text = source.updated(value["data"])
    return snapshot.encode(text), value["version"]


def slow_request(request):
    """Requests that can take minutes (a Bases card queries the whole library).

    Hosts answer them in their own lane, so card pictures and page turns never
    wait behind one.
    """
    return (request.get("op") == "preview"
            and str(request.get("name", "")).lower().endswith(".base"))


def query(library, path, request, *, visible, cancelled, snapshot=None):
    """Return a host action or a call on the originating canvas surface."""
    op = request["op"]
    check_cancelled(cancelled)
    if op == "embed":
        return import_attachment(library, path, snapshot, request, cancelled)
    if op in ("embeddedPreview", "promote"):
        if not getattr(snapshot, "container", False):
            raise ValueError("Only Better Canvas boards embed files.")
        return board_query(library, snapshot, request, visible=visible, cancelled=cancelled)
    if op == "newBoard":
        if not getattr(snapshot, "container", False):
            raise ValueError("Only Better Canvas boards hold sub-boards.")
        from posixpath import relpath
        from ..better_canvas.sub_boards import create_sub_board
        target = create_sub_board(library, path, cancelled=cancelled)
        return "boardCreated", (request.get("point"), relpath(target, library.root or "."))
    if op == "list":
        rows = files_in(library, request["path"], visible=visible, cancelled=cancelled,
                        images_only=request.get("imagesOnly") is True)
        return "files", (request["serial"], rows)
    if op == "preview":
        try:
            if request.get("background") is True:
                from services.documents.raster.pipeline import IMAGE_EXTENSIONS
                if PurePosixPath(request["name"]).suffix.lower() in IMAGE_EXTENSIONS:
                    target = canvas_file(library, request["name"], visible=visible, cancelled=cancelled)
                    value = background_picture(read_file(library, target, MAX_BACKGROUND, cancelled=cancelled),
                                               cancelled=cancelled)
                    return "receivePreview", (request["key"], value)
            value = preview_card(
                library,
                path,
                request["name"],
                request["subpath"],
                visible=visible,
                cancelled=cancelled,
                dark=bool(request.get("dark")),
                page=request.get("page") or 0,
                edge=request.get("edge") or 320,
            )
        except Exception as error:  # noqa: BLE001 - any failure still answers the card
            value = preview_failure(error, cancelled)
        check_cancelled(cancelled)
        return "receivePreview", (request["key"], value)
    if op == "video":
        return "playVideo", (request["key"], video_url(library, path, request, snapshot,
                                                       visible=visible, cancelled=cancelled))
    if op == "open":
        return "open", (
            canvas_file(library, request["name"], visible=visible, cancelled=cancelled),
            request["subpath"].lstrip("#"),
        )
    if op == "url":
        return "url", (external_url(request["url"]),)
    if op in ("noteRead", "noteWrite", "kanban"):
        from .note_cards import note_query
        return note_query(library, request, visible=visible, cancelled=cancelled)
    if op == "reveal":
        return "reveal", (canvas_file(library, request["name"], visible=visible, cancelled=cancelled),)
    if op == "pens":
        # Plain boards share the device's pens: the host stores them. A Better Canvas
        # board saves its own with the board instead (``serialize``).
        from ..better_canvas.pens import read_pens
        return "pens", (read_pens(request.get("pens")),)
    raise ValueError("Unknown canvas action.")


def board_query(library, snapshot, request, *, visible, cancelled):
    """Requests about files stored inside a Better Canvas package."""
    op = request["op"]
    if op == "embeddedPreview":
        try:
            if request.get("background") is True:
                value = background_picture(snapshot.member(request["name"]), cancelled=cancelled)
            else:
                value = snapshot.preview(request["name"], dark=bool(request.get("dark")), cancelled=cancelled,
                                         page=request.get("page") or 0, edge=request.get("edge") or 320)
        except Exception as error:  # noqa: BLE001 - any failure still answers the card
            value = preview_failure(error, cancelled)
        return "receivePreview", (request["key"], value)
    return "promoted", (request["id"], promote(library, snapshot, request, visible=visible,
                                                cancelled=cancelled))


def import_attachment(library, path, snapshot, request, cancelled, *, selected=None):
    from commonUtils.runtime.streams import read_up_to
    from ..better_canvas.package import MAX_EMBEDDED, decode_upload
    from ..files.attachments import save_attachment
    from ..files.drops import root_relative_path

    into_field = request.get("target") in ("background", "file")
    embedded = getattr(snapshot, "container", False)
    point, serial = request.get("point"), request.get("serial")
    try:
        if selected is None:
            name, data = request["name"], decode_upload(request["data"])
        else:
            adapter, reference = selected
            with adapter.open(reference) as (name, stream):
                data = read_up_to(stream, MAX_EMBEDDED + 1, cancelled=cancelled)
            if len(data) > MAX_EMBEDDED:
                raise ValueError(f"{name} is larger than 64 MiB.")
        if request.get("target") == "background":
            # Refuse undecodable selections before publishing an attachment.
            background_picture(data, cancelled=cancelled)
        check_cancelled(cancelled)
        if embedded:
            file = snapshot.embed(name, data)
        else:
            target = save_attachment(library, path, name, data, cancelled=cancelled)
            file = root_relative_path(library.root, target)
    except (OSError, ValueError) as error:
        if into_field:
            return "pickedAttachment", (serial, "", False, str(error))
        raise
    if into_field:
        return "pickedAttachment", (serial, file, embedded, "")
    if embedded:
        return "embedded", (file, name, point, serial)
    return "linked", (file, point, serial)


def promote(library, snapshot, request, *, visible, cancelled):
    """Copy an embedded file into the library; the card then links to it."""
    from posixpath import dirname, join, relpath
    from services.documents.storage import DocumentResource
    from ..better_canvas.package import MAX_FILE
    name = request["name"]
    data = (request["text"].encode("utf-8") if name.startswith("notes/") and "text" in request
            else snapshot.member(name))
    destination = str(request["destination"]).strip().lstrip("/")
    if not destination or destination.endswith("/"):
        raise ValueError("Enter a file name for the library copy.")
    target = library.contained(join(library.root, destination))
    if not visible(target, directory=False):
        raise ValueError("Choose a visible folder in this Notes Library.")
    ensure_folders(library, dirname(target), cancelled)
    check_cancelled(cancelled)
    DocumentResource.publish(library.provider, target, data, max_bytes=MAX_FILE, cancelled=cancelled)
    return relpath(target, library.root or ".")


def ensure_folders(library, folder, cancelled):
    """Create the missing folders between the library root and ``folder``."""
    from posixpath import basename, dirname
    missing = []
    while folder and folder != library.root:
        try:
            if library.provider.entry(folder)["directory"]:
                break
            raise ValueError("A file is in the way of this destination folder.")
        except (OSError, KeyError):
            missing.append(folder)
            folder = dirname(folder)
    for path in reversed(missing):
        check_cancelled(cancelled)
        library.create_folder(basename(path), dirname(path), cancelled=cancelled)


def validate_canvas(data):
    from ..better_canvas.package import BoardArchive, is_board_archive
    if is_board_archive(data):
        data = BoardArchive.from_bytes(data).board
    CanvasSource(data.decode("utf-8-sig"))


def video_url(library, canvas_path, request, snapshot, *, visible, cancelled):
    """A loopback URL that plays a video card's file in place on the board."""
    from features.video.playback.formats import VIDEO_EXTENSIONS
    from ..better_canvas.package import EmbeddedVideo

    name = request["name"]
    if PurePosixPath(name).suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError("This card is not a video.")
    if request.get("embedded"):
        if not getattr(snapshot, "container", False):
            raise ValueError("Only Better Canvas boards embed files.")
        data = snapshot.member(name)
        url = library.stream_document_video(canvas_path, "board:" + name,
                                            lambda: EmbeddedVideo(name, data), cancelled=cancelled)
    else:
        url = library.stream_video(canvas_path, canvas_file(library, name, visible=visible, cancelled=cancelled),
                                   cancelled=cancelled)
    if not url:
        raise ValueError("This video cannot be played right now.")
    return url


def saves_on_leave(resource, writable):
    """Library documents on lasting, writable storage save themselves when you
    move to another document, as notebooks do; elsewhere leaving asks first."""
    from services.documents.storage import saves_itself
    return saves_itself(getattr(resource, "policy", None), writable=writable)
