"""Choose where to send a captured selection and start the admitted transfer."""

from services.mobile_prompts import Action, ChoicePrompt, Role, choose


async def copy_selection(window, *, current, finish, local, remote, include_tablet):
    """The browser owns the selection, the session admits it, and the transfer owns delivery."""
    choice = 'local'
    if remote is not None:
        caption = 'Device, drive or reMarkable…' if include_tablet else 'Device or drive…'
        choice = await choose(window, ChoicePrompt('Copy selected items', 'Choose a destination.',
            [Action('local', caption), Action('remote', 'Upload to…'), Action('cancel', 'Cancel', Role.CANCEL)],
            valid=current))
    if choice not in ('local', 'remote') or not current():
        return
    finish()
    return await (remote if choice == 'remote' else local)()
