"""The single writer of Better Canvas packages on disk.

A board package holds its layout (``board.json``) and its attachments
(``notes/…``, ``assets/…``). They are edited from different places: the board
window, a notebook window, an in-place note editor or a tab opened from the
Files tree. Every write goes through this module so that:

* writes to one package run one at a time in this app (``board_lock``);
* an attachment save rewrites only that member, on top of whatever the
  package holds on disk at that moment (``update_members``);
* a board window's save keeps attachments that were saved elsewhere since it
  opened, and only replaces the members it changed itself (``save_board``);
* open board windows hear about attachment saves (``watch``) and refresh the
  card instead of writing the old bytes back later.

Another app changing the file between our read and our write makes the save
fail without replacing anything ("File changed"); both writers then re-read
and apply their change again.
"""

from pathlib import PurePosixPath
from threading import Lock, RLock

from services.documents.storage import DocumentPolicy, DocumentResource

from .package import BOARD, MAX_EMBEDDED, MAX_FILE, OWNED, BoardArchive, _member_name

ATTEMPTS = 3
_guard = Lock()
_locks = {}
_watchers = []


def board_key(provider, path):
    """A stable name for one package file, shared by every window of this app."""
    root = getattr(provider, "root", None)
    return str(PurePosixPath(str(root)) / str(path)) if root is not None else str(path)


def board_lock(provider, path):
    with _guard:
        return _locks.setdefault(board_key(provider, path), RLock())


def watch(callback):
    """``callback(key, changes)`` runs after attachments of package ``key`` are saved.

    ``changes`` maps each member name to its new bytes, or ``None`` if removed.

    It may run on a worker thread; Qt hosts forward it with a queued signal.
    Returns a function that stops watching.
    """
    with _guard:
        _watchers.append(callback)

    def stop():
        with _guard:
            if callback in _watchers:
                _watchers.remove(callback)
    return stop


def _notify(key, changes):
    with _guard:
        watchers = list(_watchers)
    for callback in watchers:
        callback(key, dict(changes))


def _changed_on_disk(resource):
    try:
        return resource.check()["revision"] != resource.revision
    except (OSError, ValueError):
        return False


def check_member(name):
    name = _member_name(name)
    if not name.startswith(OWNED):
        raise ValueError("Only notes and attachments of a board can be saved on their own.")
    return name


def update_members(provider, path, changes, *, validate=lambda data: None, cancelled=lambda: False):
    """Replace (bytes) or remove (``None``) attachments of the package at ``path``.

    Only the named members change; the layout and every other attachment are
    taken from the file as it is on disk now. Returns the new package bytes.
    """
    changes = {check_member(name): value for name, value in changes.items()}
    for value in changes.values():
        if value is not None and len(value) > MAX_EMBEDDED:
            raise ValueError("Files stored in a board are limited to 64 MiB. Move it to the library first.")
    with board_lock(provider, path):
        for attempt in range(ATTEMPTS):
            with DocumentResource(provider, path, max_bytes=MAX_FILE, independent=False) as resource:
                archive = BoardArchive.from_bytes(resource.read(cancelled=cancelled))
                members = dict(archive.members)
                for name, value in changes.items():
                    if value is None:
                        members.pop(name, None)
                    else:
                        members[name] = bytes(value)
                data = archive.with_board(archive.board, members).to_bytes()
                try:
                    resource.save(data, validate=validate, cancelled=cancelled)
                except ValueError:
                    if attempt + 1 < ATTEMPTS and _changed_on_disk(resource):
                        continue
                    raise
        _notify(board_key(provider, path), changes)
        return data


def save_board(resource, snapshot, data, *, validate=lambda data: None, cancelled=lambda: False):
    """Save a board window's package without undoing attachment saves made elsewhere.

    ``snapshot`` is what the window opened (or last saved); ``data`` is the
    package it wants to write. When the file changed since, the save is rebuilt
    on the current file: the window's layout and the attachments it changed
    win, everything else stays as it is on disk.
    """
    with board_lock(resource.provider, resource.path):
        for attempt in range(ATTEMPTS):
            try:
                resource.save(data, validate=validate, cancelled=cancelled)
                return data
            except ValueError:
                if attempt + 1 >= ATTEMPTS or not _changed_on_disk(resource):
                    raise
            data = merge(snapshot.archive, BoardArchive.from_bytes(data),
                         BoardArchive.from_bytes(resource.read(cancelled=cancelled)))
    return data


