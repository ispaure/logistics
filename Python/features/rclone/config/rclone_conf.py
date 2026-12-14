"""
rclone configuration handling for the Logistics rclone feature.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from commonUtils.filesystem import files
from commonUtils.formats import txtType


def get_rclone_config_dir() -> Path:
    """Return the current user's rclone configuration directory."""

    return Path(files.get_user_home_dir(), '.config', 'rclone')


def ensure_rclone_config_dir() -> Path:
    """Ensure the rclone configuration directory exists and return it."""

    config_dir = get_rclone_config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir


def get_rclone_conf_path() -> Path:
    """Return the legacy/default rclone.conf path."""

    return get_rclone_config_dir() / 'rclone.conf'


def get_credential_config_path(credential_zip_path: str | Path) -> Path:
    """Return the generated .conf path paired with one credential ZIP."""

    return get_rclone_config_dir() / f'{Path(credential_zip_path).stem}.conf'


def get_rclone_remote_names(config_path: str | Path) -> list[str]:
    """Return remote names defined in one explicit rclone config file."""

    config_path = Path(config_path)
    from ..credentials import application_session as session
    loaded = session.names(config_path)
    if loaded is not None:
        return loaded

    if not config_path.is_file():
        if config_path.suffix == '.session':
            from ..remote.desktop_catalog import read
            record = read(config_path)
            return list(record[1]) if record is not None else []
        return []

    config_file = txtType.TXTFile(config_path)
    config_file.read_lines()

    remote_names = []

    for line in config_file.line_lst:
        stripped_line = line.strip()

        if stripped_line.startswith('[') and stripped_line.endswith(']'):
            remote_names.append(stripped_line[1:-1])

    return remote_names


def delete_config_file(config_path: str | Path) -> bool:
    """Delete one rclone .conf file if it exists."""

    from ..composition.desktop_service import service
    return bool(service.credentials.forget(Path(config_path)))


def get_all_conf_paths() -> list[Path]:
    """Return all .conf files directly inside the rclone configuration folder."""

    config_dir = get_rclone_config_dir()

    if not config_dir.is_dir():
        return []

    return sorted(
        (
            path
            for path in config_dir.iterdir()
            if path.is_file() and path.suffix.casefold() == '.conf'
        ),
        key=lambda path: path.name.casefold()
    )


def clear_all_conf_files() -> list[Path]:
    """
    Delete every .conf file directly inside the rclone configuration folder.

    This includes the legacy/default rclone.conf and Logistics-generated
    per-credential config files. Credential ZIP packages are not touched.
    """

    from ..composition.desktop_service import service
    return service.credentials.forget()


def get_crypt_remote_names(config_path):
    """Inspect loaded configuration metadata without opening a remote connection."""
    from ..credentials import application_session as session
    values = session.credentials(config_path)
    if values is not None:
        return {name for name, settings in values.items() if settings.get('type') == 'crypt'}
    from configparser import ConfigParser
    parser = ConfigParser(interpolation=None)
    parser.read(config_path, encoding='utf-8-sig')
    return {name for name in parser.sections() if parser.get(name, 'type', fallback='') == 'crypt'}
