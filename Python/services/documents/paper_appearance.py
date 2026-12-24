"""Paper appearance for paged documents: System, Light or Dark.

Notebooks (``.rmdoc``) and PDFs each keep one choice for the whole app.
System, the default, follows the app's light or dark appearance. The desktop
app keeps each choice in a small JSON file beside its preferences
(``ui_toolkit.qt.documents.paper_appearance``); the mobile app keeps them in its
preferences (``notebook_paper_appearance`` and ``pdf_paper_appearance``).

Views that draw these pages (the readers and editors, and boards showing
notebook or PDF cards) register with ``watch`` and receive
``paper_changed(kind, value)`` when a choice is saved, so every open window
follows at once.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import logging
from weakref import WeakSet

CHOICES = ("system", "light", "dark")
LABELS = {"system": "Follow system", "light": "Light", "dark": "Dark"}
KINDS = ("notebook", "pdf")
# Mobile preference keys.
PREFERENCES = {"notebook": "notebook_paper_appearance", "pdf": "pdf_paper_appearance"}
_watchers = WeakSet()


def dark_paper(value, *, app_dark):
    """Whether the paper is drawn dark for ``value`` while the app is ``app_dark``."""
    return value == "dark" or (value == "system" and app_dark)


def check_kind(kind):
    if kind not in KINDS:
        raise ValueError("Unknown paper kind.")
    return kind


def mobile_appearance(preferences, kind):
    """The mobile choice for ``kind`` from a preferences object (or None)."""
    if preferences is None:
        return "system"
    preferences = getattr(preferences, "feature_preferences", preferences)
    value = preferences.values.get(PREFERENCES[check_kind(kind)], "system")
    return value if value in CHOICES else "system"


def mobile_appearances(preferences):
    return {kind: mobile_appearance(preferences, kind) for kind in KINDS}


def save_mobile_appearance(preferences, kind, value):
    """Save the mobile choice for ``kind`` and tell every open view."""
    if value not in CHOICES:
        raise ValueError("Choose System, Light or Dark.")
    target = getattr(preferences, "feature_preferences", preferences)
    if mobile_appearance(target, kind) != value:
        target.save(**{PREFERENCES[check_kind(kind)]: value})
    notify(kind, value)
    return value


def watch(view):
    """Send ``view.paper_changed(kind, value)`` whenever a choice is saved."""
    _watchers.add(view)
    return view


def notify(kind, value):
    for view in tuple(_watchers):
        try:
            view.paper_changed(kind, value)
        except Exception as error:  # noqa: BLE001 - one closed view must not stop the others
            logging.getLogger(__name__).debug("Paper appearance refresh failed: %s", type(error).__name__)
