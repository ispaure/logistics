"""Verified rclone copy events and revision-bound previews for an integrated Pull."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
import os
from pathlib import Path
import re

from commonUtils.filesystem.local_access import check_local_path
from commonUtils.runtime.resources.paths import resource_path
from .desktop_download_source import DesktopRanges
from .download_recovery import _open_stage
from .playback import _stamp, fast_start


class DesktopCopyFiles:
    def __init__(self, files, provider, prefix, root, *, single=None, staged=False):
        self.files, self.provider = files, provider
        self.prefix, self.root, self.single, self.staged = prefix, Path(root), single, staged
        self.executor = ThreadPoolExecutor(1, thread_name_prefix='Logistics copy receipts')
        self.seen = set()
        self.checked = {}

    def record(self, record):
        stats = record.get('stats') or {}
        for row in stats.get('transferring') or ():
            name = row.get('name')
            if not isinstance(name, str) or not name.lower().endswith('.mp4') or name in self.seen:
                continue
            self.seen.add(name)
            self.executor.submit(self.probe, name)
        message = record.get('msg', '')
        if (isinstance(record.get('object'), str) and record.get('level') == 'info'
                and re.fullmatch(r'(?:Multi-thread )?Copied \((?:Rcat, )?(?:new|replaced existing|server-side copy)\)', message)):
            self.executor.submit(self.finished, record['object'], record.get('size'))
        elif re.fullmatch(r'Attempt \d+/\d+ failed with .*', message):
            self.executor.submit(self.retry)
            self.seen.clear()

    def retry(self):
        for member, _, _ in self.checked.values():
            if not member.finished:
                self.files.discard(member)
        self.checked.clear()

    def probe(self, name):
        try:
            name = resource_path(self.single or name)
            source = self.single or '/'.join(filter(None, (self.prefix, name)))
            ranges = DesktopRanges(self.provider, source)
            version = ranges.stat()
            if not (version.get('checksum') or (ranges.raw_local is not None and not ranges.crypt)):
                return
            size = version['size']
            def fetch(offset, count):
                return ranges.playback_range(version, offset, count)
            header = fetch(0, min(1024 * 1024, size))
            from io import BytesIO
            playable, _ = fast_start(BytesIO(header), len(header), size)
            if playable:
                member = self.files.member(name, size, self.provider)
                with self.files.changed:
                    member.fetch, member.playable = fetch, True
                self.checked[name] = member, ranges, version
        except (OSError, ValueError, KeyError):
            return

    def finished(self, name, size):
        try:
            name = resource_path(self.single or name)
            local = self.root if self.single else self.root / name
            if local.resolve(strict=True) != local:
                return
            check_local_path(local)
            stream, _ = _open_stage(local, os.O_RDONLY)
            with stream:
                before = local.lstat()
                opened = os.fstat(stream.fileno())
                if _stamp(before)[:4] != _stamp(opened)[:4]:
                    return
                if type(size) is not int or before.st_size != size:
                    return
                existing = self.files.files.get(name)
                if existing and existing.finished and existing.snapshot == _stamp(before):
                    return
                preview = self.checked.pop(name, None)
                member = None
                if preview:
                    member, ranges, version = preview
                    try:
                        same = self.matches(stream, ranges, version)
                    except (ValueError, OSError):
                        same = False
                    if not same:
                        self.files.discard(member)
                        member = None
                if (_stamp(local.lstat()) != _stamp(before)
                        or _stamp(os.fstat(stream.fileno())) != _stamp(opened)):
                    return
                member = member or self.files.member(name, size, self.provider)
                member.ready(local, before, published=not self.staged)
        except (OSError, ValueError):
            return

    def matches(self, stream, ranges, version):
        if version.get('checksum'):
            return file_digest(stream, version['algorithm']).hexdigest() == version['checksum']
        check_local_path(ranges.raw_local)
        with ranges.raw_local.open('rb') as source:
            return (ranges.stat() == version and file_digest(source, 'sha256').digest() == file_digest(stream, 'sha256').digest()
                    and ranges.stat() == version)

    def drain(self):
        self.executor.shutdown()
