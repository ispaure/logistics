"""What the Media feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from feature_registry.contributions import DebugActionContribution, Feature, WorkflowContribution


def _open_rename_mka(data=None, parent=None):
    from features.media.desktop.dialogs import RenameMkaDialog

    dialog = RenameMkaDialog(initial_path=data, parent=parent)
    return dialog.exec()


def declare() -> Feature:
    return Feature(
        id='media', label='Media Tools',
        debug_actions=[
            DebugActionContribution(
                name='Rename MKA from CSV...',
                workflow_id='debug_media_rename_mka',
                destructive=True
            )
        ],
        workflows=[
            WorkflowContribution(
                workflow_id='debug_media_rename_mka',
                handler=_open_rename_mka
            )
        ]
    )
