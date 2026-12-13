"""Shared wording for document save state, used by mobile and notebook hosts.

Keep one phrase per state here so the Workspaces list, editor footers and
reader titles describe the same situation in the same words.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__status__ = "Production"

UNSAVED = 'Unsaved changes'
DRAFT = 'Draft'
RECOVERED_DRAFT = 'Recovered draft'
SESSION_ONLY = 'Session only'
SAVED = 'Saved'
SAVED_ON_DEVICE = 'Saved on this device'
SAVED_LOCALLY = 'Saved locally'
NOT_SAVED_YET = 'Not saved yet'
CHANGED_OUTSIDE = 'File changed outside the editor'
CHANGED_OUTSIDE_SAVE_COPY = CHANGED_OUTSIDE + '. Save a copy to keep your edits.'

# Longer guidance built from the phrases above.
UNSAVED_SESSION_ONLY = UNSAVED + ' · session only. Save before closing.'
UNSAVED_RECOVERY_KEPT = UNSAVED + ' · recovery copy kept'
SAVE_OR_DISCARD = UNSAVED + ': save, or discard and close.'
RECOVERED_SAVE_AS = RECOVERED_DRAFT + '. Use Save As because the source changed or is unavailable.'

# Compact badges for narrow rows such as the Workspaces list.
SHORT = {UNSAVED: 'Unsaved', RECOVERED_DRAFT: 'Recovered'}


def short(phrase):
    """Return the badge form of a status phrase (unchanged when it has none)."""
    return SHORT.get(phrase, phrase)
