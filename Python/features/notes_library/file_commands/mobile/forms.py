"""Forms for creating and renaming entries in the mobile Notes Library."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import posixpath
from pathlib import PurePosixPath
from textwrap import fill

import toga
from services.mobile_sizes import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN

from commonUtils.runtime.operations import OperationCancelled
from services.documents.names import document_name
from ...files.operations import renamed_path
from ...core.documents import MARKDOWN, document_labels, document_suffix
from .destination import LibraryDestination


class LibraryFileForms:
    """Present file commands through the browser's existing Notes routes."""

    def new_note(self, widget=None, **kwargs):
        async def choose():
            if not self.valid() or self.file_command_busy or not self.library.supports('create'):
                return False
            side, origin = self.sidebar.side, self.host.destination()
            request = self.file_action_request = getattr(self, 'file_action_request', 0) + 1
            extension = await self.host.choose_type() if self.host.choose_type else 'md'
            if (self.valid() and self.file_action_request == request and self.host.destination() == origin
                    and self.host.view_current(self.view) and extension in document_labels()):
                return self.name_document(extension, return_side=side)
        return self.host.loop.create_task(choose())

    def name_document(self, extension, filename='', *, return_side=None):
        stored = document_suffix(extension)
        suffixes = MARKDOWN if stored == 'md' else {'.' + stored}
        suffix = PurePosixPath(filename).suffix
        suffix = suffix if suffix.lower() in suffixes else '.' + stored
        name = self.host.presentation.filename_input(
            value=filename, extension=suffix, placeholder='Untitled', style=Pack(height=BUTTON_HEIGHT))
        status = toga.Label('')

        async def next_step(widget=None, **kwargs):
            if not self.file_action_current(form):
                return
            try:
                filename = document_name(name.value or 'Untitled.' + stored)
                if PurePosixPath(filename).suffix.lower() not in suffixes:
                    filename += '.' + stored
                await self.choose_location(filename, extension, self.selected_parent())
            except (OSError, ValueError) as error:
                status.text = str(error)
        form = toga.Box(children=[toga.Label('Name your document', style=Pack(font_size=20)),
            toga.Label(document_labels()[extension]), name, status,
            toga.Button('Choose location', on_press=next_step, style=Pack(height=BUTTON_HEIGHT)),
            toga.Button('Cancel', on_press=lambda widget: self.return_from_file_action(view=form), style=Pack(height=BUTTON_HEIGHT))],
            style=Pack(direction=COLUMN, margin=16))
        return self.show_file_action(form, title='New document', route='notes-new', return_side=return_side)

    async def choose_location(self, name, extension, parent):
        naming = getattr(self, 'file_action_view', None)
        if not self.file_action_current(naming) or not self.host.view_current(naming):
            return
        relative = posixpath.relpath(self.contained(parent) or '.', self.root or '.')

        async def create(target, chooser):
            await self._create_document(name, extension, target, current=chooser.current)

        def back():
            self.host.show_view(naming, destination=self.destination, route='notes-new', title='New document')

        chooser = LibraryDestination(self, title=name, primary='Create here',
            eligible=lambda target: self.library.supports('create'), submit=create,
            cancel=lambda: self.return_from_file_action(view=naming), back=back)
        self.folder_chooser = chooser
        if not self.host.show_view(chooser.view, destination=self.destination,
                                   route='notes-new-location', title='Choose location'):
            self.clear_folder_chooser()
            return
        await chooser.navigate('' if relative == '.' else relative)

    def manage_entry(self, *, folder=False, move=False, return_side=None, path=None):
        if not self.valid() or not self.library.supports('rename' if move else 'create'):
            return False
        source = (self.selected_path if path is None else path) if move else None
        if move and source is None:
            return False
        title = 'Rename' if move else 'New folder'
        initial = PurePosixPath(source).name if move else ''
        directory = not move or self.library.provider.entry(source)['directory']
        name = self.host.presentation.filename_input(value=initial, directory=directory, style=Pack(height=BUTTON_HEIGHT))
        status = toga.Label('Links are not rewritten.' if move else '')
        submit_button = toga.Button('Rename' if move else 'Create folder', style=Pack(height=BUTTON_HEIGHT))
        cancel = toga.Button('Cancel', on_press=lambda widget: self.return_from_file_action(view=action_view),
                             style=Pack(height=BUTTON_HEIGHT))
        parent = self.selected_parent()

        async def submit(widget=None, **kwargs):
            if self.file_command_busy or not self.file_action_current(action_view):
                return
            submit_button.enabled = cancel.enabled = False
            try:
                if move:
                    target = renamed_path(source, name.value)
                    if not await self.move_entry_to(source, target):
                        if self.file_action_current(action_view):
                            status.text = self.notice.text
                        return
                elif not await self._create_folder(name.value, parent):
                    return
                self.return_from_file_action(view=action_view)
                if not move and self.valid():
                    self.refresh_reader_actions()
            except OperationCancelled:
                return
            except (OSError, ValueError) as error:
                if self.file_action_current(action_view):
                    status.text = str(error) if move else fill(str(error)[:180], width=28)
            finally:
                submit_button.enabled = cancel.enabled = True
        submit_button.on_press = submit
        form = toga.Box(children=[toga.Label(title, style=Pack(font_size=20)),
            toga.Label('Name' if move else 'Folder name'),
            name, status, submit_button, cancel], style=Pack(direction=COLUMN, margin=16))
        action_view = toga.ScrollContainer(content=form, horizontal=False, style=Pack(flex=1))
        return self.show_file_action(action_view,
                                     route='notes-manage', title=title, return_side=return_side)
