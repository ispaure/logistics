"""Where Logistics remembers the side-pane widths people drag on desktop."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

_store = None


def pane_width_store():
    """One shared store, beside the preferences, so every window sees the same widths."""
    global _store
    from services.personal_preferences import preferences_path
    path = preferences_path().parent / 'state' / 'pane-widths.json'
    if _store is None or _store.path != path:
        from commonUtils.ui.pyside.side_pane import PaneWidthStore
        _store = PaneWidthStore(path)
    return _store


def fit_side(splitter, index, natural, key):
    """Size a splitter's side pane to ``natural()`` until dragged; remember drags under ``key``."""
    from commonUtils.ui.pyside.side_pane import fit_splitter_side
    return fit_splitter_side(splitter, index, natural, store=pane_width_store(), key=key)


def fit_dock(window, dock, opposite, natural, key):
    from commonUtils.ui.pyside.side_pane import fit_dock_side
    return fit_dock_side(window, dock, opposite, natural, store=pane_width_store(), key=key)
