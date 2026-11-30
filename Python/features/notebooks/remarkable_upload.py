"""Create-only tablet folder plans and in-session reconciliation by native ID."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Protocol
import unicodedata
from uuid import uuid4

from commonUtils.runtime.operations import OperationCancelled, check_cancelled
from .remarkable_send import QualifiedSendRoute, SendDestination, SendRejected, SendTarget, verified_target
from .remarkable_store import TabletSnapshot
from .remarkable_upload_source import LocalItem, UploadSource


class ConflictChoice(Enum):
    MERGE = 'Merge folders'
    KEEP = 'Keep both'
    SKIP = 'Skip'


class QualifiedFolderRoute(QualifiedSendRoute, Protocol):
    """Bound to the same tablet across retries, independently qualified for batches.

    Both create operations must atomically guard the UUID, named ancestry and
    sibling title (NFKC + casefold), including writes by other clients. The
    route owns service-window admission for the entire batch. confirm_absent
    covers folder creation as well as notebook publication.
    """

    def create_folder(self, target: SendTarget, *, report, cancelled) -> None: ...
    def snapshot(self, *, cancelled) -> TabletSnapshot: ...


def _name_key(title):
    return unicodedata.normalize('NFKC', title).casefold()


def _numbered_title(title, siblings):
    number = 2
    while True:
        suffix = f' ({number})'
        candidate = title[:512 - len(suffix)] + suffix
        if _name_key(candidate) not in siblings:
            return candidate
        number += 1


@dataclass(frozen=True)
class UploadItem:
    source: LocalItem
    target: SendTarget | None
    action: str
    conflict: bool = False
    merge: bool = False


@dataclass(frozen=True)
class UploadPlan:
    source: UploadSource
    destination: SendDestination
    items: tuple[UploadItem, ...]


def plan_upload(source, snapshot, destination, choice):
    if SendDestination.from_snapshot(snapshot, destination.identity) != destination:
        raise ValueError('The tablet destination changed. Refresh the preview.')
    parents = {Path(): destination}
    occupied = {}
    used = set(snapshot.inventory) | {item.document_id for item in source.items}
    assigned = set()
    items = []
    for item in source.items:
        parent = parents.get(item.relative.parent)
        if item.issue or parent is None:
            items.append(UploadItem(item, None, item.issue or 'Skipped with parent folder'))
            continue
        if parent.identity not in occupied:
            names = {}
            for key in snapshot.children.get(parent.identity, ()):
                names.setdefault(_name_key(snapshot.entries[key].title), []).append(key)
            occupied[parent.identity] = names
        siblings = occupied[parent.identity]
        title = item.title
        matches = siblings.get(_name_key(title), ())
        merge = False
        if matches:
            if choice is ConflictChoice.MERGE and item.directory and len(matches) == 1:
                existing = SendDestination.from_snapshot(snapshot, matches[0])
                merge = existing is not None and matches[0] not in assigned
            if merge:
                identity = matches[0]
                title = snapshot.entries[identity].title
            elif choice is ConflictChoice.KEEP:
                title = _numbered_title(item.title, siblings)
            else:
                items.append(UploadItem(item, None, 'Skipped name conflict', conflict=True))
                continue
        if not merge:
            identity = str(uuid4())
            if identity in used:
                raise ValueError('Could not reserve a fresh tablet UUID. Preview the folder again.')
            used.add(identity)
            siblings[_name_key(title)] = [identity]
        target = SendTarget(identity, parent, title)
        assigned.add(identity)
        if item.directory:
            parents[item.relative] = SendDestination((*parent.folders, (identity, title)))
        action = 'Reuse existing folder' if merge else 'Create folder' if item.directory else 'Send notebook'
        items.append(UploadItem(item, target, action, conflict=bool(matches), merge=merge))
    return UploadPlan(source, destination, tuple(items))


@dataclass(frozen=True)
class UploadOutcome:
    message: str
    snapshot: TabletSnapshot | None = None


@dataclass
class UploadBatch:
    plan: UploadPlan
    verified: set[str] = field(default_factory=set, init=False)
    pending: UploadItem | None = field(default=None, init=False)
    details: dict[Path, str] = field(default_factory=dict, init=False)
    complete: bool = field(default=False, init=False)

    @property
    def included(self):
        return tuple(item for item in self.plan.items if item.target is not None)

    @property
    def unfinished(self):
        return not self.complete

    @property
    def verified_count(self):
        return sum(item.target.identity in self.verified and item.source.relative not in self.details
                   for item in self.included)

    def status(self, item):
        if item.target is None:
            return item.action
        if self.pending is item:
            return self.details.get(item.source.relative, 'Publication interrupted') + ' · awaiting verification'
        if item.source.relative in self.details:
            return self.details[item.source.relative]
        if item.target.identity in self.verified:
            return 'Verified existing folder' if item.merge else 'Verified new copy'
        return 'Unfinished'

    def _verify(self, snapshot, item):
        if not verified_target(snapshot, item.target, directory=item.source.directory):
            raise ValueError('Tablet UUID, type, title or folder ancestry differs from the confirmed plan.')
        if item.merge:
            siblings = snapshot.children[item.target.destination.identity]
            if any(key != item.target.identity and _name_key(snapshot.entries[key].title) == _name_key(item.target.title)
                   for key in siblings):
                raise ValueError('The existing folder name became ambiguous after the preview.')
        self.verified.add(item.target.identity)
        self.details.pop(item.source.relative, None)

    def _submit(self, route, snapshot, item, folders, *, report, cancelled):
        target = item.target
        if SendDestination.from_snapshot(snapshot, target.destination.identity) != target.destination:
            raise ValueError('The target folder changed.')
        if (target.identity in snapshot.inventory or
                any(_name_key(snapshot.entries[key].title) == _name_key(target.title)
                    for key in snapshot.children[target.destination.identity])):
            raise SendRejected('A tablet item appeared after the preview.')
        candidate = self.plan.source.prepare(item.source, folders, cancelled=cancelled)
        check_cancelled(cancelled)
        self.pending = item
        try:
            if item.source.directory:
                route.create_folder(target, report=report, cancelled=cancelled)
            else:
                route.publish(target, candidate, keep_both=False, report=report, cancelled=cancelled)
        except SendRejected:
            self.pending = None  # The route guarantees this call can never commit.
            raise
        except Exception as error:
            return str(error) or 'Submission interrupted.'
        return ''

    def run(self, route: QualifiedFolderRoute, *, report, cancelled):
        entries = self.included
        total = len(entries)
        folders = {item.relative: item.identity for item in self.plan.source.items if item.directory}
        snapshot = None
        current = None
        interruption = ''

        def progress(message):
            report(len(self.verified), total, f'{len(self.verified)} of {total} verified · {message}')

        try:
            check_cancelled(cancelled)
            snapshot = route.snapshot(cancelled=cancelled)
            if SendDestination.from_snapshot(snapshot, self.plan.destination.identity) != self.plan.destination:
                raise ValueError('The confirmed tablet destination changed.')
            if self.pending is not None:
                current = self.pending
                target = current.target
                if target.identity in snapshot.inventory or target.identity in snapshot.entries:
                    self._verify(snapshot, current)
                elif not route.confirm_absent(target, cancelled=cancelled):
                    raise ValueError('The previous submission is still unsettled.')
                self.pending = None
                self.details.pop(current.source.relative, None)
            # A previously verified ID that moved or vanished must never be recreated.
            for item in entries:
                check_cancelled(cancelled)
                if item.target.identity in self.verified:
                    current = item
                    self._verify(snapshot, item)
            for current in entries:
                check_cancelled(cancelled)
                target = current.target
                if target.identity in self.verified:
                    continue
                path = current.source.relative.as_posix()
                progress(path)
                if current.merge:
                    self._verify(snapshot, current)
                    continue
                def per_item(_done, _total, message):
                    progress(f'{path} · {message}')

                failure = self._submit(route, snapshot, current, folders, report=per_item, cancelled=cancelled)
                check_cancelled(cancelled)
                snapshot = route.snapshot(cancelled=cancelled)
                self._verify(snapshot, current)
                self.pending = None
                if failure:
                    interruption = f'Publication verified after interruption. {failure}'
                    if len(self.verified) < total:
                        return UploadOutcome(interruption, snapshot)
            # Earlier siblings may have changed while later items were publishing.
            for current in entries:
                check_cancelled(cancelled)
                self._verify(snapshot, current)
            self.complete = True
            progress('Finished')
            return UploadOutcome(interruption or 'Upload complete.', snapshot)
        except OperationCancelled:
            message = 'Upload cancelled.'
        except Exception as error:
            message = str(error)
            if current is not None:
                self.details[current.source.relative] = message
        if self.pending is not None:
            message += ' Retry to check the original UUID before sending more.'
        return UploadOutcome(message, snapshot)
