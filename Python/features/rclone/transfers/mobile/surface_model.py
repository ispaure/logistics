"""Presentation fields shared by the transfer WebView and native controls."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.operation_status import OperationStatus


def surface_presentation(model):
    phase = model.get('phase', 'idle')
    busy = bool(model.get('busy'))
    failed_title = {
        'failed': 'Transfer stopped',
        'cancelled': 'Transfer cancelled',
        'conflict': 'Files changed during sync',
    }.get(phase, '')
    phase_title = {
        'idle': 'Transfers',
        'complete': 'Transfer complete',
    }.get(phase)
    if phase_title is None:
        phase_title = failed_title or {
            'Download': 'Downloading', 'Pull': 'Pulling', 'Push': 'Pushing',
        }.get(model.get('operation'), 'Transferring')

    complete_review = bool(model.get('complete'))
    approve = bool(model.get('can_confirm'))
    return {
        'phase_title': phase_title,
        'failed_title': failed_title,
        'approve': approve,
        'show_native_approve': complete_review or approve,
        'skip_review': bool(model.get('can_early')) and not complete_review,
        'show_stop': busy,
        'stop_enabled': busy and OperationStatus(phase).can_cancel,
        'show_native_continue': phase != 'idle',
    }
