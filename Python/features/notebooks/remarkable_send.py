"""Desktop send coordination for a route qualified to publish a fresh tablet ID."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from commonUtils.runtime.operations import OperationCancelled, check_cancelled

from services.documents.local_transfer import read_local_transfer_file

from .notebook import TABLET_MAX_ARCHIVE
from .remarkable_store import ROOT, UNFILED, TabletSnapshot
from .remarkable_transfer import PreparedUpload, prepare_upload


@dataclass(frozen=True)
class SendDestination:
    folders: tuple[tuple[str, str], ...]

    @classmethod
    def from_snapshot(cls, snapshot, directory):
        if directory not in snapshot.children:
            return None
        ancestry = snapshot.ancestry(directory)
        if UNFILED in ancestry or any(not _unique_visible(snapshot, key) for key in ancestry if key != ROOT):
            return None
        return cls(tuple((key, snapshot.entries[key].title) for key in ancestry))

    @property
    def identity(self):
        return self.folders[-1][0]

    @property
    def label(self):
        return ' / '.join(title for _, title in self.folders)


@dataclass(frozen=True)
class SendTarget:
    identity: str
    destination: SendDestination
    title: str


def _unique_visible(snapshot, identity):
    record = snapshot.inventory.get(identity)
    return (record is not None and record.visible and record.occurrences == 1 and not record.read_issues
            and not snapshot.entries[identity].issue)


def verified_target(snapshot, target, *, directory):
    entry = snapshot.entries.get(target.identity)
    return (entry is not None and entry.directory == directory and not entry.issue
            and entry.title == target.title and entry.parent == target.destination.identity
            and _unique_visible(snapshot, target.identity)
            and SendDestination.from_snapshot(snapshot, entry.parent) == target.destination)


class SendRejected(Exception):
    """The route guarantees that this submission made no write and cannot commit later."""


class QualifiedSendRoute(Protocol):
    """A route bound to one qualified tablet and a supported folder-targeting import.

    Publish is create-only, keyed by the fresh tablet UUID in target. It must
    atomically guard destination ancestry, identity and title conflicts, and
    preserve the confirmed title and existing items when keep_both is set. The
    route must leave all existing IDs intact, including the source archive's ID.
    """

    def publish(self, target: SendTarget, candidate: PreparedUpload, *,
                keep_both: bool, report, cancelled) -> None: ...

    def confirm_absent(self, target: SendTarget, *, cancelled) -> bool:
        """Return true only if the submission is settled and can never appear later."""
        ...


@dataclass(frozen=True)
class SendResult:
    message: str
    snapshot: TabletSnapshot | None = None
    pending: bool = False


def prepare_file(path: Path, *, cancelled):
    check_cancelled(cancelled)
    if path.suffix.lower() != '.rmdoc' or not path.is_file():
        raise ValueError('Choose one local .rmdoc file.')
    data = read_local_transfer_file(path.resolve(strict=True), limit=TABLET_MAX_ARCHIVE, cancelled=cancelled)
    return prepare_upload(data, cancelled=cancelled)


def reconcile_send(route, target, read_snapshot, *, report, cancelled, failure=''):
    report(0, 0, 'Checking the tablet for the sent notebook…')
    try:
        check_cancelled(cancelled)
        snapshot = read_snapshot(cancelled)
        entry = snapshot.entries.get(target.identity)
        record = snapshot.inventory.get(target.identity)
        if verified_target(snapshot, target, directory=False):
            return SendResult(f'Sent “{target.title}” to {target.destination.label}.', snapshot)
        if entry is None and record is None and route.confirm_absent(target, cancelled=cancelled):
            return SendResult('No notebook was published. You can send again.')
        if entry is not None or record is not None:
            failure = 'The tablet identity did not match the intended notebook and folder.'
    except Exception as error:
        failure = str(error) if not isinstance(error, OperationCancelled) else 'The check was cancelled.'
    status = 'Send status is uncertain. Check Send Status before sending again.'
    return SendResult(f'{status} {failure}'.strip(), pending=True)


def send_notebook(route, target, candidate, read_snapshot, *, keep_both, report, cancelled):
    if cancelled():
        return SendResult('Cancelled before sending.')
    report(0, 0, 'Sending notebook to the tablet…')
    failure = ''
    try:
        route.publish(target, candidate, keep_both=keep_both, report=report, cancelled=cancelled)
    except SendRejected as error:
        return SendResult(f'Send stopped. {error}')
    except Exception as error:
        # A broken connection or cancellation after submission does not
        # establish whether publication happened. Read back the same UUID.
        failure = str(error)
    return reconcile_send(route, target, read_snapshot, report=report, cancelled=cancelled, failure=failure)
