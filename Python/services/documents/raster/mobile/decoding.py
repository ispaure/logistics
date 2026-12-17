"""Sampled orientation-aware decoding for transient still images."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from math import ceil, sqrt

# Android's hardware canvas refuses bitmaps above 100 MB (ARGB_8888: 4 bytes per
# pixel). Viewing has no image size limit; only Android's decoded copy is sampled.
ANDROID_DRAW_PIXELS = 100 * 1024 * 1024 // 4
# Large Android frames use the sampled bitmap decoder and skip the RGBA copy
# through the Java heap. Individual decoded images still use the draw ceiling.
ANDROID_BRIDGE_PIXELS = 12 * 1024 * 1024


def viewer_target(size, backend):
    """Full-resolution target, reduced on Android only to fit its draw ceiling."""
    width, height = size
    if not backend.startswith('toga_android.') or width * height <= ANDROID_DRAW_PIXELS:
        return width, height
    # sample_size keeps each side below twice the target, so halve the side
    # that would exactly fill the ceiling.
    scale = sqrt(ANDROID_DRAW_PIXELS / (width * height)) / 2
    return max(1, int(width * scale)), max(1, int(height * scale))


def sample_size(source, target):
    """Largest power of two that keeps both decoded dimensions at draw resolution."""
    factor = 1
    # Ceil never drops below one before floating-point underflow. A 1px
    # target must stop at a source-sized factor, not overflow the native int.
    while (factor * 2 <= max(source)
           and all(ceil(value / (factor * 2)) >= needed for value, needed in zip(source, target))):
        factor *= 2
    return factor


def decode_page(data, size, target, backend):
    from ..pipeline import decode_raster
    return decode_raster(data, backend=backend, size=size, target=target)


def mobile_image(data, size, target, backend):
    import toga
    from .. import pipeline as raster

    if backend.startswith(('toga_iOS.', 'toga_android.')):
        from .portable import needs_platform_color, portable_native_image
        android = backend.startswith('toga_android.')
        can_copy_pixels = not android or size[0] * size[1] <= ANDROID_BRIDGE_PIXELS
        if can_copy_pixels and not raster.USE_PLATFORM_IMAGE_DECODER and not needs_platform_color(data):
            try:
                bitmap = portable_native_image(data, target, android=android)
            except (AttributeError, OSError, TypeError, ValueError):
                pass  # Older hosts and platform-specific codecs use the existing platform path.
            else:
                return toga.Image(src=bitmap)

    import toga
    if backend.startswith('toga_android.'):
        from android.graphics import BitmapFactory
        options = BitmapFactory.Options()
        options.inSampleSize = sample_size(size, target)
        bitmap = BitmapFactory.decodeByteArray(data, 0, len(data), options)
        if bitmap is None:
            raise ValueError('Cannot decode comic page.')
        from services.documents.raster.orientation import image_orientation
        orientation = image_orientation(data)
        if orientation != 1:
            from android.graphics import Bitmap, Matrix
            matrix = Matrix()
            # Android BitmapFactory returns encoded pixels, with no EXIF transform.
            rotations = {3: 180, 5: 90, 6: 90, 7: -90, 8: -90}
            matrix.setRotate(rotations.get(orientation, 0))
            if orientation in (2, 5, 7):
                matrix.postScale(-1, 1)
            elif orientation == 4:
                matrix.postScale(1, -1)
            oriented = Bitmap.createBitmap(bitmap, 0, 0, bitmap.getWidth(), bitmap.getHeight(), matrix, True)
            if oriented != bitmap:
                bitmap.recycle()
            bitmap = oriented
        return toga.Image(src=bitmap)
    if backend.startswith('toga_iOS.'):
        return _apple_thumbnail(data, min(max(size), max(target)))
    if backend.startswith('toga_dummy.'):
        from toga.platform import get_factory
        return toga.Image(src=get_factory().Image.RAW_TYPE(raster.pillow_frame(data, target=target)))
    return toga.Image(src=data)


def _apple_thumbnail(data, maximum):
    from ctypes import c_void_p, c_size_t
    from rubicon.objc import ObjCInstance, ns_from_py
    from rubicon.objc.runtime import load_library
    from toga_iOS.libs import NSData, UIImage
    import toga
    imageio = load_library('ImageIO')
    core = load_library('CoreFoundation')
    imageio.CGImageSourceCreateWithData.argtypes = [c_void_p, c_void_p]
    imageio.CGImageSourceCreateWithData.restype = c_void_p
    imageio.CGImageSourceCreateThumbnailAtIndex.argtypes = [c_void_p, c_size_t, c_void_p]
    imageio.CGImageSourceCreateThumbnailAtIndex.restype = c_void_p
    core.CFRelease.argtypes = [c_void_p]
    core.CFRelease.restype = None
    # Read the framework's actual CFString keys rather than assuming their value.
    # Rubicon's NSString proxies are unhashable; use their actual string values
    # as Python keys, then let ns_from_py build the native dictionary.
    options = ns_from_py({str(ObjCInstance(c_void_p.in_dll(imageio, key))): value for key, value in (
        ('kCGImageSourceCreateThumbnailFromImageAlways', True),
        ('kCGImageSourceCreateThumbnailWithTransform', True),
        ('kCGImageSourceThumbnailMaxPixelSize', int(maximum)),
        ('kCGImageSourceShouldCacheImmediately', True))})
    raw = NSData.dataWithBytes(data, length=len(data))
    source = imageio.CGImageSourceCreateWithData(raw.ptr, None)
    if not source:
        raise ValueError('Cannot read comic page.')
    thumbnail = None
    try:
        thumbnail = imageio.CGImageSourceCreateThumbnailAtIndex(source, 0, options.ptr)
        if not thumbnail:
            raise ValueError('Cannot decode comic page.')
        image = UIImage.imageWithCGImage(c_void_p(thumbnail))
        return toga.Image(src=image)
    finally:
        if thumbnail:
            core.CFRelease(thumbnail)
        core.CFRelease(source)
