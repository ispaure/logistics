"""File and folder commands in the browser: actions menu, cut and paste, rename, delete, move and opening."""

from pathlib import Path

import toga
from toga.style import Pack

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.provider import capabilities
from services.mobile_prompts import confirm as prompt_confirm

from .read_availability import local_read_available


class FileItemActions:
    """Offer and run the commands for the current folder and its selected item."""

    def show_file_actions(self, widget=None, *, operation=None, **kwargs):
        if self.cloud_busy:
            return
        if operation == 'move':
            try:
                provider, path = self.selected_file()
            except ValueError as error:
                self.file_status.value = str(error)
                return
            if not self.file_operations().host.allowed(False):
                return
            from ..operations import FileOperationRequest
            row = self.file_rows.get(self.file_selection.value)
            request = FileOperationRequest('move', provider, path, expected_revision=row.get('revision'))
            return self.loop.create_task(self.editor_picker().show_move_destination(request, start_folder=self.file_path))
        box = self.file_operation_view.content
        for child in list(box.children):
            box.remove(child)
        selected = self.file_rows.get(self.file_selection.value)
        item_action = operation == 'rename'
        title = selected['name'] if item_action and selected else Path(self.file_path).name or 'Folder actions'
        box.add(toga.Label(title, style=Pack(font_size=20, margin_bottom=12)))
        if operation in ('new', 'rename'):
            if operation == 'rename' and selected:
                self.file_name.set_filename(selected['name'], directory=selected['directory'])
            else:
                self.file_name.set_filename('', directory=True)
            self.file_name.placeholder = 'Folder name' if operation == 'new' else 'New name'
            box.add(self.file_name)
            box.add(self.file_commands[3 if operation == 'new' else 4])
        else:
            for label, callback in self.current_folder_commands():
                async def run(widget=None, target=callback, **kw):
                    import inspect
                    result = target()
                    if inspect.isawaitable(result):
                        await result
                box.add(toga.Button(label, on_press=run, style=Pack(height=48, margin_bottom=4)))
        box.add(self.file_action_status)
        box.add(toga.Button('Return to files', on_press=self.show_files, style=Pack(height=48, margin_top=12)))
        self.show_view(self.file_operation_view, destination='files', route='file-actions', title='File actions')

    def current_folder_commands(self):
        provider = self.file_provider
        access = capabilities(provider)
        commands = []
        if getattr(provider, 'external_storage', False):
            from ...workspaces.drive_actions import drive_options, open_library
            folder = self.file_path
            commands.append(('Drive details…', lambda: drive_options(self.app, provider, folder)))
            if self.app.feature_enabled('notes_library'):
                commands.append(('Open as Notes Library', lambda: open_library(self.app, provider, folder)))
        if access.create and not getattr(provider, 'read_only', False):
            commands.append(('New folder…', lambda: self.show_file_actions(operation='new')))
        if self.can_select_file_entries(provider):
            commands.append(('Select items', self.begin_file_selection))
        if self.can_edit_comic_metadata(provider):
            folder = self.file_path
            commands.append(('Edit comic metadata…', lambda: self.edit_local_comic_folder(folder=folder)))
        return commands

    def can_edit_comic_metadata(self, provider):
        """Comics in ordinary local folders and unlocked LocalCrypt folders can be edited together."""
        from features.rclone.localcrypt.mobile.resources import CryptFiles
        return (self.app.feature_enabled('reading') and isinstance(provider, LocalFiles)
                and not getattr(provider, 'read_only', False)
                and (not provider.private or isinstance(provider, CryptFiles)))

    def file_item_commands(self, *, context=None, row=None):
        if context is None:
            provider = self.file_provider
            selected = row if row is not None else self.file_rows.get(self.file_selection.value)
        else:
            provider, _, selected = context

        from ..item_commands import browser_item_commands
        opener = self.enter_file_folder if selected and selected['directory'] else self.read_managed_file
        return browser_item_commands(self.app, provider, selected,
            open_item=opener, details=self.show_file_details,
            rename=lambda: self.show_file_actions(operation='rename'),
            move=lambda: self.show_file_actions(operation='move'),
            copy_to=lambda: self.copy_files_to(provider, ((selected['path'], selected.get('revision')),)),
            duplicate=lambda: self.duplicate_file(provider, selected),
            delete=self.delete_file, document_actions=context is None)

    def update_file_selection_controls(self, visible):
        browser = self.file_browser
        header = browser.location_bar
        if visible:
            header._file_selection_actions = [(control, control.style.display, control.style.visibility)
                for control in (browser.search_button, browser.view_switch, self.file_actions_button)]
            for control, _, _ in header._file_selection_actions:
                control.style.update(display='none', visibility='hidden')
        else:
            for control, display, visibility in header._file_selection_actions:
                control.style.update(display=display, visibility=visibility)
            del header._file_selection_actions
            self._update_file_actions_visibility()
        header.update_back_icon()
        if getattr(header, '_android_title', False):
            header.balance_android_title()
        if self.app.routes.apple and getattr(header, '_native_title_mounted', False):
            self.app.adaptive.render()

    def pending_file_cut(self):
        cut = getattr(self, '_file_cut', None)
        client = self.cloud_client
        if cut is not None and cut[0].private and cut[2] != (client, getattr(client, 'generation', None)):
            self._file_cut = cut = None
        return cut

    def file_move_shortcut(self, key):
        from commonUtils.runtime.resources.provider import capabilities

        if (not self.active_host or self.cloud_busy or self.file_browser.navigation_busy
                or self.file_provider is None):
            return False
        access = capabilities(self.file_provider)
        if key == 'x' and access.delete:
            if not self.file_checked and self.file_selection.value not in self.file_rows:
                return False
            self.cut_files()
            return True
        if key == 'v' and access.create and access.rename and access.delete and self.pending_file_cut():
            task = getattr(self, '_file_paste_shortcut_task', None)
            if task is None or task.done():
                self._file_paste_shortcut_task = self.loop.create_task(self.paste_files())
            return True
        return False

    def cut_files(self, widget=None, **kwargs):
        provider = self.file_provider
        from commonUtils.runtime.resources.provider import capabilities
        if self.cloud_busy or not capabilities(provider).delete:
            return
        selected = self.file_rows.get(self.file_selection.value)
        rows = list(self.file_checked.values()) or ([selected] if selected else [])
        entries = {}
        for row in rows:
            path = row['path']
            if 'revision' not in row:
                self.file_status.value = 'Refresh this folder before cutting these items.'
                return
            entries[path] = row['revision']
        if entries:
            client = self.cloud_client
            self._file_cut = provider, entries, (client, getattr(client, 'generation', None))
            self.end_file_selection()
            if self.file_operation_view is self.body:
                self.loop.create_task(self.show_files())
            self.file_status.value = f'{len(entries)} item(s) cut. Browse to the destination and choose Paste move here.'

    async def paste_files(self, widget=None, **kwargs):
        from ..operations import FileDestination, FileOperationRequest

        cut = self.pending_file_cut()
        destination = self.file_provider
        from commonUtils.runtime.resources.provider import capabilities
        access = capabilities(destination)
        if cut is None or self.cloud_busy or not (access.rename and access.create and access.delete):
            return
        source, entries, (client, generation) = cut
        folder = self.file_path
        plaintext = source.private and not destination.private
        if plaintext and not await prompt_confirm(self.main_window,
                'Move to unencrypted storage?', 'The destination will contain decrypted files. Continue?'):
            return
        if (self.pending_file_cut() is not cut or self.file_provider is not destination or self.file_path != folder
                or self.cloud_busy):
            return
        reopened = None
        if getattr(source, 'closed', False):
            try:
                source = reopened = source.reopen()
            except (OSError, ValueError):
                self.file_status.value = 'The source is no longer open. Select its items again.'
                return
        captured = FileDestination(self.private_root, client, destination, generation)
        requests = [FileOperationRequest('move', source, path, '/'.join(filter(None, (folder, Path(path).name))),
                                        captured, plaintext_approved=plaintext, expected_revision=revision)
                    for path, revision in entries.items()
                    if not any(parent.as_posix() in entries for parent in Path(path).parents)]

        def completed(request):
            for path in tuple(entries):
                if path == request.path or Path(request.path) in Path(path).parents:
                    del entries[path]
            if not entries:
                self._file_cut = None

        cancel = toga.Button('Cancel move', on_press=self.cancel_cloud, style=Pack(height=48))
        self.file_browser.location_bar.add(cancel)
        try:
            result = await self.file_operations().run_selection(requests, completed, verb='Moving')
        finally:
            self.file_browser.location_bar.remove(cancel)
            if reopened is not None:
                reopened.close()
        if result is not None:
            failures, notice, cancelled = result
            await self.browse_files()
            self.file_status.value = ('Move stopped. Inspect both locations.' if cancelled else
                                      '\n'.join(failures) if failures else notice or 'Move finished.')

    def show_file_details(self, widget=None, **kwargs):
        self.file_browser.show_details_panel(self.files_view)

    async def file_work(self, work, *, mutation=True):
        # Compatibility for existing callbacks; built-in commands use captured requests.
        return await self.file_operations().run(lambda: work, mutation=mutation)

    def capture_file_operation(self, kind):
        from ..operations import FileDestination, FileOperationRequest
        row = self.file_rows.get(self.file_selection.value)
        path = row['path'] if row else None
        if kind == 'new':
            return FileOperationRequest(kind, self.file_provider, self.file_path, self.file_name.value)
        if kind == 'rename':
            return FileOperationRequest(kind, self.file_provider, path, self.file_name.value)
        if self.file_provider is None or path is None:
            return FileOperationRequest(kind, self.file_provider, path)
        client = self.cloud_client
        destination = FileDestination(self.private_root, client, self.file_roots[self.file_destination.value],
                                      getattr(client, 'generation', None))
        return FileOperationRequest(kind, self.file_provider, path, self.file_target.value, destination)

    def _update_file_actions_visibility(self):
        available = bool(self.file_actions.actions) and self.file_browser.on_check_entry is None
        self.file_actions_button.style.update(display='pack' if available else 'none',
                                              visibility='visible' if available else 'hidden')

    def selected_file(self):
        row = self.file_rows.get(self.file_selection.value)
        if self.file_provider is None or row is None:
            raise ValueError('Browse and select a file or folder first.')
        return self.file_provider, row['path']

    async def enter_file_folder(self, widget=None, **kwargs):
        if self.cloud_busy and not self.can_browse_local(self.file_storage.value):
            return
        row = self.file_rows.get(self.file_selection.value)
        if row and row['directory']:
            return await self.browser_file_location((self.file_storage.value, row['path']))

    async def new_file_folder(self, widget=None, **kwargs):
        if await self.file_operations().run(lambda: self.capture_file_operation('new')):
            await self.browse_files()

    async def rename_file(self, widget=None, **kwargs):
        if await self.file_operations().run(lambda: self.capture_file_operation('rename')):
            await self.browse_files()

    async def duplicate_file(self, provider, row):
        from ..operations import FileOperationRequest
        request = FileOperationRequest('copy', provider, row['path'], expected_revision=row.get('revision'))
        awake = self.app.acquire_awake_lease()
        try:
            if await self.file_operations().run(lambda: request):
                message = self.file_status.value
                if await self.browse_files():
                    self.file_status.value = message
        finally:
            awake.close()

    async def delete_file(self, widget=None, **kwargs):
        from ..operations import FileOperationRequest
        if self.cloud_busy:
            return
        try:
            provider, path = self.selected_file()
            revision = provider.entry(path)['revision']
        except (OSError, ValueError) as error:
            self.file_status.value = str(error)
            return
        request = FileOperationRequest('delete', provider, path, expected_revision=revision)
        from services.documents.storage import display_path
        if not await prompt_confirm(self.main_window,
                f'Delete {Path(path).name}?',
                f'{display_path(provider, path)}\n\nThis permanently deletes the selected item and its contents.'):
            return
        if await self.file_operations().run(lambda: request):
            await self.browse_files()

    async def move_file(self, widget=None, **kwargs):
        if not self.file_operations().host.allowed(False):
            return
        # Capture before confirmation so changing selection cannot move a
        # different item when the native dialog returns.
        try:
            request = self.capture_file_operation('move')
            location = request.destination.location if request.destination else None
            plaintext = location is None or (isinstance(location, LocalFiles) and not location.private)
            if request.provider is not None and request.provider.private and plaintext:
                if not await prompt_confirm(self.main_window, 'Move to unencrypted storage?',
                        'The destination will contain a decrypted copy. Continue?'):
                    return
                from dataclasses import replace
                request = replace(request, plaintext_approved=True)
        except (OSError, ValueError, KeyError) as error:
            self.file_status.value = str(error)
            return
        if await self.file_operations().run(lambda: request):
            await self.browse_files()
            await self.refresh_crypt()

    async def read_managed_file(self, widget=None, **kwargs):
        try:
            provider, path = self.selected_file()
            if self.file_storage.value == 'Shared files' and path.startswith('Local/'):
                # Search can find collection files from the outer root. Keep
                # their editor identity the same as opening inside Collection.
                provider, path = self.file_provider_for('Local files'), path.removeprefix('Local/')
            if self.cloud_busy and not (local_read_available(self, private=getattr(provider, 'private', False)) and isinstance(provider, LocalFiles)):
                return
            if provider.entry(path)['directory']:
                raise ValueError('Choose a file to read.')
            from commonUtils import archives
            from features.archives.mobile.operations import ArchiveItem, ordinary
            if (self.feature_enabled('archives') and ordinary(provider)
                    and path.lower().endswith(archives.TAR_SUFFIXES)):
                from ...app.composition.archives import archive_workspace
                return await archive_workspace(self.app).open(ArchiveItem(provider, path))
            from services.documents.mobile_storage import open_provider_document
            if self.file_browser.search_open and self.file_browser.search.value.strip():
                from features.notes_library.mobile.sessions import (
                    open_search_note,
                )
                return await open_search_note(self.app, provider, path,
                    regular=lambda: open_provider_document(self.app, provider, path))
            return await open_provider_document(self.app, provider, path)
        except ValueError as error:
            self.file_status.value = str(error)
            return False

    async def use_local_download(self, widget=None, **kwargs):
        if self.cloud_busy:
            return
        path = self.download_labels.get(self.download_selector.value)
        if path is None:
            self.file_status.value = 'Select a private download on the remote-files screen first.'
            return
        self.file_provider = LocalFiles(path.parent)
        self.file_path = ''
        row = self.file_provider.entry(path.name)
        self.file_rows = {row['name']: row}
        self.set_file_items(list(self.file_rows))
        self.populate_file_browser([row])
        self.file_status.value = 'Choose a local folder or encrypted copy for this downloaded file.'
