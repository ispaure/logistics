"""Consistent Qt orientation, including plugins that ignore WebP EXIF."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.formats.image_frames import ImageDimensionsError
from commonUtils.ui import pyside as qt
from services.documents.raster.orientation import image_orientation


def read_oriented(reader, data):
    orientation = image_orientation(data)
    # Apply known metadata exactly once. Other native formats (e.g. HEIF)
    # retain their plugin's container-orientation support.
    reader.setAutoTransform(orientation == 1)
    image = reader.read()
    matrices = {2: (-1, 0, 0, 1), 3: (-1, 0, 0, -1), 4: (1, 0, 0, -1),
                5: (0, 1, 1, 0), 6: (0, 1, -1, 0), 7: (0, -1, -1, 0),
                8: (0, -1, 1, 0)}
    if not image.isNull() and orientation in matrices:
        image = image.transformed(qt.QTransform(*matrices[orientation], 0, 0))
    return image


def image_thumbnail(data, size):
    """Bounded, oriented preview bytes; shared caches retain only these pixels."""
    if not isinstance(size, qt.QSize):
        size = qt.QSize(*size)
    image = decode_qt(data, target=(size.width(), size.height()), pixel_limit=16 * 1024 * 1024)
    if image.isNull():
        return b''
    image = image.scaled(size, qt.Qt.AspectRatioMode.KeepAspectRatio, qt.Qt.TransformationMode.SmoothTransformation)
    output = qt.QBuffer()
    output.open(qt.QIODevice.OpenModeFlag.WriteOnly)
    image.save(output, 'PNG')
    return bytes(output.data())


class RasterDecodeError(ValueError):
    def __init__(self, qt_error, pillow_error):
        super().__init__(f'Qt: {qt_error}. Pillow: {pillow_error}.')
        self.qt_error = qt_error
        self.pillow_error = pillow_error


def decode_qt(data, **options):
    """Adapt the shared raster entry point to desktop Qt."""
    from .pipeline import decode_raster
    return decode_raster(data, backend=qt_image, **options)


def qt_image(data, *, target=None, pixel_limit=None, resize_above=None, explain=False):
    """Return an owned QImage using the shared raster policy."""
    from . import pipeline as raster

    def native():
        buffer = qt.QBuffer()
        buffer.setData(qt.QByteArray(data))
        buffer.open(qt.QIODevice.OpenModeFlag.ReadOnly)
        reader = qt.QImageReader(buffer)
        dimensions = reader.size()
        pixels = dimensions.width() * dimensions.height()
        if pixel_limit and (not dimensions.isValid() or pixels > pixel_limit):
            raise ImageDimensionsError('Image exceeds decode dimensions.')
        active_target = target if not resize_above or pixels > resize_above else None
        if active_target and dimensions.isValid():
            oriented_target = qt.QSize(*active_target)
            encoded_target = qt.QSize(*active_target[::-1]) if image_orientation(data) >= 5 else oriented_target
            if dimensions.width() > encoded_target.width() or dimensions.height() > encoded_target.height():
                reader.setScaledSize(dimensions.scaled(encoded_target, qt.Qt.AspectRatioMode.KeepAspectRatio))
        image = read_oriented(reader, data)
        if image.isNull():
            raise ValueError(reader.errorString() or 'This image could not be displayed')
        if active_target and (image.width() > active_target[0] or image.height() > active_target[1]):
            image = image.scaled(qt.QSize(*active_target), qt.Qt.AspectRatioMode.KeepAspectRatio,
                                 qt.Qt.TransformationMode.SmoothTransformation)
        return image

    def portable():
        active_target = target
        if resize_above:
            from .validation import raster_header
            try:
                header = raster_header(data)
            except ValueError:
                pass
            else:
                if header.width * header.height <= resize_above:
                    active_target = None
        return _pillow_qimage(data, active_target, pixel_limit)

    decoders = {'Qt': native, 'Pillow': portable}
    preferences = ('Qt',) if raster.USE_PLATFORM_IMAGE_DECODER else ('Pillow', 'Qt')
    errors = {}
    for codec in preferences:
        try:
            return decoders[codec]()
        except ImageDimensionsError as error:
            errors[codec] = str(error)
            break
        except (ImportError, OSError, ValueError) as error:
            errors[codec] = str(error)
    if explain:
        raise RasterDecodeError(errors.get('Qt', 'Unavailable'), errors.get('Pillow', 'Disabled'))
    return qt.QImage()


def _pillow_qimage(data, target, pixel_limit):
    from .pipeline import pillow_frame

    with pillow_frame(data, target=target, pixel_limit=pixel_limit) as frame:
        profile = frame.info.get('icc_profile') if frame.mode in ('RGB', 'RGBA') else None
        with frame.convert('RGBA') as rgba:
            image = qt.QImage(rgba.tobytes(), rgba.width, rgba.height, rgba.width * 4,
                              qt.QImage.Format.Format_RGBA8888).copy()
        if image.isNull():
            raise ValueError('Could not allocate an image.')
        if profile:
            color_space = qt.QColorSpace.fromIccProfile(profile)
            if color_space.isValid():
                image.setColorSpace(color_space)
        return image
