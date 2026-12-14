"""Desktop service composition over the existing credential and CLI authorities."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from .service import CredentialService, LocalCryptService, RcloneService
from ..credentials.desktop_publication import DesktopCredentials
from ..remote.access import DesktopRemoteLocation, RemoteService
from ..transfers.service import TransferService


def _open_localcrypt(connection):
    from ..localcrypt.backend import CryptResources
    return CryptResources(connection)


def open_remote(location, *, binary=None):
    if not isinstance(location, DesktopRemoteLocation):
        raise TypeError('Choose an explicit credential config and remote.')
    from ..remote.resources import RemoteResources
    from ..remote import executable
    if binary is None:
        binary = executable.ensure_rclone()
    if binary is None:
        raise ValueError('The rclone executable is required to browse remotes.')
    return RemoteResources(location.config, location.remote, binary=binary)


def _create_service():
    credentials = CredentialService(DesktopCredentials())

    def transfer_plan(request):
        from ..transfers.desktop_planning import build_plan
        return build_plan(request, credentials)

    return RcloneService(
        credentials=credentials,
        localcrypt=LocalCryptService(_open_localcrypt),
        remotes=RemoteService(open_remote),
        transfers=TransferService(transfer_plan))


service = _create_service()
