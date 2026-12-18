"""Fetch the reviewed simulator-only Duo hinge helper (duoctl) by pinned commit and hash."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
import json
from urllib.request import urlopen

REVIEWED_COMMIT = 'caad72ec15cae2e6090a4ae2749c6fed721b275e'
REVIEWED_FILES = {'duoctl': '9d9d151afb303ddec426beffadb9bfb21309e8ca9ce52fdd6cc4dcc3fd1dbf45',
                  'duoctl-helper.m': 'b2d8fb45b0abab1802316ac0c0fa953e9cf644ac54dfbf06281593d4bae28b1f'}
_SOURCE = f'https://raw.githubusercontent.com/skarol/duoctl/{REVIEWED_COMMIT}/skills/duoctl/scripts/'


def download_reviewed_duoctl(workspace, output):
    """Download the helper into ``workspace`` and return its entry script.

    The helper drives the simulator only; it is never copied into an app payload.
    Raises if any file differs from the previously reviewed source.
    """
    folder = workspace / 'duo-pose-tool'
    folder.mkdir()
    for name, expected in REVIEWED_FILES.items():
        with urlopen(_SOURCE + name, timeout=30) as stream:
            data = stream.read(256 * 1024)
        if sha256(data).hexdigest() != expected:
            raise ValueError('Simulator helper differs from the previously reviewed source: ' + name)
        (folder / name).write_bytes(data)
    (output / 'pose-tool.json').write_text(json.dumps(REVIEWED_FILES, indent=2))
    return folder / 'duoctl'
