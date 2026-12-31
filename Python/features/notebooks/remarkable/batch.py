"""One create-only SSH publication for a checked selection of notebooks."""

from dataclasses import dataclass, replace
from hashlib import sha256
from io import BytesIO
import tarfile
from uuid import uuid4
from zipfile import ZipFile

from commonUtils.runtime.operations import OperationCancelled, check_cancelled
from commonUtils.runtime.resources.provider import capabilities
from commonUtils.runtime.streams import iter_chunks
from services.documents.storage import FileItem, document_display_name, document_operation, document_remote
from ..documents.notebook import TABLET_MAX_ARCHIVE as ARCHIVE_LIMIT
from .archive import UUID
from .send import SendDestination, SendTarget, verified_target
from .transfer import UploadReceipt, prepare_upload

STREAM_LIMIT = 320 * 1024 * 1024
MAX_ITEMS = 1024
ONLY_NOTEBOOKS = 'reMarkable accepts only .rmdoc notebooks. Select one or more .rmdoc files without folders or other file types.'


@dataclass(frozen=True)
class Notebook:
    item: FileItem
    selected: dict
    receipt: UploadReceipt
    target: SendTarget

    @property
    def filename(self):
        return document_display_name(self.item.provider, self.item.path)


@dataclass(frozen=True)
class Conflict:
    identity: str
    title: str
    message: str


@dataclass(frozen=True)
class Selection:
    books: tuple[Notebook, ...]
    moving: bool
    existing: frozenset[tuple[str, str]]
    conflicts: tuple[Conflict, ...]
    skipped: int = 0

    def excluding(self, skipped):
        books = tuple(book for book in self.books if book.target.identity not in skipped)
        return replace(self, books=books, conflicts=(), skipped=len(self.books) - len(books))

    @property
    def targets(self):
        return tuple(book.target for book in self.books)

    @property
    def prompt(self):
        count = len(self.books)
        target = self.books[0].target
        what = f'“{target.title}”' if count == 1 else f'{count} notebooks'
        verb = 'Move' if self.moving else 'Copy'
        lines = [f'{verb} {what} to {target.destination.label}?']
        if self.skipped:
            lines.append(f'Skipped {self.skipped}. Skipped files will stay where they are.')
        if any(book.item.provider.private for book in self.books):
            lines.append('Encrypted notebooks will be readable on the tablet.')
        if self.moving:
            lines.append('Logistics will remove the originals only after verifying all tablet copies.')
        lines.append('Save and close open notebooks on the tablet. Its interface will restart once for this transfer.')
        return '\n\n'.join(lines)


@dataclass(frozen=True)
class Outcome:
    message: str
    snapshot: object = None
    pending: bool = False
    removed: tuple = ()


def validate_selection(items, moving):
    if not items or any(not item.path.lower().endswith('.rmdoc') for item in items):
        raise ValueError(ONLY_NOTEBOOKS)
    if len(items) > MAX_ITEMS:
        raise ValueError(f'Choose up to {MAX_ITEMS} notebooks per transfer.')
    for item in items:
        provider = item.provider
        if provider is None or document_remote(provider):
            raise ValueError('Download the notebooks to a local folder first.')
        if moving and (not capabilities(provider).delete or getattr(provider, 'read_only', False)):
            raise ValueError('This location is read-only. Use Copy instead.')


def existing_matches(snapshot, targets):
    folder = targets[0].destination.identity
    titles = {target.title.casefold() for target in targets}
    return frozenset((entry.title.casefold(), entry.id) for key in snapshot.children[folder]
                     if (entry := snapshot.entries[key]).title.casefold() in titles)


def name_conflicts(snapshot, books, existing):
    """Ask about each source separately, including titles shared only within this selection."""
    matches = {}
    for name, key in sorted(existing):
        matches.setdefault(name, []).append(snapshot.entries[key])
    first = {}
    for index, book in enumerate(books, 1):
        target = book.target
        name = target.title.casefold()
        previous = first.setdefault(name, book)
        if name in matches:
            entry = matches[name][0]
            kind = 'folder' if entry.directory else 'notebook'
            reason = f'{target.destination.label} already contains a {kind} named “{entry.title}”.'
            if len(matches[name]) > 1:
                reason = f'{target.destination.label} already contains {len(matches[name])} items with this name.'
        elif previous is not book:
            reason = f'“{previous.filename}” in this selection has the same title in {target.destination.label}.'
        else:
            continue
        message = (f'“{book.filename}” has the notebook title “{target.title}”.\n\n{reason}\n\n'
                   'Keep both adds a separate notebook with the same title. Skip leaves this file where it is.')
        yield Conflict(target.identity, f'Name conflict · File {index} of {len(books)}', message)


