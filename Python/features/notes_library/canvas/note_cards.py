"""Library notes edited from their card on a board.

A file card that links a Markdown note in the library can be edited in place:
the page asks for the note (``noteRead``), edits it, and sends it back
(``noteWrite``) with the version stamp it read. Kanban notes come back as a
board model instead and change through ``kanban`` commands, the same ones the
Kanban editor uses. Every write re-reads the file and refuses to overwrite a
version the page did not see.
"""

from pathlib import PurePosixPath

from commonUtils.persistence.text import decode_bytes
from services.documents.storage import DocumentResource

from .json_canvas import canvas_file

NOTE_SUFFIXES = (".md", ".markdown")
CHANGED = "This note changed in another app. Its card now shows that version; edit it again."


def note_query(library, request, *, visible, cancelled):
    """Answer one in-place note request with a page method and its arguments."""
    from ..obsidian_compat.plugins.kanban.board import is_kanban, stamp
    from ..obsidian_compat.plugins.kanban.surface import KanbanSession
    from ..core.documents import MAX_NOTE

    op, key = request["op"], request.get("key")
    try:
        path = canvas_file(library, request["name"], visible=visible, cancelled=cancelled)
        if PurePosixPath(path).suffix.lower() not in NOTE_SUFFIXES:
            raise ValueError("Only Markdown notes are edited on the board.")
        if op != "noteRead" and not library.writable:
            raise ValueError("This Notes Library is read-only.")
        with DocumentResource(library.provider, path, max_bytes=MAX_NOTE, independent=False) as resource:
            snapshot = decode_bytes(resource.read(cancelled=cancelled), path=PurePosixPath(path))
            text = snapshot.text
            if op == "noteRead":
                if is_kanban(text):
                    return "receiveNote", (key, {"kanban": KanbanSession(library, resource, snapshot).model(cancelled)})
                return "receiveNote", (key, {"text": text, "stamp": stamp(text)})
            if op == "noteWrite":
                if stamp(text) != request.get("stamp"):
                    return "noteWritten", (key, {"error": CHANGED})
                value = request.get("text")
                if not isinstance(value, str) or len(value) > MAX_NOTE:
                    raise ValueError("This note is too large to save.")
                resource.save(snapshot.encode(value), cancelled=cancelled)
                result = "noteWritten", (key, {})
            else:
                session = KanbanSession(library, resource, snapshot)
                args = request.get("args") if isinstance(request.get("args"), dict) else {}
                result = "kanbanModel", (key, session.command(str(request.get("action", "")), args, cancelled))
        library.connection_index.invalidate(path)
        return result
    except (OSError, ValueError) as error:
        if op == "noteRead":
            return "receiveNote", (key, {"error": str(error)})
        return "tell", (str(error),)


def kanban_preview(text, *, cards=12):
    """The lists of a Kanban note, small enough to draw on its card."""
    from ..obsidian_compat.plugins.kanban.board import Board

    model = Board(text).model()
    return {"lanes": [{"title": lane["title"], "total": len(lane["cards"]),
                       "cards": [{"text": card["text"][:200], "checked": card["checked"]}
                                 for card in lane["cards"][:cards]]}
                      for lane in model["lanes"]]}
