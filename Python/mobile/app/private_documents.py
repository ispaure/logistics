"""Host commands for provider and encrypted documents, Save As handoff and saved files."""

import asyncio


class PrivateDocumentCommands:
    """Open, save, close and hold provider documents through their retained owners."""

    def saved_files(self):
        from ..settings.saved_files import SavedFilesController
        if not hasattr(self, '_saved_files'):
            self._saved_files = SavedFilesController(self)
        return self._saved_files

    def show_saved_files(self, widget=None, **kwargs):
        return self.saved_files().show_saved_files(widget, **kwargs)

    async def delete_saved_file(self, key):
        return await self.saved_files().delete_saved_file(key)

    async def delete_all_saved_files(self, widget=None, **kwargs):
        return await self.saved_files().delete_all_saved_files(widget, **kwargs)

    def editor_picker(self):
        from ..documents.pickers.editor_picker.picker import EditorPicker
        if not hasattr(self, '_editor_picker'):
            self._editor_picker = EditorPicker(self)
        return self._editor_picker

    def finish_save_as_source(self, source_document):
        if self.current is source_document:
            self.loading = True
            try:
                self.editor.value = source_document.text
            finally:
                self.loading = False
        source_document.private = False
        self.store.checkpoint(source_document)

    async def open_local_document(self, path, *, destination=None):
        from ..documents.sources import open_local_document
        return await open_local_document(self, path, destination=destination)

    async def open_download(self, widget=None, *, path=None, destination=None, **kwargs):
        if path is None:
            return await self.cloud_controller().open_download(widget, destination=destination, **kwargs)
        if not self.require_document_feature(str(path)):
            return False
        from ..documents.window_owners import local_open_available
        if not await local_open_available(self, path):
            return False
        from ..documents.sources import open_local_document, opening_status
        with opening_status(self, dict(path=str(path)), destination=destination):
            await asyncio.sleep(0)
            return await open_local_document(self, path, destination=destination)

    def provider_sessions(self):
        from ..documents.providers.private_sessions import PrivateSessions
        if not hasattr(self, 'private_sessions'):
            self.private_sessions = PrivateSessions(self)
        return self.private_sessions

    def hold_document(self, provider, path):
        from services.access_policy import session_only
        from services.documents.storage import DocumentPolicy

        from ..documents.window_owners import hold_document
        private = not DocumentPolicy.for_provider(provider).persistent or session_only(provider)
        return hold_document(self, provider, path, private=private)

    @property
    def protection(self):
        from ..privacy.protection import for_app
        return for_app(self)

    @property
    def clipboard(self):
        from ..privacy.clipboard import controller
        return controller(self)

    async def open_crypt(self, widget=None, *, copies=None, key=None, prepared=None, destination=None,
                         privacy_gate=None, edit=False, password=None, **kwargs):
        copies = copies or self.cloud_controller().crypt_copies
        if key is None:
            cloud = self.cloud_controller()
            key = cloud.crypt_labels.get(cloud.crypt_selector.value)
        if key is None:
            return False
        from commonUtils.archives.zip_access import ArchivePasswordError

        from ..documents.sources import opening_ready, opening_status
        from ..documents.window_owners import hold_document
        origin_destination = destination or self.native_host.state.destination
        generation = self.navigation_generation
        release = None
        sessions = self.provider_sessions()
        try:
            if len(self.scene_manager.owners.hosts) > 1:
                try:
                    release = hold_document(self, copies, key)
                except (ValueError, OSError) as error:
                    return await sessions.opening_rejected(str(error))
            with opening_status(self, dict(key=key), destination=destination):
                if not await opening_ready(self):
                    return False
                supplied_password = {} if password is None else {'password': password}
                return await sessions.open(copies, key, prepared=prepared, destination=destination,
                                           privacy_gate=privacy_gate, edit=edit, **supplied_password)
        except ArchivePasswordError as error:
            if self.active_host and self.navigation_generation == generation:
                from ..reading.reader_host import show_archive_unlock
                show_archive_unlock(self, copies, key, error, destination=origin_destination,
                                    privacy_gate=privacy_gate, edit=edit)
            return False
        finally:
            if release:
                release()

    def private_dirty(self):
        return self.provider_sessions().dirty()

    def clear_private_reader(self, *, discard=False):
        from features.notebooks.documents.mobile.workspace import prepare_notebook_lock
        if not prepare_notebook_lock(self, discard=discard):
            return False
        return self.provider_sessions().clear(discard=discard)

    def resume_crypt(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return owner.resume_crypt()

    async def save_crypt(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return await owner.save_crypt()

    def edit_crypt_metadata(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return owner.edit_crypt_metadata()

    async def save_crypt_metadata(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return await owner.save_crypt_metadata()

    async def read_crypt_page(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return await owner.read_crypt_page()

    def close_crypt(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return owner.close_crypt()

    def discard_crypt(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return owner.discard_crypt()

    def request_provider_close(self, owner):
        async def save():
            if owner.session.id not in self.workspace.sessions or self.cloud_controller().cloud_busy:
                return
            if owner.crypt_metadata_fields:
                await owner.save_crypt_metadata()
            else:
                await owner.save_crypt()
            if not owner.private_dirty():
                await close()

        async def close(*, discard=False):
            progress = getattr(owner, '_provider_progress', None)
            if progress is not None:
                progress.sample_surface()
                await progress.flush()
            key = owner.session.id
            if self.active_host and key in self.workspace.sessions:
                self.close_session(key, choice='discard' if discard else 'keep')

        return self.document_close_dialog(owner.session.id, owner.session.title,
            save, lambda: close(discard=True))
