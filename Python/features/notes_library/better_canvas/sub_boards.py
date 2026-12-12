"""Sub-boards: Better Canvas boards linked from a card on another board.

A sub-board is an ordinary ``.bettercanvas`` file, never nested inside its
parent's package. New sub-boards are created in a folder named after the
parent board (``Trip.bettercanvas`` → ``Trip/``), and that convention is also
how a board finds its parents for the breadcrumb trail.
"""

from base64 import b64decode, b64encode
from pathlib import PurePosixPath
import json
import posixpath

from commonUtils.runtime.operations import check_cancelled
from .package import MAX_FILE, SUFFIX, BoardArchive, new_board

THUMBNAIL = "thumbs/board.png"
MAX_THUMBNAIL = 512 * 1024
MAX_SUMMARY_READ = 64 * 1024 * 1024
MAX_TRAIL = 12
NEW_NAME = "Untitled board"


def is_board(path):
    return PurePosixPath(path).suffix.lower() == SUFFIX


def child_folder(board_path):
    """The folder that holds a board's new sub-boards."""
    path = PurePosixPath(board_path)
    return str(path.with_name(path.stem))


def parent_board(library, board_path, *, cancelled=lambda: False):
    """The board whose sub-board folder contains this board, if that board exists."""
    folder = posixpath.dirname(board_path)
    if not folder or folder == library.root:
        return None
    candidate = folder + SUFFIX
    check_cancelled(cancelled)
    try:
        entry = library.provider.entry(candidate)
    except (OSError, KeyError, ValueError):
        return None
    return None if entry.get("directory") else candidate


def board_trail(library, board_path, *, cancelled=lambda: False):
    """Breadcrumb entries from the outermost parent board down to this one."""
    trail, path, seen = [], board_path, set()
    while path and path not in seen and len(trail) < MAX_TRAIL:
        seen.add(path)
        trail.append({"title": PurePosixPath(path).stem,
                      "path": posixpath.relpath(path, library.root or ".")})
        path = parent_board(library, path, cancelled=cancelled)
    return trail[::-1]


def create_sub_board(library, board_path, *, cancelled=lambda: False):
    """Create an empty board in the parent's sub-board folder; return its path."""
    from services.documents.storage import DocumentResource
    from ..canvas.runtime import ensure_folders
    folder = child_folder(board_path)
    ensure_folders(library, folder, cancelled)
    names = {row["name"].casefold() for row in library.folders(folder, cancelled=cancelled)}
    name = NEW_NAME + SUFFIX
    number = 2
    while name.casefold() in names:
        name = f"{NEW_NAME} {number}{SUFFIX}"
        number += 1
    target = posixpath.join(folder, name)
    check_cancelled(cancelled)
    DocumentResource.publish(library.provider, target, new_board(), max_bytes=MAX_FILE, cancelled=cancelled)
    return target


def decode_thumbnail(data_uri):
    """Validate the PNG the editor renders of a board when it saves."""
    prefix = "data:image/png;base64,"
    if not isinstance(data_uri, str) or not data_uri.startswith(prefix):
        raise ValueError("Unexpected board thumbnail.")
    data = b64decode(data_uri[len(prefix):], validate=True)
    if len(data) > MAX_THUMBNAIL or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Unexpected board thumbnail.")
    return data


def board_card(library, path, *, cancelled=lambda: False):
    """What a sub-board card shows: its title, card count and cached thumbnail."""
    size = library.entry(path)["size"]
    title = PurePosixPath(path).stem
    if size > MAX_SUMMARY_READ:
        return {"text": f"{title}\nBoard"}
    from ..canvas.surface import read_file
    package = BoardArchive.from_bytes(read_file(library, path, MAX_SUMMARY_READ, cancelled=cancelled))
    count = len(json.loads(package.board.decode("utf-8-sig")).get("nodes", []))
    caption = f"{count} {'card' if count == 1 else 'cards'}"
    thumbnail = package.members.get(THUMBNAIL)
    if thumbnail:
        return {"image": "data:image/png;base64," + b64encode(thumbnail).decode("ascii"),
                "caption": caption}
    return {"text": f"{title}\n{caption}"}
