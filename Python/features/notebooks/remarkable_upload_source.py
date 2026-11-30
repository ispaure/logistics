"""Bounded read-only scan of a local tree for a tablet folder upload."""

from contextlib import ExitStack
from dataclasses import dataclass
import os
from pathlib import Path
import stat

from commonUtils.filesystem.local_access import check_local_path
from commonUtils.filesystem.native_paths import native_path
from commonUtils.runtime.operations import OperationCancelled, check_cancelled

from services.documents.local_transfer import is_filesystem_link, pin_local_directory, read_local_transfer_file

from .notebook import TABLET_MAX_ARCHIVE
from .remarkable_transfer import prepare_upload

MAX_ENTRIES = 1024
MAX_DEPTH = 64
MAX_SOURCE_BYTES = 256 * 1024 * 1024


@dataclass(frozen=True)
class LocalItem:
    relative: Path
    title: str
    directory: bool
    identity: tuple[int, int]
    digest: str = ''
    document_id: str = ''
    size: int = 0
    issue: str = ''


def _candidate(path, parent_fd, identity, size, cancelled):
    data = read_local_transfer_file(path, parent_fd=parent_fd, identity=identity, size=size,
                                    limit=TABLET_MAX_ARCHIVE, cancelled=cancelled)
    return prepare_upload(data, cancelled=cancelled)


@dataclass(frozen=True)
class UploadSource:
    parent: Path
    items: tuple[LocalItem, ...]

    def prepare(self, item, folders, *, cancelled):
        """Check the source folder chain and prepare the original notebook when present."""
        directory = item.relative if item.directory else item.relative.parent
        with ExitStack() as stack:
            fd = None
            for relative in (*reversed(directory.parents), directory):
                if relative.parts:
                    check_cancelled(cancelled)
                    path = self.parent / relative
                    fd = stack.enter_context(pin_local_directory(path, identity=folders[relative], parent_fd=fd))
            if item.directory:
                return None
            path = self.parent / item.relative
            candidate = _candidate(path, fd, item.identity, item.size, cancelled)
        if candidate.receipt.source_sha256 != item.digest:
            raise ValueError('The local notebook changed since the preview.')
        return candidate


def scan_upload(folder, *, report, cancelled):
    selected = native_path(folder)
    if not selected.name:
        raise ValueError('Choose a named local folder.')
    check_local_path(selected, recursive=True)
    path = selected.parent.resolve(strict=True) / selected.name
    root = path.lstat()
    if not stat.S_ISDIR(root.st_mode) or is_filesystem_link(root):
        raise ValueError('Choose a local folder without following a link.')
    items = []
    counted = 1
    source_bytes = 0

    def visit(relative, info, parent_fd):
        nonlocal counted, source_bytes
        check_cancelled(cancelled)
        local = path.parent / relative
        identity = info.st_dev, info.st_ino
        directory = stat.S_ISDIR(info.st_mode) and not is_filesystem_link(info)
        if len(relative.parts) > MAX_DEPTH:
            raise ValueError(f'An upload can include up to {MAX_DEPTH} path components per entry.')
        report(0, 0, f'Checking {relative.as_posix()}…')
        if directory:
            items.append(LocalItem(relative, relative.name, True, identity))
            with pin_local_directory(local, identity=identity, parent_fd=parent_fd) as fd:
                names = []
                with os.scandir(local if fd is None else fd) as children:
                    for child in children:
                        check_cancelled(cancelled)
                        counted += 1
                        if counted > MAX_ENTRIES:
                            raise ValueError(f'An upload can include up to {MAX_ENTRIES} local entries.')
                        names.append(child.name)
                for name in sorted(names, key=lambda value: (value.casefold(), value)):
                    child = os.stat(local / name if fd is None else name, dir_fd=fd, follow_symlinks=False)
                    visit(relative / name, child, fd)
            return
        if is_filesystem_link(info) or not stat.S_ISREG(info.st_mode):
            issue = 'Skipped link or special file'
        elif relative.suffix.lower() != '.rmdoc':
            issue = 'Unsupported file'
        elif info.st_size > TABLET_MAX_ARCHIVE:
            issue = 'Invalid notebook · archive exceeds the single-notebook size limit'
        else:
            source_bytes += info.st_size
            if source_bytes > MAX_SOURCE_BYTES:
                raise ValueError(f'Select up to {MAX_SOURCE_BYTES // (1024 * 1024)} MiB of notebook archives per upload.')
            try:
                candidate = _candidate(local, parent_fd, identity, info.st_size, cancelled)
            except OperationCancelled:
                raise
            except Exception as error:
                issue = f'Invalid or unreadable notebook · {error}'
            else:
                receipt = candidate.receipt
                items.append(LocalItem(relative, candidate.title, False, identity, receipt.source_sha256,
                                       receipt.document_id, info.st_size))
                return
        items.append(LocalItem(relative, relative.name, False, identity, issue=issue))

    visit(Path(path.name), root, None)
    return UploadSource(path.parent, tuple(items))
