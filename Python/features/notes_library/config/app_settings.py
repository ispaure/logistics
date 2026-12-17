"""App-level settings the Notes Library keeps outside any library.

The keys and the desktop file name are stored on people's devices; keep them
unchanged.

* ``SEARCH_OPENING``: mobile preference for where a search result opens
  (``ask``, ``notes`` or ``viewer``; checked by the mobile preference schema).
* ``PEN_POINTS``: mobile preference; whether a pen on a board draws (``false``)
  or points (``true``).
* ``BOARD_PENS``: mobile preference holding the saved board pens as JSON.
* ``board_pens_path``: the desktop file holding the saved board pens, beside the
  app preferences.
"""

SEARCH_OPENING = 'notes_search_open'
PEN_POINTS = 'canvas_pen_points'
BOARD_PENS = 'board_brush_presets'


def board_pens_path(preferences_file):
    """``board-pens.json`` in the Notes Library folder beside ``preferences_file``."""
    from pathlib import Path
    return Path(preferences_file).parent / 'Notes Library' / 'board-pens.json'
