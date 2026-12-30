"""Native transfer transport and progress worker; the coordinator owns preflight."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from features.rclone.transfers.playback import transfer_listing
from contextlib import nullcontext
from threading import Event, Thread
from uuid import uuid4
from features.rclone.remote.mobile.bridge_protocol import mirror_progress, validate_result
from features.rclone.transfers.transfer_options import TransferOptions, DEFAULT_EXCLUDES


def sync_copy(
    job, client, *, check, local_path, push, cancelled, progress, options=None, download=None, upload=None
):
    check(client, job, cancelled)
    run = uuid4().hex
    done = Event()

    def monitor():
        while not done.wait(0.2):
            if cancelled():
                try:
                    client.cancel()
                except (OSError, ValueError):
                    pass
                return
            try:
                state = mirror_progress(client, run)
                progress(
                    phase=state["phase"] or "Discovering / checking files",
                    files=state.get("files", 0),
                    done=state["done"],
                    total=state["total"],
                    total_files=state.get("total_files", 0),
                    file_delete_attempts=state.get("file_delete_attempts"),
                    folder_removal_attempts=state.get("folder_removal_attempts"),
                    checks=state.get("checks", 0),
                    listed=state.get("listed", 0),
                    active=state.get("active", 0),
                    active_files=state.get("active_files", []),
                    attempt=state.get("attempt", 0),
                    max_attempts=state.get("max_attempts", 0),
                    retrying=state.get("retrying", False),
                )
            except (OSError, ValueError, TypeError, KeyError):
                pass

    watcher = Thread(target=monitor, daemon=True)
    watcher.start()
    try:
        progress(phase="Discovering / checking files", files=0, done=0, total=0)
        check(client, job, cancelled)
        receipts = nullcontext({})
        listing = transfer_listing(progress)
        if (listing is not None and not push and not job['crypt'] and not (download or {}).get('destination_remote')
                and getattr(client, 'supports_download_streams', False)):
            from .playback import native_receipts
            receipts = native_receipts(listing, local_path().resolve(), client, job, staged=bool(download))
        action = 'upload_item' if upload is not None else 'mirror_sync'
        with receipts as output:
            result = client.request(
                action,
                decrypted=not job["crypt"],
                remote=job["remote"],
                path=job["prefix"],
                identity=job["identity"],
                local_path=str(local_path().resolve()),
                run=run,
                push=push,
                **(download or {}),
                **(upload or {}),
                **output,
                **(options or TransferOptions(excludes=DEFAULT_EXCLUDES)).bridge_arguments(
                    push=push
                ),
            )
        result = validate_result(action, result)
    finally:
        done.set()
        watcher.join()

    try:
        state = mirror_progress(client, run)
    except (OSError, ValueError):
        # Progress is advisory. The sync result and destination checks establish success.
        state = {}
    progress(
        phase="Upload complete" if upload is not None else "Sync complete; verifying local copy",
        files=result,
        total_files=state.get("total_files", 0),
        file_delete_attempts=state.get("file_delete_attempts"),
        folder_removal_attempts=state.get("folder_removal_attempts"),
        checks=state.get("checks", 0),
        listed=state.get("listed", 0),
        done=state.get("done", 0),
        total=state.get("total", 0),
    )
    return result
