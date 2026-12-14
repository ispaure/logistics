"""What the YouTube Downloader feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from feature_registry.contributions import Feature, FolderFeatureContribution, UIAction, WorkflowContribution
from features.youtube_downloader.downloads import detection
from services.folders.managed_folders import FolderEntry


def _is_available(entry: FolderEntry) -> bool:
    """Return whether this local folder has YouTube Downloader configuration."""

    return entry.local is not None and detection.has_config(entry.local)


def _get_actions(entry: FolderEntry) -> list[UIAction]:
    """Return YouTube Downloader actions available for a logical folder entry."""

    if entry.local is None:
        return []

    return [
        UIAction(
            name='YouTube Downloader...',
            workflow_id='youtube_downloader_manage',
            workflow_data=entry,
            description='Download configured channels/playlists and manage YouTube-specific remote sync operations.'
        )
    ]

def _open_manage(data=None, parent=None):
    from features.youtube_downloader.desktop.dialog import YouTubeDownloaderDialog

    dialog = YouTubeDownloaderDialog(data, parent=parent)
    return dialog.exec()


def declare() -> Feature:
    """Declare what YouTube Downloader contributes to the app."""

    return Feature(
        id='youtube_downloader', label='YouTube Downloader', optional_requires=('rclone',),
        folder_features=[
            FolderFeatureContribution(
                name='YouTube Downloader',
                is_available=_is_available,
                get_actions=_get_actions,
                order=50
            )
        ],
        workflows=[
            WorkflowContribution(
                workflow_id='youtube_downloader_manage',
                handler=_open_manage
            )
        ]
    )
