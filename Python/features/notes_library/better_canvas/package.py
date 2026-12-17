"""Better Canvas boards: a zip container around a JSON Canvas board.

A ``.bettercanvas`` file is a zip archive with a fixed layout:

``manifest.json``
    Format name and version, creation and modification times, and the board's
    saved pens (``pens``: up to two ``{"id", "brush"}`` entries).
``board.json``
    The board itself, in the JSON Canvas node/edge structure that the shared
    canvas editor reads and writes.
``notes/<id>.md``
    Markdown notes that belong to this board.
``assets/<name>``
    Images, pasted content and other files embedded in this board.
``thumbs/<name>``
    Optional cached previews; never required to open the board.

Saving replaces ``board.json`` and ``manifest.json`` and copies every other
member byte for byte, so content the editor does not interpret is preserved.
"""

from base64 import b64decode, b64encode
from datetime import datetime, timezone
from io import BytesIO
from pathlib import PurePosixPath
from uuid import uuid4
import json
import re
import zipfile

FORMAT = "logistics-bettercanvas"
VERSION = 1
SUFFIX = ".bettercanvas"
BOARD = "board.json"
MANIFEST = "manifest.json"
FOLDERS = ("notes/", "assets/", "thumbs/")
MAX_MEMBERS = 4096
MAX_EXPANDED = 256 * 1024 * 1024
MAX_BOARD = 16 * 1024 * 1024
ZIP_MAGIC = b"PK\x03\x04"
EMPTY_BOARD = '{\n  "nodes": [],\n  "edges": []\n}\n'
MAX_EMBEDDED = 64 * 1024 * 1024
MAX_FILE = MAX_EXPANDED
# File cards with this source read their file from the board package.
EMBEDDED_SOURCE = "board"
OWNED = ("notes/", "assets/")
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".gif": "image/gif", ".webp": "image/webp", ".svg": "image/svg+xml"}
MAX_IMAGE_PREVIEW = 4 * 1024 * 1024


def is_board_archive(data):
    return bytes(data[:4]) == ZIP_MAGIC


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _member_name(name):
    path = PurePosixPath(name)
    if (
        not name
        or name.startswith("/")
        or "\\" in name
        or "\0" in name
        or any(part in ("", ".", "..") for part in path.parts)
        or ":" in path.parts[0]
    ):
        raise ValueError("This board contains an unsafe file name.")
    if name not in (BOARD, MANIFEST) and not name.startswith(FOLDERS):
        raise ValueError("This board contains an unexpected file: " + name)
    return name


