"""Bounded, aspect-preserving cover previews; browser workers call this lazily."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from features.reading.epub.package import BookError


def cover_thumbnail(book, size):
    try:
        path = book.cover_path()
        if not path:
            return b'', 'No cover image is included in this book.'
        from services.documents.raster.qt import decode_qt
        image = decode_qt(book.read(path), target=size, pixel_limit=40_000_000)
        if image.isNull():
            return b'', 'The cover image could not be decoded.'
        image = image.scaled(qt.QSize(*size), qt.Qt.AspectRatioMode.KeepAspectRatio,
                             qt.Qt.TransformationMode.SmoothTransformation)
        output = qt.QBuffer()
        output.open(qt.QIODevice.OpenModeFlag.WriteOnly)
        image.save(output, 'PNG')
        return bytes(output.data()), ''
    except (OSError, BookError) as error:
        return b'', str(error)
