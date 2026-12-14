"""Desktop paper appearance for the notebook editor: System, Light or Dark.

System (the default) follows the app's light or dark appearance, as the mobile
editor does. The choice is kept in ``notebook-paper.json`` beside the app's
preferences. ``ui_toolkit.qt.documents.paper_appearance`` holds the shared storage
(PDFs keep their own choice the same way).
"""

from services.documents.paper_appearance import CHOICES, dark_paper  # noqa: F401
from ui_toolkit.qt.documents import paper_appearance as _paper
from ui_toolkit.qt.documents.paper_appearance import MAX_BYTES  # noqa: F401


def load_appearance(path=None):
    return _paper.load_appearance("notebook", path)


def save_appearance(value, path=None):
    return _paper.save_appearance("notebook", value, path)
