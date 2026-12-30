"""Item commands for browsers that retain their own provider, folder and selection."""

import toga
from toga.style import Pack
from toga.style.pack import COLUMN

from services.mobile_prompts import confirm as prompt_confirm

from .selection import FileSelectionUI


class ScopedFileActions(FileSelectionUI):
    """File commands for browsers with their own retained location and selection."""

    def item_actions(self, row):
        from ..item_commands import browser_item_commands
        from ..operations import FileSelectionMove

        app, provider = self.app, self.file_provider
        opener = self.open_folder if row['directory'] else self.open_file

        def move():
            action = FileSelectionMove(provider, ((row['path'], row['revision']),),
                                       on_complete=self.selection_destination_finished)
            return app.editor_picker().show_move_destination(action, start_folder=self.file_path)

        return browser_item_commands(app, provider, row,
            open_item=lambda: opener(row), details=lambda: self.browser.show_details_panel(self.page),
            rename=lambda: self.name_form('rename', row), move=move,
            copy_to=lambda: self.copy_files_to(provider, ((row['path'], row.get('revision')),)),
            duplicate=lambda: self.mutate('copy', row),
            delete=lambda: self.delete_item(row))

    async def delete_item(self, row):
        provider, generation = self.file_provider, self.app.navigation_generation
        if not await prompt_confirm(self.app.main_window, 'Delete ' + row['name'],
                                    'This permanently deletes the selected item and its contents.'):
            return False
        if self.file_provider is not provider or self.app.navigation_generation != generation:
            return False
        return await self.mutate('delete', row)

    async def mutate(self, kind, row=None, name='', *, reload=True):
        from ..operations import FileOperationRequest
        row = row or {}
        request = FileOperationRequest(kind, self.file_provider, row.get('path', self.file_path),
                                       name, expected_revision=row.get('revision'))
        if self.browser.closed or not await self.file_operations().run(lambda: request):
            return False
        if reload:
            await self.selection_destination_finished(self.file_status.value)
        return True

    def name_form(self, kind, row=None):
        from ...app.routes import dismiss_scoped_form
        from ...ui.filename_input import FilenameInput
        app, provider = self.app, self.file_provider
        title = 'New folder' if kind == 'new' else 'Rename'
        field = FilenameInput(placeholder='Folder name' if kind == 'new' else 'New name', style=Pack(height=48))
        if row is not None:
            field.set_filename(row['name'], directory=row['directory'])
        status = toga.Label('', style=Pack(margin_top=8))

        async def save(widget=None, **kwargs):
            if self.file_provider is not provider:
                return
            if await self.mutate(kind, row, field.value, reload=False):
                message = self.file_status.value
                if dismiss_scoped_form(app, view):
                    await self.selection_destination_finished(message)
            else:
                status.text = self.file_status.value

        view = toga.Box(children=[field, toga.Button(title, on_press=save, style=Pack(height=48)),
                                 toga.Button('Cancel', on_press=lambda widget: dismiss_scoped_form(app, view),
                                             style=Pack(height=48)), status],
                        style=Pack(direction=COLUMN, flex=1, margin=12))
        return app.show_view(view, destination=self.destination, route=f'folder-item-name:{id(view)}', title=title)
