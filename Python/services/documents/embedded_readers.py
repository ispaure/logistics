"""Readers one feature lends to another feature's screens, found by document kind.

The feature that owns a reader names it here with ``provide`` as a lazy
``module`` or ``module:attribute`` reference for one platform (``desktop`` or
``mobile``). A screen of another feature that shows such documents inline, such
as Notes Library's file preview, asks for the kind it shows with ``find`` and
works without it. Nothing imports a reader before it is shown, and neither
feature imports the other.
"""

from importlib import import_module

PLATFORMS = ('desktop', 'mobile')

_readers: dict[tuple[str, str], str] = {}


def provide(kind, platform, reference):
    """Name the reader for ``kind`` documents on ``platform``; a later call replaces it."""
    if platform not in PLATFORMS:
        raise ValueError(f'Unknown platform: {platform!r}')
    if not isinstance(kind, str) or not kind or not isinstance(reference, str) or not reference:
        raise ValueError('Name a document kind and a module reference.')
    _readers[kind, platform] = reference


def withdraw(kind, platform):
    """Forget the reader for ``kind`` on ``platform``, if any."""
    _readers.pop((kind, platform), None)


def provided(kind, platform):
    """Whether a reader is named for ``kind`` on ``platform``, without importing it."""
    return (kind, platform) in _readers


def find(kind, platform):
    """The reader named for ``kind`` on ``platform``, imported now, or None when none is provided."""
    reference = _readers.get((kind, platform))
    if reference is None:
        return None
    module, _, attribute = reference.partition(':')
    target = import_module(module)
    return getattr(target, attribute) if attribute else target
