"""Native retention requests keep storage ports separate from presentation.

The package store retains original password-protected ZIPs, whereas the client's
vault retains decoded credentials. Neither request contains a ZIP password.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class NativeCredentialRetention:
    store: object = field(repr=False)
    package: object = field(repr=False)
    remotes: tuple[str, ...]
    generation: int
    crypt_remotes: tuple[str, ...] = ()


@dataclass(frozen=True)
class NativeCredentialForget:
    # Resolve lazily so a broken package index cannot prevent live revocation
    # or erasure of the independent saved-credential vault.
    packages: Callable[[], object] = field(repr=False)
    document_cache_root: Path
    package_name: str | None = None


@dataclass(frozen=True)
class NativeCredentialMetadata:
    store: object = field(repr=False)
    key: str
    generation: int
    crypt_remotes: tuple[str, ...]
    aliases: dict[str, str] = field(default_factory=dict)


def retain(client, request):
    if not isinstance(request, (NativeCredentialRetention, NativeCredentialMetadata)):
        raise TypeError('Choose an original ZIP and its protected package store.')
    if request.store.client is not client:
        raise ValueError('This package store belongs to another credential client.')
    if request.generation != client.generation:
        raise ValueError('Credentials changed before ZIP retention. Try loading it again.')
    if isinstance(request, NativeCredentialMetadata):
        return request.store.update_crypt_remotes(request.key, request.crypt_remotes, aliases=request.aliases)
    identities = {remote: client.connection_identity(remote) for remote in request.remotes}
    record = next((item for item in getattr(client, 'package_records', ())
                   if item['package_name'] == request.package.name), {})
    aliases = record.get('aliases', {})
    aliases = {name: alias for name, alias in aliases.items() if alias in identities}
    options = {'state_identity': record['document_cache_id']} if record.get('document_cache_id') else {}
    return request.store.remember(request.package, identities, aliases=aliases,
                                  crypt_remotes=request.crypt_remotes, **options)


def forget(client, request):
    if request is not None and not isinstance(request, NativeCredentialForget):
        raise ValueError('Choose credential material to forget.')
    if request is not None and request.package_name is not None:
        from ...remote.mobile.document_lists import forget_cache
        keys = [record['document_cache_id'] for record in getattr(client, 'package_records', ())
                if record['package_name'] == request.package_name and record.get('document_cache_id')]
        failure = None
        try:
            client.forget_package(request.package_name)
        except Exception as error:
            failure = error
            # Forget must revoke live access even when a damaged/inaccessible
            # saved vault prevents package erasure. The native lock scope is all
            # packages; preserve the original failure so saved leftovers remain
            # visible to the caller and can be retried without losing user data.
            try:
                client.lock()
            except Exception:
                failure = OSError('Credential removal failed and session locking could not be confirmed. '
                                  'Restart Logistics before retrying Forget; saved material may remain.')
        def forget_package():
            store = request.packages()
            if store is not None:
                if store.client is not client:
                    raise ValueError('This package store belongs to another credential client.')
                store.forget_package(request.package_name)
        operations = [forget_package, *(lambda key=key: forget_cache(request.document_cache_root, key) for key in keys)]
        for operation in operations:
            try:
                operation()
            except Exception as error:
                failure = failure or error
        if failure is not None:
            raise failure
        return
    failure = None
    operations = [client.clear]
    if request is not None:
        def forget_packages():
            store = request.packages()
            if store is not None:
                if store.client is not client:
                    raise ValueError('This package store belongs to another credential client.')
                store.forget()
        from ...remote.mobile.document_lists import forget_cache
        operations.extend((forget_packages, lambda: forget_cache(request.document_cache_root)))
    for operation in operations:
        try:
            operation()
        except Exception as error:
            failure = failure or error
    if failure is not None:
        raise failure
