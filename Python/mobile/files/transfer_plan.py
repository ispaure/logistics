"""Plan local file conflicts on the UI thread. Check revisions again during publication."""

import asyncio
from dataclasses import replace
from pathlib import PurePosixPath

from commonUtils.persistence.publication import mutation_lock
from commonUtils.persistence.transfers import cleanup_published
from commonUtils.runtime.operations import MutationResult, OperationCancelled, check_cancelled
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.mutations import copy_resource, delete_resource, inventory, move_resource
from commonUtils.runtime.resources.provider import capabilities
from services.mobile_prompts import Action, ChoicePrompt, Role, choose
from .drive_info import preflight


def existing(provider, target):
    try:
        return provider.entry(target)
    except FileNotFoundError:
        return None


def alternative(provider, target, folder, cancelled):
    path = PurePosixPath(target)
    stem, suffix = (path.name, '') if folder else (path.stem, path.suffix)
    for index in range(2, 10002):
        check_cancelled(cancelled)
        candidate = path.with_name(f'{stem} ({index}){suffix}').as_posix()
        if existing(provider, candidate) is None:
            return candidate
    raise ValueError('Choose a different destination.')


def ensure_closed(app, provider, path):
    from ..documents.mutations import _affected_text_path
    from .operations import FileOperationRequest
    request = FileOperationRequest('move', provider, path)
    owners = getattr(getattr(app, 'workspace', None), 'window_owners', None)
    for host in owners.hosts.values() if owners else (app,):
        sessions = getattr(host, 'private_sessions', None)
        for owner in list(sessions.controllers.values()) if sessions else ():
            reader = owner.crypt_reader
            if reader is not None and _affected_text_path(getattr(owner, '_crypt_reader_store', None),
                                                          reader, request) is not None:
                raise ValueError('Close the destination document before replacing it.')


async def conflict(app, request, provider, work, valid, choices, *, multiple=False):
    if not isinstance(provider, LocalFiles) or provider.private or request.provider.private:
        return request
    prior = await asyncio.to_thread(existing, provider, request.target)
    if not prior:
        return request
    source = await asyncio.to_thread(request.provider.entry, request.path)
    can_replace = (not prior['directory'] and not source['directory'] and capabilities(provider).replace
                   and prior['revision'] != source['revision'])
    decision = choices.get('all')
    if not decision or decision == 'replace' and not can_replace:
        if not getattr(app, 'main_window', None):
            raise FileExistsError('Destination already exists.')
        actions = [Action('keep', 'Keep both'), Action('skip', 'Skip')]
        if can_replace:
            actions.append(Action('replace', 'Replace file', Role.DESTRUCTIVE))
        if multiple:
            actions += [Action(a.id + '-all', a.label + ' · apply to remaining', a.role) for a in actions]
        actions.append(Action('later', 'Review later'))
        actions.append(Action('cancel', 'Cancel transfer', Role.CANCEL))
        decision = await choose(app.main_window, ChoicePrompt('Name already in use',
            f'“{prior["name"]}” exists here. Keep both adds a number to the new name.',
            actions, list_items=True, valid=valid))
        if not decision or decision == 'cancel' or not valid():
            work.cancel.set()
            raise OperationCancelled()
        if decision.endswith('-all'):
            decision = choices['all'] = decision[:-4]
    if decision == 'later':
        raise FileExistsError('Destination already exists. Review before retrying.')
    if decision == 'skip':
        return None
    if decision == 'replace' and can_replace:
        ensure_closed(app, provider, request.target)
        return replace(request, replace_revision=prior['revision'])
    target = await asyncio.to_thread(alternative, provider, request.target, source['directory'], work.cancel.is_set)
    return replace(request, target=target)


def transfer(request, destination, cancelled, progress):
    from services.documents.mutations import copy_document_tree
    source, path, target = request.provider, request.path, request.target
    moving = request.kind == 'move'
    external = getattr(source, 'external_storage', False) or getattr(destination, 'external_storage', False)
    if not moving and request.replace_revision is None:
        return copy_document_tree(source, path, target, destination=destination,
                                  expected_revision=request.expected_revision, cancelled=cancelled,
                                  progress=progress, preflight=preflight if external else None)
    with mutation_lock:
        if request.replace_revision is not None or external and not (
                moving and source.storage_id == destination.storage_id):
            rows = inventory(source, path, cancelled=cancelled)
            if request.expected_revision is not None and rows['']['revision'] != request.expected_revision:
                raise ValueError('The selected item changed. Select it again.')
            preflight(destination, target, rows)
        if request.replace_revision is not None:
            if (source.private or destination.private or not isinstance(destination, LocalFiles)
                    or moving and not capabilities(source).delete
                    or rows['']['revision'] == request.replace_revision):
                raise ValueError('Choose a different destination file.')
            copy_resource(source, path, destination, target, rows=rows, cancelled=cancelled,
                          progress=progress, replace_revision=request.replace_revision)
            if not moving:
                return target
            if external and hasattr(destination, 'require_connected'):
                destination.require_connected()
            result = cleanup_published(lambda: delete_resource(source, path, cancelled=cancelled, expected=rows),
                                       source_state=lambda: 'unchanged')
            return MutationResult(True, result.source_state, result.removed_paths)
        return move_resource(source, path, destination, target, cancelled=cancelled, progress=progress)
