"""Copy selected ordinary files directly to an unlocked remote without a mirror mapping."""

import asyncio
from pathlib import PurePosixPath

from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.resources.mutations import inventory
from commonUtils.runtime.resources.paths import resource_path
from services.mobile_prompts import Action, ChoicePrompt, Role, choose, confirm, message
from features.rclone.transfers.mobile.models import TransferOutcome
from features.rclone.transfers.mobile.transport import sync_copy


def available(app, provider):
    return bool(getattr(provider, 'external_storage', False) and app.feature_enabled('rclone')
                and getattr(getattr(app, 'cloud_client', None), 'package_records', ()))


async def destination(app, client, valid):
    remotes = app.cloud_controller().loaded_remote_names()
    cancel = Action('cancel', 'Cancel', Role.CANCEL)
    if not remotes:
        raise ValueError('Unlock a connection to upload files.')
    selected = await choose(app.main_window, ChoicePrompt('Upload to', 'Choose a connection.',
        [*(Action(str(i), name) for i, name in enumerate(remotes)), cancel], list_items=True, valid=valid))
    if not selected or selected == 'cancel' or not valid():
        return None
    remote = remotes[int(selected)]
    identity = await asyncio.to_thread(client.connection_identity, remote)
    path = ''
    while valid():
        rows = await asyncio.to_thread(client.entries, remote, path)
        folders = [resource_path(row['path']) for row in rows if row['directory']]
        actions = [Action('here', 'Upload here')]
        if path:
            actions.append(Action('up', 'Parent folder'))
        actions.extend(Action(str(i), PurePosixPath(folder).name) for i, folder in enumerate(folders))
        selected = await choose(app.main_window, ChoicePrompt('Upload to ' + remote, path or 'Top folder',
            [*actions, cancel], list_items=True, valid=valid))
        if not valid() or not selected or selected == 'cancel':
            return None
        if selected == 'here':
            return remote, identity, path
        path = path.rpartition('/')[0] if selected == 'up' else folders[int(selected)]


def upload(provider, entries, remote, identity, folder, client, generation, cancelled, progress):
    def check(active, job, stop):
        check_cancelled(stop)
        if active is not client or generation != client.generation:
            raise ValueError('The connection changed. Choose the destination again.')
        provider.require_connected()

    for index, (path, revision) in enumerate(entries, 1):
        check(client, None, cancelled)
        if not resource_path(path):
            raise ValueError('Choose a file or folder inside the drive.')
        rows = inventory(provider, path, cancelled=cancelled)
        if rows['']['revision'] != revision:
            raise ValueError('The selected item changed. Select it again.')
        target = '/'.join(filter(None, (folder, PurePosixPath(path).name)))
        job = dict(remote=remote, prefix=target, identity=identity, crypt=False)
        progress(phase=f'Uploading item {index} of {len(entries)}', done=0, total=0, files=0)
        sync_copy(job, client, check=check, local_path=lambda: provider._locate(path), push=True,
                  cancelled=cancelled, progress=progress, upload=dict(directory=rows['']['directory']))
        check(client, job, cancelled)
        if inventory(provider, path, cancelled=cancelled) != rows:
            raise ValueError('Source changed during upload. Check the destination.')
    return TransferOutcome('upload', status='complete')


async def upload_to(app, provider, entries):
    if app.cloud_busy or getattr(app, 'transfer_busy', False) or not available(app, provider):
        return
    client = app.cloud_client
    generation, navigation = client.generation, app.navigation_generation

    def valid():
        return (app.active_host and app.navigation_generation == navigation and app.cloud_client is client
                and client.generation == generation and not app.cloud_busy and not getattr(app, 'transfer_busy', False))

    try:
        choice = await destination(app, client, valid)
        if not choice or not valid():
            return
        remote, identity, folder = choice
        label = f'{remote}:{folder or "/"}'
        source = PurePosixPath(entries[0][0]).name if len(entries) == 1 else f'{len(entries)} items'
        if not await confirm(app.main_window, 'Upload to ' + label + '?',
                f'Copy {source} directly from the drive, including all files inside selected folders. '
                'An existing name stops the upload. Completed files stay in place.', valid=valid) or not valid():
            return

        def work(active, cancelled, progress):
            if active is not client:
                raise ValueError('Choose the connection again.')
            return upload(provider, entries, remote, identity, folder, client, generation, cancelled, progress)

        return await app.run_mirror_work(work, 'upload', source=source, destination=label,
                                         authority=(remote, identity))
    except (OSError, ValueError) as error:
        if valid():
            await message(app.main_window, 'Could not upload', str(error), valid=valid)
