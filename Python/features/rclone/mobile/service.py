"""Compose native credentials, resource sessions and transfers for one client."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from features.rclone.composition.service import CredentialService, LocalCryptService, RcloneService
from features.rclone.remote.access import NativeRemoteLocation, RemoteService
from features.rclone.localcrypt.mobile.locations import LocalCryptLocation, OfflineCryptLocation
from ..credentials.mobile.adapter import NativeCredentials


def native_service(client):
    """One composition per client; grants follow the shared native generation."""
    if '_rclone_service' not in client.__dict__:
        credentials = CredentialService(NativeCredentials(client))

        def open_resource(location):
            from features.rclone.localcrypt.mobile.resources import CryptFiles, DownloadedCryptFile
            if isinstance(location, OfflineCryptLocation):
                if location.copies.client is not client:
                    raise ValueError('This encrypted copy belongs to another credential client.')
                return DownloadedCryptFile(location.copies, location.key)
            if not isinstance(location, LocalCryptLocation):
                raise TypeError('Choose a managed LocalCrypt location or an existing offline copy.')
            return CryptFiles(location.root, client, location.remote,
                              namespace=location.namespace, storage_root=location.storage_root,
                              create=location.create, cipher_identity=location.cipher_identity)

        def open_remote(location):
            if not isinstance(location, NativeRemoteLocation):
                raise TypeError('Choose a native remote location.')
            from ..remote.mobile.resources import NativeRemoteResources
            return NativeRemoteResources(client, location)

        def transfer_plan(request):
            from features.rclone.transfers.mobile.plan import build_plan
            return build_plan(client, request, credentials)

        from features.rclone.transfers.service import TransferService
        client._rclone_service = RcloneService(
            credentials=credentials,
            localcrypt=LocalCryptService(open_resource),
            remotes=RemoteService(open_remote),
            transfers=TransferService(transfer_plan))
    return client._rclone_service
