"""Listing, navigating and creating folders inside the picker, including the reMarkable tablet."""

import asyncio

from commonUtils.formats.code_syntax import SOURCE_EXTENSIONS
from commonUtils.runtime.resources.paths import resource_name
from commonUtils.runtime.resources.provider import capabilities
from commonUtils.runtime.resources.selection import ResourceSelection
from features.archives.mobile.operations import ACTION_KINDS, ordinary
from services.mobile_prompts import retry as prompt_retry

from .operation import MOVE_ACTIONS, TABLET_LOCATION


class TabletUnavailable(ValueError):
    """The reMarkable location could not be listed; the message is the reason."""


class PickerFolderBrowsing:
    """List the selected storage folder and move between folders and storage entries."""

    async def load_picker_location(self):
        panel = self.panel
        # Cold-start credential restoration can replace the client and then
        # advance its generation during the first local directory read. Retry
        # discarded results using fresh tokens without waiting for cloud setup.
        for _ in range(3):
            if await self.refresh_editor_browser():
                break
            if (not self.active_host or self.panel is not panel or not self.visible()
                    or self.save_as_status.value != 'Loading folder…'):
                break
        else:
            self.save_as_status.value = 'Locations changed while loading. Select a location to refresh.'

    def picker_extensions(self):
        if self.operation.destination_action is not None:
            return ()
        # Creation keeps all supported document types visible while the user
        # switches format; Save As retains its existing format-specific filter.
        if self.operation.creation is not None:
            return ('.txt', '.md', '.markdown', '.rmdoc', '.canvas', '.bettercanvas', '.base')
        return ('.rmdoc',) if self.creating_notebook() else SOURCE_EXTENSIONS

    def has_parent_folder(self):
        label = self.save_as_storage.value
        return self.picker_folder.value != self.editor_storage_folders.get(label, '') or (
            self.operation.creation is not None and label in ('Local', 'Received Files'))

    def update_picker_actions(self):
        from ....files.local_sources import DeviceFiles
        busy = self.cloud_busy
        ready = (not busy and self.editor_picker_location ==
                 (self.save_as_storage.value, self.picker_folder.value))
        client = getattr(self.app, 'cloud_client', None)
        ready = ready and self._listed_credentials == (client, getattr(client, 'generation', None))
        provider = self._listed_provider if ready else None
        virtual_root = isinstance(provider, DeviceFiles) and not self.picker_folder.value
        writable = provider is not None and not getattr(provider, 'remote_storage', False) and not virtual_root
        mode = self.operation.mode
        can_create_folder = mode != 'open' and writable and capabilities(provider).create
        action = getattr(self.operation.destination_action, 'kind', '')
        if ready and self.save_as_storage.value == TABLET_LOCATION and self.offers_tablet(self.operation.destination_action):
            can_submit = True
        elif action in ACTION_KINDS:
            can_submit = ready and ordinary(provider) and (action == 'archive-add' or can_create_folder)
            can_create_folder = can_create_folder and action != 'archive-add'
        elif mode == 'open':
            can_submit = ready
        elif mode == 'folder':
            can_submit = can_create_folder and capabilities(provider).delete
        else:
            can_submit = writable and all(getattr(capabilities(provider), key) for key in ('create', 'rename', 'delete'))
        self.present_picker_actions(ready=ready, has_parent=ready and self.has_parent_folder(),
                                    busy=busy, working=self._work is not None, can_create_folder=can_create_folder,
                                    can_submit=can_submit, virtual_root=virtual_root)

    async def create_picker_folder(self, widget=None, **kwargs):
        from commonUtils.runtime.resources.mutations import create_resource_folder
        if self.cloud_busy or not self.picker_new_folder.enabled:
            return
        work = self._begin_work()
        try:
            name = resource_name(self.new_folder_name.value)
            provider = self.editor_provider(self.save_as_storage.value)
            path = '/'.join(p for p in (self.picker_folder.value, name) if p)
            await asyncio.to_thread(create_resource_folder, provider, path, cancelled=work.cancel.is_set)
            if not self._accepts(work):
                return
            self._finish_work(work)
            self.hide_new_folder()
            self.picker_folder.value = path
            await self.refresh_editor_browser()
        except Exception as error:
            if self._accepts(work):
                self.save_as_status.value = 'Folder creation failed: ' + str(error)[:200]
        finally:
            self._finish_work(work)

    def browser_editor_selected(self, row):
        if row is None:
            self.picker_entries.items = ['Select an item…', *self.editor_picker_rows]
            picker = getattr(self.picker_entries._impl, 'native_picker', None)
            if picker is not None:
                picker.reloadAllComponents()
            self.picker_entries.value = 'Select an item…'
            return
        label = next((label for label, value in self.editor_picker_rows.items() if value['path'] == row['path']), None)
        if label is None:
            label = 'Search: ' + row['path']
            self.editor_picker_rows[label] = row
            self.browser_editor_selected(None)
        self.picker_entries.value = label
        if getattr(self.operation.destination_action, 'kind', '') == 'archive-add':
            self.save_as_name.value = row['name']
        elif (not row['directory'] and self.operation.mode != 'folder'
                and self.operation.creation is None and self.operation.destination_action is None):
            self.save_as_name.value = row['name']

    async def browser_editor_file(self, row):
        """A search hit names a file in its own containing folder."""
        if self.cloud_busy:
            return
        folder = row['path'].rpartition('/')[0]
        if folder != self.picker_folder.value:
            await self.browser_editor_location((self.save_as_storage.value, folder))

    async def create_editor_folder(self, widget=None, **kwargs):
        return await self.create_picker_folder()

    def close_destination_search(self):
        browser = self.editor_browser
        if browser.search_open:
            if type(browser.search._impl).__module__.startswith('toga_android.'):
                from ....ui.keyboard import dismiss_picker_keyboard
                dismiss_picker_keyboard(self, browser.search)
            browser.close_search()

    async def browser_editor_folder(self, row):
        if self.cloud_busy:
            return False
        browser = self.editor_browser
        loaded = await self.browser_editor_location((self.save_as_storage.value, row['path']))
        if loaded and browser is self.editor_browser:
            self.close_destination_search()
        return loaded

    async def browser_editor_location(self, location):
        if self.cloud_busy or self.entering_creation_folder():
            return False
        label, folder = location
        start = self.editor_storage_folders.get(label, '')
        if start and folder != start and not folder.startswith(start + '/'):
            location = label, start
        if label == 'Shared Files':
            # Collection roots have their own providers, just as in Workspaces.
            # In particular, iOS protects the shared Local directory itself.
            from services.documents.collection_drive import collection_path

            from ....system.incoming_files import inbox_path
            for name, root in (('Local', collection_path(self.app.private_root)),
                               ('Received Files', inbox_path(self.app.private_root))):
                if folder == root.name or folder.startswith(root.name + '/'):
                    location = name, folder.removeprefix(root.name).lstrip('/')
                    break
        self._changing_location = True
        try:
            self.save_as_storage.value, self.picker_folder.value = location
        finally:
            self._changing_location = False
        return await self.refresh_editor_browser()

    def change_editor_storage(self, widget=None, **kwargs):
        if (self.panel is None or (self.panel is self.name_panel and not self.creation_layout.paired)
                or getattr(self, '_changing_location', False)):
            return
        if (self.creation is not None or self.operation.mode == 'folder'
                or getattr(self.operation.destination_action, 'kind', '') in MOVE_ACTIONS):
            # Native selectors may echo a programmatic change after navigation
            # has already started (or completed) the matching directory read.
            location = self.save_as_storage.value, self.picker_folder.value
            if location == self.editor_picker_location or self._work is not None and location == self._work.location:
                return
        if self.cloud_busy:
            if self.editor_picker_location is not None:
                self._changing_location = True
                try:
                    self.save_as_storage.value = self.editor_picker_location[0]
                finally:
                    self._changing_location = False
            return
        self.hide_new_folder()
        self.picker_folder.value = self.editor_storage_folders.get(self.save_as_storage.value, '')
        pending = getattr(self, '_storage_refresh', None)
        if pending is not None and not pending.done():
            pending.cancel()
        self._storage_refresh = self.app.loop.create_task(self.refresh_editor_browser())

    async def refresh_editor_browser(self, widget=None, **kwargs):
        if self.cloud_busy:
            return
        from ....files.apple_drives import SavedFolder
        label, folder = self.save_as_storage.value, self.picker_folder.value
        if label in self.editor_locked_roots:
            return await self.unlock_picker_storage(label)
        tablet = None
        if label == TABLET_LOCATION and self.offers_tablet(self.operation.destination_action):
            from ....app.composition.notebooks import tablet_panel
            tablet = tablet_panel(self.app)
        work = self._begin_work()
        previous_destination = self.picker_destination.text
        if self.creation is not None:
            self.picker_destination.text = ''
        self.save_as_status.value = 'Loading folder…'
        try:
            if tablet is not None:
                from features.notebooks.remarkable.mobile.tablet import TabletMoveFolders
                self.tablet_items(self.operation.destination_action)
                if tablet.session is None:
                    await tablet.connect()
                if not self._accepts(work):
                    return False
                if tablet.session is None or tablet.snapshot is None:
                    raise TabletUnavailable(self.tablet_unavailable_reason(tablet))
                provider = self.editor_storage_roots[label] = TabletMoveFolders(tablet.session, tablet.snapshot)
            elif isinstance(saved := self.editor_storage_roots.get(label), SavedFolder):
                from ....workspaces.external_tab import reopen_saved_folder
                provider = await reopen_saved_folder(self.app, saved.key, lambda: self._accepts(work))
                if not self._accepts(work):
                    return False
                if provider is None or (self.operation.mode != 'open' and provider.read_only):
                    raise OSError('Folder unavailable. Check access in Workspaces → Local → External.')
                self.editor_storage_roots[label] = provider
            else:
                provider = self.editor_provider(label)
            model = ResourceSelection(provider, mode=self.operation.mode,
                                      extensions=self.picker_extensions())
            rows = await asyncio.to_thread(model.list, folder, cancelled=work.cancel.is_set)
            if self.operation.mode == 'folder':
                rows = [row for row in rows if row['directory'] and not row['name'].startswith('.')]
            if not self._accepts(work):
                return False
            self.editor_picker_rows = {f'{i+1}. {"Folder" if row["directory"] else "File"}: {row["name"]}': row for i,row in enumerate(rows)}
            self.editor_picker_location = label, folder
            self._listed_provider = model.provider
            self._listed_credentials = work.client, work.credential_generation
            self.picker_entries.items = list(self.editor_picker_rows)
            picker = getattr(self.picker_entries._impl, 'native_picker', None)
            if picker is not None:
                picker.reloadAllComponents()
            if self.editor_picker_rows:
                self.picker_entries.value = next(iter(self.editor_picker_rows))
            self.editor_browser.set_entries(model, folder, rows, location=(label, folder))
            destination = provider.destination(folder) if tablet is not None else None
            self.picker_header.update_provider(folder, model.provider,
                                               name=destination.folders[-1][1] if destination else None)
            self.present_picker_location(label, folder, has_parent=self.has_parent_folder(),
                                         private=model.provider.private, suggest_creation=(
                                             self.creation is not None and not rows and capabilities(model.provider).create))
            return True
        except TabletUnavailable as error:
            if not self._accepts(work):
                return False
            unavailable = str(error)
        except Exception as error:
            if not self._accepts(work):
                return False
            if self.editor_browser.tree is not None:
                self._changing_location = True
                try:
                    self.save_as_storage.value, self.picker_folder.value = self.editor_picker_location
                    self.picker_destination.text = previous_destination
                finally:
                    self._changing_location = False
            else:
                self.editor_picker_rows = {}
                self.picker_entries.items = []
                self.editor_browser.stop()
            self.save_as_status.value = str(error)
            return False
        finally:
            self._finish_work(work)
        return await self.tablet_access_failed(unavailable, folder)

    def tablet_unavailable_reason(self, tablet):
        if self.app.cloud_client is None:
            return 'Tablet SSH is unavailable in this build.'
        if tablet.pending is not None:
            return 'The tablet is still connecting. Retry in a moment.'
        text = tablet.status.text
        return text if text and text != 'Disconnected' else 'The tablet could not be reached.'

    async def tablet_access_failed(self, reason, folder):
        """Explain an unreachable tablet; Retry re-checks, Cancel restores the last location."""
        operation = self.operation
        self.save_as_status.value = ''

        def current():
            return (self.operation is operation and self.active_host and self.visible()
                    and self.save_as_storage.value == TABLET_LOCATION)

        again = await prompt_retry(self.app.main_window, 'reMarkable unavailable', reason, valid=current)
        if not current():
            return False
        if again:
            return await self.browser_editor_location((TABLET_LOCATION, folder))
        previous = self.editor_picker_location
        if previous is None or previous[0] == TABLET_LOCATION:
            label, start = self.initial_location(None)
            return label is not None and await self.browser_editor_location((label, start))
        self._changing_location = True
        try:
            # The previous listing is still displayed; only the selector moved.
            self.save_as_storage.value, self.picker_folder.value = previous
        finally:
            self._changing_location = False
        self.update_picker_actions()
        return False

    async def parent_editor_folder(self, widget=None, **kwargs):
        if not self.cloud_busy and not self.entering_creation_folder() and self.has_parent_folder():
            if (not self.picker_folder.value and self.operation.creation is not None
                    and self.save_as_storage.value in ('Local', 'Received Files')):
                return await self.browser_editor_location(('Shared Files', ''))
            self.picker_folder.value = self.picker_folder.value.rpartition('/')[0]
            await self.refresh_editor_browser()

    async def select_editor_item(self, widget=None, **kwargs):
        if self.cloud_busy:
            return
        if getattr(self, 'editor_picker_location', None) != (self.save_as_storage.value, self.picker_folder.value):
            await self.refresh_editor_browser()
            return
        row = self.editor_picker_rows.get(self.picker_entries.value)
        if row:
            if row['directory']:
                self.picker_folder.value = row['path']
                await self.refresh_editor_browser()
            elif self.operation.creation is None and self.operation.mode != 'folder':
                self.save_as_name.value = row['name']
