"""Paint LibVLC's SDR memory frames in Qt without a second native video window."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from services.skins import media
from ui_toolkit.qt.media_appearance import image_for_display


class ImageFrame:
    """The frame operations used by the shared desktop presentation owner."""
    def __init__(self, image):
        self.image = image

    def isValid(self):
        return not self.image.isNull()

    def toImage(self):
        return self.image


class ImageSink(qt.QObject):
    """VLC already decoded the pixels; no Qt Multimedia backend is needed."""
    videoFrameChanged = qt.Signal(object)
    videoSizeChanged = qt.Signal(qt.QSize)

    def __init__(self, parent):
        super().__init__(parent)
        self.frame = ImageFrame(qt.QImage())

    def videoSize(self):
        return self.frame.toImage().size()

    def setImage(self, image):
        previous = self.videoSize()
        self.frame = ImageFrame(image)
        if image.size() != previous:
            self.videoSizeChanged.emit(image.size())
        self.videoFrameChanged.emit(self.frame)


class VideoSurface(qt.QWidget):
    def __init__(self):
        super().__init__()
        media.follow(self, VideoSurface.update)
        self.sink = ImageSink(self)
        self.image = qt.QImage()
        self.aspect = qt.Qt.AspectRatioMode.KeepAspectRatio
        self.sink.videoFrameChanged.connect(self.present)
        self.setAccessibleName('Video')

    def videoSink(self):
        return self.sink

    def present(self, frame):
        self.image = frame.toImage() if frame.isValid() else qt.QImage()
        self.update()

    def setAspectRatioMode(self, mode):
        self.aspect = mode
        self.update()

    def paintEvent(self, event):
        with qt.QPainter(self) as painter:
            painter.fillRect(self.rect(), qt.Qt.GlobalColor.black)
            if not self.image.isNull():
                size = self.image.size().scaled(self.size(), self.aspect)
                target = qt.QRectF((self.width() - size.width()) / 2,
                    (self.height() - size.height()) / 2, size.width(), size.height())
                painter.setRenderHint(qt.QPainter.RenderHint.SmoothPixmapTransform)
                treatment = media.current().for_role('video')
                image = self.image
                if treatment != media.TREATMENTS['original']:
                    image = image.scaled(size, transformMode=qt.Qt.TransformationMode.SmoothTransformation)
                    image = image_for_display(image, treatment)
                painter.drawImage(target, image)
