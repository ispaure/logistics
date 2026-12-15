"""A picked credential ZIP held only as bounded bytes in memory."""

from contextlib import contextmanager
from io import BytesIO

from ...remote.mobile.cloud_bridge import PACKAGE_LIMIT, download_name


class SelectedCredentialZIP:
    """Consume picker access immediately; retain only bounded ZIP bytes in memory."""
    def __init__(self, access, reference):
        with access.open(reference) as (name, source):
            self.data = source.read(PACKAGE_LIMIT + 1)
        if len(self.data) > PACKAGE_LIMIT:
            raise ValueError('Credential ZIPs are limited to 1 MiB.')
        self.name = download_name(name)

    @contextmanager
    def open(self, reference=None):
        with BytesIO(self.data) as stream:
            yield self.name, stream

    def needs_password(self):
        from zipfile import ZipFile, BadZipFile
        try:
            with ZipFile(BytesIO(self.data)) as archive:
                entries = archive.infolist()
                files = [item for item in entries if not item.is_dir()]
                if not files or len(entries) > 64 or any(not item.filename.lower().endswith('.txt') for item in files):
                    raise ValueError('Choose a credential ZIP containing TXT files.')
                return any(item.flag_bits & 1 for item in files)
        except BadZipFile:
            raise ValueError('Choose a valid credential ZIP file.') from None
