"""Desktop storage for the paper appearance of notebooks and PDFs.

Each type keeps its System, Light or Dark choice in a small JSON file beside
the app's preferences. Saving tells every open view through
``services.documents.paper_appearance.notify``.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path

from services.documents.paper_appearance import CHOICES, KINDS, check_kind, notify

MAX_BYTES = 4096
_FILES = {"notebook": ("Notebooks", "notebook-paper.json"), "pdf": ("PDF", "pdf-paper.json")}


def desktop_path(kind):
    from services.personal_preferences import preferences_path

    folder, name = _FILES[check_kind(kind)]
    return preferences_path().parent / folder / name


def load_appearance(kind, path=None):
    """The desktop choice for ``kind``; System when unset or unreadable."""
    check_kind(kind)
    path = Path(path) if path is not None else desktop_path(kind)
    try:
        if path.is_symlink() or path.stat().st_size > MAX_BYTES:
            return "system"
        value = json.loads(path.read_text(encoding="utf-8")).get("appearance")
    except (OSError, ValueError, AttributeError):
        return "system"
    return value if value in CHOICES else "system"


def save_appearance(kind, value, path=None):
    """Keep the desktop choice for ``kind`` and tell every open view."""
    from commonUtils.persistence import atomic_write_json

    check_kind(kind)
    if value not in CHOICES:
        raise ValueError("Choose System, Light or Dark.")
    path = Path(path) if path is not None else desktop_path(kind)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError("Linked preference files are not supported.")
    atomic_write_json(path, {"appearance": value}, max_bytes=MAX_BYTES)
    notify(kind, value)
    return value


def desktop_appearances():
    return {kind: load_appearance(kind) for kind in KINDS}
