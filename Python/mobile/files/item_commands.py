"""File-scoped menu commands, independent of the active editor."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import message as prompt_message

import asyncio
from functools import partial
from pathlib import Path


from commonUtils.runtime.resources.local import LocalFiles
from services.documents.storage import FileItem, document_display_name
from services.location_cache.sealing import keeping_for
from ..hubs import favourites
from ..system import outbound_share
from ..documents.sources import local_document_path, local_reference_available


def reference_available(app, source):
    if not source:
        return False
    kind = source.get('type')
    if kind == 'local':
        return local_reference_available(app, source)
    if kind not in {'remote', 'crypt', 'download'}:
        return False
    client = getattr(app, 'cloud_client', None)
    try:
        remote = client.resolve_remote(source['remote'], source['identity'], cipher=kind != 'remote')
    except (AttributeError, OSError, ValueError):
        return False
    field = 'identities' if kind == 'remote' else 'crypt_identities'
    return any(record.get(field, {}).get(remote) == source['identity']
               for record in client.package_records)


def row_actions(app, provider, row, *, anchor=None, opener=None, favourite=False):
    if provider is None or not row or row.get('directory') or not row.get('path'):
        return []
    item = FileItem(provider, row['path'], row.get('revision'))
    actions = []
    if favourite:
        try:
            source, cipher = favourites.resource_reference(app, provider, item.path)
            title = document_display_name(provider, item.path)
            actions.append(favourites.favourite_action(
                app, source, title, opener or dict(kind='file'), cipher, validate=item.validate))
        except (OSError, ValueError):
            pass
    if outbound_share.supported():
        actions.append((outbound_share.SEND, partial(outbound_share.send, app, item, anchor=anchor)))
    return actions


def browser_item_commands(app, provider, row, *, open_item, details, rename, move,
                          duplicate, delete, copy_to=None, document_actions=True):
    """Apply the same file and folder command policy to every browsing route."""
    from commonUtils.runtime.resources.provider import capabilities
    from services.documents.storage import document_writable
    from ..app.composition.archives import archive_commands
    from .local_sources import SharedFiles
    from .operations import can_copy_to

    if provider is None or not row or not row.get('path'):
        return []
    if isinstance(provider, SharedFiles) and provider.is_managed_collection(row['path']):
        return [('Open', open_item)]
    access = capabilities(provider)
    writable = not getattr(provider, 'read_only', False)
    actions = [('Open', open_item), ('Details', details)]
    if writable and access.rename:
        actions.append(('Rename…', rename))
    if copy_to is not None and can_copy_to(provider):
        actions.append(('Copy to…', copy_to))
    from features.rclone.remote.mobile.uploads import available, upload_to
    if available(app, provider):
        actions.append(('Upload to…', partial(upload_to, app, provider, ((row['path'], row.get('revision')),))))
    if row.get('directory') and not provider.private and isinstance(provider, LocalFiles):
        from .external import external_roots
        from features.archives.mobile.operations import ordinary
        if ordinary(provider) and (getattr(provider, 'external_storage', False) or external_roots(app)):
            from .backup import review
            actions.append(('Compare or back up…', partial(review, app, provider, row)))
    if writable and access.delete:
        actions.append(('Move…', move))
    if document_writable(provider):
        actions.append(('Duplicate', duplicate))
    if document_actions:
        actions.extend(app.file_item_actions(provider, row))
    actions.extend(archive_commands(app, provider, row))
    if writable and access.delete:
        actions.append(('Delete…', delete))
    return actions


def _resolve_reference(app, source):
    kind = source['type']
    if kind == 'local':
        path = local_document_path(app, source['path'])
        return FileItem(LocalFiles(path.parent), path.name), lambda: None
    from features.rclone.mobile.service import native_service
    from features.rclone.remote.access import NativeRemoteLocation
    from features.rclone.localcrypt.mobile.locations import LocalCryptLocation, OfflineCryptLocation
    from services.documents.collection_drive import collection_path

    client = getattr(app, 'cloud_client', None)
    if client is None:
        raise PermissionError('Unlock the file’s connection and try again.')
    identity = source['identity']
    remote = client.resolve_remote(source['remote'], identity, cipher=kind != 'remote')
    service = native_service(client)
    path = source['key']
    if kind == 'remote':
        provider = service.remotes.open(NativeRemoteLocation(remote, identity=identity))
    elif kind == 'crypt':
        provider = service.localcrypt.open(LocalCryptLocation(collection_path(app.private_root, True), remote,
            namespace=source['namespace'], storage_root=app.private_root, create=False, cipher_identity=identity))
    elif kind == 'download':
        copies = getattr(app, 'crypt_copies', None)
        if copies is None:
            raise PermissionError('Unlock the downloaded file’s connection and try again.')
        if copies.record(path)['identity'] != identity:
            raise ValueError('The downloaded file connection changed.')
        provider = service.localcrypt.open(OfflineCryptLocation(copies, path))
        path = provider.name
    else:
        raise ValueError('This file no longer has an opening reference.')
    return FileItem(provider, path), provider.close


def reference_folder_action(app, source):
    if not source or source['type'] not in {'local', 'remote', 'crypt', 'download'}:
        return []

    async def reveal():
        from ..documents.sources import show_folder_location
        if not app.active_host:
            return False
        try:
            if source['type'] == 'local':
                path = local_document_path(app, source['path'])
                if not path.is_file():
                    raise FileNotFoundError('The file is no longer at its saved location.')
                return await show_folder_location(app, dict(path=path))
            if source['type'] == 'remote':
                app.show_cloud(present=False)
                client = app.cloud_client
                remote = client.resolve_remote(source['remote'], None) if hasattr(client, 'resolve_remote') else source['remote']
                if not await app.require_remote_credentials_async(remote, resume=reveal):
                    return False
                return await show_folder_location(app, dict(remote=remote, key=source['key']))
            origin = app.navigation_generation
            item, close = await asyncio.to_thread(_resolve_reference, app, source)
            if not app.active_host or app.navigation_generation != origin:
                close()
                return False
            try:
                release = item.provider.acquire()
            except BaseException:
                close()
                raise
            try:
                return await show_folder_location(app, dict(provider=item.provider, key=item.path))
            finally:
                release()
        except (OSError, ValueError) as error:
            if app.active_host:
                await prompt_message(app.main_window, 'Could not show folder', str(error))
            return False

    return [('Show in folder', reveal)]


def reference_actions(app, source, title, opener, *, anchor=None, favourite=False):
    if not source or source['type'] not in {'local', 'remote', 'crypt', 'download'}:
        return []
    resolve = partial(_resolve_reference, app, source)
    actions = []

    def validate():
        item, close = resolve()
        try:
            item.validate()
        finally:
            close()

    if favourite:
        try:
            # The cache manager seals session-only favourites; locked ones cannot be kept.
            cipher = keeping_for(source=source, app=app, required=True).cipher
            actions.append(favourites.favourite_action(app, source, title, opener, cipher, validate=validate))
        except (OSError, ValueError):
            pass

    if outbound_share.supported():
        async def send():
            try:
                item, close = await asyncio.to_thread(resolve)
            except (OSError, ValueError) as error:
                if app.active_host:
                    await prompt_message(app.main_window, outbound_share.SEND, str(error))
                return False
            try:
                return await outbound_share.send(app, item, anchor=anchor)
            finally:
                close()
        actions.append((outbound_share.SEND, send))
    return actions


def native_menu(app, button, actions):
    import inspect
    from ..ui.action_menu import WorkspaceMenu

    def invoke(callback):
        if app.active_host:
            result = callback()
            if inspect.isawaitable(result):
                app.loop.create_task(result)

    button.document_actions = WorkspaceMenu(button, actions, invoke=invoke,
        context=lambda: app._impl.native, fallback=lambda: app.show_editor_actions(None, menu=button.document_actions))
    return button
