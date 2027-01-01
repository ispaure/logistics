"""Showing the file browser: storage roots, folder listing, navigation and populating rows."""

from pathlib import Path

import toga
from toga.style import Pack
from toga.style.pack import COLUMN, ROW

from commonUtils.runtime.browsing import folder_tree
from commonUtils.runtime.resources.local import LocalFiles
from services.documents.collection_drive import CollectionFiles, collection_path, visible_transfer_rows
from services.mobile_prompts import message as prompt_message

from ...ui.control_icons import icon_button
from .read_availability import local_read_available


class FileBrowsing:
    """Build the file browser for a storage root and list, enter and leave its folders."""

    @staticmethod
    def file_browser_rows(rows, provider=None):
        return {f'{i + 1}. {"Folder" if row["directory"] else "File"}: {row["name"]}': row
                for i, row in enumerate(visible_transfer_rows(provider, rows))}

    def folder_listing(self):
        if not hasattr(self, '_folder_listing'):
            from ..folder_listing import FolderListing
            self._folder_listing = FolderListing(active=lambda: self.active_host,
                context=lambda: (id(self.file_browser),
                    id(getattr(self, 'file_roots', {}).get(self.file_storage.value))),
                location=lambda: (self.file_storage.value, self.file_location.value),
                credentials=lambda: (self.cloud_client, getattr(self.cloud_client, 'generation', None)))
        return self._folder_listing

    def can_browse_local(self, label='Local files'):
        provider = getattr(self, 'file_roots', {}).get(label)
        ordinary = label == 'Local files' or (isinstance(provider, LocalFiles) and not provider.private)
        return (self.cloud_busy and local_read_available(self, private=not ordinary)
                and (label == 'Local files' or label in getattr(self, 'file_roots', {})))

    async def browse_local_during_transfer(self, folder, *, preserve_listing=False):
        listing = FileBrowsing.folder_listing(self)
        work = listing.begin()
        # Keep the existing cancellation handle available to compatibility callers.
        self._local_browse_cancel = work.cancel
        browser = self.file_browser
        app = getattr(self, 'app', self)
        origin = getattr(app, 'navigation_generation', None)
        def restore_location():
            if (listing.work is work and browser is self.file_browser and hasattr(self, 'file_loaded_location')
                    and (self.file_storage.value, self.file_location.value) == (label, folder)):
                self.file_changing_location = True
                try:
                    self.file_storage.value, self.file_location.value = self.file_loaded_location
                finally:
                    self.file_changing_location = False
                self.refresh_file_source_tabs()
        with browser.population_paused():
            label = self.file_storage.value
            request = None
            try:
                provider = self.file_provider_for(label)
                path = provider.relative(folder)
                location = label, path
                retained = getattr(self, 'file_provider', None)
                # Resolving the managed collection creates a fresh adapter.
                # Reuse its live browser adapter only for the same collection
                # and folder so a Back refresh can preserve the viewport.
                if (preserve_listing and getattr(self, 'file_loaded_location', None) == location
                        and type(provider) is CollectionFiles and type(retained) is CollectionFiles
                        and retained.root == provider.root and retained.private_root == provider.private_root):
                    provider = retained
                request = listing.capture(work, provider, path, (label, folder))
                browser._notes_requested_location = (str(getattr(provider, 'root', '')), getattr(provider, 'remote', ''), path)
                def prepare(rows):
                    visible = tuple(visible_transfer_rows(provider, rows))
                    return FileBrowsing.file_browser_rows(visible), folder_tree(provider, path, visible)

                prepared = await listing.read(request, prepare=prepare)
                if prepared is None or app.navigation_generation != origin or not listing.accepts(work, request):
                    restore_location()
                    return False
                lookup, tree = prepared
                same_folder = getattr(self, 'file_loaded_location', None) == location
                preserve = preserve_listing and same_folder and self.file_provider is provider and browser.folder_tree is not None
                if not same_folder:
                    self.end_file_selection()
                self.file_provider, self.file_path = provider, path
                self.file_rows = lookup
                # set_entries publishes selection reset once with the new snapshot.
                self.file_loaded_location = location
                if preserve:
                    browser.refresh_entries(folder=tree)
                else:
                    self.populate_file_browser(None, location=location, tree=tree)
                self.refresh_file_source_tabs()
                self.file_status.value = ''
                return True
            except Exception as error:
                if (listing.accepts(work, request, private=request is None)
                        and (self.file_storage.value, self.file_location.value) == (label, folder)):
                    self.file_status.value = 'Could not browse local folder: ' + str(error)[:200]
                    if self.file_provider is not None and browser.tree is not None:
                        self.file_changing_location = True
                        try:
                            self.file_storage.value, self.file_location.value = self.file_loaded_location
                        finally:
                            self.file_changing_location = False
                        self.refresh_file_source_tabs()
                    else:
                        self.file_provider = None
                        self.file_rows = {}
                        self.file_selection.items = []
                        browser.stop()
                return False

    async def show_files(self, widget=None, *, local_root=False, location=None, location_provider=None, **kwargs):
        # Files can be opened directly from Home/Documents on a cold launch.
        # Ordinary local browsing does not depend on saved credentials.
        if not self.active_host or getattr(self, '_storage_changing', False):
            return False
        try:
            collection_path(self.private_root)
        except (OSError, ValueError) as error:
            await prompt_message(self.main_window, 'Collection drive unavailable', str(error))
            return False
        if self.cloud_busy and not self.can_browse_local():
            return False
        if (hasattr(self, 'files_view') and self.file_provider is not None
                and not self.file_browser.closed):
            if local_read_available(self, private=True) or location_provider is not None:
                roots, location = self.file_browser_roots(location, location_provider)
                storage, destination = self.file_storage.value, self.file_destination.value
                local_root = local_root or storage not in roots
                self.file_changing_location = True
                try:
                    self.file_roots = roots
                    self.file_storage.items = list(roots)
                    self.file_destination.items = list(roots)
                    self.file_storage.value = storage if storage in roots else 'Local files'
                    self.file_destination.value = destination if destination in roots else 'Local files'
                finally:
                    self.file_changing_location = False
            previous_notes = getattr(self.app, 'notes_library_browser', None)
            opened = None
            if location is not None:
                self.file_browser.document_reveal_return = None
                self.files_view._folder_entry_location = location
                if self.file_browser.on_check_entry is not None:
                    self.end_file_selection()
                self.file_browser.search.value = ''
                self.file_browser.history.clear()
                opened = await self.browser_file_location(location)
            elif local_root or (self.cloud_busy and not self.can_browse_local(self.file_storage.value)):
                self.files_view._folder_entry_location = (self.local_browser_root(), '')
                self.file_changing_location = True
                try:
                    self.file_storage.value = self.local_browser_root()
                    self.file_location.value = self.file_path if (not local_root and isinstance(self.file_provider, LocalFiles)
                        and self.file_provider.root == collection_path(self.private_root)) else ''
                finally:
                    self.file_changing_location = False
                if local_root:
                    self.file_browser.search.value = ''
                    self.file_browser.history.clear()
                opened = await self.browse_files()
            if getattr(self.app, 'notes_library_browser', None) is not previous_notes:
                return opened
            if opened is False:
                return False
            self.refresh_file_source_tabs()
            if self.show_view(self.files_view, destination='files', route='browser', title='Local File Browser') is False:
                return False
            return opened
        if hasattr(self, 'file_browser'):
            await self.file_browser.close()
        roots, location = self.file_browser_roots(location, location_provider)
        self._build_file_browser(location, roots)
        self.refresh_file_source_tabs()
        # A direct folder shortcut must make the choice over its origin screen.
        previous_notes = getattr(self.app, 'notes_library_browser', None)
        opened = await self.browse_files()
        self.file_storage.on_change = self.change_file_storage
        if getattr(self.app, 'notes_library_browser', None) is not previous_notes:
            return opened
        if not opened:
            return False
        if self.show_view(self.files_view, destination='files', route='browser', title='Local File Browser') is False:
            return False
        return opened

    def file_browser_roots(self, location, provider):
        roots = self.ordinary_file_roots(include_collections=False)
        if local_read_available(self, private=True):
            # The provider being opened is added back below even if it is hidden.
            roots.update(self.visible_locations({**self.existing_crypt_locations(), **self.linked_crypt_locations()}))
        if provider is not None:
            label, folder = location
            # Use the admitted provider itself so the browser can adopt its lease.
            # Keep a scoped root distinct from any existing destination.
            match = next((name for name, entry in roots.items() if entry is provider or (
                provider.private and isinstance(entry, LocalFiles) and entry.private
                and entry.root == provider.root and entry.client is provider.client
                and entry.identity == provider.identity)), None)
            if match is None:
                match = label
                number = 2
                while match in roots:
                    match = f'{label} ({number})'
                    number += 1
            roots[match] = provider
            location = match, folder
        return roots, location

    def _build_file_browser(self, location, roots):
        """Construct browser/command controls before route publication and first listing."""
        self.file_roots = roots
        self.file_storage = toga.Selection(items=list(self.file_roots), style=Pack(height=48))
        self.file_storage.value = self.local_browser_root()
        self.file_location = toga.TextInput(placeholder='Folder path (empty for root)', style=Pack(height=48))
        if location is not None:
            self.file_storage.value, self.file_location.value = location
        self.file_selection = toga.Selection(style=Pack(height=48))
        from ..browser_view import LocalFileBrowser
        self.file_browser = LocalFileBrowser(folder_visible=self.folder_path_visible, selected=self.browser_file_selected, open_folder=self.browser_file_folder, navigate=self.browser_file_location, open_file=self.browser_file_open)
        self.file_browser.install_item_commands(lambda row: self.file_item_commands(row=row))
        backend = self.file_browser.native_list.factory.DetailedList.__module__
        if backend.startswith('toga_iOS.'):
            from ...platform.ios.file_drag import install as install_file_drag
            install_file_drag(self, self.file_browser)
        elif backend.startswith('toga_android.'):
            from ...platform.android.file_drag import install as install_file_drag
            install_file_drag(self, self.file_browser)
        from weakref import ref

        from ..move_shortcuts import install
        owner = ref(self)

        def file_key(browser, key):
            current = owner()
            return current is not None and current.file_browser is browser and current.file_move_shortcut(key)

        install(self.file_browser, file_key)
        self.file_browser.navigation_controls.remove(self.file_browser.back_button)
        from ...ui.filename_input import FilenameInput
        self.file_name = FilenameInput(placeholder='New name / folder name', style=Pack(height=48))
        self.file_destination = toga.Selection(items=list(self.file_roots), style=Pack(height=48))
        self.file_target = toga.TextInput(placeholder='Destination path including name', style=Pack(height=48))
        (collection_path(self.private_root)).mkdir(exist_ok=True)
        self.file_status = LocalFileBrowser.status_label(style=Pack(height=20, margin_top=14, margin_bottom=14, font_size=15))
        self.file_action_status = toga.Label('', style=Pack(font_size=12, margin_top=8))
        self.file_rows, self.file_provider = {}, None
        buttons = [toga.Button(label, on_press=handler, style=Pack(height=48)) for label, handler in (
            ('Browse folder', self.browse_files), ('Open folder', self.enter_file_folder),
            ('Open file', self.read_managed_file), ('New folder', self.new_file_folder),
            ('Rename selected', self.rename_file), ('Delete selected…', self.delete_file),
            ('Move selected', self.move_file), ('Use selected offline encrypted copy', self.use_downloaded_file),
            ('Cancel operation', self.cancel_cloud), ('Back to remote files', self.files_back))]
        self.file_commands = buttons
        self.file_operation_view = toga.ScrollContainer(horizontal=False, content=toga.Box(children=[
            toga.Button('Workspaces', on_press=self.show_workspaces, style=Pack(height=48)),
            toga.Label('Local files and folders'), self.file_storage, self.file_location, buttons[0],
            icon_button('up', 'Parent folder', on_press=self.parent_file_folder),
            self.file_browser.widget, buttons[1], buttons[2], self.file_name, *buttons[3:6],
            toga.Label('Move destination'), self.file_destination, self.file_target, *buttons[6:],
            toga.Button('Use selected private download', on_press=self.use_local_download, style=Pack(height=48)),
            toga.Label('Moving to Local creates decrypted files.\nCloud originals are unchanged.'), self.file_status],
            style=Pack(direction=COLUMN, margin=12)), style=Pack(flex=1))
        # Keep mutations and destination fields in a separate commands route.
        # A widget has one native parent; move browser/status into the main view.
        operation_box = self.file_operation_view.content
        operation_box.remove(self.file_browser.widget)
        operation_box.remove(self.file_status)
        operation_box.remove(buttons[1])
        operation_box.remove(buttons[2])
        operation_box.remove(self.file_storage)
        from ...ui.action_menu import FeatureCommands
        self.file_actions_button = icon_button('overflow', 'File and folder actions')
        self.file_actions_button.style.update(display='none', visibility='hidden')
        self.file_actions = FeatureCommands(self.file_actions_button, self,
            self.current_folder_commands(), self.show_file_actions)
        self.file_browser.attach_location_header(self.file_status,
            icon_button('back', 'Back to Workspaces', on_press=self.parent_file_folder))
        from ..browser_location import browser_command
        browser_command(self.file_actions_button)
        self.file_browser.location_bar.add(self.file_browser.view_switch, self.file_actions_button)
        self.build_file_selection()
        self.file_source_tabs = toga.Box(style=Pack(direction=ROW, height=48))
        self.files_view = toga.Box(children=[
            self.file_browser.location_bar,
            self.file_browser.scroll_container()],
            style=Pack(direction=COLUMN, margin=12, flex=1))
        self.file_selection_parent = self.files_view
        self.files_view._refresh_file_listing = lambda: self.browse_files(preserve_listing=True)
        from ...ui.scroll_edges import fill_bottom
        fill_bottom(self.files_view, self.file_browser.native_list, self.file_browser._tile_scroll)
        self.files_view._folder_entry_location = location or (self.local_browser_root(), '')

    def refresh_file_source_tabs(self):
        if not hasattr(self, 'file_source_tabs'):
            return
        # Workspaces owns source selection. A folder browser has one active
        # provider, described by its location header on every platform.
        for child in list(self.file_source_tabs.children):
            self.file_source_tabs.remove(child)
        self.file_source_buttons = {}
        if self.file_source_tabs.parent is not None:
            self.file_source_tabs.parent.remove(self.file_source_tabs)

    def change_file_storage(self, widget=None, **kwargs):
        # Check programmatic-change guards synchronously. Native async handlers
        # otherwise run after the guard has been cleared and undo valid switches.
        if getattr(self, 'file_changing_location', False):
            return
        try:
            selected = self.file_storage.value
        except IndexError:
            # Android Spinner can report its old index while a source is cleared.
            return
        if selected is None:
            return
        native = getattr(getattr(self.file_storage, '_impl', None), 'native', None)
        if native is not None and hasattr(native, 'resignFirstResponder'):
            native.resignFirstResponder()
        loaded = getattr(self, 'file_loaded_location', (None, ''))[0]
        if self.cloud_busy and not self.can_browse_local(selected):
            self.file_changing_location = True
            try:
                if loaded in [row.value for row in self.file_storage.items]:
                    self.file_storage.value = loaded
            finally:
                self.file_changing_location = False
            self.file_status.value = 'This connection is busy. Local files remain available.'
            return
        self.refresh_file_source_tabs()
        if selected != loaded:
            self.file_location.value = ''
            return self.loop.create_task(self.browse_files())

    async def parent_file_folder(self, widget=None, **kwargs):
        if self.file_browser.on_check_entry is not None:
            self.end_file_selection()
            return True
        if ((self.file_storage.value, self.file_path) == getattr(self.files_view, '_folder_entry_location', None)
                and not (self.file_path and getattr(self.file_browser, 'document_reveal_return', None) is not None)):
            self.show_workspaces()
            return
        if not self.file_path and self.file_storage.value == 'Local files' and self.local_browser_root() == 'Shared files':
            return await self.browser_file_location(('Shared files', ''))
        if not self.file_path:
            self.show_workspaces()
            return
        if not self.cloud_busy or self.can_browse_local(self.file_storage.value):
            self.file_location.value = self.file_path.rpartition('/')[0]
            await self.browse_files()

    def browser_file_selected(self, row):
        if row is None:
            self.set_file_items(list(self.file_rows))
            return
        label = next((label for label, value in self.file_rows.items() if value['path'] == row['path']), None)
        if label is None:
            label = 'Search: ' + row['path']
            self.file_rows[label] = row
            self.set_file_items(list(self.file_rows))
        self.file_selection.value = label

    async def browser_file_open(self, row):
        # Selection has already been published by the browser on the GUI thread.
        await self.read_managed_file()

    async def browser_file_folder(self, row):
        if self.cloud_busy and not self.can_browse_local(self.file_storage.value):
            return False
        return await self.browser_file_location((self.file_storage.value, row['path']))

    async def browser_file_location(self, location):
        if not self.app.routes.folders.restoring:
            self.app.routes.folders.capture()
        label, path = location
        local_name = collection_path(self.private_root).name
        from services.documents.phone_storage_paths import enabled
        if (not enabled(self.private_root) and label == 'Shared files'
                and (path == local_name or path.startswith(local_name + '/'))):
            location = ('Local files', path.removeprefix(local_name).lstrip('/'))
        if self.cloud_busy and not self.can_browse_local(location[0]):
            return False
        self.file_changing_location = True
        try:
            self.file_storage.value, self.file_location.value = location
        finally:
            self.file_changing_location = False
        return await self.browse_files()

    def update_file_locations(self):
        self.file_changing_location = True
        try:
            self.file_storage.items = list(self.file_roots)
            picker = getattr(self.file_storage._impl, 'native_picker', None)
            if picker is not None:
                picker.reloadAllComponents()
        finally:
            self.file_changing_location = False

        self.refresh_file_source_tabs()

    def files_back(self, widget=None, **kwargs):
        if not self.cloud_busy:
            self.show_cloud()

    def local_browser_root(self):
        return 'Shared files' if 'Shared files' in self.ordinary_file_roots() else 'Local files'

    def ordinary_file_roots(self, *, include_collections=True):
        from services.documents.collection_drive import MobileLocalFiles
        from services.documents.phone_storage_paths import enabled

        from ...system.incoming_files import inbox_path
        from ..local_sources import device_files
        roots = {'Local files': None, 'Shared files': device_files(self.private_root, include_collections=include_collections)}
        if not enabled(self.private_root):
            roots['Received Files'] = MobileLocalFiles(inbox_path(self.private_root))
        from ..external import external_roots
        roots.update(external_roots(getattr(self, 'app', self)))
        return roots

    def file_provider_for(self, label):
        return self.storage_provider(label, self.file_roots)

    def storage_provider(self, label, roots):
        """One provider resolution path for browsing, moving and editor pickers."""
        from ..operations import FileDestination
        location = roots[label]
        if isinstance(location, LocalFiles):
            if getattr(location, 'closed', False) and hasattr(location, 'reopen'):
                location = roots[label] = location.reopen()
            return location
        client = self.cloud_client if location is not None else None
        return FileDestination(self.private_root, client, location, getattr(client, 'generation', None)).resolve()

    async def browse_files(self, widget=None, *, preserve_listing=False, **kwargs):
        previous = getattr(self, '_local_browse_cancel', None)
        if previous is not None:
            previous.set()
        if not self.active_host:
            return False
        if self.cloud_busy:
            if self.can_browse_local(self.file_storage.value):
                return await self.browse_local_during_transfer(self.file_location.value, preserve_listing=preserve_listing)
            return False
        # Listing is a cancellable read, not a mutation. Keep cloud controls and
        # download discovery out of the navigation path, including idle browsing.
        return await self.browse_local_during_transfer(self.file_location.value, preserve_listing=preserve_listing)

    def populate_file_browser(self, rows, password='', *, location=None, tree=None):
        from ..browser_preview import LocalThumbnails, dark_paper_thumbnails
        client = self.cloud_client
        provider = self.file_provider
        source = LocalThumbnails(provider, client, password, dark_notebooks=dark_paper_thumbnails(self.app))
        self.file_browser.configure_previews(source)
        self.file_browser.details = source.details
        self.file_actions.raw_actions = self.current_folder_commands()
        self.file_actions.refresh()
        self._update_file_actions_visibility()
        if location is None:
            self.file_browser.history.clear()
        if tree is None:
            self.file_browser.set_entries(provider, self.file_path, rows, location=location)
        else:
            self.file_browser.set_folder(provider, self.file_path, tree, location=location)
        label = self.file_storage.value
        managed_root = label == 'Local files' and self.local_browser_root() == 'Shared files'
        name = ('Local' if managed_root else 'On this device'
                if label in ('Local files', 'Shared files') else label)
        from services.documents.phone_storage_paths import COPIES, enabled

        from ..local_sources import device_files_label
        root_title = ''
        if enabled(self.private_root):
            if label == 'Shared files':
                root_title = device_files_label(self.app)
            elif label == 'Local files':
                root_title = COPIES
        self.file_browser.location_bar.update_provider(self.file_path,
            self.file_provider, name=Path(self.file_path).name if self.file_path else root_title or name)
        from ..folder_navigation import record
        record(getattr(self, 'app', self), self.files_view, self.file_browser, 'browser', label,
               self.file_path, self.browser_file_location, root_title=root_title)
        from ..browser.mounted import sync_browser_population
        sync_browser_population(self.app)
