"""Library settings on mobile (the document menu's Library settings…).

The same ``.noteslibrary/settings.json`` the desktop Library Settings dialog
edits (see ``features.notes_library.config.library_folder``).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import posixpath

import toga
from toga.style import Pack
from toga.style.pack import COLUMN

from services.mobile_sizes import BUTTON_HEIGHT
from ..config.library_folder import (
    BESIDE_NOTE, DEFAULT_ATTACHMENT_FOLDER, LibrarySettings, read_settings, save_settings)
from ..obsidian_compat.vault_config import attachment_folder_setting

BESIDE, IN_FOLDER = 'Next to the note', 'In one folder of the library'
ROUTE, TITLE = 'notes-settings', 'Library settings'


def folder_label(folder):
    return folder or 'Top level'


def _is_folder(library, folder):
    try:
        return library.provider.entry(posixpath.join(library.root or '', folder))['directory']
    except (OSError, ValueError, KeyError):
        return False


async def show_library_settings(owner):
    """Show the settings form for ``owner``'s library (a mobile Notes Library)."""
    if not owner.valid():
        return False
    library = owner.library
    settings, vault = await asyncio.to_thread(
        lambda: (read_settings(library), attachment_folder_setting(library)))
    state = dict(folder=DEFAULT_ATTACHMENT_FOLDER if settings.folder is None else settings.folder)

    choice = toga.Selection(items=[BESIDE, IN_FOLDER], style=Pack(height=BUTTON_HEIGHT))
    choice.value = BESIDE if settings.folder is None else IN_FOLDER
    folder = toga.Label(folder_label(state['folder']))
    choose = toga.Button('Choose folder…', style=Pack(height=BUTTON_HEIGHT))
    status = toga.Label('')
    note = toga.Label(f'Until you choose here, the vault’s own setting is used (“{vault}”).'
                      if vault and settings.attachment_folder is None else '')
    save = toga.Button('Save', style=Pack(height=BUTTON_HEIGHT), enabled=library.writable)
    cancel = toga.Button('Cancel', style=Pack(height=BUTTON_HEIGHT))

    def sync(widget=None, **kwargs):
        in_folder = choice.value == IN_FOLDER
        choose.enabled = in_folder and library.writable
        folder.text = folder_label(state['folder']) if in_folder else ''

    async def submit(widget=None, **kwargs):
        if not owner.file_action_current(view):
            return
        chosen = (LibrarySettings(BESIDE_NOTE) if choice.value == BESIDE
                  else LibrarySettings.in_folder(state['folder']))
        save.enabled = cancel.enabled = False
        try:
            await asyncio.to_thread(save_settings, library, chosen)
        except (OSError, ValueError) as error:
            if owner.file_action_current(view):
                status.text = str(error)
            return
        finally:
            save.enabled, cancel.enabled = library.writable, True
        owner.return_from_file_action(view=view)

    async def pick(widget=None, **kwargs):
        from ..file_commands.mobile.destination import LibraryDestination
        if not owner.file_action_current(view):
            return

        def back():
            owner.clear_folder_chooser()
            owner.host.show_view(view, destination=owner.destination, route=ROUTE, title=TITLE)

        async def use(target, chooser):
            relative = posixpath.relpath(target or '.', library.root or '.')
            state['folder'] = '' if relative == '.' else relative
            back()
            sync()

        chooser = LibraryDestination(owner, title='Attachment folder', primary='Use this folder',
                                     eligible=lambda target: True, submit=use, cancel=back)
        owner.folder_chooser = chooser
        if not owner.host.show_view(chooser.view, destination=owner.destination,
                                    route='notes-settings-folder', title='Choose folder'):
            owner.clear_folder_chooser()
            return
        # Paths here are relative to the library; a folder not made yet opens the top level.
        exists = await asyncio.to_thread(_is_folder, library, state['folder'])
        await chooser.navigate(state['folder'] if exists else '')

    choice.on_change = sync
    choose.on_press = pick
    save.on_press = submit
    cancel.on_press = lambda widget: owner.return_from_file_action(view=view)
    form = toga.Box(children=[
        toga.Label(TITLE, style=Pack(font_size=20)),
        toga.Label('Pasted and dropped files'),
        toga.Label('Pictures pasted into a note, and files added from outside the library, are saved here.'),
        choice, folder, choose, note, status, save, cancel], style=Pack(direction=COLUMN, margin=16))
    view = toga.ScrollContainer(content=form, horizontal=False, style=Pack(flex=1))
    sync()
    return owner.show_file_action(view, route=ROUTE, title=TITLE)
