"""Shared media treatment recipes. Source pixels and exports remain owned by callers."""

from dataclasses import dataclass
import logging
from weakref import WeakKeyDictionary


@dataclass(frozen=True)
class Treatment:
    saturation: float = 1.0
    contrast: float = 1.0
    opacity: float = 1.0

    def css(self):
        return (f'filter:var(--media-base-filter, saturate(1)) saturate({self.saturation}) '
                f'contrast({self.contrast});opacity:{self.opacity}')


TREATMENTS = {
    'original': Treatment(),
    'softened': Treatment(saturation=.75, contrast=.94, opacity=.8),
    'grayscale': Treatment(saturation=0),
}
TREATMENT_LABELS = {'original': 'Original', 'softened': 'Softened', 'grayscale': 'Grayscale'}
MEDIA_ROLES = ('thumbnail', 'image', 'video')


@dataclass(frozen=True)
class MediaPreferences:
    thumbnail: str = 'original'
    image: str = 'original'
    video: str = 'original'

    def __post_init__(self):
        if any(getattr(self, role) not in TREATMENTS for role in MEDIA_ROLES):
            raise ValueError('Unknown media appearance.')

    def for_role(self, role):
        return TREATMENTS[getattr(self, role)]

    @classmethod
    def read(cls, get):
        choices = (get(f'media_{role}_str', 'original') for role in MEDIA_ROLES)
        return cls(*(value if value in TREATMENTS else 'original' for value in choices))


_current = MediaPreferences()
_views = WeakKeyDictionary()


def current():
    return _current


def configure(preferences):
    global _current
    if preferences == _current:
        return
    _current = preferences
    for view, refresh in list(_views.items()):
        try:
            refresh(view)
        except RuntimeError:
            # A widget can be retired by a native callback during a refresh.
            logging.getLogger(__name__).debug('A media view could not refresh.')


def follow(view, refresh):
    """Refresh a living display on changes. Pass an unbound callback."""
    _views[view] = refresh


def unfollow(view):
    _views.pop(view, None)


def paint(image, treatment):
    """Return a display copy with its own alpha, leaving the decoded image alone."""
    if treatment == TREATMENTS['original']:
        return image
    from PIL import ImageEnhance

    rgba = image.convert('RGBA')
    alpha = rgba.getchannel('A')
    rgb = rgba.convert('RGB')
    if treatment.saturation != 1:
        rgb = ImageEnhance.Color(rgb).enhance(treatment.saturation)
    if treatment.contrast != 1:
        rgb = ImageEnhance.Contrast(rgb).enhance(treatment.contrast)
    if treatment.opacity != 1:
        alpha = alpha.point(lambda value: round(value * treatment.opacity))
    rgb.putalpha(alpha)
    return rgb
