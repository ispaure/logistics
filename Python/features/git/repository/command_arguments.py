"""Validation of user-supplied values before they are passed to Git as arguments."""

import re

from .runner import GitError


def argument(value, label='Value'):
    value = str(value)
    if not value or value.startswith('-') or any(ord(c) < 32 for c in value):
        raise GitError(f'{label} must be nonempty, cannot start with a dash, and cannot contain control characters.')
    return value


def remote_url(value):
    value = argument(value.strip(), 'Repository URL')
    if (re.search(r'https?://[^/\s]*@', value) or re.search(r'https?://[^\s]*\?', value)
            or re.search(r'[a-z][a-z0-9+.-]{0,31}://[^/\s]*:[^/\s]*@', value)):
        raise GitError('Use a repository URL without credentials or query tokens. Configure a Git credential helper or SSH agent.')
    return value
