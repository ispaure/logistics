"""Shared setting and decision for application-controlled clipboard commands."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

LABEL = 'Restrict clipboard in protected sessions'
DESCRIPTION = (
    'Block Cut, Copy and Paste in Logistics while session-only credentials or protected content '
    'are present. Other apps and what the clipboard already holds are not affected.'
)
CLIPBOARD_COMMANDS = frozenset(('cut', 'copy', 'paste'))


def blocked(enabled, protection):
    return enabled and protection.protected()
