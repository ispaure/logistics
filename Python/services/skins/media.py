"""Shared media treatment recipes. Source pixels and exports remain owned by callers."""

from dataclasses import dataclass, replace
import logging
from weakref import WeakKeyDictionary

from .profile import Profile


@dataclass(frozen=True)
class Treatment:
    saturation: float = 1.0
    contrast: float = 1.0
    opacity: float = 1.0
    paper: bool = False

    def css(self):
        paper_filter = ' url(#logistics-paper)' if self.paper else ''
        return (f'filter:var(--media-base-filter, saturate(1)) saturate({self.saturation}) '
                f'contrast({self.contrast}){paper_filter};opacity:{self.opacity}')


TREATMENTS = {
    'skin': Treatment(),
    'original': Treatment(),
    'softened': Treatment(saturation=.75, contrast=.94, opacity=.8),
    'grayscale': Treatment(saturation=0),
}
TREATMENT_LABELS = {'skin': 'Follow skin', 'original': 'Original', 'softened': 'Softened', 'grayscale': 'Grayscale'}
MEDIA_ROLES = ('thumbnail', 'image', 'video')
DEFAULT = TREATMENTS['original']


@dataclass(frozen=True)
class MediaPreferences:
    thumbnail: str = 'skin'
    image: str = 'skin'
    video: str = 'skin'
    profile: Profile = Profile()

    def __post_init__(self):
        if any(getattr(self, role) not in TREATMENTS for role in MEDIA_ROLES):
            raise ValueError('Unknown media appearance.')

    def for_role(self, role):
        choice = getattr(self, role)
        treatment = TREATMENTS[choice]
        if choice == 'skin' and self.profile.high_contrast and not self.profile.simulate and role != 'video':
            treatment = Treatment(saturation=.73)
        if self.profile.simulate:
            saturation = .39 if role == 'thumbnail' else .59
            treatment = replace(treatment, saturation=treatment.saturation * saturation,
                                contrast=treatment.contrast * .89, paper=True)
        return treatment

    @classmethod
    def read(cls, get, *, legacy_contrast=False):
        choices = (get(f'media_{role}_str', 'skin') for role in MEDIA_ROLES)
        return cls(*(value if value in TREATMENTS else 'skin' for value in choices),
                   profile=Profile.read(get, legacy_contrast=legacy_contrast))

    @classmethod
    def mobile(cls, values):
        return cls.read(values.get, legacy_contrast=values.get('android_eink') == 'true')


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
    try:
        _views.pop(view, None)
    except TypeError:
        # Generic retirement also accepts view adapters that cannot subscribe.
        pass


def paint(image, treatment):
    """Return a display copy with its own alpha, leaving the decoded image alone."""
    if treatment == DEFAULT:
        return image
    from PIL import ImageEnhance

    rgba = image.convert('RGBA')
    alpha = rgba.getchannel('A')
    rgb = rgba.convert('RGB')
    if treatment.saturation != 1:
        rgb = ImageEnhance.Color(rgb).enhance(treatment.saturation)
    if treatment.contrast != 1:
        rgb = ImageEnhance.Contrast(rgb).enhance(treatment.contrast)
    if treatment.paper:
        from .paper import grain
        rgb = grain(rgb)
    if treatment.opacity != 1:
        alpha = alpha.point(lambda value: round(value * treatment.opacity))
    rgb.putalpha(alpha)
    return rgb
