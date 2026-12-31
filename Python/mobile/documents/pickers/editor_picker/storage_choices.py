"""Which storage roots and start folders the picker offers, and unlocking encrypted ones."""

import asyncio
from dataclasses import replace
from pathlib import Path

from commonUtils.runtime.resources.provider import capabilities
from features.archives.mobile.operations import ordinary
from services.mobile_prompts import message as prompt_message

from ....files.external import refresh_android
from ....files.local_sources import destination_location_labels
from .operation import MOVE_ACTIONS, TABLET_LOCATION


class PickerStorageChoices:
    """Build the picker's storage list for each operation and unlock encrypted entries."""

    def destination_storage(self, destination_action, *, include_encrypted=True):
        action = getattr(destination_action, 'kind', '')
        refresh_android(self.app)
        roots = self.app.ordinary_file_roots(include_collections=action != 'download')
        if getattr(getattr(self, 'operation', None), 'mode', '') != 'open':
            roots = {key: value for key, value in roots.items() if not getattr(value, 'read_only', False)}
        if not include_encrypted:
            from commonUtils.runtime.resources.local import LocalFiles
            roots = {label: provider for label, provider in roots.items()
                     if provider is None or isinstance(provider, LocalFiles) and not provider.private}
        self.editor_storage_roots = destination_location_labels(self.app, roots)
        self.editor_storage_folders = {}
        self.editor_locked_roots = {}
        self.editor_linked_roots = {}
        if self.offers_tablet(destination_action):
            self.editor_storage_roots[TABLET_LOCATION] = None
        if not self.app.feature_enabled('rclone'):
            return
        from services.documents.phone_storage_paths import enabled
        if enabled(self.app.private_root):
            self.add_local_copy_destinations(roots)
        if not include_encrypted:
            return
        self.editor_storage_roots.update(self.visible_locations(self.existing_crypt_locations()))
        if action in MOVE_ACTIONS:
            self.editor_linked_roots = self.linked_crypt_locations(
                folders=self.editor_storage_folders, locked=self.editor_locked_roots, include_missing_credentials=True)
        else:
            self.editor_linked_roots = self.linked_crypt_locations()
        self.editor_linked_roots = self.visible_locations(self.editor_linked_roots)
        self.editor_storage_roots.update(self.editor_linked_roots)
        self.editor_locked_roots = self.visible_locations(self.editor_locked_roots)

    async def connect_external_storage(self, widget=None, **kwargs):
        """Connect without losing the current selection, draft or destination on cancel."""
        from ....workspaces.external import choose_external
        if self.cloud_busy or not self.visible() or self.entering_creation_folder():
            return
        operation, navigation = self.operation, self.app.navigation_generation

        def valid():
            return (self.active_host and self.app.navigation_generation == navigation and self.visible()
                    and self.operation is operation and not self.cloud_busy)

        try:
            provider = await choose_external(self.app, valid, from_picker=True)
            if provider is None or not valid():
                return
            provider.require_connected()
            if provider.read_only and operation.mode != 'open':
                self.save_as_status.value = 'This location is read-only. Choose a writable destination.'
                return
            self.close_destination_search()
            self.hide_new_folder()
            self.editor_storage_roots[provider.label] = provider
            self._changing_location = True
            try:
                self.save_as_storage.items = [*self.editor_storage_roots, *self.editor_locked_roots]
                self.save_as_storage.value = provider.label
            finally:
                self._changing_location = False
            await self.browser_editor_location((provider.label, ''))
        except (OSError, ValueError, RuntimeError) as error:
            if valid():
                self.save_as_status.value = str(error)[:250]

    def offers_tablet(self, action):
        return (getattr(action, 'kind', '') in ('move', 'move-selection', 'copy-selection')
                and self.app.feature_enabled('notebooks') and not getattr(self.app, 'ordinary_window', False))

    def tablet_items(self, action):
        from features.notebooks.remarkable.batch import validate_selection
        from services.documents.storage import FileItem
        if not self.offers_tablet(action):
            raise ValueError('This action cannot transfer notebooks to reMarkable.')
        entries = ((action.path, action.expected_revision),) if action.kind == 'move' else action.entries
        items = tuple(FileItem(action.provider, path, revision) for path, revision in entries)
        validate_selection(items, action.kind != 'copy-selection')
        return items

    def initial_location(self, source):
        """Open in the listed location holding the source, else the first usable one.

        The source itself is never added as an extra location. A source outside
        every listed location cannot take the action, so the first location the
        action can use is selected instead. Returns ``(None, '')`` when none is.
        """
        if source is not None:
            found = self.source_location(*source)
            if found is not None:
                return found
        # The tablet must connect first, so it is never an automatic default.
        label = next((label for label in self.editor_storage_roots if label != TABLET_LOCATION), None)
        return label, self.editor_storage_folders.get(label, '')

    def source_location(self, provider, folder):
        """Return the listed ``(label, folder)`` that contains a source folder."""
        from commonUtils.runtime.resources.local import LocalFiles
        from services.documents.collection_drive import collection_path

        from ....files.local_sources import DeviceFiles

        if provider is None:
            return None

        def physical(root):
            if root is None:
                # Unbound "Local" resolves to the on-device collection.
                return collection_path(self.app.private_root).resolve()
            if isinstance(root, LocalFiles) and not root.private:
                return Path(getattr(root, 'storage_id', None) or root.root.resolve())
            return None

        location = getattr(provider, 'location', None)
        source_path = physical(provider) if isinstance(provider, LocalFiles) else None
        if source_path is not None and folder:
            source_path = source_path / folder
        best = None
        for label, root in self.editor_storage_roots.items():
            if label == TABLET_LOCATION:
                continue
            if root is provider or (location is not None and root == location):
                relative, rank = folder, (1, 0)
            elif source_path is not None and (root_path := physical(root)) is not None:
                try:
                    relative = source_path.relative_to(root_path).as_posix()
                except ValueError:
                    continue
                relative = '' if relative == '.' else relative
                if isinstance(root, DeviceFiles) and relative.partition('/')[0] not in root.folders:
                    # The device root admits only its collection folders.
                    continue
                rank = (0, len(root_path.parts))
            else:
                continue
            base = self.editor_storage_folders.get(label, '')
            if base and relative != base and not relative.startswith(base + '/'):
                continue
            # The deepest matching location wins, e.g. Local over Shared Files.
            rank = (*rank, len(base))
            if best is None or rank > best[0]:
                best = rank, (label, relative)
        return best[1] if best is not None else None

    def creation_storage(self, *, include_encrypted=True):
        """Use the same on-device destination inventory for both creation forms."""
        refresh_android(self.app)
        roots = {key: value for key, value in self.app.ordinary_file_roots().items()
                 if not getattr(value, 'read_only', False)}
        self.editor_storage_roots = destination_location_labels(self.app, {'Shared files': roots['Shared files'], **roots})
        self.editor_storage_folders = {}
        self.editor_locked_roots = {}
        self.editor_linked_roots = {}
        if not self.app.feature_enabled('rclone'):
            return
        self.add_local_copy_destinations(roots)
        if include_encrypted:
            self.editor_storage_roots.update(self.visible_locations(self.existing_crypt_locations()))
            self.editor_linked_roots = self.visible_locations(self.linked_crypt_locations(
                folders=self.editor_storage_folders, locked=self.editor_locked_roots))
            self.editor_storage_roots.update(self.editor_linked_roots)
            self.editor_locked_roots = self.visible_locations(self.editor_locked_roots)

    def add_local_copy_destinations(self, roots):
        from ....files.local_sources import synced_local_folders
        folders = synced_local_folders(self.app.mirror_store(),
                                       visible=lambda name: self.location_visible(workspace=name.split('/', 1)[0]))
        self.editor_storage_folders.update(folders)
        self.editor_storage_roots.update(dict.fromkeys(folders, roots['Local files']))

    def refresh_unlock_storage(self, *, include_encrypted):
        label, locked = self.save_as_storage.value, self.editor_locked_roots
        if getattr(self.operation.destination_action, 'kind', '') in MOVE_ACTIONS:
            self.destination_storage(self.operation.destination_action, include_encrypted=include_encrypted)
        else:
            self.creation_storage(include_encrypted=include_encrypted)
        if not include_encrypted:
            # A wrong password must still allow another attempt after Back.
            self.editor_locked_roots = locked
        self._changing_location = True
        try:
            self.save_as_storage.items = [*self.editor_storage_roots, *self.editor_locked_roots]
            self.save_as_storage.value = label if label in self.editor_storage_roots else next(iter(self.editor_storage_roots))
        finally:
            self._changing_location = False

    def preserve_for_destination_unlock(self):
        if (self.panel is None or self.editor_picker_location is None or not ordinary(self._listed_provider)
                or self.save_as_storage.value != self.editor_picker_location[0]):
            return False
        if (getattr(self.operation.destination_action, 'kind', '') not in MOVE_ACTIONS
                and self.operation.creation is None and self.operation.mode != 'folder'):
            return False
        self.refresh_unlock_storage(include_encrypted=False)
        return True

    async def rebind_move_source(self, operation):
        action = operation.destination_action
        source = action.provider
        if not source.private:
            return True
        from features.rclone.localcrypt.mobile.locations import LocalCryptLocation
        from features.rclone.mobile.service import native_service
        if not isinstance(getattr(source, 'location', None), LocalCryptLocation):
            raise ValueError('The encrypted source could not be reopened.')
        client = self.app.cloud_client
        generation = client.generation
        remote = client.resolve_remote(source.location.remote, source.location.cipher_identity, cipher=True)
        provider = await asyncio.to_thread(native_service(client).localcrypt.open, replace(source.location, remote=remote))
        if (self.operation is not operation or not self.visible() or self.app.cloud_client is not client
                or client.generation != generation):
            provider.close()
            return False
        operation.destination_action = replace(action, provider=provider)
        return True

    async def unlock_picker_storage(self, label):
        key, remote, identity, unlocked = self.editor_locked_roots[label]
        from services.documents.phone_storage_paths import enabled

        from ....files.local_sources import device_files_label
        label_on_device = device_files_label(self.app) if enabled(self.app.private_root) else 'Local'
        moving = getattr(self.operation.destination_action, 'kind', '') in MOVE_ACTIONS
        previous = (self.editor_picker_location if moving and ordinary(self._listed_provider)
                    else (label_on_device, ''))
        if not await self.browser_editor_location(previous):
            return False
        operation = self.operation
        if key is None:
            await prompt_message(self.app.main_window,
                'Unlock required', 'Load the matching credential ZIP in Workspaces to unlock this copy.')
            return False

        async def resume():
            if self.operation is not operation or not self.visible():
                return
            self.refresh_unlock_storage(include_encrypted=True)
            if unlocked in self.editor_storage_roots:
                if moving:
                    try:
                        if not await self.rebind_move_source(operation):
                            return
                    except (OSError, ValueError):
                        if self.operation is operation and self.visible():
                            self.save_as_status.value = 'The source copy is locked. Unlock it and start the transfer again.'
                            self.update_picker_actions()
                        return
                await self.browser_editor_location((unlocked, self.editor_storage_folders.get(unlocked, '')))
            else:
                self.save_as_status.value = 'The encrypted copy is no longer available.'

        self.app.show_cloud(present=False)
        self.app.show_retained_unlock(key, remote, identity=identity, resume=resume,
            destination=self.app.native_host.state.destination, preserve_destination_picker=True)
        return False

    def editor_provider(self, label):
        return self.storage_provider(label, self.editor_storage_roots)
