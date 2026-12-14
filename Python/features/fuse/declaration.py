"""What the FUSE feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from feature_registry.contributions import (
    Feature,
    FolderFeatureContribution,
    UIAction,
)
from features.fuse.mounts import actions
from services.folders.managed_folders import FolderEntry


def _get_config_path(entry: FolderEntry) -> Path | None:
    if entry.remote_source != 'rclone' or entry.remote_context is None:
        return None

    path = Path(entry.remote_context)
    # Session-only credentials are owned by Logistics transfers, not detached mounts.
    return None if path.suffix == '.session' else path


def _is_available(entry: FolderEntry) -> bool:
    """
    Return whether this logical folder can expose the lazy mount action.

    This intentionally performs no FUSE, mount, filesystem-readiness, or network
    probing while the user browses the Folders tree.
    """

    return entry.remote_name is not None and _get_config_path(entry) is not None


def _get_actions(entry: FolderEntry) -> list[UIAction]:
    """Return the lazy mounted-folder action for one configured remote."""

    remote_name = entry.remote_name
    config_path = _get_config_path(entry)

    if remote_name is None or config_path is None:
        return []

    return [
        UIAction(
            name='Open Mount Folder',
            callback=lambda remote_name=remote_name, config_path=config_path:
            actions.mount_and_open_remote(remote_name, config_path),
            description=(
                'Open this rclone remote mount. If it is not already mounted, '
                'mount it on demand first.'
            )
        )
    ]


def initialize() -> None:
    """Initialize local mount housekeeping without mounting any remotes."""
    from features.fuse.mounts import manager as mounts
    mounts.initialize()


def declare() -> Feature:
    """Declare what FUSE contributes to the app."""

    return Feature(
        id='fuse', label='FUSE', requires=('rclone',), initialize=initialize,
        folder_features=[
            FolderFeatureContribution(
                name='fuse',
                is_available=_is_available,
                get_actions=_get_actions,
                order=15
            )
        ]
    )
