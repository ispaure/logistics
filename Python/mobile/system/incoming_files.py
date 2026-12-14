"""Consume complete native handoffs into an ordinary, browsable Inbox.

The native receivers own temporary OS grants. Only atomically ready directories
reach this owner; publication is exclusive and retryable after interruption.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from hashlib import sha256
import json
from itertools import islice
import os
from pathlib import Path
import re
import shutil
import stat
import time

from commonUtils.persistence import atomic_write_json
from commonUtils.persistence.publication import rename_exclusive
from services.documents.collection_drive import _unlinked

MAX_FILE = 1024 * 1024 * 1024
MAX_FILES = 100

# ReceiveActivity and LogisticsIncomingFiles stage one file per delivery. A
# same-queue rename makes both the payload and its UTF-8 metadata visible.
_QUEUE_DIRECTORY = 'Incoming'
_DELIVERY_NAME = re.compile(r'[0-9a-fA-F-]{32,36}\.(partial|ready)')
_PAYLOAD_FILE = 'payload'
_METADATA_FILE = 'metadata.json'
_NAME_FIELD = 'name'
_FAILURE_MARKER = 'failed'

# Consumer-owned state. A receipt pins the chosen destination and the content
# identity before publication so a retry can retire an already-published file.
_CONSUMER_LOCK = '.consumer.lock'
_RECEIPT_FILE = 'receipt.json'
_RECEIPT_FIELDS = {_NAME_FIELD, 'sha256', 'size'}
_MAX_RECORD_BYTES = 4096


RECEIVED_FILES = 'Received Files'


def inbox_path(private_root):
    private_root = Path(private_root)
    from services.documents.phone_storage_paths import enabled, phone_path
    if enabled(private_root):
        path = phone_path(private_root)
        path.mkdir(parents=True, exist_ok=True)
        return path
    from services.documents.migrations.legacy_inbox import legacy_inbox_path
    return legacy_inbox_path(private_root)


def valid_name(name):
    if (not isinstance(name, str) or name in ('', '.', '..') or len(name.encode('utf-8')) > 240
            or any(c in name for c in '/\\\0') or any(ord(c) < 32 for c in name)):
        raise ValueError('Invalid incoming filename.')
    return name


def _read_json(path):
    path = _unlinked(path)
    if not path.is_file() or path.stat().st_size > _MAX_RECORD_BYTES:
        raise ValueError('Invalid incoming record.')
    return json.loads(path.read_text(encoding='utf-8'))


def _digest(path):
    path = _unlinked(path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE:
        raise ValueError('Invalid incoming file.')
    digest = sha256()
    size = 0
    with path.open('rb') as stream:
        while block := stream.read(1024 * 1024):
            size += len(block)
            if size > MAX_FILE:
                raise ValueError('Incoming file exceeds the size limit.')
            digest.update(block)
    after = path.stat()
    if (info.st_ino, info.st_size, info.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns) or size != info.st_size:
        raise ValueError('Incoming file changed while reading.')
    return digest.hexdigest(), size


def _publish(delivery, inbox, *, reserved=lambda name: False):
    record = _read_json(delivery / _METADATA_FILE)
    if not isinstance(record, dict) or set(record) != {_NAME_FIELD}:
        raise ValueError('Invalid incoming record.')
    name = valid_name(record[_NAME_FIELD])
    source = _unlinked(delivery / _PAYLOAD_FILE)
    digest, size = _digest(source)
    receipt_path = delivery / _RECEIPT_FILE
    if receipt_path.exists():
        receipt = _read_json(receipt_path)
        if (not isinstance(receipt, dict) or set(receipt) != _RECEIPT_FIELDS
                or receipt['sha256'] != digest or receipt['size'] != size):
            raise ValueError('Incoming file changed before publication.')
        name = valid_name(receipt[_NAME_FIELD])
    else:
        original = Path(name)
        for number in range(10000):
            suffix = original.suffix.encode('utf-8')[:80].decode('utf-8', 'ignore')
            counter = f' ({number})'
            budget = 240 - len((counter + suffix).encode('utf-8'))
            stem = original.stem.encode('utf-8')[:budget].decode('utf-8', 'ignore')
            name = original.name if number == 0 else stem + counter + suffix
            if reserved(name) and name.startswith(('.incoming-', '.storage-copy-')):
                name = 'Received ' + name
            if not reserved(name) and not (inbox / name).exists() and not (inbox / name).is_symlink():
                break
        else:
            raise FileExistsError('Too many incoming files with this name.')
        atomic_write_json(receipt_path, {_NAME_FIELD: name, 'sha256': digest, 'size': size}, durable_directory=True)
    if reserved(name):
        raise ValueError('The incoming filename is reserved.')
    destination = _unlinked(inbox / name)
    if destination.exists():
        if _digest(destination) != (digest, size):
            raise FileExistsError('Inbox destination changed; incoming file preserved.')
    else:
        # Stage on the destination volume; publish without overwriting, including
        # Android removable filesystems which do not support hard links.
        temporary = _unlinked(inbox / ('.incoming-' + delivery.name))
        temporary.unlink(missing_ok=True)
        try:
            with temporary.open('xb') as output, source.open('rb') as stream:
                shutil.copyfileobj(stream, output, 1024 * 1024)
                output.flush()
                os.fsync(output.fileno())
            if _digest(temporary) != (digest, size):
                raise OSError('Incoming copy verification failed.')
            try:
                rename_exclusive(temporary, destination)
            except OSError as error:
                import errno
                from commonUtils.runtime.platform import get_os, OS
                if get_os() is not OS.ANDROID or error.errno not in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):
                    raise
                from services.documents.collection_drive import MobileLocalFiles
                MobileLocalFiles(inbox).rename(temporary.name, destination.name)
        finally:
            temporary.unlink(missing_ok=True)
        descriptor = os.open(inbox, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    shutil.rmtree(delivery)


def consume(queue, inbox, *, failed_deliveries=None, reserved=lambda name: False):
    """Return saved/failed counts. Failed ready imports remain retryable."""
    import fcntl
    queue, inbox = _unlinked(queue), _unlinked(inbox)
    if not queue.exists():
        return 0, 0
    saved = failed = 0
    with _unlinked(queue / _CONSUMER_LOCK).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0, 0
        failure = _unlinked(queue / _FAILURE_MARKER)
        if failure.exists():
            failed += 1
            failure.unlink()
        admitted = 0
        for delivery in sorted(islice(queue.iterdir(), 1000)):
            match = _DELIVERY_NAME.fullmatch(delivery.name)
            if match is None:
                continue
            if match[1] == 'partial':
                try:
                    _unlinked(delivery)
                    if time.time() - delivery.stat().st_mtime > 24 * 60 * 60:
                        shutil.rmtree(delivery)
                except (OSError, ValueError):
                    failed += 1
                continue
            if failed_deliveries is not None and delivery.name in failed_deliveries:
                continue
            if admitted >= MAX_FILES:
                continue
            admitted += 1
            try:
                _unlinked(delivery)
                _publish(delivery, inbox, reserved=reserved)
                saved += 1
            except (OSError, ValueError, TypeError):
                failed += 1
                if failed_deliveries is not None:
                    failed_deliveries.add(delivery.name)
    return saved, failed


def native_queues(app):
    if type(app._impl).__module__.startswith('toga_android.'):
        return [Path(str(app._impl.native.getNoBackupFilesDir().getAbsolutePath())) / _QUEUE_DIRECTORY]
    if type(app._impl).__module__.startswith('toga_iOS.'):
        from rubicon.objc import ObjCClass
        receiver = ObjCClass('LogisticsIncomingFiles')
        paths = [Path(str(receiver.privateQueue()))]
        shared = receiver.sharedQueue()
        if shared is not None:
            paths.append(Path(str(shared)))
        return paths
    return []


def start_receiving(app):
    if getattr(app, 'window_id', 'primary') != 'primary':
        return
    queues = native_queues(app)
    if not queues:
        return
    from threading import Event
    from commonUtils.persistence.publication import mutation_lock
    from commonUtils.runtime.operations import drain_worker

    cancelled = Event()
    failed_deliveries = {queue: set() for queue in queues}

    def live_host():
        return (not cancelled.is_set() and getattr(app, 'active_host', True)
                and not getattr(app, '_reset_scheduled', False)
                and not getattr(getattr(app, '_host_lifecycle', None), 'exited', False))

    def can_receive():
        return live_host() and not getattr(app, '_storage_changing', False)

    def receive_ready():
        from services.documents.phone_storage_paths import enabled, reserved_phone_name
        with mutation_lock:
            if not can_receive():
                return None, 0, 0
            # Once admitted, finish the batch under the lock so publication
            # and ready-record cleanup retain their existing journal semantics.
            inbox = inbox_path(app.private_root)
            saved = failed = 0
            for queue in queues:
                options = {'reserved': reserved_phone_name} if enabled(app.private_root) else {}
                good, bad = consume(queue, inbox, failed_deliveries=failed_deliveries[queue], **options)
                saved += good
                failed += bad
            return inbox, saved, failed

    async def receive():
        while live_host():
            worker = asyncio.create_task(asyncio.to_thread(receive_ready))
            try:
                inbox, saved, failed = await asyncio.shield(worker)
                if not live_host():
                    break
                if (saved or failed) and can_receive():
                    from services.documents.phone_storage_paths import enabled
                    from ..files.local_sources import device_files_label
                    location = device_files_label(app) if enabled(app.private_root) else RECEIVED_FILES
                    app.incoming_status = (f'{saved} file(s) saved to {location}.' if saved else '')
                    if failed:
                        app.incoming_status += ' Some incoming files could not be saved; reopen the app to retry.'
                    status = getattr(app, 'incoming_notice', None)
                    if status is not None:
                        status.text = app.incoming_status
                        status.style.display = 'pack'
                    provider = getattr(app, 'file_provider', None)
                    root = getattr(provider, 'root', None)
                    shown = Path(root) / getattr(app, 'file_path', '') if root is not None else None
                    if (saved and shown == inbox and getattr(app, 'body', None) is getattr(app, 'files_view', None)
                            and not getattr(app, 'cloud_busy', False)):
                        await app.browse_files()
            except asyncio.CancelledError:
                cancelled.set()
                await drain_worker(worker)
                raise
            except (OSError, ValueError):
                if can_receive():
                    app.incoming_status = 'Incoming files are waiting. Check available storage and reopen the app.'
            if live_host():
                await asyncio.sleep(2)
    app.incoming_task = app.loop.create_task(receive())
