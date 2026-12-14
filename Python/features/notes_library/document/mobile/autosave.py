"""Library documents save themselves while you edit (mobile).

The mobile counterpart of ``desktop/autosave.py``: while an editor is shown in the
library, a small loop saves it once it has unsaved changes and has not been
edited for a moment. Editors record ``edited_at`` (``mark_edited``) when they
change; one without it counts from when it first became dirty. Only writable
libraries on lasting storage autosave; elsewhere leaving still asks.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from time import monotonic

QUIET = 2.0     # Seconds without an edit before saving, so a save never lands mid-word or mid-stroke.
CHECK = 0.75


def mark_edited(target):
    target.edited_at = monotonic()
    refresh_save(getattr(target, 'browser', None) or getattr(target, 'library', None))


def refresh_save(browser):
    """Show or hide the library's Save checkmark for the current document."""
    refresh = getattr(browser, 'refresh_save', None)
    if refresh is not None:
        refresh()


def autosaves(browser):
    """Whether documents in this library save themselves."""
    from services.documents.storage import saves_itself
    library, access = getattr(browser, 'library', None), getattr(browser, 'access', None)
    if library is None or access is None:
        return False
    try:
        policy = access.policy
    except (AttributeError, OSError, ValueError):
        return False
    return saves_itself(policy, writable=library.writable)


def shows_save(browser, *, writable=True, dirty=None):
    """Whether an editor in this library shows Save (the checkmark): hidden
    where the library saves documents itself. See
    ``services.documents.storage.shows_save``."""
    from services.documents.storage import shows_save as rule
    library = getattr(browser, 'library', None)
    return rule(writable=writable and library is not None and library.writable,
                autosaves=autosaves(browser), dirty=dirty)


async def autosave_while_shown(document, editor):
    """Save ``editor`` after each pause in editing while it stays the shown document."""
    browser = document.browser
    dirty_since = failed = None
    while document.embedded is editor and browser.valid():
        await asyncio.sleep(CHECK)
        if document.embedded is not editor or not browser.valid():
            continue
        # Edits, saves and failures all change whether the checkmark shows.
        refresh_save(browser)
        if not autosaves(browser):
            continue
        try:
            dirty = bool(editor.dirty)
        except (AttributeError, RuntimeError):
            return
        if not dirty or getattr(editor, 'busy', False) or not getattr(editor, 'writable', True):
            dirty_since = None
            continue
        now = monotonic()
        dirty_since = dirty_since or now
        edited = getattr(editor, 'edited_at', None) or dirty_since
        if now - edited < QUIET or failed == edited:
            continue  # Still editing, or this version already failed to save: wait for the next edit.
        try:
            await editor.flush()
            if document.embedded is editor:
                await editor.save()
        except (OSError, ValueError) as error:
            failed = edited
            if document.embedded is editor and browser.valid():
                browser.notice.text = str(error)
