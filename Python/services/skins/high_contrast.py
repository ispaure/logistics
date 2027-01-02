"""Semantic colors and shared web control rules for High Contrast."""

from functools import lru_cache

from .slate import MOBILE_DARK, MOBILE_LIGHT


def _colors(base, *, paper, ink, muted, border, destructive, dark):
    fill, inverse = ('#ffffff', '#000000') if dark else ('#000000', '#ffffff')
    return {
        **base, 'window': paper, 'surface': paper, 'alternate': paper, 'hover': paper,
        'text': ink, 'muted': muted, 'border': border, 'control_border': fill,
        'primary': fill, 'accent': ink, 'focus': ink, 'selection': fill,
        'on_selection': inverse, 'notes_selection': paper,
        'button_ink': fill, 'button_paper': paper, 'progress_track': border,
        'settings_background': paper, 'settings_group': paper, 'settings_separator': border,
        'chat_background': paper, 'chat_panel': paper, 'chat_selected': paper,
        'chat_input': paper, 'chat_bubble': paper, 'chat_primary': fill, 'chat_on_primary': inverse,
        'destructive': destructive, 'destructive_fill': destructive, 'on_destructive': paper,
        'reading_active': ink, 'reading_complete': ink, 'tree_guide': muted,
        'file_icon': ink, 'folder': ink, 'folder_unlocked': ink, 'folder_locked': destructive,
    }


def _light(paper):
    return _colors(MOBILE_LIGHT, paper=paper, ink='#121311', muted='#494b45',
                   border='#52544d', destructive='#941f1b', dark=False)


def _dark(paper):
    return _colors(MOBILE_DARK, paper=paper, ink='#f4f3ed', muted='#b0b0a6',
                   border='#abaca0', destructive='#ffaaa5', dark=True)


CONTRAST = _light('#ffffff')
DARK_CONTRAST = _dark('#10110f')


@lru_cache(maxsize=32)
def _paper(tone, dark):
    endpoints = ('10110f', '232420', '3c3d37') if dark else ('bdbcb4', 'd9d8d1', 'faf9f3')
    lower, upper = endpoints[:2] if tone <= 50 else endpoints[1:]
    amount = tone / 50 if tone <= 50 else (tone - 50) / 50
    shade = '#' + ''.join(f'{round(a + (b - a) * amount):02x}'
                         for a, b in zip(bytes.fromhex(lower), bytes.fromhex(upper)))
    return _dark(shade) if dark else _light(shade)


def colors(profile, dark=False):
    if profile.simulate:
        return _paper(profile.tone, dark)
    return DARK_CONTRAST if dark else CONTRAST


def _variables(profile, dark):
    return ';'.join(f'--{role}:{value} !important' for role, value in colors(profile, dark).items())


def web_styles(profile, dark=None):
    if dark is None:
        palette = (f':root:root {{color-scheme:light!important;{_variables(profile, False)}}}'
                   '@media (prefers-color-scheme: dark) {'
                   f':root:root {{color-scheme:dark!important;{_variables(profile, True)}}}'
                   '}')
    else:
        scheme = 'dark' if dark else 'light'
        palette = f':root:root {{color-scheme:{scheme}!important;{_variables(profile, dark)}}}'
    return f"""
        {palette}
        html {{background-color:var(--window);color:var(--text);accent-color:var(--primary);
               scrollbar-color:var(--control_border) var(--alternate)}}
        html body {{color:var(--text)!important;background-color:var(--window)!important}}
        :where(a[href]) {{color:var(--accent);text-decoration:underline;text-underline-offset:.14em}}
        :is(button,input:not([type=file]),select,textarea,[role=button]):focus-visible {{
            outline:2px solid var(--focus)!important;outline-offset:1px;
        }}
        :root :is(button,select,input:not([type=range]):not([type=checkbox]):not([type=radio]),textarea) {{
            border:1px solid var(--control_border);box-shadow:none;
        }}
        :is(.ec-panel,.ec-view,dialog,.menu,[role=menu]) {{
            border-color:var(--control_border);box-shadow:none;
        }}
        :is(button.primary,button[aria-pressed=true],[role=tab][aria-selected=true]) {{
            color:var(--on_selection)!important;background-color:var(--selection)!important;
        }}
        :is(button,select,input,textarea):disabled {{opacity:.65!important}}
        ::selection {{background:var(--selection);color:var(--on_selection)}}
    """
