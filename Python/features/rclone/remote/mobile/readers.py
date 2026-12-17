"""Format readers over an independently owned remote resource session."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from commonUtils.archives.zip_access import ArchivePasswordError

from services.documents.readers import PrivateReader
from services.documents.mobile_reading import DocumentReadCapabilities
from features.rclone.remote.policy import direct_kind, TEXT_LIMIT
from .source import RemoteSource as RemoteSource


class RemoteReaders:
    remote_storage = True
    document_capabilities = DocumentReadCapabilities(
        private=True, writable=False, credential_bound=True, offline=False, remote=True, required_feature='rclone')

    def capture_access(self, key):
        return self.resource.capture_access(key)

    @property
    def privacy_gate(self):
        return self.resource.privacy_gate

    def __init__(self, client, remote, *, progress=lambda message: None, resource=None, identity=None):
        from features.rclone.remote.access import NativeRemoteLocation
        from ...mobile.service import native_service
        if resource is not None and (resource.client is not client or resource.remote != remote):
            raise ValueError('The remote view belongs to another connection.')
        self.resource = resource or native_service(client).remotes.open(NativeRemoteLocation(remote, identity=identity))
        self.client, self.remote = client, remote
        self.progress = progress
        self.root = self.resource.root

    def open(self, key, *, password='', cancelled=lambda: False):
        self.progress('Checking remote connection')
        resource = self.resource.reopen()
        source = RemoteSource(self.client, self.remote, key, password=password, cancelled=cancelled,
                              progress=self.progress, resource=resource, owns_resource=True)
        reader = None
        try:
            kind = direct_kind(key, source.size, image_limit=None)
            if kind == 'text':
                with source.open(key) as stream:
                    reader = PrivateReader(key, stream.read(TEXT_LIMIT + 1))
                reader.source = source
            elif kind == 'image':
                with source.open(key) as stream:
                    data = stream.read()
                reader = RemoteImageReader(key, data, source)
            else:
                suffix = Path(key).suffix.lower()
                if suffix in {'.epub', '.cbz', '.zip'}:
                    source.cache_archive()
                try:
                    reader = PrivateReader(key, source=source)
                except ArchivePasswordError:
                    if password or suffix not in {'.cbz', '.zip'}:
                        raise
                    from services.documents.zip_passwords import inherited_remote_password
                    with resource.operation(cancelled):
                        password = inherited_remote_password(resource.relative(key), resource.read_bytes)
                    if not password:
                        raise
                    # The source is still private to this worker and has no decoded members.
                    source.password = password
                    reader = PrivateReader(key, source=source)
            reader.key, reader.password, reader.read_only = key, password, True
            source.check()
            return reader
        except BaseException:
            from services.documents.mobile_reading import close_document_reader
            try:
                close_document_reader(reader)
            finally:
                source.close()
            raise



# Compatibility import for existing remote-reader callers.
from services.documents.raster.document import ImageReader as RemoteImageReader
