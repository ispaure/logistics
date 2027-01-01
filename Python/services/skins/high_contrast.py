"""Semantic colors and shared web control rules for High Contrast."""

from .slate import MOBILE_LIGHT


def _colors(*, window, surface, alternate, hover):
    return {
        **MOBILE_LIGHT, 'window': window, 'surface': surface, 'alternate': alternate, 'hover': hover,
        'text': '#161817', 'muted': '#4d504e', 'border': '#525551', 'control_border': '#353934',
        'primary': '#252925', 'accent': '#174b72', 'focus': '#004f93', 'selection': '#252925',
        'on_selection': '#ffffff', 'notes_selection': '#c6d8e4',
        'button_ink': '#000000', 'button_paper': '#ffffff', 'progress_track': '#a0a49d',
        'settings_background': window, 'settings_group': surface, 'settings_separator': '#525551',
        'destructive': '#971c19', 'destructive_fill': '#971c19', 'on_destructive': '#ffffff',
        'reading_active': '#174b72', 'reading_complete': '#16552f', 'tree_guide': '#686c66',
        'file_icon': '#253a49', 'folder': '#253a49', 'folder_unlocked': '#16552f', 'folder_locked': '#971c19',
    }


CONTRAST = _colors(window='#ffffff', surface='#ffffff', alternate='#efefed', hover='#e3e6e3')
PAPER = _colors(window='#e8e7e0', surface='#efeee7', alternate='#deded7', hover='#d4d8d1')


def colors(profile):
    return PAPER if profile.simulate else CONTRAST


def web_styles(profile):
    variables = ';'.join(f'--{role}:{value} !important' for role, value in colors(profile).items())
    return f'''
        :root:root {{color-scheme:light!important;{variables}}}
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
    '''
