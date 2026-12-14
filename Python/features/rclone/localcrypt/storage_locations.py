"""Application-owned storage locations and legacy migration decisions."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.filesystem.relocation import relocate_directory


def application_root():
    from services.personal_preferences import preferences_path
    return preferences_path().parent


def crypt_root():
    import config
    destination = application_root() / 'LocalCrypt'
    relocate_directory(config.LogisticsConfig().server_path / 'LocalCrypt', destination)
    return destination


def local_records(local_root):
    destination = application_root() / 'Connections' / 'Local'
    relocate_directory(Path(local_root).parent / '.local-connections', destination)
    return destination


def install_local_storage_policy(root=None):
    """Guard this backend's ciphertext root against ordinary filesystem operations."""
    from commonUtils.filesystem.local_access import protect_local_root
    root = crypt_root() if root is None else root
    return protect_local_root(('logistics-localcrypt', str(root.absolute())), root,
        'Open LocalCrypt in its unlocked file browser. Use its Move or Save As actions; '
        'ordinary filesystem operations cannot access encrypted storage directly.')
