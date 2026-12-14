"""Static local Kanban board surface and the commands shared by its Qt and mobile hosts."""

from pathlib import PurePosixPath
from pkgutil import get_data
import re

from commonUtils.persistence.text import decode_bytes
from services.appearance_palette import css_variables
from services.documents.keymap import web_keys
from services.web_assets import editor_chrome_css

from .board import EDITS, MAX_TEXT, Board, edit, stamp

CHANNEL = "kanban"
NAMESPACE = "Kanban"
UNDO_DEPTH = 30
LABELS = {
    "addCard": "add card", "editCard": "edit card", "checkCard": "check card", "moveCard": "move card",
    "deleteCard": "delete card", "archiveCard": "archive card", "restoreCard": "restore card",
    "addLane": "add list", "renameLane": "rename list", "completeLane": "change list", "moveLane": "move list",
    "deleteLane": "delete list", "source": "edit Markdown",
}
_EXTERNAL = re.compile(r"^(https?|mailto):", re.IGNORECASE)


def surface_html(token, *, mobile=False):
    def asset(name):
        data = get_data(__package__, "assets/" + name)
        if data is None:
            raise ValueError("The packaged Kanban board could not be loaded.")
        return data.decode("utf-8")

    return (
        asset("board.html")
        .replace("/*palette*/", css_variables(mobile=mobile) + editor_chrome_css())
        .replace("/*script*/", web_keys(__package__) + asset("board.js"))
        .replace("HOST_MOBILE", "true" if mobile else "false")
        .replace("BRIDGE_TOKEN", token)
    )


class KanbanSession:
    """One board editor's retained Markdown revision."""

    def __init__(self, library, resource, snapshot):
        self.library, self.resource, self.snapshot = library, resource, snapshot
        self.notice = ""
        self.history = []  # (source before, stamp after, label) for edits made in this editor

    @property
    def path(self):
        return self.resource.path

    def reload(self, cancelled):
        self.snapshot = decode_bytes(self.resource.read(cancelled=cancelled), path=self.snapshot.path)
        return self.snapshot.text

    def model(self, cancelled=lambda: False):
        text = self.snapshot.text
        model = {
            "title": PurePosixPath(self.path).stem,
            "source": text,
            "stamp": stamp(text),
            "writable": bool(self.library.writable),
            "notice": self.notice,
            "undo": self.history[-1][2] if self.history else "",
            "error": "",
            "lanes": [],
            "archive": None,
            "preamble": "",
        }
        self.notice = ""
        try:
            model.update(Board(text).model())
        except (ValueError, RecursionError) as error:
            model["error"] = str(error)
        return model

    def save(self, text, cancelled):
        data = self.snapshot.encode(text)
        self.resource.save(data, cancelled=cancelled)
        self.snapshot = decode_bytes(data, path=self.snapshot.path)

    def command(self, action, args, cancelled=lambda: False):
        if action == "refresh":
            self.reload(cancelled)
            return self.model(cancelled)
        if action == "undo":
            return self.undo(cancelled)
        if action != "source" and action not in EDITS:
            raise ValueError("Unknown board command.")
        if not self.library.writable:
            raise ValueError("This Notes Library is read-only.")
        drawn = self.snapshot.text
        current = self.reload(cancelled)
        if stamp(current) != args.get("stamp") and not (
                action != "source" and stamp(drawn) == args.get("stamp") and untouched(drawn, current, args)):
            self.notice = "This board changed in another app. It was reloaded; repeat your change."
            return self.model(cancelled)
        if action == "source":
            text = args.get("text")
            if not isinstance(text, str) or len(text) > 16 * 1024 * 1024:
                raise ValueError("Board Markdown exceeds the editing limit.")
        else:
            text = edit(current, action, args)
        if text != current:
            self.save(text, cancelled)
            self.history = self.history[-(UNDO_DEPTH - 1):] + [(current, stamp(text), LABELS[action])]
        return self.model(cancelled)

    def undo(self, cancelled):
        if not self.library.writable:
            raise ValueError("This Notes Library is read-only.")
        current = self.reload(cancelled)
        if not self.history:
            self.notice = "Nothing to undo."
        elif stamp(current) != self.history[-1][1]:
            self.history.clear()
            self.notice = "This board changed in another app, so earlier changes cannot be undone."
        else:
            before, _, label = self.history.pop()
            self.save(before, cancelled)
            self.notice = "Undid " + label + "."
        return self.model(cancelled)


def untouched(drawn, current, args):
    """Whether another app's edit left every list this command refers to as it was drawn."""
    try:
        old, new = Board(drawn), Board(current)
    except ValueError:
        return False
    if len(old.lanes) != len(new.lanes) or (old.archive is None) != (new.archive is None):
        return False
    lanes = {args.get(key) for key in ("lane", "toLane") if key in args}
    if "card" in args and "lane" not in args:
        lanes.add(-1)  # restoring from the archive
    for index in lanes:
        try:
            a, b = old.lane(index), new.lane(index)
        except ValueError:
            return False
        if a.heading != b.heading or a.intro_lines != b.intro_lines or [c.raw for c in a.cards] != [c.raw for c in b.cards]:
            return False
    return True


def link_target(args):
    target = args.get("target")
    if not isinstance(target, str) or not target.strip() or len(target) > MAX_TEXT:
        raise ValueError("This link has no target.")
    return target.strip()


def execute(session, action, args, cancelled):
    """Return (surface method or host action, payload) for one board command."""
    if action == "load":
        return "draw", session.model(cancelled)
    if action == "open":
        target = link_target(args)
        return ("external" if _EXTERNAL.match(target) else "link"), target
    return "draw", session.command(action, args, cancelled)
