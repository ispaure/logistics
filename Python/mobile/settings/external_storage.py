"""Manage Files folder permissions separately from the active browser session."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = 'Marc-André Voyer'
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


import toga
from toga.style import Pack
from toga.style.pack import COLUMN

from services.mobile_prompts import confirm, message
from ..files.apple_drives import Access
from ..files.external import external_roots, locations
from ..ui.metrics import BUTTON_HEIGHT
from ..workspaces.drive_actions import busy
from .forms import SettingsLabel, page, page_button


def forget_access(app, key):
    """A saved grant can be open in several windows. Release each matching scope."""
    if busy(app):
        raise OSError('Wait for transfers to finish, then try again.')
    Access(app.private_root).forget(key)
    owners = getattr(getattr(app, 'workspace', None), 'window_owners', None)
    for host in owners.hosts.values() if owners else (app,):
        for label, provider in external_roots(host).items():
            if getattr(provider, 'access_id', None) == key:
                locations(host).disconnect(label)


def external_storage(app):
    box = page('External Storage')
    box.add(SettingsLabel('Choose a folder in Files once. Logistics remembers access on this device '
                          'and shows available folders in Workspaces → Local → External.'))
    rows = toga.Box(style=Pack(direction=COLUMN))

    def browse(widget, **kwargs):
        app.show_workspaces()
        app.change_folder_source('Local')
        app.folder_local_buttons['External'].on_press()

    def refresh():
        for child in list(rows.children):
            rows.remove(child)
        try:
            items = Access(app.private_root).items()
        except (OSError, ValueError):
            rows.add(SettingsLabel('Could not read saved access. Try reopening Settings.'))
            return
        if not items:
            rows.add(SettingsLabel('No saved folders.'))
        for item in items:
            async def forget(widget, *, folder=item, **kwargs):
                generation = app.navigation_generation

                def valid():
                    return app.active_host and app.navigation_generation == generation

                if not await confirm(app.main_window, 'Forget “' + folder['name'] + '”?',
                        'Save open edits first. This closes access in all windows and leaves files on the drive.',
                        valid=valid) or not valid():
                    return
                try:
                    forget_access(app, folder['id'])
                except (OSError, ValueError) as error:
                    await message(app.main_window, 'Could not forget folder', str(error), valid=valid)
                refresh()

            rows.add(page_button('Forget ' + item['name'] + '…', on_press=forget, destructive=True,
                                 style=Pack(height=BUTTON_HEIGHT)))

    box.add(page_button('Browse external storage', on_press=browse, style=Pack(height=BUTTON_HEIGHT)))
    box.add(rows)
    box._settings_on_open = refresh
    return box
