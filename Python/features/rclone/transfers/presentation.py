"""Bounded display models; transfer authorization stays in ReviewSession."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath
from time import monotonic

from services.operation_status import OperationStatus

PAGE_SIZE = 30
KINDS = ('all', 'add', 'replace', 'delete', 'cleanup')


def workspace_name(source, destination, operation):
    local = source if operation in ('Push', 'Upload') else destination
    parts = local.replace('\\', '/').rstrip('/').split('/')
    return parts[1] if parts and parts[0] in ('Local', 'LocalCrypt') and len(parts) > 1 else PurePosixPath(local).name or local


class ReviewProjection:
    def __init__(self, request):
        self.request = request
        self.snapshot = None
        self.kind, self.query, self.page = 'all', '', 0
        self._rows = ()
        self._key = None
        self._counted = None
        self._counts = {}

    def select(self, *, kind=None, query=None, step=0):
        if kind is not None or query is not None:
            self.kind = kind if kind in KINDS else 'all'
            self.query = (query or '')[:1000]
            self.page = 0
        else:
            self.page = max(0, self.page + step)

    def model(self, snapshot, *, state, can_confirm, can_early):
        self.snapshot = snapshot
        if self._counted is not snapshot:
            self._counts = snapshot.counts
            self._counted = snapshot
        filters = self.kind, self.query
        if self._key is None or snapshot is not self._key[0] or filters != self._key[1]:
            self._rows = snapshot.rows(self.kind, self.query)
            self._key = snapshot, filters
        self.page = min(self.page, max(0, (len(self._rows) - 1) // PAGE_SIZE))
        notices = dict(scanning='Comparing files… Nothing has changed yet.', ready='',
            checking='Checking that this review is still current…', stopping='Stopping comparison…',
            changed='Files changed. Review the updated results before confirming again.',
            failed='Comparison failed: ' + snapshot.error)
        request = self.request
        return dict(mode='review', operation=request.operation, source=request.source,
            destination=request.destination, workspace=workspace_name(request.source, request.destination, request.operation),
            counts=self._counts, rows=self._rows[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE],
            total=len(self._rows), page=self.page, page_size=PAGE_SIZE, filter=self.kind, query=self.query,
            complete=snapshot.complete, notice=notices.get(state, ''),
            can_confirm=bool(snapshot.complete and can_confirm), can_early=can_early)

    def clear(self):
        self.snapshot = self._key = self._counted = None
        self._counts = {}
        self._rows = ()
        self.query = ''


def removal_counts(values):
    counts = (f'{values[key]:,} {label}' for key, label in (
        ('file_delete_attempts', 'files'), ('folder_removal_attempts', 'folders'))
        if values.get(key) is not None)
    return ', '.join(counts) or 'Not reported'


def transfer_status(values):
    """Choose counts from the active phase only, for every transfer control."""
    activity = values.get('phase', '')
    if activity in ('Sync complete; verifying local copy', 'Verifying the local copy…'):
        return OperationStatus('verify', values.get('verified_bytes'), values.get('verification_total'))
    if activity in ('Inspecting local transfer storage', 'Discovering / checking files',
                    'Checking / finishing sync', 'Removing destination entries'):
        return OperationStatus('transfer' if activity == 'Removing destination entries' else 'scan')
    if activity == 'Transferring' or values.get('done') or values.get('total_files'):
        if values.get('total'):
            return OperationStatus('transfer', values.get('done'), values['total'])
        return OperationStatus('transfer', values.get('files'), values.get('total_files'))
    return OperationStatus('scan')


def transfer_percentage(status):
    percentage = status.percentage
    if percentage is not None and status.phase == 'transfer':
        # The copy can finish before the destination has been verified.
        return min(99, percentage)
    return percentage


def progress_model(state):
    if state.display_revoked:
        return dict(mode='progress', operation='Pull', source='—', destination='—', workspace='Transfer',
            phase='failed', busy=False, message='Connection locked or changed. Review again after unlocking.',
            status='', percentage=None, done=0, total=0, files=0, total_files=0, checks=0, listed=0,
            file_delete_attempts=None, folder_removal_attempts=None,
            active=0, active_files=(), attempt=0, max_attempts=0, retrying=False, elapsed=0)
    values = state.metrics
    activity = values.get('phase', '')
    removing = activity == 'Removing destination entries'
    result = state.result
    if state.busy:
        status = transfer_status(values)
        if state.cancel is not None and state.cancel.is_set():
            status = OperationStatus('stopping')
    else:
        status = OperationStatus(result if result in ('complete', 'failed', 'cancelled', 'conflict') else 'idle')
    phase = status.phase
    elapsed = max(0, int((state.finished_at or monotonic()) - state.started_at)) if state.started_at else 0
    source, destination = state.endpoints or ('—', '—')
    operation = state.operation.capitalize() if state.operation in ('push', 'pull', 'upload') else 'Download'
    percentage = transfer_percentage(status)
    verified_bytes = values.get('verified_bytes')
    verification_total = values.get('verification_total')
    transfer_label = 'Copying files…'
    if removing:
        transfer_label = 'Removing destination entries…'
    elif activity in ('Discovering / checking files', 'Checking / finishing sync'):
        transfer_label = 'Finding and comparing more files…'
    return dict(mode='progress', operation=operation, source=source, destination=destination,
        workspace=workspace_name(source, destination, operation), phase=phase, busy=state.busy,
        message=state.message, status={'stopping': 'Stopping transfer…',
            'scan': ('Checking local files before syncing…' if values.get('phase') == 'Inspecting local transfer storage'
                     else 'Finding and comparing more files…' if values.get('done') else
                     'Finding and comparing files…' if values.get('phase') else 'Preparing transfer…'),
            'verify': values.get('verification_status', 'Verifying the destination…')}.get(phase, transfer_label),
        percentage=percentage, done=values.get('done', 0), total=values.get('total', 0),
        verified_bytes=verified_bytes if phase == 'verify' else None,
        verification_total=verification_total if phase == 'verify' else None,
        bytes_per_second=values.get('bytes_per_second') if phase == 'transfer' else None,
        files=values.get('files', 0), total_files=values.get('total_files', 0),
        file_delete_attempts=values.get('file_delete_attempts'),
        folder_removal_attempts=values.get('folder_removal_attempts'),
        checks=values.get('checks', 0), listed=values.get('listed', 0), active=values.get('active', 0),
        active_files=tuple(dict(row) for row in values.get('active_files', ())) if phase == 'transfer' else (),
        attempt=values.get('attempt', 0), max_attempts=values.get('max_attempts', 0),
        retrying=values.get('retrying', False), elapsed=elapsed)
