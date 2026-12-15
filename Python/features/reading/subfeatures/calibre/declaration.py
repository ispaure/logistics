"""What the Calibre sub-feature of Reading declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from features.reading.subfeatures.calibre.library import detection
from feature_registry.contributions import Feature, FolderFeatureContribution

from . import FEATURE_LABEL
from services.folders.managed_folders import FolderEntry


def _is_available(entry: FolderEntry) -> bool:
    """Return whether the selected folder contains at least one Calibre library."""

    return entry.local is not None and detection.has_library(entry.local)


def _get_actions(_entry: FolderEntry):
    """Calibre uses a custom folder widget rather than flat folder actions."""

    return []


def _create_widget(entry: FolderEntry, parent=None):
    """Create the Calibre library selector/action section for a folder."""

    from features.reading.subfeatures.calibre.desktop.folder_widget import CalibreFolderWidget

    return CalibreFolderWidget(entry, parent=parent)


def declare() -> Feature:
    """Declare what Calibre contributes to the app."""

    return Feature(
        id='reading.calibre', label=FEATURE_LABEL,
        folder_features=[
            FolderFeatureContribution(
                name='Calibre',
                is_available=_is_available,
                get_actions=_get_actions,
                order=20,
                create_widget=_create_widget
            )
        ]
    )
