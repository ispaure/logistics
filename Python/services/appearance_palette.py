"""Logistics Slate roles, independent of Qt and native widget imports.

Matches the desktop Slate defaults (including its 6% blue dark tint). Light
cards use a near-white surface so large mobile screens avoid a stark white fill.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.skins.slate import (
    DARK as DARK,
    DEFAULT_ACCENT as DEFAULT_ACCENT,
    DEFAULT_ACCENT_COLOR as DEFAULT_ACCENT_COLOR,
    FILE_ICON_BLUE as FILE_ICON_BLUE,
    LIGHT as LIGHT,
    MOBILE_DARK as MOBILE_DARK,
    MOBILE_DARK_ACCENT_COLOR as MOBILE_DARK_ACCENT_COLOR,
    MOBILE_LIGHT as MOBILE_LIGHT,
)


from commonUtils.ui.appearance.colors import argb as argb



def validate_accent(hue, saturation):
    import math
    try:
        hue, saturation = float(hue), float(saturation)
    except (TypeError, ValueError):
        raise ValueError('Invalid accent color.') from None
    if not (math.isfinite(hue) and math.isfinite(saturation)
            and 0 <= hue <= 359 and 0 <= saturation <= 100):
        raise ValueError('Invalid accent color.')
    return hue, saturation


def accent_colors(hue=DEFAULT_ACCENT[0], saturation=DEFAULT_ACCENT[1], *, mobile=False):
    """Resolve the accents for light and dark appearance."""
    import colorsys
    hue, saturation = validate_accent(hue, saturation)
    if (hue, saturation) == DEFAULT_ACCENT:
        return DEFAULT_ACCENT_COLOR, MOBILE_DARK_ACCENT_COLOR if mobile else DEFAULT_ACCENT_COLOR
    rgb = colorsys.hls_to_rgb(hue / 360, .5, saturation / 100)
    color = '#' + ''.join(f'{round(channel * 255):02x}' for channel in rgb)
    return color, color


def notes_selection_color(accent, surface):
    """Tint the Notes selection surface with 16% of the Settings accent."""
    colors = [bytes.fromhex(value[1:]) for value in (accent, surface)]
    return '#' + bytes(round(a * .16 + b * .84) for a, b in zip(*colors)).hex()


for colors in (LIGHT, DARK, MOBILE_LIGHT, MOBILE_DARK):
    colors['notes_selection'] = notes_selection_color(colors['accent'], colors['surface'])


def set_accent(hue=DEFAULT_ACCENT[0], saturation=DEFAULT_ACCENT[1]):
    """Change only accent roles; semantic artwork and lock colors are independent."""
    hue, saturation = validate_accent(hue, saturation)
    light, dark = accent_colors(hue, saturation)
    _, mobile_dark = accent_colors(hue, saturation, mobile=True)
    for colors, color in ((LIGHT, light), (DARK, dark), (MOBILE_LIGHT, light), (MOBILE_DARK, mobile_dark)):
        colors['accent'] = color
        colors['primary'] = color
        colors['notes_selection'] = notes_selection_color(color, colors['surface'])

def css_variables(mode='system', *, mobile=False):
    if mode not in ('system', 'light', 'dark'):
        raise ValueError('Unknown appearance mode.')
    light, dark = (MOBILE_LIGHT, MOBILE_DARK) if mobile else (LIGHT, DARK)
    def variables(colors):
        return ';'.join(f'--{key}:{value}' for key, value in colors.items())
    base = (':root{color-scheme:' + ('light dark' if mode == 'system' else mode) + ';'
            + variables(dark if mode == 'dark' else light) + '}')
    return base + ('@media(prefers-color-scheme:dark){:root{' + variables(dark) + '}}'
                   if mode == 'system' else '')


def themed_chapter(content, mode, *, mobile=False):
    """Style the sanitized chapter without changing its offline content policy."""
    if mode not in ('system', 'light', 'dark'):
        return content
    return content.replace('</style>', css_variables(mode, mobile=mobile)
        + 'html,body{background:var(--window);color:var(--text)}</style>', 1)


EINK = dict(window='#ffffff', surface='#ffffff', alternate='#ffffff',
            text='#000000', muted='#000000', border='#000000',
            primary='#000000', accent='#000000', hover='#ffffff')
EINK.update(notes_selection=EINK['hover'], file_icon='#000000', folder='#000000', folder_unlocked='#000000', folder_locked='#000000')
EINK.update(settings_background='#ffffff', settings_group='#ffffff', settings_separator='#000000')
EINK.update(control_border='#000000', destructive='#000000')
EINK.update(destructive_fill='#000000', on_destructive='#ffffff')
EINK.update(selection='#000000', on_selection='#ffffff', progress_track='#767676')
EINK.update(tree_guide='#000000')
_eink_enabled = False


def set_eink_enabled(enabled):
    global _eink_enabled
    _eink_enabled = bool(enabled)


def eink_enabled():
    return _eink_enabled
