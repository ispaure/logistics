"""Compatibility entry point for desktop Chat edit leases."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import warnings

from ..desktop_locks import lock_file as _lock_file


def lock_file(path):
    """Forward the former UI entry point to the desktop lock owner.

    Before: from features.lm.desktop.leases import lock_file
    After: from features.lm.desktop_locks import lock_file
    """
    warnings.warn(
        'features.lm.desktop.leases.lock_file is deprecated. Import '
        'features.lm.desktop_locks.lock_file and pass the same path.',
        FutureWarning, stacklevel=2)
    return _lock_file(path)
