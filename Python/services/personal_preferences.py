"""Where the desktop keeps personal preferences.

``preferences_path()`` names the per-user ``preferences.ini``; its folder holds
every other personal file (``configuration/``, ``state/``, feature JSON and
caches), so shells, features, services and the UI toolkit build their paths
from it.
"""

import os
import sys
from pathlib import Path


def preferences_path():
    if sys.platform == 'darwin':
        root = Path.home() / 'Library' / 'Application Support' / 'Logistics'
    elif sys.platform == 'win32':
        root = Path(os.environ.get('APPDATA') or Path.home() / 'AppData' / 'Roaming') / 'Logistics'
    else:
        root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
        if not root.is_absolute():
            root = Path.home() / '.config'
        root /= 'logistics'
    return root / 'preferences.ini'
