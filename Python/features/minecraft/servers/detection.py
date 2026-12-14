"""
Detection helpers for the Logistics Minecraft feature.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.filesystem.directories import Directory
from services.folders.managed_folders import LocalFolder

from features.minecraft.servers.server import MinecraftServer


MAX_SERVER_DEPTH = 3


def get_servers(folder: LocalFolder) -> list[MinecraftServer]:
    """Return Minecraft servers found up to three directory levels below a local folder."""

    # Directory.list_directories(depth=2) returns immediate children plus two
    # additional levels, which corresponds to paths 1-3 levels below folder.
    directories = Directory(folder.path).list_directories(depth=MAX_SERVER_DEPTH - 1)

    server_paths = [
        directory.path
        for directory in directories
        if (directory.path / 'server.properties').is_file()
    ]

    return [MinecraftServer(path) for path in server_paths]


def has_server(folder: LocalFolder) -> bool:
    """Return whether a local folder contains at least one Minecraft server."""

    return bool(get_servers(folder))
