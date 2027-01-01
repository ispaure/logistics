"""Apply skin rules to the displayed DOM without editing its source content."""

import json

from .media import MEDIA_ROLES, TREATMENTS, current


_STYLE = 'logistics-media-appearance'
_SELECTORS = {
    'thumbnail': '[data-media-role="thumbnail"]',
    'image': 'img:not([data-media-role]):not([role="presentation"]), svg image, [data-media-role="image"]',
    'video': 'video, [data-media-role="video"]',
}


def stylesheet(preferences=None):
    preferences = preferences or current()
    rules = []
    for role in MEDIA_ROLES:
        treatment = preferences.for_role(role)
        if treatment != TREATMENTS['original']:
            rules.append(f'{_SELECTORS[role]}{{{treatment.css()}}}')
    return '\n'.join(rules)


def update_script():
    """Reapply the same style without reloading or disturbing page position."""
    preferences = current()
    css = json.dumps(stylesheet(preferences))
    canvas = json.dumps({role: dict(saturation=item.saturation, contrast=item.contrast, opacity=item.opacity)
                         for role in MEDIA_ROLES if (item := preferences.for_role(role)) != TREATMENTS['original']})
    return (f'(()=>{{const id={json.dumps(_STYLE)},css={css},canvas={canvas};'
            'window.logisticsMedia=canvas;'
            'window.dispatchEvent(new Event("logistics-media-appearance"));'
            'const old=document.getElementById(id);if(!css){old?.remove();return;}'
            'const style=old||document.createElement("style");style.id=id;'
            'if(style.textContent!==css)style.textContent=css;'
            'if(!old)(document.head||document.documentElement).appendChild(style);})()')
