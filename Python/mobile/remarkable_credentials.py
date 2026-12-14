"""Device storage for saved reMarkable settings (Settings → reMarkable).

The 256-bit file key is wrapped by the device key store through
ProtectedVault, in its own ``tablets`` namespace, and is not backed up.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
from pathlib import Path

from commonUtils.persistence.atomic import atomic_write_bytes
from features.notebooks.mobile.tablet_credentials import MAX_FILE, TabletSettings, decode, encode, open_sealed, seal


class TabletCredentialStore:
    """Read and replace the single encrypted settings file for this device."""

    def __init__(self, vault):
        self.vault = vault
        self.path = Path(vault.root) / 'tablets.bin'

    @classmethod
    def for_app(cls, app):
        from features.rclone.mobile.credential_vault import ProtectedVault
        return cls(ProtectedVault.for_app(app, kind='tablets'))

    def _key(self, *, create):
        values = self.vault.unlock(create=create)
        return None if values is None else base64.b64decode(values['key'])

    def load(self):
        if not self.path.exists():
            return TabletSettings()
        if self.path.is_symlink() or self.path.stat().st_size > MAX_FILE:
            raise ValueError('Saved tablet settings are unreadable. Forget them in Settings → reMarkable.')
        key = self._key(create=False)
        if key is None:
            raise ValueError('The device key for saved tablets is missing. Forget them in Settings → reMarkable.')
        return decode(open_sealed(key, self.path.read_bytes()))

    def save(self, settings):
        data = seal(self._key(create=True), encode(settings))
        atomic_write_bytes(self.path, data, file_mode=0o600)
        return settings

    def forget(self):
        self.path.unlink(missing_ok=True)
        self.vault.forget()
