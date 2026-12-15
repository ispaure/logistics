"""What the Video Player feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from . import FEATURE_DESCRIPTION


def _open(context):
    from .playback.desktop.player import open_video
    return open_video(context.path, context.host or context.browser)


def launch(parent):
    from .playback.desktop.player import launch as open_player
    return open_player(parent)


def rename_mka(data=None, parent=None):
    from .media.desktop.dialogs import RenameMkaDialog
    dialog = RenameMkaDialog(initial_path=data, parent=parent)
    return dialog.exec()


def declare():
    from feature_registry.contributions import (DebugActionContribution, DocumentLauncherContribution, Feature,
                                                WorkflowContribution)
    from commonUtils.ui.features import FileType, BrowserExtension, FileActivation
    from .playback.formats import VIDEO_EXTENSIONS
    return Feature(id='video', label='Video Player',
        file_types=[FileType('features.video.playback.file_type:VideoFile', extensions=tuple(sorted(suffix[1:] for suffix in VIDEO_EXTENSIONS)))],
        document_launchers=[DocumentLauncherContribution('video', 'Video Player', launch, 'tools', 47,
            description=FEATURE_DESCRIPTION)],
        browser=BrowserExtension(activation=[FileActivation('features.video.playback.file_type:VideoFile', _open)]),
        # The workflow id predates Media Tools joining the Video Player.
        debug_actions=[DebugActionContribution(name='Rename MKA from CSV…', workflow_id='debug_media_rename_mka',
                                               destructive=True)],
        workflows=[WorkflowContribution(workflow_id='debug_media_rename_mka', handler=rename_mka)])
