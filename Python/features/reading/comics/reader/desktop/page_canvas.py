"""Page decoding and spread painting, independent of reader window controls."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


from commonUtils.ui import pyside as qt
from services.documents.raster.qt import RasterDecodeError, decode_qt
from features.reading.comics.reader.spreads import visible_pages, SPREAD_GAP
from ui_toolkit.qt.media_appearance import MediaEffect

MAX_DISPLAY_PIXELS = 40_000_000
MAX_DISPLAY_SIDE = 6000


class PageCanvas(qt.QWidget):
    resized = qt.Signal()

    def __init__(self):
        super().__init__()
        self.pixmaps = ()
        self.visual_pages = ()
        self.message = 'Loading page…'
        self.setMinimumSize(100, 100)
        self.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Expanding)
        self._media_effect = MediaEffect(self, 'image')

    @property
    def pixmap(self):
        return self.pixmaps[0][1] if self.pixmaps else qt.QPixmap()

    def set_pages(self, pages, right_to_left):
        self.pixmaps = tuple(reversed(pages)) if right_to_left else tuple(pages)
        self.visual_pages = tuple(index for index, _ in self.pixmaps)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()

    def paintEvent(self, event):
        painter = qt.QPainter(self)
        painter.fillRect(self.rect(), self.palette().brush(qt.QPalette.ColorRole.Base))
        if not self.pixmaps:
            painter.setPen(self.palette().color(qt.QPalette.ColorRole.Text))
            painter.drawText(self.rect().adjusted(20, 20, -20, -20),
                             qt.Qt.AlignmentFlag.AlignCenter | qt.Qt.TextFlag.TextWordWrap, self.message)
            return
        gap = SPREAD_GAP if len(self.pixmaps) == 2 else 0
        ratios = [pixmap.width() / pixmap.height() for _, pixmap in self.pixmaps]
        height = min(self.height(), (self.width() - gap) / sum(ratios))
        width = sum(ratios) * height + gap
        x, y = (self.width() - width) / 2, (self.height() - height) / 2
        painter.setRenderHint(qt.QPainter.RenderHint.SmoothPixmapTransform)
        for ratio, (_, pixmap) in zip(ratios, self.pixmaps):
            target = qt.QRectF(x, y, ratio * height, height)
            painter.drawPixmap(target, pixmap, qt.QRectF(pixmap.rect()))
            x += target.width() + gap


def read_image(pages, index):
    entry = pages.pages[index]
    location = f'page {index + 1} ({entry}) in {pages.path.name}'
    try:
        data, mime = pages.read_page(index)
    except Exception as error:
        raise ValueError(f'Could not load {location} from the archive: {error}') from error
    try:
        return decode_qt(data, target=(MAX_DISPLAY_SIDE, MAX_DISPLAY_SIDE),
                         resize_above=MAX_DISPLAY_PIXELS, explain=True)
    except RasterDecodeError as error:
        formats = ', '.join(sorted(bytes(fmt).decode('ascii', errors='replace')
                                   for fmt in qt.QImageReader.supportedImageFormats())) or 'none'
        from commonUtils.formats.image_conversion import webp_available
        webp = 'available' if webp_available() else 'unavailable'
        raise ValueError(
            f'Could not decode {location}. Archive entry read: {len(data):,} bytes ({mime}). '
            f'{error} '
            f'Qt image formats: {formats}. Pillow WebP support: {webp}. '
            'The page may be damaged or a required image decoder may be unavailable.'
        ) from error


def read_candidates(pages, index, *, decode=None):
    decode = decode or read_image
    images = {index: decode(pages, index)}
    if index + 1 < len(pages.pages) and index not in pages.double_pages and images[index].width() < images[index].height():
        try:
            images[index + 1] = decode(pages, index + 1)
        except KeyError:
            if decode is not read_image:
                raise
        except Exception:
            # A damaged following page must not prevent reading this page.
            pass
    return images


def read_previous(pages, index, viewport, mode, *, decode=None):
    """Choose the previous spread from its actual images after a seek or resize."""
    if index > 0:
        images = read_candidates(pages, index - 1, decode=decode)
        sizes = {page: (image.width(), image.height()) for page, image in images.items()}
        if visible_pages(index - 1, sizes, viewport, mode, pages.double_pages) == (index - 1, index):
            return index - 1, images
    return index, read_candidates(pages, index, decode=decode)
