"""
Folder helpers for the Logistics Plex feature.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

import config

from services.folders.managed_folders import LocalFolder
from services.folders.managed_folders import LogisticsFolder
from services.folders.managed_folders import RemoteFolder

from .detection import PMS_DATA_SUFFIX


def get_pms_data_name(folder: LogisticsFolder) -> str:
    """Return the PMS data folder name associated with a Logistics folder."""

    return f"{folder.name}{PMS_DATA_SUFFIX}"


def get_local_pms_data_folder(folder: LogisticsFolder) -> LocalFolder:
    """Return the LocalFolder containing Plex Media Server package data."""

    folder_name = get_pms_data_name(folder)
    folder_path = Path(config.LogisticsConfig(create_resources=False).path_remote_local, folder_name)

    return LocalFolder(folder_path)


def get_remote_pms_data_folder(folder: LogisticsFolder) -> RemoteFolder:
    """Return the RemoteFolder containing Plex Media Server package data."""

    folder_name = get_pms_data_name(folder)
    folder_path = Path(config.LogisticsConfig(create_resources=False).path_remote_network_mount, folder_name)

    return RemoteFolder(folder_path)