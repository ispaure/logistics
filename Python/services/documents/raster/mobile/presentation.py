"""Install Logistics' still-image pipeline at its mobile toolkit boundary."""

from functools import lru_cache

from .. import pipeline as raster


def apple_picture(image=None):
    from commonUtils.ui.native.apple_raster import apple_picture as make_picture
    return make_picture(image, use_uikit_view=raster.USE_UIKIT_IMAGE_VIEW)


@lru_cache(maxsize=2)
def install(backend):
    """Route still-image sources that reach Toga directly through the same decoder."""
    if backend.startswith('toga_iOS.'):
        from commonUtils.ui.native.apple_raster import install_apple_views
        from toga_iOS import images

        install_apple_views(use_uikit_view=raster.USE_UIKIT_IMAGE_VIEW)
    elif backend.startswith('toga_android.'):
        from toga_android import images
    else:
        return

    original_init = images.Image.__init__
    image_backend = images.Image.__module__

    def initialize(impl, interface, data=None, raw=None):
        if data:
            try:
                raw = raster.decode_raster(data, backend=image_backend)._impl.native
            except (AttributeError, ImportError, OSError, ValueError):
                # Toolkit assets and platform-specific encoded formats still
                # use the factory's usual decoding and error contract.
                pass
            else:
                return original_init(impl, interface, raw=raw)
        return original_init(impl, interface, data=data, raw=raw)

    images.Image.__init__ = initialize