class BoardArchive:
    """Validated members of a Better Canvas archive."""

    def __init__(self, members, manifest):
        self.members = members
        self.manifest = manifest

    @classmethod
    def new(cls, board_text=EMPTY_BOARD):
        stamp = _now()
        manifest = {"format": FORMAT, "version": VERSION, "created": stamp, "modified": stamp}
        return cls({BOARD: board_text.encode("utf-8")}, manifest)

    @classmethod
    def from_bytes(cls, data):
        if not is_board_archive(data):
            raise ValueError("This file is not a Better Canvas board.")
        try:
            archive = zipfile.ZipFile(BytesIO(data))
        except zipfile.BadZipFile as error:
            raise ValueError("This Better Canvas board is damaged.") from error
        with archive:
            infos = [info for info in archive.infolist() if not info.is_dir()]
            if len(infos) > MAX_MEMBERS:
                raise ValueError("This board contains too many files.")
            if sum(info.file_size for info in infos) > MAX_EXPANDED:
                raise ValueError("This board is too large to open.")
            members = {}
            for info in infos:
                name = _member_name(info.filename)
                if name in members:
                    raise ValueError("This board contains a duplicate file: " + name)
                if info.flag_bits & 0x1:
                    raise ValueError("Encrypted boards are not supported.")
                try:
                    members[name] = archive.read(info)
                except (zipfile.BadZipFile, OSError, RuntimeError) as error:
                    raise ValueError("This Better Canvas board is damaged.") from error
        if BOARD not in members:
            raise ValueError("This Better Canvas board has no board.json.")
        if len(members[BOARD]) > MAX_BOARD:
            raise ValueError("This board's layout is too large to open.")
        try:
            manifest = json.loads(members.pop(MANIFEST, b"{}").decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("This board's manifest is damaged.") from error
        if not isinstance(manifest, dict):
            raise ValueError("This board's manifest is damaged.")
        if manifest.get("format", FORMAT) != FORMAT:
            raise ValueError("This file is not a Better Canvas board.")
        version = manifest.get("version", VERSION)
        if not isinstance(version, int) or version > VERSION:
            raise ValueError("This board was saved by a newer version of Logistics.")
        return cls(members, manifest)

    @property
    def board(self):
        return self.members[BOARD]

    def notes(self):
        return sorted(name for name in self.members if name.startswith("notes/"))

    def assets(self):
        return sorted(name for name in self.members if name.startswith("assets/"))

    def with_board(self, board_bytes, members=None):
        if len(board_bytes) > MAX_BOARD:
            raise ValueError("This board's layout is too large to save.")
        members = dict(self.members if members is None else members)
        members[BOARD] = board_bytes
        manifest = dict(self.manifest, format=FORMAT, version=VERSION, modified=_now())
        manifest.setdefault("created", manifest["modified"])
        return BoardArchive(members, manifest)

    def to_bytes(self):
        output = BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            # Small text members are deflated; embedded media is usually
            # already compressed and is stored to keep saves fast.
            archive.writestr(MANIFEST, json.dumps(self.manifest, indent=2) + "\n",
                             compress_type=zipfile.ZIP_DEFLATED)
            for name in sorted(self.members, key=lambda key: (key != BOARD, key)):
                compressed = name == BOARD or name.endswith((".md", ".json", ".txt", ".svg"))
                archive.writestr(name, self.members[name],
                                 compress_type=zipfile.ZIP_DEFLATED if compressed else zipfile.ZIP_STORED)
        return output.getvalue()


def embedded_members(board):
    """Package members referenced by file cards and group backgrounds."""
    try:
        nodes = json.loads(board).get("nodes", [])
    except (ValueError, AttributeError):
        return set()
    members = set()
    for node in nodes:
        if not isinstance(node, dict):
            continue
        if node.get("type") == "file" and node.get("source") == EMBEDDED_SOURCE:
            member = node.get("file")
        elif node.get("type") == "group" and node.get("backgroundSource") == EMBEDDED_SOURCE:
            member = node.get("background")
        else:
            continue
        if isinstance(member, str):
            members.add(member)
    return members


def _safe_filename(name):
    stem = re.sub(r"[^\w.\- ]+", "_", PurePosixPath(str(name)).name).strip(" ._")
    return stem[-80:] or "file"


class BoardSnapshot:
    """An open Better Canvas board, seen by the editor as its board.json text.

    ``pool`` holds every notes/ and assets/ member known during the editing
    session. Saving writes only the members that cards still refer to, so a
    removed card's file leaves the package, while undoing that removal before
    the next save still finds it.
    """

    container = True

    def __init__(self, archive, board, path, pool=None):
        self.archive, self.board, self.path = archive, board, path
        self.text = board.text
        self.pool = dict(pool or {})
        self.pool.update((name, data) for name, data in archive.members.items() if name != BOARD)
        self.pens = board_pens(archive.manifest)

    def editor_options(self):
        notes = {}
        for name, data in self.pool.items():
            if name.startswith("notes/"):
                notes[name] = data.decode("utf-8-sig", errors="replace")
        options = {"container": True, "notes": notes}
        if self.pens is not None:
            options["pens"] = self.pens
        return options

    def update_pens(self, pens):
        # Pens never stop a board from saving: unreadable ones keep the last good set.
        from .pens import read_pens
        try:
            self.pens = read_pens(pens)
        except (ValueError, TypeError):
            pass

    def member(self, name):
        if name not in self.pool or not name.startswith(OWNED):
            raise ValueError("This embedded file is missing from the board.")
        return self.pool[name]

    def embed(self, name, data):
        if len(data) > MAX_EMBEDDED:
            raise ValueError("Embedded files are limited to 64 MiB each.")
        member = "assets/" + uuid4().hex[:8] + "-" + _safe_filename(name)
        self.pool[member] = data
        return member

    def new_note_name(self):
        return "notes/" + uuid4().hex[:12] + ".md"

    def update_notes(self, notes):
        for name, text in (notes or {}).items():
            if not isinstance(name, str) or not name.startswith("notes/") or not name.endswith(".md"):
                raise ValueError("Unexpected embedded note.")
            _member_name(name)
            self.pool[name] = text.encode("utf-8")

    def preview(self, name, *, dark=False, cancelled=None, page=0, edge=320):
        data = self.member(name)
        suffix = PurePosixPath(name).suffix.lower()
        if name.startswith("notes/"):
            return {"text": data.decode("utf-8-sig", errors="replace")[:24 * 1024]}
        if suffix in IMAGE_TYPES and len(data) <= MAX_IMAGE_PREVIEW:
            return {"image": "data:" + IMAGE_TYPES[suffix] + ";base64," + b64encode(data).decode("ascii")}
        if suffix == ".rmdoc":
            from ..canvas.surface import notebook_picture
            return notebook_picture(data, dark=dark, cancelled=cancelled or (lambda: False), page=page, edge=edge)
        if suffix == ".pdf":
            from ..canvas.surface import pdf_picture
            return pdf_picture(data, cancelled=cancelled or (lambda: False), page=page, edge=edge)
        return {"text": f"{suffix.lstrip('.').upper() or 'File'}  ·  {len(data):,} bytes"}

    def encode(self, text):
        board = self.board.encode(text)
        referenced = embedded_members(board.decode("utf-8-sig"))
        members = {name: data for name, data in self.pool.items()
                   if not name.startswith(OWNED) or name in referenced}
        return with_pens(self.archive.with_board(board, members), self.pens).to_bytes()


def board_pens(manifest):
    """The pens a board saved, or None when it has none of its own (a board from before pens)."""
    from .pens import read_pens
    if "pens" not in manifest:
        return None
    try:
        return read_pens(manifest["pens"])
    except (ValueError, TypeError):
        return None


def with_pens(archive, pens):
    if pens is not None:
        archive.manifest["pens"] = pens
    return archive


class EmbeddedVideo:
    """A board's embedded video, served to the shared loopback video transport."""

    remote = False

    def __init__(self, name, data):
        self.path, self.data, self.size, self.closed = name, data, len(data), False

    def check(self):
        if self.closed:
            raise ValueError("This video is no longer open.")

    check_access = check

    def open(self):
        from contextlib import closing
        self.check()
        return closing(BytesIO(self.data))

    def close(self):
        self.closed, self.data = True, b""


def decode_upload(data):
    try:
        return b64decode(data, validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("The embedded file could not be read.") from error


def new_board():
    return BoardArchive.new().to_bytes()




def board_contents(library, path, *, cancelled=lambda: False):
    """The notes and files stored in a board, for the Files tree.

    Returns ``[(member, label), ...]``: notes first (labelled by their first
    heading), then files (without the prefix that keeps their names unique).
    """
    from ..canvas.surface import read_file

    archive = BoardArchive.from_bytes(read_file(library, path, MAX_EXPANDED, cancelled=cancelled))
    rows = []
    for name in archive.notes():
        text = archive.members[name].decode("utf-8-sig", errors="replace")
        heading = next((line.lstrip("#").strip() for line in text.splitlines() if line.strip()), "")
        rows.append((name, (heading or "Note")[:80]))
    for name in archive.assets():
        label = PurePosixPath(name).name
        prefix, _, rest = label.partition("-")
        if rest and len(prefix) == 8 and all(c in "0123456789abcdef" for c in prefix):
            label = rest
        rows.append((name, label))
    return rows
