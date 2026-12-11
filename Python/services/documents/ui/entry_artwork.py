"""Desktop rendering for the shared document and folder artwork."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from base64 import b64decode
from commonUtils.ui import pyside as qt
from services.documents.entry_icons import ENTRY_ICONS


# Source pixels added on each side of each 128 px outline so desktop strokes
# match at about 10 px: folders and files are drawn at 6 px, folder notes at 8 px.
OUTLINE_GROWTH = {'files': 2, 'documents': 2, 'folder_document': 1}


def thickened(image, radius):
    """Dilate an outline's alpha by drawing it at every offset within a disc."""
    result = qt.QImage(image.size(), qt.QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(qt.Qt.GlobalColor.transparent)
    with qt.QPainter(result) as painter:
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                if dx * dx + dy * dy <= radius * radius:
                    painter.drawImage(dx, dy, image)
    return result


class EntryArtwork:
    def __init__(self, kind):
        self.image = qt.QImage.fromData(b64decode(ENTRY_ICONS[kind]))
        if kind in OUTLINE_GROWTH:
            # Desktop entries draw at 16 px, where the shared mobile strokes
            # are thin and uneven; mobile keeps the original artwork.
            self.image = thickened(self.image, OUTLINE_GROWTH[kind])

    def paint(self, painter, rect, mode, state):
        ratio = painter.device().devicePixelRatioF()
        image = self.image.scaled(rect.size() * ratio, qt.Qt.AspectRatioMode.KeepAspectRatio,
                                  qt.Qt.TransformationMode.SmoothTransformation)
        tint = qt.QPainter(image)
        try:
            tint.setCompositionMode(qt.QPainter.CompositionMode.CompositionMode_SourceIn)
            group = (qt.QPalette.ColorGroup.Disabled if mode == qt.QIcon.Mode.Disabled
                     else qt.QPalette.ColorGroup.Active)
            role = (qt.QPalette.ColorRole.HighlightedText if mode == qt.QIcon.Mode.Selected
                    else qt.QPalette.ColorRole.Highlight)
            tint.fillRect(image.rect(), qt.QApplication.palette().color(group, role))
        finally:
            tint.end()
        painter.drawImage(rect, image)
