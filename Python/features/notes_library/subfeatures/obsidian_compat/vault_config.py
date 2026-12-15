"""Settings an Obsidian vault keeps in its ``.obsidian`` folder that Notes Library honours.

A folder holding ``.obsidian`` is treated as a Notes Library (see
``core.discovery``). From ``.obsidian/app.json`` the library reads where new
attachments go (``attachmentFolderPath``) when it has not chosen a folder of its
own, and which paths the Neural view and search leave out (``userIgnoreFilters``).
Property types come from ``.obsidian/types.json`` (``property_types``).
"""

import posixpath

from services.documents.storage import DocumentResource

VAULT_FOLDER = '.obsidian'
MAX_APP_SETTINGS = 256 * 1024


def vault_file(library, name):
    """The path of ``name`` inside the library's ``.obsidian`` folder."""
    return posixpath.join(library.root or '', VAULT_FOLDER, name)


def attachment_folder_setting(library, cancelled=lambda: False):
    """The vault's ``attachmentFolderPath``, or None when it names none."""
    from ...config.library_folder import read_small_json
    try:
        value, _revision = read_small_json(library, vault_file(library, 'app.json'), cancelled)
    except (OSError, ValueError):
        return None
    setting = (value or {}).get('attachmentFolderPath')
    return setting if isinstance(setting, str) else None


def excluded_patterns(library, cancelled):
    """Read only the vault's explicit exclusions (``userIgnoreFilters``), under the provider lease."""
    import json
    try:
        with DocumentResource(library.provider, vault_file(library, 'app.json'), independent=False,
                              max_bytes=MAX_APP_SETTINGS) as resource:
            value = json.loads(resource.read(cancelled=cancelled))
    except (FileNotFoundError, NotADirectoryError):
        return []
    if not isinstance(value, dict):
        raise ValueError("Cannot read the vault exclusion settings.")
    patterns = value.get("userIgnoreFilters", [])
    if not isinstance(patterns, list) or any(not isinstance(s, str) for s in patterns):
        raise ValueError("Cannot read the vault exclusion settings.")
    return patterns
