"""Bulk selection for file browsers: check entries, then move, delete or archive them."""

from pathlib import Path

import toga
from toga.style import Pack
from toga.style.pack import CENTER, ROW

from commonUtils.runtime.resources.provider import capabilities
from services.mobile_prompts import confirm as prompt_confirm

from ..operations import can_copy_to


class FileSelectionUI:
    """Bulk selection for a browser with its own provider and folder listing."""

    selection_destination_finished = None

    def build_file_selection(self):
        from commonUtils.ui.native.presentation import allow_label_to_shrink
        from ...ui.appearance.controls import action_button
        from ...ui.appearance.surfaces import surface
        from ...ui.control_icons import icon_button

        self.file_browser.finish_selection = self.end_file_selection
        self.file_checked = {}
        self.file_selection_count = toga.Label('0 selected', style=Pack(flex=1, font_size=14, margin_left=8))
        allow_label_to_shrink(self.file_selection_count)
        self.file_copy_button = action_button(icon_button('copy_to', 'Copy selected items to a folder',
            on_press=self.copy_checked_files, enabled=False))
        self.file_move_button = action_button(icon_button('move_file', 'Move selected items',
            on_press=self.move_checked_files, enabled=False))
        self.file_archive_button = action_button(icon_button('archive', 'Archive selected items',
            on_press=self.create_file_archive, enabled=False))
        self.file_metadata_button = action_button(icon_button('edit', 'Edit comic metadata of selected items',
            on_press=self.edit_checked_comics, enabled=False))
        self.file_delete_button = action_button(icon_button('trash_file', 'Delete selected items',
            on_press=self.delete_checked_files, enabled=False), destructive=True)
        self.file_select_bar = surface(toga.Box(children=[self.file_selection_count, self.file_copy_button, self.file_move_button,
            self.file_archive_button, self.file_metadata_button, self.file_delete_button],
            style=Pack(direction=ROW, align_items=CENTER, height=48, gap=4)), radius=10, background='alternate')
        self.file_selection_parent = None
        self._show_file_selection_bar(False)

    def can_edit_comic_metadata(self, provider):
        """Library folder drawers select for moving and archiving only."""
        return False

    def can_select_file_entries(self, provider):
        from features.archives.mobile.operations import ordinary
        can_move = capabilities(provider).delete and not getattr(provider, 'read_only', False)
        return (can_move or can_copy_to(provider) or (ordinary(provider) and self.app.feature_enabled('archives'))
                or self.can_edit_comic_metadata(provider))

    def begin_file_selection(self, widget=None, **kwargs):
        browser = self.file_browser
        if (self.app.cloud_busy or browser.on_check_entry is not None
                or not self.can_select_file_entries(self.file_provider)):
            return
        if browser.search_open:
            browser.close_search()
        browser.on_check_entry = self.check_file_entry
        browser.highlight_selection()
        self.file_move_button.enabled = self.file_archive_button.enabled = self.file_delete_button.enabled = False
        self.file_copy_button.enabled = False
        self.file_copy_button.style.display = 'pack' if can_copy_to(self.file_provider) else 'none'
        self.file_metadata_button.enabled = False
        self.file_metadata_button.style.display = 'pack' if self.can_edit_comic_metadata(self.file_provider) else 'none'
        self.file_selection_count.text = '0 selected'
        can_delete = capabilities(self.file_provider).delete and not getattr(self.file_provider, 'read_only', False)
        self.file_move_button.style.display = self.file_delete_button.style.display = 'pack' if can_delete else 'none'
        from features.archives.mobile.operations import ordinary
        self.file_archive_button.style.display = ('pack' if ordinary(self.file_provider)
                                                  and self.app.feature_enabled('archives') else 'none')
        self._show_file_selection_bar(True)

    def _show_file_selection_bar(self, visible):
        bar = self.file_select_bar
        # A hidden Pack row can still contribute to the page's minimum width.
        if visible:
            for control in bar.children:
                control.style.visibility = 'hidden' if control.style.display == 'none' else 'visible'
            if bar.parent is None:
                self.file_selection_parent.insert(1, bar)
        elif bar.parent is not None:
            bar.parent.remove(bar)
        browser = self.file_browser
        header = browser.location_bar
        if getattr(header, 'file_selection_mode', False) == visible:
            return
        header.file_selection_mode = browser.widget._file_selection_mode = visible
        self.update_file_selection_controls(visible)

    def check_file_entry(self, entry):
        if self.app.cloud_busy:
            return
        from ..local_sources import SharedFiles
        if isinstance(self.file_provider, SharedFiles) and self.file_provider.is_managed_collection(entry.payload['path']):
            return
        if entry.identity in self.file_checked:
            del self.file_checked[entry.identity]
        else:
            self.file_checked[entry.identity] = entry.payload
        self.file_browser.checked_entries = set(self.file_checked)
        self.file_browser.highlight_selection()
        self.file_move_button.enabled = bool(self.file_checked) and self.file_move_button.style.display != 'none'
        self.file_archive_button.enabled = bool(self.file_checked)
        self.file_copy_button.enabled = bool(self.file_checked)
        self.file_metadata_button.enabled = bool(self.file_checked) and self.file_metadata_button.style.display != 'none'
        self.file_delete_button.enabled = bool(self.file_checked) and self.file_delete_button.style.display != 'none'
        self.file_selection_count.text = f'{len(self.file_checked)} selected'

    async def edit_checked_comics(self, widget=None, **kwargs):
        """Edit the comics among the selected files and inside the selected folders."""
        if self.app.cloud_busy or not self.file_checked or not self.can_edit_comic_metadata(self.file_provider):
            return
        paths = tuple(path for path, _ in self.selected_file_roots())
        folder = self.file_path
        self.end_file_selection()
        return await self.edit_local_comic_folder(folder=folder, paths=paths)

    async def copy_checked_files(self, widget=None, **kwargs):
        if self.app.cloud_busy or not self.file_checked:
            return
        selection = self.selected_file_roots()
        from features.rclone.remote.mobile.uploads import available, upload_to
        from .selection_transfer import copy_selection

        app, browser = self.app, self.file_browser
        provider, folder, handler = self.file_provider, self.file_path, browser.on_check_entry
        navigation, client = app.navigation_generation, app.cloud_client
        generation = getattr(client, 'generation', None)

        def current():
            return (app.active_host and app.navigation_generation == navigation and not app.cloud_busy
                    and self.file_browser is browser and not browser.closed and handler is not None
                    and browser.on_check_entry is handler and self.file_provider is provider and self.file_path == folder
                    and app.cloud_client is client and getattr(client, 'generation', None) == generation
                    and self.selected_file_roots() == selection)

        remote = (lambda: upload_to(app, provider, selection)) if available(app, provider) else None
        return await copy_selection(app.main_window, current=current, finish=self.end_file_selection,
            local=lambda: self.copy_files_to(provider, selection), remote=remote,
            include_tablet=app.feature_enabled('notebooks'))

    async def copy_files_to(self, provider, entries):
        from ..operations import FileSelectionMove
        if self.app.cloud_busy or not can_copy_to(provider):
            return
        action = FileSelectionMove.copy_to(provider, entries, on_complete=self.selection_destination_finished)
        await self.app.editor_picker().show_move_destination(action, start_folder=self.file_path)

    async def move_checked_files(self, widget=None, **kwargs):
        from ..operations import FileSelectionMove

        provider = self.file_provider
        if (self.app.cloud_busy or not self.file_checked or not capabilities(provider).delete
                or getattr(provider, 'read_only', False)):
            return
        selection = self.selected_file_roots()
        folder = self.file_path
        self.end_file_selection()
        action = FileSelectionMove(provider, selection, on_complete=self.selection_destination_finished)
        await self.app.editor_picker().show_move_destination(action, start_folder=folder)

    def selected_file_roots(self):
        entries = {row['path']: row['revision'] for row in self.file_checked.values()}
        return tuple((path, revision) for path, revision in entries.items()
                     if not any(parent.as_posix() in entries for parent in Path(path).parents))

    async def delete_checked_files(self, widget=None, **kwargs):
        from ..operations import FileOperationRequest

        provider = self.file_provider
        if (self.app.cloud_busy or self.file_browser.on_check_entry is None or not self.file_checked
                or not capabilities(provider).delete or getattr(provider, 'read_only', False)):
            return
        browser = self.file_browser
        client = self.app.cloud_client
        generation = getattr(client, 'generation', None)
        navigation = self.app.navigation_generation
        selection = self.selected_file_roots()
        requests = tuple(FileOperationRequest('delete', provider, path, expected_revision=revision)
                         for path, revision in selection)
        count = len(requests)
        items = 'item' if count == 1 else 'items'
        if not await prompt_confirm(self.app.main_window, f'Delete {count} selected {items}?',
                'This permanently deletes the selected files, folders and their contents.'):
            return
        if (not self.app.active_host or self.file_browser is not browser or browser.on_check_entry is None
                or self.file_provider is not provider or self.app.cloud_busy or self.app.cloud_client is not client
                or getattr(client, 'generation', None) != generation or self.app.navigation_generation != navigation
                or self.selected_file_roots() != selection):
            return
        completed = []
        self.end_file_selection()
        result = await self.file_operations().run_selection(requests, completed.append, verb='Deleting')
        if (result is not None and self.app.navigation_generation == navigation
                and self.file_provider is provider):
            failures, _, cancelled = result
            await self.browse_files()
            summary = 'Deletion stopped.' if cancelled else f'Deleted {len(completed)} of {count} {items}.'
            self.file_status.value = '\n'.join((summary, *failures))

    async def create_file_archive(self, widget=None, **kwargs):
        from features.archives.mobile.operations import ArchiveItem, ordinary

        from ...app.composition.archives import archive_workspace
        provider = self.file_provider
        if ordinary(provider) and self.app.feature_enabled('archives'):
            sources = tuple(ArchiveItem.from_row(provider, row) for row in self.file_checked.values())
            if sources:
                self.end_file_selection()
                await archive_workspace(self.app).create(sources, on_complete=self.selection_destination_finished)

    def end_file_selection(self, widget=None, **kwargs):
        self.file_checked.clear()
        self.file_browser.on_check_entry = None
        self.file_browser.checked_entries.clear()
        self.file_browser.highlight_selection()
        self._show_file_selection_bar(False)
