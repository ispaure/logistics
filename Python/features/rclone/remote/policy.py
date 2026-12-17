"""Portable rules for read-only, memory-only remote documents."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath

from services.documents.raster.pipeline import IMAGE_EXTENSIONS
from features.video.playback.formats import VIDEO_EXTENSIONS

LOCAL_COPY_MESSAGE = ('This file cannot be previewed directly through the remote. '
                      'Download a local copy, then open it.')
TEXT = {'.txt', '.md', '.markdown', '.ini'}
IMAGES = IMAGE_EXTENSIONS
ARCHIVES = {'.epub', '.cbz', '.zip'}
TEXT_LIMIT = 1024 * 1024
IMAGE_LIMIT = 16 * 1024 * 1024


class LocalCopyRequired(ValueError):
    def __init__(self):
        super().__init__(LOCAL_COPY_MESSAGE)


def direct_kind(path, size, *, image_limit=IMAGE_LIMIT):
    """Classify a streamable remote file; mobile image viewing passes ``image_limit=None``."""
    suffix = PurePosixPath(str(path)).suffix.lower()
    if size < 0:
        raise LocalCopyRequired()
    if suffix in VIDEO_EXTENSIONS:
        return 'video'
    if suffix in TEXT and size <= TEXT_LIMIT:
        return 'text'
    if suffix in IMAGES and (image_limit is None or size <= image_limit):
        return 'image'
    if suffix == '.pdf' and size <= 32 * 1024 * 1024:
        return 'pdf'
    if suffix in ARCHIVES:
        return 'archive'
    raise LocalCopyRequired()
