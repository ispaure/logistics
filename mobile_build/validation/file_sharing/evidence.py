"""Checks and JSON evidence writers shared by the file-sharing drivers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path


def require(condition, message):
    """Raise RuntimeError with message unless condition holds."""
    if not condition:
        raise RuntimeError(message)


def write_json(path, value, *, ensure_ascii=True):
    """Write indented UTF-8 JSON evidence with a trailing newline, creating its folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=ensure_ascii) + '\n', encoding='utf-8')


def evidence_directory(path):
    """Resolve an evidence folder and create it if needed."""
    path = Path(path).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path
