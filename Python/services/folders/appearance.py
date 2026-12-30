"""Canonical folder artwork for desktop and mobile.

Edit FOLDER_PATHS, FOLDER_FILLS and TRANSFER_PATHS on their 24-point grid here.
After geometry/fill/stroke edits, run mobile_build/build_support/generate_folder_icons.py to refresh
the generated mobile browser indicators in mobile/ui/assets/.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from math import cos, sin, pi

FOLDER_STROKE_WIDTH = 1.275


def _arc(cx, cy, rx, ry, start, end, steps=12):
    return tuple((cx + rx * cos(start + (end - start) * i / steps),
                  cy + ry * sin(start + (end - start) * i / steps))
                 for i in range(steps + 1))


def _rounded_rect(x, y, width, height, radius):
    points = ()
    for cx, cy, start in ((x + width - radius, y + radius, -pi / 2),
                          (x + width - radius, y + height - radius, 0),
                          (x + radius, y + height - radius, pi / 2),
                          (x + radius, y + radius, pi)):
        points += _arc(cx, cy, radius, radius, start, start + pi / 2, 6)
    return points + (points[0],)


def _grid(points):
    return tuple((x * .75, y * .75) for x, y in points)


# The approved 32-point proposal is normalized to the native 24-point grid.
_folder_outline = _grid(((3, 26), (3, 8))) + _grid(_arc(5, 8, 2, 2, pi, 1.5 * pi)) + _grid(
    ((12, 6), (15, 10), (27, 10))) + _grid(_arc(27, 12, 2, 2, -pi / 2, 0)) + _grid(((29, 26), (3, 26)))
# Balanced proportions: nearly square body, with the shackle opening outward.
_closed_shackle = _grid(((13.4, 16.7), (13.4, 14.3)) + _arc(16, 14.3, 2.6, 2.002, pi, 2 * pi) + ((18.6, 16.7),))
_open_shackle = _grid(((18.5, 16.7), (18.5, 14.3)) + _arc(21.1, 14.3, 2.6, 2.002, pi, 2 * pi) + ((23.7, 16),))

# Passive file-browser and drop-target images use the same 24-point grid as
# the interactive controls. Keep the exposed USB connector readable at 12 pt.
TRANSFER_PATHS = {
    'storage_drive': (
        ((8, 9), (8, 2), (16, 2), (16, 9)), ((10.5, 5), (10.5, 6)), ((13.5, 5), (13.5, 6)),
        _rounded_rect(5.5, 9, 13, 13, 2.5), ((10, 18), (14, 18))),
    'copy_to': (
        ((14, 6), (14, 2), (3, 2), (3, 16), (6, 16)),
        ((20, 11), (20, 8), (9, 8), (9, 22), (20, 22), (20, 19)),
        ((13, 15), (22, 15)), ((18.5, 11.5), (22, 15), (18.5, 18.5))),
    'upload': (
        ((7, 17), (5, 17), (2, 14), (2, 11), (4, 8), (7, 8), (9, 4), (13, 3), (17, 5),
         (18, 9), (20, 9), (22, 12), (22, 15), (19, 17), (17, 17)),
        ((12, 22), (12, 10)), ((8, 14), (12, 10), (16, 14))),
    'compare_folders': (
        ((3, 8), (21, 8)), ((16, 3), (21, 8), (16, 13)),
        ((21, 16), (3, 16)), ((8, 11), (3, 16), (8, 21))),
}


FOLDER_PATHS = {
    'cloud': (((6, 18), (3, 17), (2, 14), (3, 11), (6, 10), (7, 6), (11, 4),
               (15, 5), (17, 9), (20, 10), (22, 13), (21, 17), (18, 18), (6, 18)),),
    'folder': (_folder_outline,),
    'folder_locked': (_folder_outline, _closed_shackle),
    'folder_unlocked': (_folder_outline, _open_shackle),
}
# Each filled shape is an even-odd compound path: solid body, transparent keyhole.
_lock_body = (_grid(_rounded_rect(12, 16.7, 8, 7.5, 1.5)),
              _grid(_rounded_rect(15.25, 18.25, 1.5, 4.6, .75)))
FOLDER_FILLS = {'folder_locked': _lock_body, 'folder_unlocked': _lock_body}
LOCK_LIGHT = {'folder': '#175eab', 'folder_unlocked': '#175eab', 'folder_locked': '#a64b00'}
LOCK_DARK = {'folder': '#86b9ff', 'folder_unlocked': '#86b9ff', 'folder_locked': '#ffb86b'}
