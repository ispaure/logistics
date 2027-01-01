"""Display-only Qt adapters for media colors."""

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QGraphicsEffect
from shiboken6 import isValid

from services.skins import media


def image_for_display(image, treatment):
    if image.isNull() or treatment == media.TREATMENTS['original']:
        return image
    from PIL import Image

    source = image.convertToFormat(QImage.Format.Format_RGBA8888)
    pixels = Image.frombytes('RGBA', (source.width(), source.height()), source.constBits(),
                             'raw', 'RGBA', source.bytesPerLine())
    painted = media.paint(pixels, treatment)
    result = QImage(painted.tobytes(), painted.width, painted.height, QImage.Format.Format_RGBA8888).copy()
    result.setColorSpace(source.colorSpace())
    result.setDevicePixelRatio(image.devicePixelRatio())
    return result


def thumbnail(pixmap):
    treatment = media.current().for_role('thumbnail')
    if treatment == media.TREATMENTS['original']:
        return pixmap
    return QPixmap.fromImage(image_for_display(pixmap.toImage(), treatment))


def refresh_covers(model):
    if not isValid(model):
        media.unfollow(model)
        return
    model.set_cover_presentation(None if media.current().for_role('thumbnail') == media.TREATMENTS['original'] else thumbnail)


class MediaEffect(QGraphicsEffect):
    """Style the rendered viewport rather than the decoded file or export."""

    def __init__(self, widget, role):
        super().__init__(widget)
        self.role = role
        self.treatment = None
        widget.setGraphicsEffect(self)
        media.follow(self, MediaEffect.refresh)
        self.refresh()

    def refresh(self):
        if not isValid(self):
            media.unfollow(self)
            return
        treatment = media.current().for_role(self.role)
        if treatment != self.treatment:
            self.treatment = treatment
            self.setEnabled(treatment != media.TREATMENTS['original'])
            self.update()

    def draw(self, painter):
        origin = QPoint()
        pixmap = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates, origin, self.PixmapPadMode.NoPad)
        if pixmap.isNull():
            return
        painter.drawImage(origin, image_for_display(pixmap.toImage(), self.treatment))
