"""Saved pens for drawing on boards: two beside the pen, as in the notebook editor.

Each pen is ``{"id": ..., "brush": [tool, color, width]}``, the same brush
settings the notebook editor's presets use, so they are checked the same way.
A Better Canvas board keeps its own pens in its ``manifest.json`` (``BoardSnapshot``).
Other boards share the device's: desktop keeps them in a small JSON file beside the
app preferences; mobile keeps them in the app's preferences under ``config.app_settings.BOARD_PENS``.
"""

import json
from pathlib import Path
from threading import RLock

from ..config.app_settings import BOARD_PENS

LIMIT = 2
MAX_ENTRIES = 16  # Older lists held more pens: the first LIMIT are kept.
MAX_BYTES = 4096
_lock = RLock()


def read_pens(value):
    """Checked pens from JSON text or a list; raises ValueError when invalid."""
    from features.notebooks.ink.brushes import validate_brush_settings

    entries = json.loads(value) if isinstance(value, str) else value
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
        raise ValueError("Invalid saved pens.")
    pens = []
    for entry in entries:
        if (not isinstance(entry, dict) or set(entry) != {"id", "brush"}
                or not isinstance(entry["id"], str) or not 1 <= len(entry["id"]) <= 64):
            raise ValueError("Invalid saved pen.")
        validate_brush_settings(entry["brush"])
        pens.append({"id": entry["id"], "brush": list(entry["brush"])})
    if len({pen["id"] for pen in pens}) != len(pens):
        raise ValueError("Duplicate saved pens.")
    return pens[:LIMIT]


def dump_pens(pens):
    return json.dumps(read_pens(pens), separators=(",", ":"))


class FilePens:
    """Desktop store: a JSON file (the desktop host passes
    ``board-pens.json`` in the app's preferences folder)."""

    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        with _lock:
            try:
                if self.path.is_symlink() or self.path.stat().st_size > MAX_BYTES:
                    return []
                return read_pens(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                return []

    def save(self, pens):
        from commonUtils.persistence import atomic_write_json

        pens = read_pens(pens)
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.path.is_symlink():
                raise ValueError("Linked preference files are not supported.")
            atomic_write_json(self.path, pens, max_bytes=MAX_BYTES)
        return pens


class PreferencePens:
    """Mobile store: the app preferences object (``values`` and ``save``)."""

    def __init__(self, preferences):
        self.preferences = preferences

    def load(self):
        try:
            return read_pens(self.preferences.values.get(BOARD_PENS, "[]"))
        except (ValueError, TypeError):
            return []

    def save(self, pens):
        text = dump_pens(pens)
        self.preferences.save(**{BOARD_PENS: text})
        return read_pens(text)
