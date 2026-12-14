"""System Tools settings read from the packaged defaults and their personal overrides."""

from pathlib import Path
import re

from commonUtils.configuration.layered import effective_settings

CONFIG_FILE = Path(__file__).with_name('config.ini')


def ntfs_drive() -> str:
    """The Windows drive letter to repair, such as ``D:``."""
    drive = effective_settings(CONFIG_FILE).get('Windows', 'ntfs_drive', fallback='D:').strip().upper()
    if re.fullmatch(r'[A-Z]:', drive) is None:
        raise ValueError('NTFS drive must be a drive letter such as D:.')
    return drive
