"""Slate color roles for desktop and mobile. User accents are resolved by the palette owner."""

DEFAULT_ACCENT = (221, 60)
DEFAULT_ACCENT_COLOR = '#3363cc'
MOBILE_DARK_ACCENT_COLOR = '#86aaff'
FILE_ICON_BLUE = '#315ea8'

LIGHT = dict(window='#f0f2f6', surface='#fafbfc', alternate='#f5f7fa',
             text='#202838', muted='#606b7c', border='#c5cedb', primary=DEFAULT_ACCENT_COLOR, accent=DEFAULT_ACCENT_COLOR, hover='#e3eaf7')
DARK = dict(window='#23262c', surface='#2d3035', alternate='#34373c',
            text='#eef1f7', muted='#a6b0c0', border='#52555a', primary=DEFAULT_ACCENT_COLOR, accent=DEFAULT_ACCENT_COLOR, hover='#3d4045')
LIGHT.update(control_border='#7b8493', destructive='#c62828')
DARK.update(control_border='#858c99', destructive='#ff8a80')
LIGHT.update(reading_active='#245bab', reading_complete='#1c6b43')
DARK.update(reading_active='#8cb8ff', reading_complete='#8cd3a9')
for colors in (LIGHT, DARK):
    colors.update(destructive_fill='#d32f2f', on_destructive='#ffffff')
LIGHT.update(tree_guide='#a8b2c1')
DARK.update(tree_guide='#737f90')

# Blue/orange plus open/closed lock shapes keep folder states distinguishable
# with red-green colour deficiencies. Both roles follow native appearance.
from services.folders.appearance import LOCK_LIGHT, LOCK_DARK
LIGHT.update(LOCK_LIGHT)
DARK.update(LOCK_DARK)
LIGHT['file_icon'] = FILE_ICON_BLUE
DARK['file_icon'] = LOCK_DARK['folder_unlocked']


# Chat uses neutral layers like the conversation drawer, independent of Slate's
# blue tint elsewhere. Keep a light counterpart and dynamic platform colours.
LIGHT.update(chat_background='#ffffff', chat_panel='#f7f7f7', chat_selected='#e9e9e9',
             chat_input='#f0f0f0', chat_bubble='#e9e9e9', chat_primary='#202020', chat_on_primary='#ffffff')
DARK.update(chat_background='#000000', chat_panel='#141414', chat_selected='#222222',
            chat_input='#141414', chat_bubble='#353535', chat_primary='#f3f3f3', chat_on_primary='#111111')


# Grouped settings share the surrounding app palette at every appearance.
for colors in (LIGHT, DARK):
    colors.update(settings_background=colors['window'], settings_group=colors['surface'],
                  settings_separator=colors['border'])

MOBILE_LIGHT = dict(LIGHT, chat_background=LIGHT['window'])
MOBILE_DARK = dict(DARK, window='#0e1013', surface='#191c21', alternate='#22262c',
                   chat_background='#0b0d10', accent=MOBILE_DARK_ACCENT_COLOR, primary=MOBILE_DARK_ACCENT_COLOR)
MOBILE_DARK.update(settings_background=MOBILE_DARK['window'], settings_group=MOBILE_DARK['surface'])
