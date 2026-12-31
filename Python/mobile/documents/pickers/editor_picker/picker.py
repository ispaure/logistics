"""Owned Open/Save As workflow; picker state never falls back to app attributes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import message as prompt_message

from commonUtils.formats.code_syntax import SOURCE_EXTENSIONS

import asyncio
import threading
from dataclasses import replace

from commonUtils.runtime.resources.selection import ResourceSelection
from ..destination_form import DestinationForm
from features.archives.mobile.operations import ACTION_KINDS, ordinary
from services.documents.storage import DocumentPolicy
from services.workflow_host import HostService, StateAttribute
from .storage_choices import PickerStorageChoices
from .folder_browsing import PickerFolderBrowsing
from .creation import PickerCreationSteps
from .destination_actions import PickerDestinationActions
from .saving import PickerSaving
from .operation import MOVE_ACTIONS, PickerOperation, PickerOrigin, PickerWork


class EditorPicker(PickerStorageChoices, PickerFolderBrowsing, PickerCreationSteps,
                   PickerDestinationActions, PickerSaving, DestinationForm):
    """The Open, Save As, New and Move destination picker.

    This module owns presentation state, entry points and cancellation; the
    sibling modules own storage choices, folder browsing, creation steps,
    destination actions and saving.
    """
    cloud_busy = HostService('cloud_busy')
    cloud_view = HostService('cloud_view')
    cloud_restore_task = HostService('cloud_restore_task')
    current = HostService('current')
    store = HostService('store')
    active_host = HostService('active_host')
    existing_crypt_locations = HostService('existing_crypt_locations')
    linked_crypt_locations = HostService('linked_crypt_locations')
    folder_path_visible = HostService('folder_path_visible')
    location_visible = HostService('location_visible')
    visible_locations = HostService('visible_locations')
    storage_provider = HostService('storage_provider')
    set_cloud_busy = HostService('set_cloud_busy')
    provider_sessions = HostService('provider_sessions')
    show_cloud = HostService('show_cloud')
    show_documents = HostService('show_documents')
    show_view = HostService('show_view')
    open_crypt = HostService('open_crypt')
    resume_crypt = HostService('resume_crypt')

    save_as_data = StateAttribute('operation', 'data')
    save_as_source_document = StateAttribute('operation', 'source_document')
    save_as_privacy_gate = StateAttribute('operation', 'privacy_gate')
    origin = StateAttribute('operation', 'origin')
    creation = StateAttribute('operation', 'creation')
    binary_owner = StateAttribute('operation', 'binary_owner')
    destination_action = StateAttribute('operation', 'destination_action')
    source_filename = StateAttribute('operation', 'filename')
    editor_picker_mode = StateAttribute('operation', 'mode')

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.operation = PickerOperation()
        self.editor_picker_rows = {}
        self.editor_picker_location = None
        self.editor_storage_roots = {}
        self.editor_storage_folders = {}
        self.editor_locked_roots = {}
        self.editor_linked_roots = {}
        self._work = None
        self._epoch = 0
        self._restore_when_idle = None
        self._listed_provider = None
        self._listed_credentials = None
        from ....privacy.protection import for_app
        for_app(app).register(self, self.privacy_gates)

    def privacy_gates(self):
        return (self.operation.privacy_gate,) if self.operation.data is not None else ()

    def cancel(self, *, interrupted=False):
        if self._work is not None:
            self._work.interrupted = interrupted or self._work.interrupted
            self._work.cancel.set()

    def moving(self):
        return self._work is not None and self._work.mutation

    def clear(self):
        """Invalidate late results and forget picker-owned private material."""
        self.fit_keyboard(False)
        notice = getattr(self, 'move_notice', None)
        if notice is not None and notice.parent is not None:
            notice.parent.remove(notice)
        self._epoch += 1
        self.cancel()
        self.reset_creation_steps()
        self.panel = self._restore_when_idle = None
        pending = getattr(self, '_storage_refresh', None)
        if pending is not None and not pending.done():
            pending.cancel()
        self._storage_refresh = None
        self._listed_provider = None
        self._listed_credentials = None
        self.editor_picker_rows = {}
        self.editor_picker_location = None
        self.editor_storage_roots = {}
        self.editor_storage_folders = {}
        self.editor_locked_roots = {}
        self.editor_linked_roots = {}
        self.clear_destination_fields()
        self.operation = PickerOperation()
        from ....privacy.protection import for_app
        for_app(self.app).changed()

    def _begin_work(self):
        client = getattr(self.app, 'cloud_client', None)
        gate = self.operation.privacy_gate
        work = PickerWork(
            cancel=threading.Event(), epoch=self._epoch, client=client,
            credential_generation=getattr(client, 'generation', None),
            navigation=self.app.navigation_generation, gate=gate,
            gate_revision=getattr(gate, 'revision', None),
            location=(self.save_as_storage.value, self.picker_folder.value),
            owner_operation=self.operation, captured_operation=replace(self.operation),
        )
        if gate is not None and gate.locked:
            work.cancel.set()
        self._work = work
        self.set_cloud_busy(True)
        self.disable_picker_actions()
        return work

    def _accepts(self, work):
        return self._work_current(work) and work.location == (self.save_as_storage.value, self.picker_folder.value)

    def _work_current(self, work):
        """Check worker ownership without reading native picker controls."""
        client = getattr(self.app, 'cloud_client', None)
        return (self._work is work and work.owner_operation is self.operation and work.epoch == self._epoch and self.active_host
                and not work.cancel.is_set() and client is work.client
                and getattr(client, 'generation', None) == work.credential_generation
                and self.app.navigation_generation == work.navigation
                and (work.gate is None or (not work.gate.locked
                     and work.gate.revision == work.gate_revision)))

    def _finish_work(self, work):
        if self._work is work:
            self._work = None
            if work.batch is not None:
                work.batch.finish(work.committed)
            if work.progress is not None:
                work.progress.close()
            if work.awake is not None:
                work.awake.close()
            if hasattr(self, 'move_progress'):
                self.move_progress.stop()
                if self.move_progress.parent is not None:
                    self.move_progress.parent.remove(self.move_progress)
            self.set_cloud_busy(False)
            self.update_picker_actions()
            restore, self._restore_when_idle = self._restore_when_idle, None
            if restore is not None and self.active_host and self.app.navigation_generation == restore[0]:
                self.app.loop.call_soon(lambda: self.cancel_text_destination(dismissed=restore[1]))

    def _capture_origin(self, owner, *, managed):
        session = getattr(owner, 'session', None)
        if session is None or session.id not in self.app.workspace.sessions:
            return None
        return PickerOrigin(self.app.workspace.token(session.id), owner,
                            self.app.native_host.state.destination, managed)

    def visible(self, body=None):
        from ....app.routes import contains
        templates = getattr(self.creation_layout, 'template_panel', None)
        panel = templates if templates is not None else self.panel
        return panel is not None and contains(body or self.app.body, panel)

    def system_back_action(self, body, *, dismiss_route):
        """Return the action for the visible picker step or its retained browser."""
        if not self.visible(body):
            return None
        if getattr(self.creation_layout, 'template_panel', None) is not None:
            return dismiss_route
        if self.panel is self.name_panel:
            return None
        if self.new_folder_form in self.save_as_view.children and not self.cloud_busy:
            return self.hide_new_folder
        action = self.editor_browser.back_action()
        if action is not None:
            return action
        if self.has_parent_folder():
            return self.parent_editor_folder
        return None

    def _restore_origin(self, origin):
        app = self.app
        if not self.active_host:
            return False
        if origin is not None and app.workspace.accepts(origin.token):
            key = origin.token[0]
            if origin.managed and app.text_views.get(key) is origin.owner:
                origin.owner.bind()
                app.workspace.activate(key)
                return app.show_documents(resume=True, destination=origin.destination)
            if getattr(app, '_notebook_views', {}).get(key) is origin.owner:
                from features.notebooks.documents.mobile.workspace import present
                present(app, origin.owner, destination=origin.destination)
                return True
            if not origin.managed and app.provider_sessions().controllers.get(key) is origin.owner:
                origin.owner.resume_crypt()
                return True
        app.show_documents_hub()
        return False

    async def show_crypt_save_as(self, widget=None, *, owner=None, **kwargs):
        owner = owner or self.provider_sessions().active
        if getattr(getattr(owner, 'crypt_reader', None), 'read_only', False):
            return
        if self.cloud_busy or owner is None or owner.crypt_reader is None or not owner.crypt_reader.editable:
            return
        source = getattr(owner.crypt_reader, 'source', None)
        provider = getattr(source, 'provider', owner._crypt_reader_store)
        operation = PickerOperation(origin=self._capture_origin(owner, managed=False),
                                    source_policy=DocumentPolicy.for_provider(provider))
        await self.show_text_destination(owner.crypt_reader.name, owner.crypt_reader.text_snapshot.encode(owner.crypt_text.value),
            privacy_gate=getattr(owner, 'privacy_gate', None), operation=operation)

    async def show_document_save_as(self, widget=None, **kwargs):
        if self.current is None:
            return
        source_document = self.current
        origin = self._capture_origin(self.app.editor_view, managed=True)
        name, data = source_document.name, source_document.snapshot.encode(source_document.text)
        if self.cloud_busy:
            return
        if not self.active_host:
            return
        if self.current is not source_document or origin is None or not self.app.workspace.accepts(origin.token):
            return
        await self.show_text_destination(name, data,
            operation=PickerOperation(origin=origin, source_document=source_document))

    async def show_editor_open(self, widget=None, **kwargs):
        if self.cloud_busy:
            return
        await self.show_editor_browser('open')

    async def show_text_destination(self, name, data, *, privacy_gate=None, operation=None):
        operation = replace(operation or PickerOperation(), privacy_gate=privacy_gate)
        await self.show_editor_browser('save', name, data, operation=operation)

    async def show_notebook_destination(self, panel):
        from features.notebooks.remarkable.export import save_rmdoc

        epoch, navigation = self._epoch, self.app.navigation_generation
        source = getattr(getattr(panel, 'document', None), 'resource', None)
        operation = PickerOperation(origin=self._capture_origin(panel, managed=False),
                                    source_policy=source.policy if source is not None else None,
                                    binary_owner=panel, privacy_gate=panel.privacy_gate)
        name = panel.editor.notebook.name + '.rmdoc'
        data = await asyncio.to_thread(save_rmdoc, panel.editor.notebook)
        if epoch != self._epoch or navigation != self.app.navigation_generation or not self.active_host:
            return
        await self.show_editor_browser('save', name, data, operation=operation)

    async def show_document_creation(self, name, origin, *, data=None):
        from ...choices import available_choices
        if not available_choices(self.app):
            self.app.require_feature('text_editor')
            return
        await self.show_editor_browser('save', name, data if data is not None else b'', creation=origin)

    async def show_destination(self, name, action, *, start_folder=None):
        if not self.cloud_busy and self.active_host and getattr(action, 'kind', '') == 'download':
            # An older picker can sit below the current cloud folder. Reusing
            # its route would trim away that newer source before downloading.
            self.app.routes.retire_destination_picker(self.app.native_host.state.destination)
        await self.show_editor_browser('destination', name, destination_action=action, start_folder=start_folder)

    async def show_move_destination(self, action, *, start_folder):
        name = action.path.rpartition('/')[2] if action.kind == 'move' else ''
        await self.show_destination(name, action, start_folder=start_folder)

    async def show_editor_browser(self, mode, name='', data=None, *, creation=None, destination_action=None,
                                  operation=None, start_folder=None):
        if self.cloud_busy or not self.active_host:
            return
        self._epoch += 1
        epoch = self._epoch
        navigation = self.app.navigation_generation
        operation = replace(operation or PickerOperation(), mode=mode, filename=name,
                            data=data, creation=creation, destination_action=destination_action)
        if hasattr(self, 'editor_browser'):
            await self.editor_browser.close()
        if not self.active_host or epoch != self._epoch:
            return
        from ....files.apple_drives import apple_host
        drives = None
        if apple_host(self.app):
            from ....workspaces.external_tab import picker_drives
            drives = await picker_drives(self.app, writable=mode != 'open')
            if not self.active_host or epoch != self._epoch or navigation != self.app.navigation_generation:
                return
        self.reset_creation_steps()
        self.editor_picker_location = self._listed_provider = self._listed_credentials = None
        self.operation = operation
        self.discard_notebook_templates()
        from ....privacy.protection import for_app
        for_app(self.app).changed()
        action = getattr(destination_action, 'kind', '')
        if action in ACTION_KINDS:
            self.creation_storage(include_encrypted=False)
            self.editor_storage_roots = {label: provider for label, provider in self.editor_storage_roots.items()
                                         if ordinary(provider) or provider is None}
        elif creation is not None or mode == 'folder':
            self.creation_storage()
        else:
            self.destination_storage(destination_action, include_encrypted=action != 'backup')
        if drives is not None:
            self.apply_picker_drives(drives)
        source_store = getattr(getattr(self.operation.origin, 'owner', None), '_crypt_reader_store', None)
        source_provider = getattr(source_store, 'provider', None)
        source_reader = getattr(getattr(self.operation.origin, 'owner', None), 'crypt_reader', None)
        if self.operation.binary_owner is not None and self.operation.binary_owner.document is not None:
            source_provider = getattr(self.operation.binary_owner.document.resource, 'provider', None)
        source = None
        if action in ACTION_KINDS:
            item = destination_action.item
            source = item.provider, item.path.rpartition('/')[0]
        elif action in MOVE_ACTIONS:
            if start_folder is None:
                start_folder = destination_action.path.rpartition('/')[0] if action == 'move' else ''
            source = destination_action.provider, start_folder
        if mode == 'save' and creation is None and source_provider is not None and not getattr(source_provider, 'remote_storage', False):
            source = source_provider, (self.operation.binary_owner.document.resource.path if self.operation.binary_owner is not None
                                       else getattr(source_reader, 'key', '') or '').rpartition('/')[0]
        source_label, source_folder = self.initial_location(source)
        if source_label is None:
            # Every action needs at least one listed, usable destination.
            # Opening an empty picker would leave only a disabled button.
            self.clear()
            await prompt_message(self.app.main_window, 'No location available',
                'No location can receive this item. Unlock or connect a storage location, then try again.')
            return
        self.editor_picker_rows = {}
        roots = [*self.editor_storage_roots, *self.editor_locked_roots]
        panel, title = self.build_destination_form(roots, source_label=source_label, source_folder=source_folder)
        if creation is not None:
            self.show_creation_name()
            if self.creation_layout.paired:
                # Both panes are usable immediately on large allocations.
                await self.load_picker_location()
            return
        self.show_view(panel, route='text-destination', title=title)
        await self.load_picker_location()


    def return_from_destination_picker(self):
        adaptive = self.app.adaptive
        if self.app.native_host.state.destination == 'documents' and adaptive.split is not None:
            adaptive.trim_details(max(0, len(adaptive.detail_routes) - 1))
            if adaptive.detail_routes:
                self.app.route_changed(adaptive.detail_routes[-1][1])
                adaptive.render()
            else:
                adaptive.show_list()
            return
        self.app.routes.back()


    async def confirm_editor_file(self, widget=None, **kwargs):
        if (self.name_panel is not None and self.panel is self.name_panel
                and not self.creation_layout.paired):
            return await self.choose_creation_location()
        pending = getattr(self, '_storage_refresh', None)
        if pending is not None:
            await pending
        if self.operation.destination_action is not None:
            return await self.complete_destination()
        if self.operation.mode == 'folder':
            return await self.create_notes_library()
        if self.operation.mode == 'save':
            return await self.save_text_destination()
        if self.cloud_busy:
            return
        from services.documents.mobile_storage import document_copies
        label, folder, name = self.save_as_storage.value, self.picker_folder.value, self.save_as_name.value
        work = self._begin_work()
        try:
            provider = self.editor_provider(label)
            model = ResourceSelection(provider, extensions=SOURCE_EXTENSIONS)
            path = await asyncio.to_thread(model.resolve, folder, name, cancelled=work.cancel.is_set)
            if not self._accepts(work):
                return
        except Exception as error:
            if self._accepts(work):
                self.save_as_status.value = str(error)
            return
        finally:
            self._finish_work(work)
        await self.open_crypt(copies=document_copies(provider), key=path, edit=True)

    def cancel_text_destination(self, widget=None, *, dismissed=False, **kwargs):
        visible = dismissed or self.visible()
        if self._work is not None:
            self.cancel()
            if (self.operation.origin is not None or self.operation.destination_action is not None
                    or self.operation.creation is not None or self.operation.mode == 'folder'):
                self._restore_when_idle = (self.app.navigation_generation, dismissed)
            verb = 'copy' if getattr(self.operation.destination_action, 'kind', '') == 'copy-selection' else 'move'
            self.save_as_status.value = (f'Stopping the {verb}… Waiting for file cleanup.' if self.moving()
                else 'Cancelling the operation. Your draft remains available.')
            return
        if not self.cloud_busy:
            origin = self.operation.origin
            creation = self.operation.creation
            destination_action = self.operation.destination_action
            self.clear()
            if visible:
                if destination_action is not None:
                    kind = destination_action.kind
                    if kind in ACTION_KINDS or (kind in ('move-selection', 'copy-selection') and destination_action.on_complete is not None):
                        return None if dismissed else self.return_from_destination_picker()
                    if kind == 'download':
                        # UIKit may already have popped this form; direct Back
                        # and Cancel still need to retire it exactly once.
                        return None if dismissed else self.app.routes.back()
                    return self.app.loop.create_task(self.app.show_files())
                if creation is not None:
                    if dismissed:
                        return
                    destination, _, details = creation
                    adaptive = self.app.adaptive
                    if destination == 'documents' and adaptive.split is not None:
                        adaptive.trim_details(details)
                        if adaptive.detail_routes:
                            self.app.body = adaptive.detail_routes[-1][1]
                            self.app.route_changed(self.app.body)
                        else:
                            adaptive.show_list()
                        return
                    return self.app.routes.back()
                return self._restore_origin(origin)