def merge(base, ours, current):
    """Package bytes with our layout and our attachment changes over ``current``."""
    if current.board != base.board and ours.board != base.board and current.board != ours.board:
        raise ValueError("This board's layout was changed in another window. "
                         "Reopen the board, then make your change again.")
    members = dict(current.members)
    for name, value in ours.members.items():
        if name != BOARD and base.members.get(name) != value:
            members[name] = value
    for name, value in base.members.items():
        # Removed here, and nobody changed it since: remove it from the file too.
        if name not in ours.members and members.get(name) == value:
            members.pop(name, None)
    from .package import board_pens, with_pens
    return with_pens(current.with_board(ours.board, members), board_pens(ours.manifest)).to_bytes()


class AttachmentResource:
    """A document resource for one attachment of a board package.

    Editors (the notebook editor, a note tab) read and save it like a file;
    saving rewrites only that member through ``update_members``, so it works
    whether or not the board itself is open, and open board windows refresh.
    """

    revision = None

    def __init__(self, provider, board_path, name, *, writable=True):
        self.provider, self.board_path, self.name = provider, str(board_path), check_member(name)
        self.path = self.board_path
        self.policy = DocumentPolicy(persistent=False, writable=writable)
        self.closed = False
        self.data = None

    @property
    def title(self):
        """"Sketch.rmdoc — Trip": the file name without its uniqueness prefix, then the board."""
        board = PurePosixPath(self.board_path).stem
        name = PurePosixPath(self.name).name
        if self.name.startswith("assets/"):
            name = name.split("-", 1)[-1]
        return name + " — " + board

    def check(self):
        if self.closed:
            raise ValueError("This attachment was closed. Use Save As to keep your changes.")
        return {"revision": None}

    def read(self, *, cancelled=lambda: False, track_local_content=False):
        self.check()
        with DocumentResource(self.provider, self.board_path, max_bytes=MAX_FILE, independent=False) as resource:
            archive = BoardArchive.from_bytes(resource.read(cancelled=cancelled))
        if self.name not in archive.members:
            raise ValueError("This file is no longer stored in the board.")
        self.data = archive.members[self.name]
        return self.data

    def save(self, data, *, validate=None, cancelled=lambda: False):
        self.check()
        if not self.policy.writable:
            raise ValueError("This board is read-only.")
        data = bytes(data)
        if validate is not None:
            validate(data)
        update_members(self.provider, self.board_path, {self.name: data}, cancelled=cancelled)
        self.data = data

    def delete(self):
        raise ValueError("Remove the card from the board to delete this file.")

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def is_board_path(path):
    return str(path).lower().endswith(".bettercanvas")


def split_board_path(path):
    """``("Trip.bettercanvas", "notes/plan.md")`` for any note or file stored in
    a board (as listed under the board in Files), else ``(path, None)``."""
    text = str(path)
    at = text.lower().find(".bettercanvas/")
    if at < 0:
        return path, None
    board, member = text[:at + len(".bettercanvas")], text[at + len(".bettercanvas/"):]
    try:
        return board, check_member(member)
    except ValueError:
        return path, None


def split_member_path(path):
    """``("Trip.bettercanvas", "assets/x.rmdoc")`` for a notebook stored in a
    board and opened in a tab, else ``(path, None)``."""
    text = str(path)
    lower = text.lower()
    at = lower.find(".bettercanvas/")
    if at < 0:
        return path, None
    board, member = text[:at + len(".bettercanvas")], text[at + len(".bettercanvas/"):]
    if not (member.startswith("assets/") and member.lower().endswith(".rmdoc")) or "/" in member[7:]:
        return path, None
    return board, member
