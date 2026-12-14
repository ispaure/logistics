"""Folders managed by Logistics: local and remote folders and the logical entry joining them."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from commonUtils.filesystem import directories


class LogisticsFolder(directories.Directory):
    """
    Base class for folders managed by Logistics.
    """

    def __init__(self, path: str | Path):
        super().__init__(Path(path))


class LocalFolder(LogisticsFolder):
    """
    Represents a folder managed by Logistics under Server/Local.
    """

    def __init__(self, path: str | Path):
        super().__init__(Path(path))


class RemoteFolder(LogisticsFolder):
    """
    Represents a folder managed by Logistics through a remote source.

    The remote source may currently be an rclone/network mount, but the model
    intentionally does not depend on rclone so other remote backends can be
    supported later.
    """

    def __init__(self, path: str | Path):
        super().__init__(Path(path))


@dataclass
class FolderEntry:
    """
    Represents one logical Logistics folder across local and remote storage.

    A folder may exist locally, remotely, or in both places. Remote source
    context is intentionally opaque to the core model. storage_scope captures the
    selected workspace view without removing either transfer endpoint.
    """

    name: str
    local: LocalFolder | None = None
    remote_name: str | None = None
    remote_source: str | None = None
    remote_context: Any = None
    storage_scope: str | None = None

    @property
    def has_local(self) -> bool:
        """Return whether this folder currently exists under Server/Local."""

        return self.local is not None

    @property
    def has_remote(self) -> bool:
        """Return whether this folder currently has a configured remote."""

        return self.remote_name is not None
