"""Desktop paper appearance for the notebook editor: System, Light or Dark.

System (the default) follows the app's light or dark appearance, as the mobile
editor does. The choice is kept in ``notebook-paper.json`` beside the app's
preferences.
"""

import json
from pathlib import Path

CHOICES = ("system", "light", "dark")
MAX_BYTES = 4096


def _path():
    from features.preferences import preferences_path

    return preferences_path().parent / "Notebooks" / "notebook-paper.json"


def load_appearance(path=None):
    path = Path(path) if path is not None else _path()
    try:
        if path.is_symlink() or path.stat().st_size > MAX_BYTES:
            return "system"
        value = json.loads(path.read_text(encoding="utf-8")).get("appearance")
    except (OSError, ValueError, AttributeError):
        return "system"
    return value if value in CHOICES else "system"


def save_appearance(value, path=None):
    from commonUtils.persistence import atomic_write_json

    if value not in CHOICES:
        raise ValueError("Choose System, Light or Dark.")
    path = Path(path) if path is not None else _path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError("Linked preference files are not supported.")
    atomic_write_json(path, {"appearance": value}, max_bytes=MAX_BYTES)
    return value


def dark_paper(value, *, app_dark):
    """Whether the paper is drawn dark for ``value`` while the app is ``app_dark``."""
    return value == "dark" or (value == "system" and app_dark)
