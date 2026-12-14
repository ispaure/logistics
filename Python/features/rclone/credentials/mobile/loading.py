"""Native load requests; the bridge remains the atomic publication authority."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from dataclasses import dataclass, field
from io import BytesIO
from typing import Callable

from commonUtils.runtime.operations import check_cancelled
from features.rclone.credentials.loading import CredentialStage, CredentialResult
from commonUtils.runtime.operations import drain_worker
from ...remote.mobile.cloud_bridge import PACKAGE_LIMIT, download_name


@dataclass(frozen=True)
class NativeCredentialLoad:
    access: object = field(repr=False)
    reference: object = field(repr=False)
    remember: bool = True
    view_current: Callable[[], bool] | None = field(default=None, repr=False)
    state_identity: str | None = None


@dataclass(frozen=True)
class NativeSMBLoad:
    name: str
    host: str
    user: str
    domain: str = ''
    port: str = '445'
    remember: bool = True


class _Package:
    def __init__(self, access, reference, state_identity):
        with access.open(reference) as (name, stream):
            self.data = stream.read(PACKAGE_LIMIT + 1)
        if len(self.data) > PACKAGE_LIMIT:
            raise ValueError('Credential ZIPs are limited to 1 MiB.')
        self.name = download_name(name)
        if state_identity is None and hasattr(access, 'state_identity'):
            state_identity = access.state_identity(self.name)
        self.state_identity = state_identity
        self._aliases = dict(access.aliases(reference)) if hasattr(access, 'aliases') else {}

    @contextmanager
    def open(self, reference=None):
        with BytesIO(self.data) as stream:
            yield self.name, stream

    def aliases(self, reference=None):
        return dict(self._aliases)


def prepare(client, request, password):
    if not isinstance(request, (NativeCredentialLoad, NativeSMBLoad)):
        raise TypeError('Choose a native credential package or SMB connection.')
    if type(request.remember) is not bool:
        raise ValueError('Choose saved or session-only credentials.')
    generation = client.generation
    secret = [password]
    try:
        package = (_Package(request.access, request.reference, request.state_identity)
                   if isinstance(request, NativeCredentialLoad) else None)
    except BaseException:
        secret.clear()
        raise

    def check_view(context):
        check_cancelled(context.cancelled)
        # Vault attachment may advance the generation inside this transaction.
        # At submission recheck the originating view and client independently.
        if not request.view_current():
            raise ValueError('Credential loading is no longer current. Try again.')

    def publish(context):
        if package is not None:
            guarded_import = getattr(client, 'import_package_guarded', None)
            if request.view_current is not None and guarded_import is not None:
                names = guarded_import(package, None, secret[0], remember=request.remember,
                                       before_submit=lambda: check_view(context))
            else:
                names = client.import_package(package, None, secret[0], remember=request.remember)
        else:
            names = client.add_smb(request.name, request.host, request.user, secret[0],
                                   request.domain, request.port, remember=request.remember)
        return CredentialResult(client.package_name, tuple(names), request.remember, client.generation)
    def close():
        secret.clear()
        if package is not None:
            package.data = b''
            package._aliases.clear()
    return CredentialStage(publish, lambda: client.generation == generation, close)


async def run_credentials(operation, *args, valid=lambda: True):
    """Keep publication ownership until a cancelled native worker retires."""
    import asyncio
    from threading import Event
    from features.rclone.credentials.loading import CredentialContext
    cancelled = Event()
    task = asyncio.create_task(asyncio.to_thread(operation, *args,
        context=CredentialContext(cancelled.is_set, valid)))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        cancelled.set()
        await drain_worker(task)
        raise
