"""Mobile reader image acceptance over reusable bounded header probes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from sys import maxsize

from commonUtils.formats.image_headers import image_header, raster_header as _raster_header

MAX_IMAGE = 8 * 1024 * 1024
# Standalone image viewing on mobile has no byte or pixel cap. Decoders sample
# to the platform's draw ceiling instead (see services.documents.raster.mobile.decoding).
VIEWER_READ_LIMIT = maxsize


def webp_dimensions(data):
    header = image_header(data, max_bytes=MAX_IMAGE)
    if header.format != 'webp':
        raise ValueError('Invalid WebP page.')
    if header.animated:
        raise ValueError('Animated WebP images are not supported.')
    return header.width, header.height


def image_dimensions(data, *, bounded=True, allow_animated_webp=False):
    """Oriented dimensions; ``bounded=False`` accepts any byte and pixel size."""
    if not isinstance(data, bytes) or (bounded and len(data) > MAX_IMAGE):
        raise ValueError('Images are limited to 8 MiB.')
    header = raster_header(data)
    if header.format == 'webp' and header.animated and not allow_animated_webp:
        raise ValueError('Animated WebP images are not supported.')
    width, height = header.width, header.height
    if not 0 < width or not 0 < height:
        raise ValueError('Invalid image dimensions.')
    if bounded and (width > 8192 or height > 8192 or width * height > 16_000_000):
        raise ValueError('Page dimensions exceed the mobile 16-megapixel limit.')
    from .orientation import image_orientation
    return (height, width) if image_orientation(data) in (5, 6, 7, 8) else (width, height)



def raster_header(data):
    return _raster_header(data, max_bytes=len(data))
