"""In-memory playback receipts issued by a single transfer attempt."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import PurePosixPath
from threading import Condition
from uuid import uuid4

from commonUtils.filesystem.local_access import check_local_path
from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.resources.paths import resource_path
from commonUtils.runtime.resources.range_reader import RangeReader
from .download_recovery import _open_stage

BLOCK = 64 * 1024


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def fast_start(stream, prefix, size, offset=0):
    for _ in range(128):
        if offset + 16 > prefix:
            return False, offset
        stream.seek(offset)
        header = stream.read(16)
        length = int.from_bytes(header[:4], 'big')
        extended = length == 1
        if extended:
            length = int.from_bytes(header[8:16], 'big')
        if (len(header) != 16 or length < (16 if extended else 8) or offset + length > size
                or header[4:8] == b'mdat' or (offset == 0 and header[4:8] != b'ftyp')):
            return False, -1
        if offset + length > prefix:
            return False, offset
        if header[4:8] == b'moov':
            return True, offset
        offset += length
    return False, offset


def transfer_listing(progress):
    listing = getattr(progress, 'transfer_files', None)
    return listing if isinstance(listing, TransferFiles) else None


class TransferFiles:
    """Own member identities, publication and the entire searchable result list."""

    def __init__(self, authorize):
        self.authorize = authorize
        self.changed = Condition()
        self.files = {}
        self.by_id = {}
        self.stopped = False
        self.query = ''
        self.page = 0

    def member(self, name, size, authority):
        name = resource_path(name)
        with self.changed:
            if self.stopped:
                raise ValueError('The transfer attempt has ended.')
            member = TransferFile(self, name, size, authority)
            previous = self.files.get(name)
            if previous:
                self.by_id.pop(previous.token, None)
            self.files[name] = self.by_id[member.token] = member
            self.changed.notify_all()
            return member

    def discard(self, member):
        with self.changed:
            if self.files.get(member.name) is member:
                del self.files[member.name]
                self.by_id.pop(member.token, None)
            self.changed.notify_all()

    def relocate(self, stage, target):
        # The caller owns the same lock across the actual file/folder rename.
        with self.changed:
            for member in tuple(self.files.values()):
                if not member.finished or member.published:
                    continue
                try:
                    path = target / member.local.relative_to(stage)
                    info = path.lstat()
                    if _stamp(info)[:4] == member.snapshot[:4]:
                        member.ready(path, info, published=True)
                        continue
                except (OSError, ValueError):
                    pass
                self.discard(member)

    def revoke(self):
        with self.changed:
            self.stop()
            self.files.clear()
            self.by_id.clear()
            self.query = ''

    def stop(self):
        with self.changed:
            self.stopped = True
            for member in self.files.values():
                member.fetch = None
            self.changed.notify_all()

    def model(self):
        with self.changed:
            self.authorize()
            active = {}
            finished = []
            for member in self.files.values():
                if member.locked():
                    continue
                if self.stopped and not member.published:
                    continue
                key = member.token if member.playable else ''
                if member.finished:
                    if self.query.casefold() in member.name.casefold():
                        finished.append((member.name, key))
                elif key:
                    active[member.name] = key
            from .presentation import PAGE_SIZE
            self.page = min(max(self.page, 0), max(0, (len(finished) - 1) // PAGE_SIZE))
            start = self.page * PAGE_SIZE
            return dict(playing_files=active, finished_files=finished[start:start + PAGE_SIZE],
                        finished_count=len(finished), finished_page=self.page, finished_query=self.query)

    def select(self, token):
        with self.changed:
            member = self.by_id.get(token)
            if member is None or not member.playable:
                raise ValueError('Select the video again in transfer details.')
            member.check()
            return member


class TransferFile:
    remote_storage = private = read_only = True

    def __init__(self, owner, name, size, authority):
        self.owner, self.name, self.size = owner, name, size
        self.token = self.storage_namespace = uuid4().hex
        self.authority = authority
        from services.access_policy import session_only
        self.session_only = session_only(authority)
        self.privacy_gate = getattr(authority, 'privacy_gate', None)
        self.destination_gate = self.destination_grant = None
        capture = getattr(authority, 'capture_access', None)
        self.source_grant = capture(name) if capture else None
        self.document_protection = getattr(authority, 'document_protection', None)
        self.local = self.inode = self.snapshot = self.fetch = None
        self.hashes = []
        self.decode = None
        self.cipher_header = None
        self.block_size = BLOCK
        self.native_stage = False
        self.prefix = 0
        self.finished = self.published = self.playable = False
        self.mp4 = PurePosixPath(name).suffix.casefold() == '.mp4'
        self.box_offset = 0

    def locked(self):
        return any(gate is not None and gate.locked for gate in (self.privacy_gate, self.destination_gate))

    def capture_access(self, path):
        self.relative(path)
        return self.check

    def check(self):
        self.owner.authorize()
        if self.source_grant:
            self.source_grant()
        if self.destination_grant:
            self.destination_grant()
        if self.owner.by_id.get(self.token) is not self or (self.owner.stopped and not self.published):
            raise PermissionError('This transfer attempt has ended. Reopen the file from its destination.')
        if self.locked():
            raise PermissionError('Unlock the connection to play this video.')

    def acquire(self):
        # Desktop views lease the original browser grant. Mobile retains its
        # credential generation independently of the short-lived worker view.
        acquire = getattr(self.authority, 'acquire', None)
        if acquire is not None and self.document_protection is not None:
            return acquire()
        return lambda: None

    def relative(self, path):
        if str(path) != self.name:
            raise ValueError('Choose the video from this transfer.')
        return self.name

    def entry(self, path):
        self.relative(path)
        self.check()
        return dict(name=PurePosixPath(self.name).name, path=self.name, size=self.size,
                    directory=False, revision=self.token)

    def list(self, path='', **kwargs):
        return [self.entry(self.name)] if path == self.name.rpartition('/')[0] else []

    def begin(self, stage, inode, fetch):
        with self.owner.changed:
            self.local, self.inode, self.fetch = stage, inode, fetch

    def checkpoint(self, offset, data):
        if not self.mp4:
            return
        with self.owner.changed:
            if offset != self.prefix or offset % BLOCK:
                raise ValueError('Invalid playback checkpoint.')
            self.hashes.extend(sha256(data[i:i + BLOCK]).digest() for i in range(0, len(data), BLOCK))
            self.prefix += len(data)
            self.inspect_header()
            self.owner.changed.notify_all()

    def encrypted_checkpoint(self, offset, header):
        from io import BytesIO
        with self.owner.changed:
            self.prefix = offset
            self.cipher_header = header
            if self.mp4 and offset and not self.playable and self.box_offset >= 0:
                stream, _ = _open_stage(self.local, os.O_RDONLY, self.inode)
                with stream:
                    data = self.decode(stream, 0, min(offset, 1024 * 1024))
                self.playable, self.box_offset = fast_start(BytesIO(data), len(data), self.size)
            self.owner.changed.notify_all()

    def inspect_header(self):
        # Walk top-level box headers only. A complete moov preceding mdat is
        # the fast-start admission point. Unrecognized media waits for finish.
        if self.playable or self.box_offset < 0:
            return
        if self.local.parent.resolve(strict=True) != self.local.parent:
            return
        check_local_path(self.local)
        stream, _ = _open_stage(self.local, os.O_RDONLY, self.inode)
        with stream:
            if list(_stamp(os.fstat(stream.fileno()))[:2]) != self.inode:
                return
            self.playable, self.box_offset = fast_start(stream, self.prefix, self.size, self.box_offset)

    def ready(self, path, info, *, published):
        with self.owner.changed:
            if self.owner.stopped or self.owner.by_id.get(self.token) is not self:
                return
            self.local, self.snapshot = path, _stamp(info)
            self.inode = list(self.snapshot[:2])
            self.finished, self.published = True, published
            self.playable = self.mp4 and self.size > 0
            self.prefix = self.size
            self.hashes.clear()
            self.fetch = None
            self.owner.changed.notify_all()

    def local_range(self, offset, count):
        """Return None while native writes or their rename receipt are pending."""
        if self.local.parent.resolve(strict=True) != self.local.parent:
            raise ValueError('The download folder changed.')
        if self.decode is None:
            check_local_path(self.local)
        try:
            stream, _ = _open_stage(self.local, os.O_RDONLY, self.inode)
        except FileNotFoundError:
            if self.native_stage and not self.finished:
                return None
            raise
        with stream:
            opened = _stamp(os.fstat(stream.fileno()))
            # Windows can report different ctimes through a path and an open
            # handle. Check both views against their own observations.
            if self.snapshot and (self.snapshot != _stamp(self.local.lstat()) or self.snapshot[:4] != opened[:4]):
                raise ValueError('The finished file changed. Reopen it.')
            if self.decode is not None:
                if self.cipher_header is not None and stream.read(32) != self.cipher_header:
                    raise ValueError('The encrypted download changed.')
                data = self.decode(stream, offset, count)
            else:
                stream.seek(offset)
                data = stream.read(count)
                if self.snapshot is None:
                    for index in range(0, count, self.block_size):
                        digest = sha256(data[index:index + self.block_size]).digest()
                        if digest != self.hashes[(offset + index) // self.block_size]:
                            if self.native_stage:
                                return None
                            raise ValueError('The staged bytes changed. Reopen the transfer.')
            if self.snapshot and (self.snapshot != _stamp(self.local.lstat())
                                  or _stamp(os.fstat(stream.fileno())) != opened):
                raise ValueError('The finished file changed during playback.')
            self.check()
            return data

    def read(self, offset, count, cancelled=None):
        condition = self.owner.changed
        while True:
            with condition:
                self.check()
                if cancelled:
                    check_cancelled(cancelled)
                if offset + count <= self.prefix:
                    data = self.local_range(offset, count)
                    if data is not None:
                        return data
                fetch = self.fetch
                if fetch is None:
                    if cancelled is None:
                        raise BlockingIOError('Waiting for download')
                    condition.wait(.1)
                    continue
            # Fetch outside the publication lock. A rename or retry can win
            # while this request is in flight, in which case discard its bytes.
            try:
                data = fetch(offset, count)
            except (OSError, ValueError):
                with condition:
                    self.check()
                    if self.snapshot is None and not self.native_stage:
                        raise
                    if self.native_stage:
                        self.fetch = None
                continue
            with condition:
                self.check()
                if cancelled:
                    check_cancelled(cancelled)
                if self.snapshot is None:
                    return bytes(data)

    @contextmanager
    def open_transfer_range(self, path, cancelled=None):
        self.entry(path)
        with RangeReader(self.size, lambda start, count: self.read(start, count, cancelled),
                         block_size=1024 * 1024, cache_blocks=1, validate=self.check) as stream:
            yield stream

    open = open_transfer_range
