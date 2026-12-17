"""What the Images feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from feature_registry.contributions import DebugActionContribution, DocumentLauncherContribution, Feature, WorkflowContribution
from commonUtils.filesystem.directories import Directory
from commonUtils.ui.features import BrowserExtension, FileActivation, FileType, SelectionAction

def _can_compress(context):
    from commonUtils.formats.image_conversion import webp_available
    return webp_available()


def _open_compress(context):
    from .processing.desktop.dialogs import ImageCompressDialog
    dialog = ImageCompressDialog(initial_path=context.paths, parent=context.host or context.browser)
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()
        context.browser.refresh()


def _open_exif_comments(data=None, parent=None):
    from features.images.processing.desktop.dialogs import ExifCommentsDialog

    dialog = ExifCommentsDialog(initial_path=data, parent=parent)
    return dialog.exec()


def _open_image(context):
    from .viewer.desktop.viewer import open_image
    return open_image(context.path, context.host or context.browser)


def launch(parent):
    from .viewer.desktop.viewer import launch as open_viewer
    return open_viewer(parent)


def declare() -> Feature:
    from services.documents.raster.pipeline import IMAGE_EXTENSIONS
    return Feature(id='images', label='Image Tools',
        file_types=[FileType('features.images.viewer.file_type:ImageFile', extensions=tuple(sorted(ext[1:] for ext in IMAGE_EXTENSIONS)))],
        document_launchers=[DocumentLauncherContribution('images', 'Image Viewer', launch, 'image', 46,
            description='View images and navigate neighboring files in the same folder.')],
        browser=BrowserExtension(
            activation=[FileActivation('features.images.viewer.file_type:ImageFile', _open_image)],
            actions=[SelectionAction('compress_webp', 'Compress Images to WebP…', Directory, _open_compress,
                                     is_available=_can_compress, order=60)]),
        debug_actions=[
            DebugActionContribution(
                name='JPG EXIF - Set Comments…',
                workflow_id='debug_images_exif_comments',
                destructive=True,
                order=20
            ),
        ],
        workflows=[
            WorkflowContribution('debug_images_exif_comments', _open_exif_comments),
        ]
    )
