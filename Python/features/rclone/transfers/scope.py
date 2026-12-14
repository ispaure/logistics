"""Folder-name inference, independent of either host's storage layout."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.filesystem.names import filename_error


def folder_name(name):
    if not isinstance(name, str) or name.startswith('.') or filename_error(name):
        raise ValueError('Choose a valid local folder name.')
    return name


def push_scope(local_name, remote=None, *, specific=False):
    name = folder_name(local_name)
    return (folder_name(remote), name) if specific else (name, '')


def pull_name(remote, folder='', *, crypt=False):
    return folder_name(remote if crypt else folder.rpartition('/')[2] or remote)