def prepare_selection(items, moving, snapshot, destination, cancelled, report):
    """Keep only the review and digests. Large selections stay bounded to one archive at a time."""
    validate_selection(items, moving)
    books = []
    for i, item in enumerate(items, 1):
        check_cancelled(cancelled)
        report(f'Checking notebook {i} of {len(items)}…')
        selected, data = read_item(item, cancelled)
        candidate = prepare_upload(data, cancelled=cancelled)
        target = SendTarget(str(uuid4()), destination, candidate.title)
        books.append(Notebook(item, selected, candidate.receipt, target))
        del candidate, data
    existing = existing_matches(snapshot, tuple(book.target for book in books))
    return Selection(tuple(books), moving, existing, tuple(name_conflicts(snapshot, books, existing)))


def reconcile(route, targets, *, failure=''):
    """Never retry an uncertain mutation or delete sources on a later status check."""
    try:
        state = route.status(targets[0].identity)
        if state == 'uncertain':
            return Outcome('Tablet service recovery is unconfirmed. Check the tablet interface and copies '
                           'before retrying. Originals were kept.', pending=True)
        if state != 'busy':
            snapshot = route.snapshot()
            if state == 'present' and all(verified_target(snapshot, t, directory=False) for t in targets):
                return Outcome(f'Found {len(targets)} in {targets[0].destination.label}. Originals were kept.', snapshot)
            if state == 'absent' and all(t.identity not in snapshot.inventory for t in targets):
                return Outcome('Send stopped. ' + failure if failure else 'No notebook was published. You can send again.')
    except (OSError, ValueError, OperationCancelled, tarfile.TarError) as error:
        failure = str(error)
    return Outcome(('Transfer unconfirmed. Use Check Send Status in Server → reMarkable. ' + failure).strip(),
                   pending=True)


def check_targets(snapshot, selection):
    targets = selection.targets
    destination = targets[0].destination
    if (SendDestination.from_snapshot(snapshot, destination.identity) != destination
            or any(t.identity in snapshot.inventory for t in targets)
            or existing_matches(snapshot, targets) - selection.existing):
        raise ValueError('The tablet folder or its contents changed. Review the selection again.')


def transfer(route, selection, cancelled, report, delete):
    """Stream each file privately, then publish once and verify all before any removal."""
    targets = selection.targets
    count = len(targets)
    batch = targets[0].identity
    folder = targets[0].destination
    receipts = []
    started = False
    try:
        check_cancelled(cancelled)
        check_targets(route.snapshot(), selection)
        for i, book in enumerate(selection.books, 1):
            check_cancelled(cancelled)
            report(f'Transferring notebook {i} of {count}…')
            item = book.item
            _, data = read_item(FileItem(item.provider, item.path, book.selected['revision']), cancelled)
            if sha256(data).hexdigest() != book.receipt.source_sha256:
                raise ValueError('The selected notebook changed. Select it again.')
            candidate = prepare_upload(data, cancelled=cancelled)
            if candidate.title != book.target.title or candidate.receipt.document_id != book.receipt.document_id:
                raise ValueError('The notebook changed after review. Select it again.')
            check_cancelled(cancelled)
            started = True
            route.stage(batch, book.target, candidate)
            # Portable PDF generation can vary. Verify exactly the bytes staged.
            receipts.append(candidate.receipt)
            del data, candidate
        check_targets(route.snapshot(), selection)
        check_cancelled(cancelled)
        report('Publishing notebooks and reopening the tablet interface…')
        route.publish(targets)
        snapshot = route.snapshot()
        if not all(verified_target(snapshot, t, directory=False) for t in targets):
            raise OSError('The tablet has not confirmed every notebook.')
    except (OSError, ValueError, OperationCancelled, tarfile.TarError) as error:
        if not started:
            return Outcome('Send stopped. ' + str(error))
        return reconcile(route, targets, failure=str(error))

    removed = []
    try:
        for i, book in enumerate(selection.books, 1):
            check_cancelled(cancelled)
            report(f'Verifying notebook {i} of {count}…')
            route.verify(book.target, receipts[i - 1], cancelled)
        snapshot = route.snapshot()
        if not all(verified_target(snapshot, t, directory=False) for t in targets):
            raise ValueError('The tablet folder changed during verification.')
        if selection.moving:
            for book in selection.books:
                check_cancelled(cancelled)
                with document_operation(book.item.provider, cancelled):
                    FileItem(book.item.provider, book.item.path, book.selected['revision']).validate()
            for book in selection.books:
                check_cancelled(cancelled)
                item = book.item
                delete(item.provider, item.path, cancelled=cancelled, expected={'': book.selected})
                removed.append(item)
    except (OSError, ValueError, OperationCancelled, tarfile.TarError) as error:
        note = f' Removed {len(removed)} of {count} originals.' if selection.moving else ''
        return Outcome(f'Check the {count} tablet copies before retrying.{note} {error}', snapshot, removed=tuple(removed))
    verb = 'Moved' if selection.moving else 'Copied'
    what = f'“{targets[0].title}”' if count == 1 else f'{count} notebooks'
    skipped = f' Skipped {selection.skipped}.' if selection.skipped else ''
    return Outcome(f'{verb} {what} to {folder.label}.{skipped}', snapshot, removed=tuple(removed))


