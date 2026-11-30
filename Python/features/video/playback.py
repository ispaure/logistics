"""Local and remote video admission and provider-owned, seekable playback content."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from pathlib import PurePosixPath

from commonUtils.runtime.resources.content import ProviderContent
from services.documents.storage import document_remote, document_sources
from services.access_policy import session_only

from .formats import VIDEO_EXTENSIONS
from .buffering import DEFAULT_BUFFERING, MemoryRanges, map_cached_ranges_to_time



class VideoContent:
    """Own one retained grant, revision and bounded decoder stream.

    ProviderContent chooses native decoded ranges for mobile LocalCrypt, whose
    ordinary open() is a ciphertext transfer stream rather than video content.
    """
    extensions = VIDEO_EXTENSIONS
    retain_ranges = True

    def __init__(self, provider, path, *, buffering=DEFAULT_BUFFERING):
        if PurePosixPath(str(path)).suffix.lower() not in self.extensions:
            raise ValueError('Choose a supported video file (MP4, MKV, AVI, MOV, WebM or MPEG).')
        self.source = ProviderContent(provider, path)
        self.provider, self.path = self.source.provider, self.source.path
        self.remote = document_remote(self.provider)
        self.closed = False
        self.buffering, self.memory = buffering, None
        self.media_bounds = None  # Optional declared per-track endpoints; session-local, never source mutations.
        self.timestamp_byte_anchors = None  # Session-only; externally verified MP4/MKV index, if available.
        try:
            self._restricted = session_only(self.provider)
            self.gate = next((source.privacy_gate for source in document_sources(self.provider)
                              if getattr(source, 'privacy_gate', None) is not None), None)
            self.check()
            with self.source.open(self.path) as stream:
                if not stream.seekable():
                    raise ValueError('Video playback requires seekable content.')
                stream.seek(0, 2)
                self.size = stream.tell()
            if not self.size:
                raise ValueError('This video is empty.')
            self.transfer_range = getattr(self.provider, 'open_transfer_range', None)
            if self.remote and self.retain_ranges and self.transfer_range is None:
                self.memory = MemoryRanges(self.size, buffering, self.check_access)
        except BaseException:
            self.close()
            raise

    @property
    def restricted(self):
        return self._restricted

    def require_external(self):
        self.check_access()
        if self.restricted:
            raise PermissionError('Casting and floating playback are unavailable with session-only credentials.')

    def check_access(self):
        """Fast credential/gate checks for native controls; no network metadata."""
        if self.closed or (self.gate is not None and self.gate.locked):
            raise PermissionError('Unlock the credential session before resuming video.')
        self.source.check_access()

    def check(self):
        self.check_access()
        self.source.check()

    @contextmanager
    def open(self):
        # ProviderContent.open owns revision validation at this boundary.
        self.check_access()
        with self.source.open(self.path) as stream:
            from commonUtils.runtime.resources.range_reader import RangeReader
            if self.memory is None:
                yield stream
                return
            if isinstance(stream, RangeReader):
                stream.block_size = self.buffering.range_bytes
                stream.cache_blocks = 0  # The shared cache owns retention.
            with RangeReader(self.size, lambda offset, count: self.memory.read(offset, count, stream),
                    block_size=self.buffering.range_bytes, cache_blocks=0,
                    max_read=16 * 1024 * 1024, validate=self.check_access) as buffered:
                yield buffered

    def open_request(self, cancelled):
        self.check_access()
        if self.transfer_range is not None:
            return self.transfer_range(self.path, cancelled)
        return self.open()

    def buffered_ranges(self):
        self.check_access()
        ranges = self.memory.ranges() if self.memory else []
        if self.transfer_range is not None:
            ranges = [[0, self.provider.prefix / self.size]] if self.provider.prefix else []
        mapped = map_cached_ranges_to_time(ranges, self.timestamp_byte_anchors) if self.remote else None
        return dict(local=not self.remote, approximate=mapped is None,
                    ranges=mapped if mapped is not None else ranges)

    def close(self):
        if not self.closed:
            self.closed = True
            if self.memory is not None:
                self.memory.close()
            self.source.close()


class SubtitleContent(VideoContent):
    retain_ranges = False  # Sidecars must not each allocate a movie rewind budget.
    extensions = frozenset({'.srt', '.vtt', '.ass', '.ssa'})
