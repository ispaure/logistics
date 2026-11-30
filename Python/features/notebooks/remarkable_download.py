"""Plan and resume read-only tablet downloads into an exclusive local hierarchy."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path
import unicodedata

from commonUtils.filesystem.local_access import check_local_path
from commonUtils.filesystem.native_paths import native_path
from commonUtils.runtime.operations import OperationCancelled, check_cancelled
from services.documents.local_transfer import directory_identity, pin_local_directory
from .remarkable_archive import safe_stem
from .remarkable_ssh import UUID, export_document, ssh_connection

MAX_ENTRIES = 1024
MAX_DEPTH = 64


@dataclass(frozen=True)
class DownloadEntry:
    identity: str
    title: str
    directory: bool
    relative: Path
    adjusted: bool
    conflict: bool


@dataclass(frozen=True)
class DownloadPlan:
    destination: Path
    destination_identity: tuple[int, int]
    entries: tuple[DownloadEntry, ...]


def _name_key(name):
    return unicodedata.normalize('NFKC', name).casefold().rstrip(' .')


def _allocate(name, occupied, extension):
    candidate = name + extension
    number = 1
    while _name_key(candidate) in occupied:
        number += 1
        candidate = f'{name} ({number}){extension}'
    occupied.add(_name_key(candidate))
    return candidate


def plan_download(snapshot, selection, destination):
    selected = set(selection)
    if not selected or len(selected) > MAX_ENTRIES or any(
            not UUID.fullmatch(key) or key not in snapshot.entries for key in selected):
        raise ValueError(f'Select up to {MAX_ENTRIES} tablet folders and notebooks.')
    roots = sorted(key for key in selected if selected.isdisjoint(snapshot.ancestry(key)[:-1]))
    destination = Path(destination).resolve(strict=True)
    check_local_path(destination)
    target = native_path(destination)
    identity = directory_identity(target.lstat())
    existing = {_name_key(child.name) for child in target.iterdir()}
    names = {}
    reserved = set()
    for key in roots:
        entry = snapshot.entries[key]
        extension = '' if entry.directory else '.rmdoc'
        names[key] = _allocate(safe_stem(entry.title, entry.directory), reserved, extension)

    # Reserve the other selected names before allocating any local-conflict copies.
    occupied = reserved | existing
    entries = []
    pending = []
    for key in roots:
        entry = snapshot.entries[key]
        name = names[key]
        conflict = _name_key(name) in existing
        if conflict:
            name = _allocate(safe_stem(entry.title, entry.directory), occupied, '' if entry.directory else '.rmdoc')
        pending.append((key, Path(name), conflict))
    pending.reverse()
    while pending:
        key, relative, conflict = pending.pop()
        if len(relative.parts) > MAX_DEPTH or len(entries) >= MAX_ENTRIES:
            raise ValueError(f'A download can include up to {MAX_ENTRIES} entries and {MAX_DEPTH} folder levels.')
        entry = snapshot.entries[key]
        original = entry.title + ('' if entry.directory else '.rmdoc')
        entries.append(DownloadEntry(key, entry.title, entry.directory, relative, relative.name != original, conflict))
        occupied = set()
        children = []
        for child in snapshot.children.get(key, ()):
            if len(entries) + len(pending) + len(children) >= MAX_ENTRIES:
                raise ValueError(f'A download can include up to {MAX_ENTRIES} folders and notebooks.')
            item = snapshot.entries[child]
            extension = '' if item.directory else '.rmdoc'
            name = _allocate(safe_stem(item.title, item.directory), occupied, extension)
            children.append((child, relative / name, conflict))
        pending.extend(reversed(children))
    return DownloadPlan(destination, identity, tuple(entries))


@dataclass
class DownloadBatch:
    plan: DownloadPlan
    skip_existing: bool = False
    completed: set[str] = field(default_factory=set, init=False)
    directories: dict[Path, tuple[int, int]] = field(default_factory=dict, init=False)

    @property
    def remaining(self):
        return tuple(entry for entry in self.plan.entries
                     if entry.identity not in self.completed and not self.skips(entry))

    def skips(self, entry):
        return self.skip_existing and entry.conflict

    @contextmanager
    def _parent(self, relative):
        root = native_path(self.plan.destination)
        parent = root / relative
        check_local_path(parent)
        with ExitStack() as stack:
            fd = None
            for path in (*reversed(parent.parents), parent):
                fd = stack.enter_context(pin_local_directory(path, parent_fd=fd))

            def validate():
                for path in reversed(root.parents):
                    directory_identity(path.lstat())
                if directory_identity(root.lstat()) != self.plan.destination_identity:
                    raise OSError('The selected download destination changed.')
                subpath = Path()
                for part in relative.parts:
                    subpath /= part
                    if directory_identity((root / subpath).lstat()) != self.directories.get(subpath):
                        raise OSError('A folder created for this download changed.')
                expected = self.directories[relative] if relative.parts else self.plan.destination_identity
                if fd is not None and directory_identity(os.fstat(fd)) != expected:
                    raise OSError('The download folder changed.')

            validate()
            yield parent, fd, validate

    def run(self, endpoint, snapshot, *, report, cancelled):
        host, port = endpoint
        remaining = self.remaining
        total = sum(not self.skips(entry) for entry in self.plan.entries)
        missing = 0
        connection = None
        try:
            with ExitStack() as session:
                for entry in remaining:
                    check_cancelled(cancelled)
                    current = snapshot.entries.get(entry.identity)
                    if current is None or current.directory != entry.directory:
                        missing += 1
                        continue
                    if entry.relative.parent.parts and entry.relative.parent not in self.directories:
                        missing += 1
                        continue
                    path = entry.relative.as_posix()
                    prefix = f'{len(self.completed)} of {total} entries complete · {path}'
                    report(len(self.completed), total, prefix)
                    if not entry.directory and connection is None and os.name == 'posix':
                        connection = session.enter_context(ssh_connection(host, cancelled, port=port))
                    with self._parent(entry.relative.parent) as (parent, fd, validate):
                        destination = parent / entry.relative.name
                        check_local_path(destination)
                        if entry.directory:
                            validate()
                            check_cancelled(cancelled)
                            if fd is None:
                                destination.mkdir()
                                info = destination.lstat()
                            else:
                                os.mkdir(entry.relative.name, dir_fd=fd)
                                info = os.stat(entry.relative.name, dir_fd=fd, follow_symlinks=False)
                            self.directories[entry.relative] = directory_identity(info)
                        else:
                            export_document(host, entry.identity, destination, port=port, connection=connection,
                                            directory_fd=fd, validate_parent=validate, cancelled=cancelled,
                                            report=lambda _bytes, _total, message:
                                            report(len(self.completed), total, f'{prefix} · {message}'))
                    self.completed.add(entry.identity)
                    report(len(self.completed), total, f'{len(self.completed)} of {total} entries complete')
        except OperationCancelled:
            return DownloadOutcome(cancelled=True)
        except Exception as error:
            if cancelled():
                return DownloadOutcome(cancelled=True)
            return DownloadOutcome(error=str(error))
        if missing:
            return DownloadOutcome(error=f'{missing} entries are unavailable in the connected tablet snapshot.')
        return DownloadOutcome()


@dataclass(frozen=True)
class DownloadOutcome:
    cancelled: bool = False
    error: str = ''