def read_item(item, cancelled):
    """Read one provider file into memory, rejecting changes during the read."""
    from commonUtils.runtime.streams import read_up_to
    with document_operation(item.provider, cancelled):
        before = item.validate()
        if not document_display_name(item.provider, item.path).lower().endswith('.rmdoc'):
            raise ValueError('Only .rmdoc notebooks can be sent to the tablet.')
        with item.provider.open(item.path) as source:
            data = read_up_to(source, ARCHIVE_LIMIT + 1, cancelled=cancelled)
        after = item.validate()
        # Encrypted providers report stored (ciphertext) sizes; compare revisions.
        if before.get('revision') != after.get('revision'):
            raise ValueError('The notebook changed while it was being read. Try again.')
    if len(data) > ARCHIVE_LIMIT:
        raise ValueError('The notebook exceeds the 128 MiB send limit.')
    return before, data


def verify_members(stream, target, receipt, cancelled):
    """A listing alone does not prove that ink, resources or PDFs survived."""
    original = receipt.document_id
    expected = {target.identity + member.name[len(original):]: member for member in receipt.members
                if member.name.startswith((original + '.', original + '/'))
                and member.name != original + '.metadata'}

    with tarfile.open(fileobj=stream, mode='r|') as archive:
        for entry in archive:
            check_cancelled(cancelled)
            member = expected.pop(entry.name, None)
            if member is None:
                continue
            if not entry.isfile() or entry.size != member.size:
                raise ValueError('The tablet returned a changed notebook member.')
            digest = sha256()
            with archive.extractfile(entry) as content:
                for chunk in iter_chunks(content, cancelled=cancelled):
                    digest.update(chunk)
            if digest.hexdigest() != member.sha256:
                raise ValueError('The tablet returned a changed notebook member.')
    if expected:
        raise ValueError('The tablet copy is missing notebook members.')


def send_payload(candidate, target, output, *, now_ms=None, limit=STREAM_LIMIT):
    """Re-key a prepared RMDOC to the fresh target UUID as a bounded tar stream.

    Only the document's own members move; the source ID is never written. The
    metadata takes the confirmed title and folder, as the desktop route requires.
    """
    import json
    import time
    original = candidate.receipt.document_id
    if not UUID.fullmatch(target.identity) or target.identity == original:
        raise ValueError('Choose the notebook again; the send ID is invalid.')
    start = output.tell()
    with ZipFile(BytesIO(candidate.archive)) as archive, tarfile.TarFile(fileobj=output, mode='w', format=tarfile.USTAR_FORMAT) as tar:
        seen = False
        for info in archive.infolist():
            name = info.filename
            if info.is_dir():
                continue
            parts = name.split('/')
            if name.startswith('/') or '\\' in name or any(part in ('', '.', '..') for part in parts):
                raise ValueError('The notebook archive has unsafe member paths.')
            root = parts[0]
            if root != original and not root.startswith(original + '.'):
                continue  # Root .template files are tablet assets, not notebook members.
            if name == original + '.sendcomplete':
                raise ValueError('The notebook uses a reserved transfer name.')
            if info.file_size > limit:
                raise ValueError('The notebook exceeds the 128 MiB send limit.')
            data = archive.read(info)
            renamed = target.identity + name[len(original):]
            if name == original + '.metadata':
                metadata = json.loads(data)
                metadata.update(visibleName=target.title, parent=target.destination.identity,
                                lastModified=str(now_ms if now_ms is not None else int(time.time() * 1000)),
                                deleted=False, metadatamodified=True, modified=True, synced=False)
                data = json.dumps(metadata, ensure_ascii=False, indent=4).encode('utf-8')
                seen = True
            member = tarfile.TarInfo(renamed)
            member.size = len(data)
            member.mode = 0o644
            tar.addfile(member, BytesIO(data))
            if output.tell() - start > limit:
                raise ValueError('The notebook exceeds the 128 MiB send limit.')
        if not seen:
            raise ValueError('The notebook has no metadata record.')
        # Last member: the tablet refuses a stream that was cut before it.
        tar.addfile(tarfile.TarInfo(target.identity + '.sendcomplete'), BytesIO())
    size = output.tell() - start
    if size > limit:
        raise ValueError('The notebook exceeds the 128 MiB send limit.')
    return size
