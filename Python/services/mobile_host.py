"""Mobile shell objects that services use without importing the shell.

Services sit below the mobile shell, so they never import ``mobile``. When a
shared service needs a mobile-only object (a source builder, a refresh call or
a limit), the shell provides it here at import time
(``mobile.app.composition.service_hooks``) and the service asks for it by name
with ``host_object``. Each provider imports its object when asked, so patches
and lazy imports keep working.
"""

_providers = {}


def provide(name, resolver):
    """Register a zero-argument callable that returns the named mobile object."""
    _providers[name] = resolver


def host_object(name):
    """The mobile object registered under ``name``; the mobile shell must be loaded."""
    try:
        resolver = _providers[name]
    except KeyError:
        raise LookupError(f'The mobile host has not provided {name!r}; import the mobile package first.') from None
    return resolver()
