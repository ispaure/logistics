"""Explicit drive actions. Remembered locations are hints, never saved permissions."""

import asyncio
from pathlib import PurePosixPath

from commonUtils.runtime.resources.paths import resource_path
from services.mobile_prompts import Action, ChoicePrompt, Role, choose, confirm, message
from ..files.drive_info import description
from ..files.external import locations
from ..files.folder_pins import Locations


class Shortcuts(Locations):
    filename = 'external-folders.json'

    @staticmethod
    def validate(item):
        if (not isinstance(item, dict) or item.get('kind') not in ('android', 'files')
                or not isinstance(item.get('connection'), str) or not 0 < len(item['connection']) <= 255
                or resource_path(item['connection']) != item['connection'] or '/' in item['connection']):
            raise ValueError('Invalid drive shortcut.')
        Locations.validate(dict(item, kind='local', connection=''))
        if resource_path(item['path']) != item['path']:
            raise ValueError('Invalid drive folder.')


def busy(app):
    owners = getattr(getattr(app, 'workspace', None), 'window_owners', None)
    for host in owners.hosts.values() if owners else (app,):
        if (getattr(host, 'cloud_busy', False) or getattr(host, 'transfer_busy', False)
                or getattr(host, '_storage_changing', False)
                or any(job.active for job in getattr(host, '_file_transfers', ()))):
            return True
    return False


async def disconnect(app, provider, valid):
    if busy(app):
        await message(app.main_window, 'Storage is in use', 'Wait for the operation to finish, then try again.',
                      valid=valid)
        return
    android = provider.volume.android
    detail = ('Use Eject in Android Storage before unplugging.' if android else
              'This releases folder access in Logistics. Check Files for any ongoing copies before unplugging.')
    if not await confirm(app.main_window, 'Open Storage settings?' if android else 'Disconnect folder?',
                         'Save any open edits first. ' + detail, valid=valid):
        return
    if not valid() or busy(app) or locations(app).roots.get(provider.label) is not provider:
        return
    if android:
        await app.storage_controller()._open_android_storage_settings()
    else:
        locations(app).disconnect(provider.label)


async def reconnect(app, item, roots, valid):
    from .external import _apple_folder
    if item['kind'] == 'android':
        matched = [p for p in roots.values() if p.volume.android and p.volume.uuid == item['connection']]
        if len(matched) != 1:
            raise OSError('Reconnect this drive. Check its permissions in Android Storage.')
        provider = matched[0]
    else:
        if not await confirm(app.main_window, 'Choose the original folder',
                             'In Files, select “' + item['connection'] + '” again to allow access.', valid=valid):
            return None
        provider = await _apple_folder(app, valid)
        if provider is None:
            return None
        if provider.root.name != item['connection']:
            raise ValueError('That folder has a different name. Open it from External storage instead.')
    if not (await asyncio.to_thread(provider.entry, item['path']))['directory']:
        raise ValueError('Choose the folder again.')
    return provider, item['path']


async def drive_options(app, provider, path):
    generation = app.navigation_generation

    def valid():
        return app.active_host and app.navigation_generation == generation

    try:
        android = provider.volume.android
        kind, key = ('android', provider.volume.uuid) if android else ('files', provider.root.name)
        actions = []
        if key and (android or path):
            actions.append(Action('remember', 'Remember this folder' if android else 'Save folder shortcut'))
        actions.extend([Action('disconnect', 'Eject in Android Storage…' if android else 'Disconnect folder…'),
                        Action('cancel', 'Close', Role.CANCEL)])
        info = await asyncio.to_thread(description, provider)
        note = ('Wait for transfers to finish before disconnecting.' if busy(app) else
                'Save open edits before disconnecting.')
        result = await choose(app.main_window, ChoicePrompt(provider.label, info + '\n' + note, actions, valid=valid))
        if not valid():
            return
        if result == 'disconnect':
            await disconnect(app, provider, valid)
        elif result == 'remember' and key and await confirm(app.main_window, 'Remember folder?',
                'Save the drive identifier or folder name and relative path on this device. '
                'Files may ask for access again.', valid=valid):
            provider.require_connected()
            Shortcuts(app.private_root).pin(kind, path, key)
            detail = 'Find it under External storage.' if android else 'Find it under External → Folder shortcuts.'
            await message(app.main_window, 'Folder remembered', detail, valid=valid)
    except (OSError, ValueError) as error:
        await message(app.main_window, 'Drive unavailable', str(error), valid=valid)


def shortcut_label(item):
    return ' / '.join(filter(None, (item['connection'], item['path'])))


async def open_library(app, provider, folder):
    from features.notes_library.mobile.sessions import find_note_library, open_library_session
    generation = app.navigation_generation
    try:
        path = (PurePosixPath(folder) / 'note.md').as_posix()
        root = await asyncio.to_thread(find_note_library, provider, path)
        if not app.active_host or app.navigation_generation != generation:
            return
        if root is None or root != folder:
            raise ValueError('Open the folder containing the Notes Library settings, then try again.')
        return await open_library_session(app, provider, root)
    except (OSError, ValueError) as error:
        await message(app.main_window, 'Could not open library', str(error))
