"""Open removable storage without moving or reconfiguring the managed collection."""

import asyncio
from pathlib import Path

from services.mobile_prompts import Action, ChoicePrompt, Role, choose, confirm, message
from ..files.external import external_roots, locations, refresh_android


async def _apple_folder(app, valid):
    from commonUtils.ui.native.documents import pick_ios
    from rubicon.objc import ObjCClass
    if int(str(ObjCClass('UIDevice').currentDevice.systemVersion).split('.')[0]) < 13:
        raise ValueError('Selecting a folder in Files requires iOS 13 or later.')
    result = await pick_ios(app, folders_only=True)
    if not result or not valid():
        return None
    from ..files.apple_drives import Access
    provider = attach_folder(app, result[1])
    try:
        Access(app.private_root).remember(provider)
    except (OSError, ValueError, RuntimeError, TypeError, AttributeError):
        await message(app.main_window, 'Access for this session only',
                      'Files could not save access. You can still browse this folder.', valid=valid)
    return provider


def attach_folder(app, url, *, expected_volume=''):
    from services.documents.collection_drive import shared_documents_path
    excluded = (Path(app.private_root), shared_documents_path(app.private_root))
    return locations(app).attach_url(url, excluded=excluded, expected_volume=expected_volume)


async def choose_external(app, valid, *, from_picker=False):
    apple = type(app._impl).__module__.startswith('toga_iOS.')
    if apple and from_picker:
        return await _apple_folder(app, valid)
    if not apple:
        from ..settings.storage import all_files_allowed, android_sdk
        refresh_android(app, required=True)
        if not all_files_allowed():
            if await confirm(app.main_window, 'Allow external storage?',
                    'Android requires All files access to browse USB drives and SD cards. '
                    'Enable it in Settings, then return and tap External storage again.', valid=valid):
                try:
                    app.allow_collection_storage()
                except Exception as error:
                    raise OSError('Open Android Settings and allow All files access for Logistics.') from error
            return None
    from .drive_actions import Shortcuts, disconnect, reconnect, shortcut_label
    from ..files.drive_info import space
    roots = external_roots(app)
    saved = None if from_picker or not getattr(app, 'private_root', None) else Shortcuts(app.private_root)
    shortcuts = {item['id']: item for item in saved.items} if saved else {}
    if not roots and not shortcuts:
        if apple:
            return await _apple_folder(app, valid)
        detail = ('On this Android version only app storage on removable cards is available.'
                  if android_sdk() < 30 else 'Connect a USB drive or insert an SD card, then try again.')
        detail += (' Check that it appears in Android Storage and that Logistics has access. '
                   'If it disconnects, check the cable or use a powered hub. '
                   'Unsupported formats may not mount. Do not format a drive containing files you need.')
        await message(app.main_window, 'No external storage found', detail, valid=valid)
        return None

    choices = []
    for label, provider in roots.items():
        try:
            detail = await asyncio.to_thread(space, provider)
        except OSError:
            detail = 'Disconnected'
        choices.append(Action(label, label + ' · ' + detail))
    choices.extend(Action(key, 'Remembered · ' + shortcut_label(item)) for key, item in shortcuts.items())
    if shortcuts:
        choices.append(Action('forget', 'Forget a folder…'))
    if apple:
        choices.append(Action('add', 'Choose another folder…'))
    if roots and not from_picker:
        choices.append(Action('remove', 'Disconnect folder…' if apple else 'Eject in Android Storage…'))
    cancel = Action('cancel', 'Cancel', Role.CANCEL)
    result = await choose(app.main_window, ChoicePrompt('External storage',
        'Choose a location to browse. Writable locations also appear in transfer and save destinations.',
        [*choices, cancel], list_items=True, valid=valid))
    if not valid():
        return None
    if result in shortcuts:
        return await reconnect(app, shortcuts[result], roots, valid)
    if result == 'forget':
        key = await choose(app.main_window, ChoicePrompt('Forget folder', 'Files on the drive will remain.',
            [*(Action(k, shortcut_label(v)) for k, v in shortcuts.items()), cancel], list_items=True, valid=valid))
        if key in shortcuts and valid():
            saved.remove(key)
        return None
    if result == 'add':
        return await _apple_folder(app, valid)
    if result == 'remove':
        label = await choose(app.main_window, ChoicePrompt('Disconnect folder',
            'Finish transfers and save open edits first. Disconnecting leaves the files on the drive.',
            [*(Action(name, name) for name in roots), cancel], list_items=True, valid=valid))
        if valid() and label in roots and locations(app).roots.get(label) is roots[label]:
            await disconnect(app, roots[label], valid)
        return None
    return roots.get(result)


async def open_external(app, *, choose_folder=False):
    generation = app.navigation_generation

    def valid():
        return app.active_host and app.navigation_generation == generation

    try:
        provider = await (_apple_folder(app, valid) if choose_folder else choose_external(app, valid))
        if provider is not None and valid():
            provider, folder = provider if isinstance(provider, tuple) else (provider, '')
            provider.require_connected()
            await app.show_files(location=(provider.label, folder), location_provider=provider)
    except (OSError, ValueError, RuntimeError) as error:
        if valid():
            await message(app.main_window, 'Could not open external storage', str(error), valid=valid)
