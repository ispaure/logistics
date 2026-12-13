"""One rule for which rclone locations count as legacy, shared by desktop and mobile.

Legacy is about rclone: a remote named ``Legacy-…`` (in the cloud, synced to a
local copy or kept as an encrypted copy) and a credential package named
``Legacy…``. Settings → Workspaces → Show Legacy decides whether they are listed
as locations: in Workspaces, in storage pickers and in Settings. Ordinary folders
named ``Legacy-…`` inside a location are never hidden by this rule.

Every list of locations asks this module instead of testing name prefixes
itself, so a new list only has to pass its names here to follow the setting.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

WORKSPACE_PREFIX = 'legacy-'
CREDENTIAL_PREFIX = 'legacy'
_CREDENTIAL_SUFFIXES = ('.zip', '.conf', '.session')
# Storage labels name a remote, then optionally its package: "Remote · keys.zip - Encrypted Copy".
_STORAGE_SUFFIXES = (' - encrypted copy', ' - local copy')
_PACKAGE_SEPARATOR = ' · '


def _text(name):
    return str(name or '').strip().casefold()


def is_legacy_workspace(name):
    """An rclone remote, or its local or encrypted copy, named ``Legacy-…``."""
    return _text(name).startswith(WORKSPACE_PREFIX)


def credential_name(value):
    """The display name of a credential package, from a name, path or ZIP file."""
    text = str(value or '').replace('\\', '/').rstrip('/').rsplit('/', 1)[-1]
    for suffix in _CREDENTIAL_SUFFIXES:
        if text.casefold().endswith(suffix):
            return text[:-len(suffix)]
    return text


def is_legacy_credential(value):
    """A credential package named ``Legacy…``."""
    return _text(credential_name(value)).startswith(CREDENTIAL_PREFIX)


def is_legacy_storage(label):
    """A storage label for a legacy remote's copy, or a copy from a legacy package."""
    text = str(label or '')
    for suffix in _STORAGE_SUFFIXES:
        if text.casefold().endswith(suffix):
            text = text[:-len(suffix)]
            break
    remote, _, package = text.partition(_PACKAGE_SEPARATOR)
    return is_legacy_workspace(remote) or bool(package and is_legacy_credential(package))


def is_legacy(*, workspace=None, credential=None, storage=None, label=None):
    """True when any of the given names marks the location as legacy.

    ``workspace`` is a remote or copy name, ``credential`` a package, ``storage``
    a picker label such as ``Remote - Encrypted Copy`` and ``label`` a saved-data
    location name, which may be a remote or a package.
    """
    return bool((workspace is not None and is_legacy_workspace(workspace))
                or (credential is not None and is_legacy_credential(credential))
                or (storage is not None and is_legacy_storage(storage))
                or (label is not None and _text(label).startswith(CREDENTIAL_PREFIX)))


def visible(show_legacy, **names):
    """Whether a location with these names is listed under the current setting."""
    return bool(show_legacy) or not is_legacy(**names)


def filter_visible(items, show_legacy, **keys):
    """Keep the items that are listed under the current setting.

    Each keyword names one of ``is_legacy``'s arguments and maps it to a function
    that reads that name from an item, for example
    ``filter_visible(copies, show, workspace=lambda c: c.remote, credential=lambda c: c.package)``.
    """
    if show_legacy:
        return list(items)
    return [item for item in items
            if not is_legacy(**{name: read(item) for name, read in keys.items()})]
