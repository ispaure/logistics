"""What the Minecraft feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from feature_registry.contributions import Feature, FolderFeatureContribution
from features.minecraft.servers import detection
from services.folders.managed_folders import FolderEntry


def _is_available(entry: FolderEntry) -> bool:
    """Return whether the selected folder contains a Minecraft server within three levels."""

    return entry.local is not None and detection.has_server(entry.local)


def _get_actions(_entry: FolderEntry):
    """Minecraft uses a custom folder widget rather than flat folder actions."""

    return []


def _create_widget(entry: FolderEntry, parent=None):
    """Create the Minecraft server selector/action section for a folder."""

    from features.minecraft.desktop.folder_widget import MinecraftFolderWidget

    return MinecraftFolderWidget(entry, parent=parent)


def declare() -> Feature:
    """Declare what Minecraft contributes to the app."""

    return Feature(
        id='minecraft', label='Minecraft Server',
        folder_features=[
            FolderFeatureContribution(
                name='Minecraft',
                is_available=_is_available,
                get_actions=_get_actions,
                order=20,
                create_widget=_create_widget
            )
        ]
    )
