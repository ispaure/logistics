"""Transfer premultiplied RGBA from the mobile bridge to platform pixel storage."""

from ctypes import CDLL, POINTER, byref, c_bool, c_char_p, c_int, c_size_t, c_uint, c_void_p, string_at
from functools import lru_cache


@lru_cache(maxsize=2)
def raster_bridge(android):
    library = CDLL('liblogisticscloud.so' if android else None)
    decode = library.LogisticsRasterRGBA
    decode.argtypes = [c_char_p, c_size_t, c_int, c_int, POINTER(c_int), POINTER(c_int)]
    decode.restype = c_void_p
    free = library.LogisticsCloudFree
    free.argtypes = [c_void_p]
    free.restype = None
    return decode, free


def needs_platform_color(data):
    """Keep native color management for explicitly tagged or high-bit-depth files."""
    if data.startswith(b'\xff\xd8'):
        offset = 2
        while offset + 4 <= len(data) and data[offset] == 255:
            marker = data[offset + 1]
            if marker in (0xDA, 0xD9):
                break
            if marker == 255:
                offset += 1
                continue
            length = int.from_bytes(data[offset + 2:offset + 4], 'big')
            if length < 2:
                break
            if marker == 0xE2 and data.startswith(b'ICC_PROFILE\0', offset + 4):
                return True
            offset += 2 + length
    elif data.startswith(b'\x89PNG\r\n\x1a\n'):
        if len(data) > 24 and data[24] > 8:
            return True
        offset = 8
        while offset + 12 <= len(data):
            kind = data[offset + 4:offset + 8]
            if kind == b'IDAT':
                break
            if kind in (b'iCCP', b'cHRM', b'gAMA', b'cICP'):
                return True
            offset += 12 + int.from_bytes(data[offset:offset + 4], 'big')
    elif data[:4] == b'RIFF' and data[8:16] == b'WEBPVP8X':
        return len(data) > 20 and bool(data[20] & 0x20)
    return False


def portable_native_image(data, target, *, android):
    """Return a platform image, transferring the pixel allocation on iOS."""
    decode, free = raster_bridge(android)
    width, height = c_int(), c_int()
    pointer = decode(data, len(data), *target, byref(width), byref(height))
    if not pointer:
        raise ValueError('The shared raster decoder could not open this image.')
    width, height = width.value, height.value
    if android:
        try:
            from android.graphics import Bitmap
            from java.nio import ByteBuffer

            bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
            bitmap.copyPixelsFromBuffer(ByteBuffer.wrap(string_at(pointer, width * height * 4)))
            return bitmap
        finally:
            free(pointer)
    return apple_rgba(pointer, width, height, free)


@lru_cache(maxsize=1)
def apple_graphics():
    from rubicon.objc.runtime import load_library

    graphics = load_library('CoreGraphics')
    core = load_library('CoreFoundation')
    graphics.CGDataProviderCreateWithCFData.argtypes = [c_void_p]
    graphics.CGDataProviderCreateWithCFData.restype = c_void_p
    graphics.CGColorSpaceCreateWithName.argtypes = [c_void_p]
    graphics.CGColorSpaceCreateWithName.restype = c_void_p
    graphics.CGImageCreate.argtypes = [c_size_t, c_size_t, c_size_t, c_size_t, c_size_t,
                                     c_void_p, c_uint, c_void_p, c_void_p, c_bool, c_int]
    graphics.CGImageCreate.restype = c_void_p
    core.CFRelease.argtypes = [c_void_p]
    core.CFRelease.restype = None
    return graphics, core.CFRelease, c_void_p.in_dll(graphics, 'kCGColorSpaceSRGB')


def apple_rgba(pointer, width, height, free):
    provider = space = image = None
    try:
        from toga_iOS.libs import NSData, UIImage
        graphics, release, srgb = apple_graphics()
        pixels = NSData.alloc().initWithBytesNoCopy(pointer, length=width * height * 4, freeWhenDone=True)
        if pixels is None:
            raise ValueError('Cannot retain the decoded pixels.')
        pointer = None  # NSData now owns the malloc allocation.
        provider = graphics.CGDataProviderCreateWithCFData(pixels.ptr)
        space = graphics.CGColorSpaceCreateWithName(srgb)
        if provider and space:
            # CGImageAlphaPremultipliedLast, big-endian byte order = RGBA.
            image = graphics.CGImageCreate(width, height, 8, 32, width * 4, space,
                                           (4 << 12) | 1, provider, None, True, 0)
        if not image:
            raise ValueError('Cannot create a drawable bitmap.')
        return UIImage.imageWithCGImage(c_void_p(image))
    finally:
        for value in (image, space, provider):
            if value:
                release(value)
        if pointer:
            free(pointer)
