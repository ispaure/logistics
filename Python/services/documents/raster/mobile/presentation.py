"""Install Logistics' still-image pipeline at its mobile toolkit boundary."""

from functools import lru_cache

from services.skins import media
from .. import pipeline as raster


def apple_picture(image=None):
    from commonUtils.ui.native.apple_raster import apple_picture as make_picture
    return make_picture(image, use_uikit_view=raster.USE_UIKIT_IMAGE_VIEW)


def display_image(source, role):
    treatment = media.current().for_role(role)
    if source is None or treatment == media.TREATMENTS['original']:
        return source
    from io import BytesIO
    from PIL import Image
    from toga import Image as TogaImage

    try:
        with Image.open(BytesIO(source.data)) as pixels, BytesIO() as output:
            pixels.thumbnail((2560, 2560))
            media.paint(pixels, treatment).save(output, format='PNG')
            return TogaImage(src=output.getvalue())
    except (AttributeError, OSError, ValueError):
        return source


class _MediaImage:
    def __init__(self, *args, role='image', **kwargs):
        self._media_role = role
        self._appearance = media.current().for_role(role)
        super().__init__(*args, **kwargs)
        media.follow(self, _MediaImage._refresh_media)

    @property
    def image(self):
        return self._image

    @image.setter
    def image(self, source):
        # Keep the original available to readers, accessibility and output.
        from toga import Image
        self._image = source if source is None or isinstance(source, Image) else Image(src=source)
        self._impl.set_image(display_image(self._image, self._media_role))
        self.refresh()

    def _show_media(self):
        image = display_image(self._image, self._media_role)
        picture = getattr(self._impl, 'picture', None)
        if picture is not None:
            self._impl.hide_magnifier()
            picture.image = image._impl.native if image is not None else None
        else:
            self._impl.set_image(image)

    def _refresh_media(self):
        treatment = media.current().for_role(self._media_role)
        if treatment != self._appearance:
            self._appearance = treatment
            if self._image is not None:
                self._show_media()


@lru_cache(maxsize=None)
def _picture_class(canvas):
    if canvas:
        from commonUtils.ui.native.image_canvas import ImageCanvas

        class SkinnedCanvas(_MediaImage, ImageCanvas):
            def dispose(self):
                media.unfollow(self)
                super().dispose()

        return SkinnedCanvas
    from toga import ImageView

    class SkinnedPicture(_MediaImage, ImageView):
        pass

    return SkinnedPicture


def media_picture(*args, **kwargs):
    return _picture_class(False)(*args, **kwargs)


def media_canvas(*args, **kwargs):
    return _picture_class(True)(*args, **kwargs)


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
