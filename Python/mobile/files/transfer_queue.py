"""Bounded, per-window history of foreground file transfers. Never persist grants."""

from dataclasses import dataclass, replace

from services.mobile_prompts import Action, ChoicePrompt, Role, choose, message


@dataclass
class Batch:
    verb: str
    destination: str
    cancel: object
    request: object
    active: bool = True
    status: str = 'Preparing'
    complete: bool = False

    def finish(self, success, remaining=None):
        if not self.active:
            return
        self.active = False
        self.complete = success
        if success:
            self.request = None
        elif remaining is not None:
            self.request = replace(self.request, entries=remaining) if remaining else None
        self.status = 'Finished' if success else 'Stopped' if self.cancel.is_set() else 'Needs review'
        self.cancel = None


def begin(app, work, provider):
    action = work.captured_operation.destination_action
    if action.provider.private or provider.private or getattr(action, 'on_complete', None) is not None:
        return
    if not hasattr(app, '_file_transfers'):
        app._file_transfers = []
    title = getattr(action, 'title', 'Move')
    row = Batch(title, ' / '.join(filter(None, work.location)), work.cancel, action)
    app._file_transfers.insert(0, row)
    del app._file_transfers[32:]
    work.batch = row


async def show(app):
    generation = app.navigation_generation

    def valid():
        return app.active_host and app.navigation_generation == generation

    rows = list(getattr(app, '_file_transfers', ()))
    actions = [Action(str(i), f'{job.verb} · {job.status} · {job.destination}') for i, job in enumerate(rows)]
    if any(not job.active for job in rows):
        actions.append(Action('clear', 'Clear finished and stopped items'))
    cancel = Action('cancel', 'Close', Role.CANCEL)
    key = await choose(app.main_window, ChoicePrompt('File transfers',
        'Copies, moves and backups in this window. Keep the transfer screen open until copying finishes.',
        [*actions, cancel], list_items=True, valid=valid))
    if not valid() or not key or key == 'cancel':
        return
    if key == 'clear':
        app._file_transfers[:] = [job for job in app._file_transfers if job.active]
        return
    row = rows[int(key)]
    if row.active:
        stop = await choose(app.main_window, ChoicePrompt(row.verb, row.status,
            [Action('stop', 'Stop transfer', Role.DESTRUCTIVE), cancel], valid=valid))
        if stop == 'stop' and row.active and valid():
            row.cancel.set()
    elif row.request is not None and not app.cloud_busy:
        retry = await choose(app.main_window, ChoicePrompt(row.verb, 'Review both locations before retrying.',
            [Action('retry', 'Choose destination again…'), cancel], valid=valid))
        if retry == 'retry' and valid():
            try:
                action = row.request
                if getattr(action.provider, 'external_storage', False):
                    action.provider.require_connected()
                await app.editor_picker().show_move_destination(action, start_folder='')
            except (OSError, ValueError) as error:
                await message(app.main_window, 'Could not retry transfer', str(error), valid=valid)
    else:
        await message(app.main_window, row.verb, row.status + '\n' + row.destination, valid=valid)
