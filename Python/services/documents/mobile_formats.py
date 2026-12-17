"""Filename classification shared by mobile document workflows."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from pathlib import PurePath

from commonUtils.formats.code_syntax import SOURCE_EXTENSIONS
from services.documents.raster.pipeline import IMAGE_EXTENSIONS
from features.video.playback.formats import VIDEO_EXTENSIONS


_SUFFIX_KINDS = {
    **dict.fromkeys(SOURCE_EXTENSIONS, 'text'),
    **dict.fromkeys(VIDEO_EXTENSIONS, 'video'),
    **dict.fromkeys(('.cbz', '.cbr', '.cb7', '.cbt'), 'comic'),
    **dict.fromkeys(IMAGE_EXTENSIONS | {'.heic'}, 'image'),
    '.rmdoc': 'notebook',
    '.epub': 'epub',
    '.pdf': 'pdf',
    '.zip': 'zip',
}


@dataclass(frozen=True)
class MobileDocumentFormat:
    suffix: str
    kind: str | None


def classify_document(path: PurePath) -> MobileDocumentFormat:
    """Classify a suffix without inspecting content or applying reader policy."""
    suffix = path.suffix.lower()
    return MobileDocumentFormat(suffix, _SUFFIX_KINDS.get(suffix))
