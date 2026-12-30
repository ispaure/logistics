"""Named, compact controls using UIKit symbols and Android vector drawables."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.native.icons import IconRenderer, IconSpec
import toga
from toga.style import Pack
from .metrics import TOUCH_TARGET
from services.folders.appearance import TRANSFER_PATHS

# Paths use a shared 24-point grid. Keep the fallback readable on desktop/test hosts.
ICONS = {
    'favourite': ('heart', '♡', (((12, 21), (3, 12), (2, 8), (3, 4), (7, 3),
                                (10, 4), (12, 7), (14, 4), (17, 3), (21, 4),
                                (22, 8), (21, 12), (12, 21)),)),
    'archive': ('archivebox', '▤', (((3, 3), (21, 3), (21, 8), (3, 8), (3, 3)),
                                  ((5, 8), (5, 21), (19, 21), (19, 8)), ((10, 12), (14, 12)))),
    'folder_document': ('folder.badge.doc', '▱', (((3, 6), (9, 6), (11, 9), (21, 9), (21, 20), (3, 20), (3, 6)), ((12, 12), (18, 12), (18, 18), (12, 18), (12, 12)))),
    'folder_hub': ('folder', '▱', (((3, 6), (9, 6), (11, 9), (21, 9), (21, 20), (3, 20), (3, 6)),)),
    'books': ('books.vertical', '▥', (((3, 4), (8, 4), (8, 21), (3, 21), (3, 4)),
                                     ((10, 4), (15, 4), (15, 21), (10, 21), (10, 4)),
                                     ((17, 5), (21, 4), (24, 20), (20, 21), (17, 5)))),
    'group': ('list.bullet.indent', '⑂', (
        ((4, 2), (10, 2), (10, 8), (4, 8), (4, 2)),
        ((7, 8), (7, 20), (15, 20)), ((7, 12), (15, 12)),
        ((15, 9), (21, 9), (21, 15), (15, 15), (15, 9)),
        ((15, 17), (21, 17), (21, 23), (15, 23), (15, 17)))),
    'storage_remote': ('cloud', '☁', (((6, 18), (3, 17), (2, 14), (3, 11), (6, 10), (7, 6), (11, 4), (15, 5), (17, 9), (20, 10), (22, 13), (21, 17), (18, 18), (6, 18)),)),
    'storage_drive': ('externaldrive', '▤', TRANSFER_PATHS['storage_drive']),
    'upload': ('icloud.and.arrow.up', '↑', TRANSFER_PATHS['upload']),
    'copy_to': ('doc.on.doc', '⧉', TRANSFER_PATHS['copy_to']),
    'compare_folders': ('arrow.left.arrow.right', '⇄', TRANSFER_PATHS['compare_folders']),
    'storage_external': ('externaldrive.badge.plus', '⊞', (((5, 4), (18, 4), (21, 13), (3, 13), (5, 4)),
        ((3, 13), (3, 19), (12, 19)), ((18, 15), (18, 22)), ((14.5, 18.5), (21.5, 18.5)))),
    'storage_local': ('internaldrive', '▣', (((5, 5), (19, 5), (22, 15), (22, 20), (2, 20), (2, 15), (5, 5)), ((2, 15), (22, 15)), ((16, 18), (19, 18)))),
    'storage_crypt': ('lock', '⚿', (((5, 10), (19, 10), (19, 21), (5, 21), (5, 10)), ((8, 10), (8, 6), (9, 3), (15, 3), (16, 6), (16, 10)), ((12, 14), (12, 17)))),
    'storage_unlocked': ('lock.open', '🔓', (((5, 10), (19, 10), (19, 21), (5, 21), (5, 10)), ((8, 10), (8, 6), (9, 3), (15, 3), (16, 6)), ((12, 14), (12, 17)))),
    'move_file': ('arrow.right.to.line', '→', (
        ((3, 6), (9, 6), (11, 9), (21, 9), (21, 20), (3, 20), (3, 6)),
        ((8, 14), (16, 14)), ((13, 11), (16, 14), (13, 17)))),
    'duplicate_file': ('doc.on.doc', '▣', (
        ((8, 8), (19, 8), (19, 22), (8, 22), (8, 8)),
        ((15, 5), (15, 2), (3, 2), (3, 17), (5, 17)))),
    'send_file': ('square.and.arrow.up', '↑', (
        ((4, 10), (4, 21), (20, 21), (20, 10)), ((12, 15), (12, 2)), ((7, 7), (12, 2), (17, 7)))),
    'trash_file': ('trash', '⌫', (
        ((3, 6), (21, 6)), ((9, 6), (9, 3), (15, 3), (15, 6)),
        ((5, 6), (7, 21), (17, 21), (19, 6)), ((10, 10), (10, 17)), ((14, 10), (14, 17)))),
    'transfers': ('arrow.up.arrow.down', '⇅', (
        ((8, 20), (8, 4)), ((4, 8), (8, 4), (12, 8)),
        ((16, 4), (16, 20)), ((12, 16), (16, 20), (20, 16)))),
    'done': ('checkmark', '✓', (((5, 12), (10, 17), (20, 7)),)),
    'add': ('plus', '+', (((5, 12), (19, 12)), ((12, 5), (12, 19)))),
    'back': ('chevron.left', '‹', (((15, 5), (8, 12), (15, 19)),)),
    'forward': ('chevron.right', '›', (((9, 5), (16, 12), (9, 19)),)),
    'previous_comic': ('backward.end', '|≪', (((4, 5), (4, 19)), ((13, 5), (7, 12), (13, 19)), ((21, 5), (15, 12), (21, 19)))),
    'next_comic': ('forward.end', '≫|', (((20, 5), (20, 19)), ((3, 5), (9, 12), (3, 19)), ((11, 5), (17, 12), (11, 19)))),
    'up': ('arrow.up', '↑', (((5, 11), (12, 4), (19, 11)), ((12, 4), (12, 21)))),
    'find': ('magnifyingglass', '⌕', (((15, 15), (21, 21)),)),
    'notes_files': ('sidebar.left', '▤', (((3, 4), (21, 4), (21, 20), (3, 20), (3, 4)), ((9, 4), (9, 20)))),
    'notes_links': ('sidebar.right', '▥', (((3, 4), (21, 4), (21, 20), (3, 20), (3, 4)), ((15, 4), (15, 20)))),
    'contents': ('list.bullet', '≡', tuple(((7, y), (21, y)) for y in (6, 12, 18))),
    'file_tiles': ('square.grid.2x2', '▦', tuple(
        ((x, y), (x + 6, y), (x + 6, y + 6), (x, y + 6), (x, y))
        for y in (4, 14) for x in (4, 14))),
    'appearance': ('textformat.size', 'Aa', (((3, 19), (9, 5), (15, 19)), ((5, 14), (13, 14)), ((16, 19), (19, 12), (22, 19)), ((17, 17), (21, 17)))),
    'more': ('ellipsis', '•••', ()),
    # Row accessory: same three dots, but keeps the row's accent colour (see surface()).
    'row_actions': ('ellipsis', '⋯', ()),
    'menu': ('line.3.horizontal', '☰', tuple(((4, y), (20, y)) for y in (6, 12, 18))),
    'overflow': ('ellipsis.circle', '⋮', ()),
    'compose': ('square.and.pencil', '✎', (((14, 4), (4, 4), (4, 20), (20, 20), (20, 10)), ((10, 14), (11, 10), (19, 2), (22, 5), (14, 13), (10, 14)))),
    'view': ('doc.text', '▤', (((5, 3), (14, 3), (20, 9), (20, 21), (5, 21), (5, 3)), ((14, 3), (14, 9), (20, 9)), ((8, 13), (17, 13)), ((8, 17), (17, 17)))),
    # Saving an edited document is a checkmark on both platforms (a download arrow reads as "download").
    'save': ('checkmark', '✓', (((5, 12), (10, 17), (20, 7)),)),
    'down': ('chevron.down', '⌄', (((5, 8), (12, 15), (19, 8)),)),
    'fullscreen': ('arrow.up.left.and.arrow.down.right', '⤢', (((10, 3), (3, 3), (3, 10)), ((3, 3), (10, 10)), ((14, 21), (21, 21), (21, 14)), ((21, 21), (14, 14)))),
    'fit': ('arrow.down.right.and.arrow.up.left', 'Fit', (((3, 3), (10, 10)), ((4, 10), (10, 10), (10, 4)), ((21, 21), (14, 14)), ((14, 20), (14, 14), (20, 14)))),
    'speaker': ('speaker.wave.2', '🔊', (((3, 9), (7, 9), (12, 5), (12, 19), (7, 15), (3, 15), (3, 9)),
                                      ((16, 8), (18, 10), (18, 14), (16, 16)), ((19, 4), (22, 8), (23, 12), (22, 16), (19, 20)))),
    'reset': ('arrow.counterclockwise', '↺', (((4, 9), (7, 5), (13, 3), (19, 6), (21, 12), (19, 18), (13, 21), (7, 19)), ((4, 3), (4, 9), (10, 9)))),
    'play': ('play.fill', '▶', (((7, 4), (20, 12), (7, 20), (7, 4)),)),
    'pause': ('pause.fill', 'Ⅱ', (((8, 4), (8, 20)), ((16, 4), (16, 20)))),
    # Match commonUtils.ui.readers.reader_chrome.ReaderIcon's back15/forward15:
    # 18-point circular arc, direction arrow, and a centred 10-point "15".
    'skip_back': ('gobackward.15', '↶15', (((8, 2), (3, 5), (7, 8)),)),
    'skip_forward': ('goforward.15', '15↷', (((16, 2), (21, 5), (17, 8)),)),
    'stop': ('stop.fill', '■', (((6, 6), (18, 6), (18, 18), (6, 18), (6, 6)),)),
    'close': ('xmark', '×', (((6, 6), (18, 18)), ((18, 6), (6, 18)))),
}
from services.documents.library_action_icons import ACTION_ICONS
ICONS.update(ACTION_ICONS)

_settings_circle = ((12, 2), (17, 3.3), (20.7, 7), (22, 12), (20.7, 17),
                    (17, 20.7), (12, 22), (7, 20.7), (3.3, 17), (2, 12),
                    (3.3, 7), (7, 3.3), (12, 2))


def _node(x, y, r=2.5):
    """A small octagonal node for drawn network glyphs."""
    d = r * 0.7
    return ((x, y - r), (x + d, y - d), (x + r, y), (x + d, y + d), (x, y + r),
            (x - d, y + d), (x - r, y), (x - d, y - d), (x, y - r))


ICONS.update(
    # Connections: linked nodes, distinct from the Workspaces folder.
    connections=('network', '⇄', (_node(12, 5), _node(5, 19), _node(19, 19),
                 ((10.8, 7.2), (6.2, 16.8)), ((13.2, 7.2), (17.8, 16.8)), ((7.5, 19), (16.5, 19)))),
    select_item=('circle', '○', (_settings_circle,)),
    selected_item=('checkmark.circle', '✓', (_settings_circle, ((7, 12), (10, 15), (17, 8)))),
    attention=('exclamationmark.circle', '!', (_settings_circle, ((12, 6), (12, 13)), ((12, 16), (12, 17)))),
    preferences=('slider.horizontal.3', '☷', (((3, 6), (21, 6)), ((3, 12), (21, 12)),
                  ((3, 18), (21, 18)), ((8, 3), (8, 9)), ((16, 9), (16, 15)), ((8, 15), (8, 21)))),
    chat=('bubble.left.and.bubble.right', '☏', (((3, 3), (18, 3), (18, 14), (9, 14), (4, 19), (4, 14), (3, 14), (3, 3)),
          ((18, 8), (22, 8), (22, 19), (20, 19), (20, 22), (16, 19), (11, 19)))),
    help=('questionmark.circle', '?', (_settings_circle, ((8, 8), (9, 6), (14, 6), (16, 8), (16, 10), (12, 13), (12, 14)), ((12, 17), (12, 18)))),
    info=('info.circle', 'ⓘ', (_settings_circle, ((12, 10), (12, 18)), ((12, 6), (12, 7)))),
    remove=('minus.circle', '−', (_settings_circle, ((7, 12), (17, 12)))),
)


# One folder silhouette with an integrated lock; use the same geometry on both
# platforms rather than depending on an OS-specific locked-folder symbol.
from services.folders.appearance import FOLDER_FILLS, FOLDER_PATHS, FOLDER_STROKE_WIDTH
ICONS.update((name, ('folder', {'folder_locked': '▱⚿', 'folder_unlocked': '▱🔓'}.get(name, '▱'), paths))
             for name, paths in FOLDER_PATHS.items())


def tint_android(impl):
    from commonUtils.ui.native.appearance import android_color_states
    from .palette import argb, android_palette, eink_enabled
    dark = impl.native.getResources().getConfiguration().uiMode & 0x30 == 0x20
    colors = android_palette(dark)
    if eink_enabled() and getattr(impl, '_surface_eink_selected', False):
        colors = dict(colors, text='#ffffff', muted='#ffffff')
    foreground = getattr(impl, '_surface_roles', ('', 'text', False))[1]
    if eink_enabled() and getattr(impl, '_surface_eink_selected', False):
        foreground = 'text'
    disabled, enabled = argb(colors['muted']), argb(colors.get(foreground, colors['text']))
    key = (disabled, enabled)
    if (getattr(impl, '_control_tint_drawable', None) is impl._control_drawable
            and getattr(impl, '_control_tint_key', None) == key):
        return
    impl._control_drawable.setTintList(android_color_states(disabled, enabled))
    impl._control_tint_drawable, impl._control_tint_key = impl._control_drawable, key


def _spec(name, artwork):
    symbol, fallback, lines = artwork
    skip = name in {'skip_back', 'skip_forward'}
    circles = ((10, 10, 6),) if name == 'find' else tuple((3, y, .6) for y in (6, 12, 18)) if name == 'contents' else tuple((x, 12, 1) for x in (5, 12, 19)) if name in {'more', 'row_actions'} else tuple((12, y, 1) for y in (5, 12, 19)) if name == 'overflow' else ()
    return IconSpec(symbol, fallback, lines, circles=circles,
        arcs=((3, 3, 21, 21, -50, -280),) if skip else (),
        fills=FOLDER_FILLS.get(name, ()),
        stroke_width=FOLDER_STROKE_WIDTH if name in FOLDER_PATHS else 1.7 if skip else 1.8,
        filled=name in {'stop', 'play'}, text='15' if skip else None,
        # SF Symbols has no converging chevron pair; draw both folder toggles.
        apple_vector=name in {'group', 'folder_document', 'collapse', 'expand', 'neural_view'}
        or skip or name in FOLDER_PATHS or name == 'storage_drive')


_renderer = IconRenderer({name: _spec(name, value) for name, value in ICONS.items()}, tint_android=tint_android)
refresh_icons = _renderer.refresh
button_icons = _renderer.leading
apply_icon = _renderer.apply


def menu_drawable(name, context):
    from commonUtils.ui.native.icons import android_drawable
    from .palette import argb, android_palette

    resources = context.getResources()
    extent = round(20 * resources.getDisplayMetrics().density)
    dark = resources.getConfiguration().uiMode & 0x30 == 0x20
    drawable = android_drawable(_renderer.icons[name], bounds=(extent, extent), resources=resources)
    if hasattr(drawable, 'setIntrinsicWidth'):
        drawable.setIntrinsicWidth(extent)
        drawable.setIntrinsicHeight(extent)
    drawable.setTint(argb(android_palette(dark)['text']))
    return drawable


def icon_button(name, label, *, on_press=None, enabled=True):
    from .appearance.surfaces import surface
    return surface(apply_icon(toga.Button(on_press=on_press, enabled=enabled,
                                 style=Pack(width=TOUCH_TARGET, height=TOUCH_TARGET)), name, label),
                   background='surface', foreground='text', outlined=False)
