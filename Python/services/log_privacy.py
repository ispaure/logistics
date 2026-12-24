"""Session-only content never reaches a log: names, paths, sizes, titles or text.

Logistics installs commonUtils' diagnostics privacy guard at startup and registers what
session-only sources list, so the diagnostics log, Python logging, standard streams (the system
log on iOS and Android) and every traceback see such names only as ``[private]``.

Once session-only credentials have been loaded, the process stays protected until it exits:
tracebacks then keep exception types and code locations but never exception messages, which
can name a file nobody registered. Encrypted (LocalCrypt physical) names may still appear.

Session-only code must still log only fixed text, an error's type name, or values wrapped in
``Private``. ``Python/tests/tooling/test_session_log_privacy_static.py`` enforces that, and
``Python/tests/services/test_session_log_privacy.py`` drives each path with canary names.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath
from threading import Lock

from commonUtils.runtime.diagnostics import privacy
from commonUtils.runtime.diagnostics.privacy import Private, path_parts

__all__ = ['Private', 'install', 'mark_protected', 'protected', 'register_entries', 'register_paths', 'register_remotes']

OWN_LOGGERS = ('root', '__main__', 'features', 'services', 'mobile', 'desktop', 'ui_toolkit', 'commonUtils',
               'logisticsmobile', 'logistics')
_hosts = []
_seen = [False]
_lock = Lock()


def protected():
    """Whether this process has held session-only content; sticky until exit."""
    if _seen[0]:
        return True
    with _lock:
        hosts = tuple(_hosts)
    for host in hosts:
        try:
            if host():
                _seen[0] = True
                break
        except Exception:
            _seen[0] = True  # A failing check counts as protected.
            break
    else:
        if privacy.private_values:
            _seen[0] = True
    return _seen[0]


def install(protection=None):
    """Guard every sink of this process; ``protection`` is the host's credential/protection test."""
    if protection is not None:
        with _lock:
            if protection not in _hosts:
                _hosts.append(protection)
    privacy.protect(protected)
    # Only Logistics' own code is held to log fixed text. While protected, libraries' messages
    # (pypdf quoting a PDF's titles, say) keep only their logger, level and error type.
    privacy.install(own_loggers=OWN_LOGGERS)


def mark_protected():
    """This process has loaded session-only credentials or content: protected until it exits."""
    _seen[0] = True


def register_paths(*paths):
    """Register session-only relative paths (each component and stem) in one update."""
    parts = set()
    for path in paths:
        if path:
            parts |= path_parts(PurePosixPath(str(privacy.reveal(path))).as_posix())
    if parts:
        privacy.private_values.add(*parts)
        _seen[0] = True


def register_entries(rows):
    """Register a session-only listing: every row's name and relative path. Returns ``rows``."""
    rows = list(rows)
    register_paths(*(row.get('path') or row.get('name') for row in rows),
                   *(row.get('name') for row in rows))
    return rows


def register_remotes(*names, roots=()):
    """Register session-only remote names: ``name:`` and anything after it, and local roots, are private."""
    prefixes = [f'{name}:' for name in names if name] + [str(root) for root in roots if root]
    if prefixes:
        privacy.private_values.add(*(name for name in names if name), prefixes=prefixes)
        _seen[0] = True
