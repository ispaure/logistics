"""One-way incremental backups between ordinary providers. No destination deletions."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from commonUtils.persistence.publication import mutation_lock
from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.resources.mutations import copy_resource, inventory, resource_digest
from services.mobile_prompts import Action, ChoicePrompt, Role, choose
from .drive_info import preflight
from .transfer_plan import ensure_closed, existing


@dataclass(frozen=True)
class Preview:
    origin: dict
    prior: dict
    added: tuple
    changed: tuple

    def summary(self):
        extra = len(self.prior.keys() - self.origin.keys())
        lines = [f'{len(self.added)} new · {len(self.changed)} changed · {extra} only at destination.',
                 'Files only at the destination will stay there.']
        for label, paths in (('New', self.added), ('Changed', self.changed)):
            lines.extend(f'{label} · {path or self.origin[""]["name"]}' for path in paths[:6])
            if len(paths) > 6:
                lines.append(f'… and {len(paths) - 6} more')
        return '\n'.join(lines)


def compare(source, path, revision, destination, target, cancelled):
    from features.archives.mobile.operations import ordinary
    if not ordinary(source) or not ordinary(destination) or not path or not target:
        raise ValueError('Choose an ordinary local or external folder.')
    origin, output = (Path(source.root) / path).resolve(), (Path(destination.root) / target).resolve()
    if origin == output or origin in output.parents or output in origin.parents:
        raise ValueError('Choose a destination outside the selected folder.')
    with mutation_lock:
        rows = inventory(source, path, cancelled=cancelled)
        if not rows['']['directory'] or rows['']['revision'] != revision:
            raise ValueError('Select the folder again before comparing.')
        prior = inventory(destination, target, cancelled=cancelled) if existing(destination, target) else {}
        changed = []
        for name, row in rows.items():
            check_cancelled(cancelled)
            old = prior.get(name)
            if old is None:
                continue
            if old['directory'] != row['directory']:
                raise ValueError(f'File and folder conflict at {name or target}. Choose another destination.')
            if not row['directory'] and (old['size'] != row['size'] or
                    resource_digest(source, row['path'], cancelled=cancelled) !=
                    resource_digest(destination, old['path'], cancelled=cancelled)):
                changed.append(name)
        return Preview(rows, prior, tuple(name for name in rows if name not in prior), tuple(changed))


def publish(plan, source, path, destination, target, replace, cancelled, progress):
    with mutation_lock:
        before = inventory(destination, target, cancelled=cancelled) if existing(destination, target) else {}
        if (plan.prior != before or inventory(source, path, cancelled=cancelled) != plan.origin):
            raise ValueError('Folders changed. Compare again before backing up.')
        chosen = plan.added + (plan.changed if replace else ())
        preflight(destination, target, {name: plan.origin[name] for name in chosen})
        for index, name in enumerate(chosen, 1):
            check_cancelled(cancelled)
            row = plan.origin[name]
            output = '/'.join(filter(None, (target, name)))
            progress(phase=f'Backing up item {index} of {len(chosen)}', done=0, total=None)
            if row['directory']:
                destination.mkdir(output)
            else:
                copy_resource(source, row['path'], destination, output, rows={'': row}, cancelled=cancelled,
                              replace_revision=plan.prior.get(name, {}).get('revision'), progress=progress)


async def review(app, source, row):
    from .operations import FileSelectionMove
    action = FileSelectionMove(source, ((row['path'], row['revision']),), kind='backup',
                               title='Compare folders', primary='Compare here')
    await app.editor_picker().show_move_destination(action, start_folder=row['path'].rpartition('/')[0])


async def run(picker, work, destination):
    from .operations import retiring_work
    from .transfer_queue import begin
    action = work.captured_operation.destination_action
    (path, revision), = action.entries
    target = '/'.join(filter(None, (work.location[1], path.rpartition('/')[2])))
    picker.save_as_status.value = 'Comparing folder contents…'
    plan = await retiring_work(lambda cancelled: compare(action.provider, path, revision, destination, target,
                                                         cancelled), work.cancel)
    if not picker._accepts(work):
        return
    actions = [Action('new', 'Copy new items')] if plan.added else []
    if plan.changed:
        actions.append(Action('update', 'Copy new and replace changed files', Role.DESTRUCTIVE))
    result = await choose(picker.app.main_window, ChoicePrompt('Compare with ' + target, plan.summary(),
        [*actions, Action('close', 'Close', Role.CANCEL)], valid=lambda: picker._accepts(work)))
    if not picker._accepts(work) or result not in ('new', 'update'):
        picker.save_as_status.value = 'No changes made.'
        return
    if result == 'update':
        for name in plan.changed:
            ensure_closed(picker.app, destination, plan.prior[name]['path'])
    begin(picker.app, work, destination)
    await retiring_work(lambda cancelled: publish(plan, action.provider, path, destination, target,
        result == 'update', cancelled, lambda **values: work.progress.publish(dict(values, verb='backup'))),
        work.cancel, completed=lambda _: setattr(work, 'committed', True))
    if picker._accepts(work):
        picker.save_as_status.value = 'Backup finished. Destination-only files were preserved.'
