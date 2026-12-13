"""What a drop or a paste brings to an open document (no UI; desktop and mobile).

``DroppedFiles`` holds files by path, from a library's Files tree (``library``
names that window) or from the system (``library`` is None), and pictures
pasted from the clipboard as bytes (``PastedFile``), which have no file yet.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from datetime import datetime

# Pasted pictures are read whole; keep them bounded.
PASTE_LIMIT = 64 * 1024 * 1024


@dataclass(frozen=True)
class PastedFile:
    """A pasted picture: the name it gets when saved, and its bytes."""
    name: str
    data: bytes

    @classmethod
    def picture(cls, data, suffix='.png', now=None):
        stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M%S')
        return cls(f'Pasted image {stamp}{suffix}', bytes(data))


@dataclass(frozen=True)
class DroppedFiles:
    """``(path, directory)`` entries plus pasted pictures.

    Paths are library paths from the window ``library`` names, or local file
    paths (``library`` is None) from the system.
    """
    entries: tuple = ()
    library: str = None
    pasted: tuple = ()

    @property
    def local(self):
        return self.library is None

    @property
    def items(self):
        """Entries then pasted pictures, in the order a document takes them."""
        return (*self.entries, *self.pasted)

    @classmethod
    def of(cls, entries, library=None, pasted=()):
        return cls(tuple((path, bool(directory)) for path, directory in entries), library, tuple(pasted))
