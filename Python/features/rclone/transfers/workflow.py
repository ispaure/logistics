"""Desktop transfer presentation over the retained rclone service."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from features.rclone.remote import executable
from features.rclone.composition.desktop_service import service
from .desktop_planning import DesktopTransferRequest
from .service import TransferContext
from .transfer_options import TransferOptions


def reviewed_sync(source, destination, *, operation, config_path, crypt_item=None, before_start=lambda: None, **kwargs):
    return sync_transfer(source, destination, operation=operation, config_path=config_path,
                         crypt_item=crypt_item, before_start=before_start, review=True, **kwargs)


def sync_transfer(source, destination, *, operation, config_path, crypt_item=None, before_start=lambda: None,
                  review=False, **kwargs):
    binary = kwargs.pop('executable_path', None) or executable.ensure_rclone()
    if binary is None:
        return False
    from .push_policy import load_excludes
    options = TransferOptions(track_renames=kwargs.pop('track_renames', False),
        bw_limit=kwargs.pop('bw_limit', None), copy_links=kwargs.pop('copy_links', True),
        excludes=load_excludes() if operation == 'Push' else ())
    cancelled = kwargs.pop('cancelled', lambda: False)
    transfer = DesktopTransferRequest(source=str(source), destination=str(destination), operation=operation,
        config=Path(config_path), binary=Path(binary), options=options, crypt_item=crypt_item,
        before_start=before_start, launch=kwargs)
    if not review:
        return service.transfers.run(transfer, TransferContext(cancelled=cancelled))
    prepared = service.transfers.review(transfer)
    try:
        from .desktop.review import confirm_review
        if not confirm_review(prepared):
            return False
        # Incomplete approval stops the comparison without creating an expected
        # snapshot. Only this explicit desktop choice bypasses full integrity I/O.
        return service.transfers.execute(prepared, TransferContext(cancelled=cancelled,
            skip_localcrypt_integrity=prepared.review.expected is None))
    finally:
        prepared.review.scan.stop()
