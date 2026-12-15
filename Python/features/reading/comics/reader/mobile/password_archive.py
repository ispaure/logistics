"""Lazy standalone encrypted CBZ reads; passwords and decoded members stay in RAM."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from commonUtils.runtime.resources.archives import LocalArchiveSource
from commonUtils.runtime.resources.content import ProviderContent
from services.documents.archive_access import NativeArchiveAccess


class LocalComicSource(NativeArchiveAccess, LocalArchiveSource):
    archive_action = 'file_archive'

    def __init__(self, path, client, password):
        super().__init__(password=password)
        LocalArchiveSource.__init__(self, path, max_read=8 * 1024 * 1024, max_members=5000)
        self.client = client

    def _request(self, action, *, password, **values):
        if action != self.archive_action:
            raise ValueError('Unsupported local archive operation.')
        with self.open(self.path) as stream:
            return self.client.request(action, fd=stream.fileno(), password=password or '', **values)


class LocalPasswordContent(ProviderContent):
    """Use the mobile native ZIP decoder for a protected ordinary file."""

    def __init__(self, provider, path, *, password, cancelled, archive_client):
        """``archive_client`` builds the host's native descriptor/image bridge."""
        self.local_archive = None
        super().__init__(provider, path, password=password, cancelled=cancelled)
        try:
            self.local_archive = LocalComicSource(
                self.provider.transfer_location(self.path), archive_client(), password)
            self.check()
        except BaseException:
            self.close()
            raise

    @contextmanager
    def open_archive(self, path, password=None):
        self.version(path)
        archive = self.local_archive
        with self.operation(), archive.open_archive(archive.path, password=password) as opened:
            yield opened

    def close(self):
        if self.local_archive is not None:
            self.local_archive.close()
        super().close()

