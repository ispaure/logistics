"""Shared 24-point artwork for Notes Library commands."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

ACTION_ICONS = {
    'notes_graph': ('point.3.connected.trianglepath.dotted', '◌', (
        ((6, 6), (18, 10), (9, 18), (6, 6)), ((4, 4), (8, 4), (8, 8), (4, 8), (4, 4)),
        ((16, 8), (20, 8), (20, 12), (16, 12), (16, 8)),
        ((7, 16), (11, 16), (11, 20), (7, 20), (7, 16)))),
    # Converging chevrons collapse every folder; diverging chevrons expand them.
    'collapse': ('chevron.down.chevron.up', '⌄⌃', (((6, 5), (12, 10), (18, 5)), ((6, 19), (12, 14), (18, 19)))),
    'expand': ('chevron.up.chevron.down', '⌃⌄', (((6, 10), (12, 5), (18, 10)), ((6, 14), (12, 19), (18, 14)))),
    'file_add': ('doc.badge.plus', '▤+', (
        ((5, 3), (14, 3), (20, 9), (20, 21), (5, 21), (5, 3)),
        ((14, 3), (14, 9), (20, 9)), ((12.5, 11.5), (12.5, 17.5)), ((9.5, 14.5), (15.5, 14.5)))),
    'folder_add': ('folder.badge.plus', '▱+', (((3, 6), (9, 6), (11, 9), (21, 9), (21, 20), (3, 20), (3, 6)), ((12, 12), (12, 18)), ((9, 15), (15, 15)))),
    'edit': ('pencil', '✎', (((4, 20), (5, 15), (17, 3), (21, 7), (9, 19), (4, 20)), ((14, 6), (18, 10)))),
}
