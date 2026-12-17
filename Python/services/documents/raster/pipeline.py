"""Select the raster decoder independently of the display surface."""

import os

from commonUtils.formats.image_frames import pillow_frame

# Read once at startup so a single process uses a consistent policy.
USE_PLATFORM_IMAGE_DECODER = os.environ.get('LOGISTICS_USE_PLATFORM_IMAGE_DECODER') == '1'
USE_UIKIT_IMAGE_VIEW = os.environ.get('LOGISTICS_USE_UIKIT_IMAGE_VIEW') == '1'

IMAGE_EXTENSIONS = frozenset({
    '.bmp', '.gif', '.jpeg', '.jpg', '.png', '.tga', '.tif', '.tiff', '.webp',
})


def apply_mobile_preferences(values):
    global USE_PLATFORM_IMAGE_DECODER, USE_UIKIT_IMAGE_VIEW
    USE_PLATFORM_IMAGE_DECODER = (os.environ.get('LOGISTICS_USE_PLATFORM_IMAGE_DECODER') == '1'
                                  or values.get('platform_image_decoder') == 'true')
    USE_UIKIT_IMAGE_VIEW = (os.environ.get('LOGISTICS_USE_UIKIT_IMAGE_VIEW') == '1'
                            or values.get('uikit_image_view') == 'true')

def decode_raster(data, *, backend, size=None, target=None, pixel_limit=None,
                  resize_above=None, explain=False):
    """Decode one still frame for a Qt, Toga or Pillow caller.

    `size` and `target` are oriented pixel sizes. A target bounds the displayed
    frame. Document readers and previews retain their own source-size limits.
    """
    if callable(backend):
        return backend(data, target=target, pixel_limit=pixel_limit, resize_above=resize_above,
                       explain=explain)
    if backend == 'pillow':
        return pillow_frame(data, target=target, pixel_limit=pixel_limit)
    if backend == 'png':
        return raster_png(data, target)
    from .mobile.decoding import mobile_image
    if size is None:
        from .validation import image_dimensions
        size = image_dimensions(data, bounded=False, allow_animated_webp=True)
    return mobile_image(data, size, target or size, backend)


def raster_png(data, target):
    from commonUtils.runtime.platform import OS, get_os
    platform = get_os()
    if platform in (OS.IOS, OS.ANDROID):
        from toga.platform import get_factory
        return decode_raster(data, backend=get_factory().Image.__module__, target=target).data
    from io import BytesIO
    with pillow_frame(data, target=target) as frame, BytesIO() as output:
        with frame.convert('RGBA') as rgba:
            rgba.save(output, 'PNG')
        return output.getvalue()


def web_raster(data):
    """Normalize a bounded still attachment to a browser-safe PNG."""
    return 'image/png', decode_raster(data, backend='png', target=(1200, 1200))
