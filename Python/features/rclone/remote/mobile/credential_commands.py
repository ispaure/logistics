"""Cloud host credential commands: workflow delegation, session lock and forget-all."""

import asyncio

from services.mobile_prompts import confirm as prompt_confirm

from features.rclone.mobile.messages import import_hint


class CloudCredentialCommands:
    """Credential entry points CloudUI exposes to the application host."""

    def refresh_retained_credentials(self):
        return self.credential_workflow.refresh_retained_credentials()

    async def lock_cloud(self, widget=None, **kwargs):
        if self.cloud_busy or self.cloud_client is None or not self.clear_private_reader():
            return
        self.set_cloud_busy(True)
        try:
            self.clear_private_catalog()
            from ...mobile.service import native_service
            await asyncio.to_thread(native_service(self.cloud_client).credentials.lock)
            self.set_loaded_remote_names([])
            self.cloud_crypt_remotes = set()
            self.session_credential_packages = []
            self.cloud_password.value = self.crypt_password.value = ''
            if hasattr(self, 'credential_unlock_password'):
                self.credential_unlock_password.value = ''
            self.credential_workflow.cancel_import()
            self.cloud_selected_zip.text = 'No ZIP selected'
            self.cloud_rows = {}
            self.cloud_entries.items = []
            self.cloud_open_remote = None
            self.cloud_location.value = self.cloud_path = ''
            self.cloud_package.text = 'Credential session: locked'
            self.cloud_status.value = 'Session locked. Retained ZIPs and saved credentials were kept.'
        except (OSError, ValueError):
            self.cloud_status.value = 'The credential session could not be locked. Try again.'
        finally:
            self.set_cloud_busy(False)

    async def _load_crypt_remote_names(self):
        return await self.credential_workflow._load_crypt_remote_names()

    def retained_packages(self, **kwargs):
        return self.credential_workflow.retained_packages(**kwargs)

    def remember_credential_association(self, name, remotes, *, session_only):
        return self.credential_workflow.remember_credential_association(name, remotes, session_only=session_only)

    def visible_remote_names(self, names):
        return self.credential_workflow.visible_remote_names(names)

    def package_remote_names(self, label, fallback):
        return self.credential_workflow.package_remote_names(label, fallback)

    def remember_loaded_packages(self, label, names, *, session_only):
        return self.credential_workflow.remember_loaded_packages(label, names, session_only=session_only)

    def loaded_package_label(self):
        return self.credential_workflow.loaded_package_label()

    def credential_groups(self, choices=None, *, loaded_remotes=None):
        return self.credential_workflow.credential_groups(choices, loaded_remotes=loaded_remotes)

    def credential_hidden_remotes(self, *, loaded_remotes=None):
        return self.credential_workflow.credential_hidden_remotes(loaded_remotes=loaded_remotes)

    def home_unlock_candidates(self):
        if not self.app.feature_enabled('rclone'):
            return []
        return self.credential_workflow.home_unlock_candidates()

    def show_home_unlock(self, widget=None, **kwargs):
        return self.credential_workflow.show_home_unlock(widget, **kwargs)

    def retained_credential_associations(self):
        return self.credential_workflow.retained_credential_associations()

    async def require_remote_credentials_async(self, remote, *, identity=None, resume=None):
        if not self.app.require_feature('rclone'):
            return False
        return await self.credential_workflow.require_remote_credentials_async(remote, identity=identity, resume=resume)

    def require_remote_credentials(self, remote, *, identity=None, resume=None, checked=False):
        if not self.app.require_feature('rclone'):
            return False
        return self.credential_workflow.require_remote_credentials(remote, identity=identity, resume=resume, checked=checked)

    def show_retained_unlock(self, key, remote=None, *, identity=None, resume=None, destination='files', choices=None,
                             preserve_destination_picker=False):
        return self.credential_workflow.show_retained_unlock(key, remote, identity=identity, resume=resume,
            destination=destination, choices=choices, preserve_destination_picker=preserve_destination_picker)

    async def restore_cloud(self, widget=None, *, initial=False, **kwargs):
        return await self.credential_workflow.restore_cloud(widget, initial=initial, **kwargs)

    def _publish_restored_connections(self, names):
        return self.credential_workflow._publish_restored_connections(names)

    async def choose_cloud_package(self, widget=None, *, automatic=False, **kwargs):
        return await self.credential_workflow.choose_cloud_package(automatic=automatic or widget is not None)

    async def import_cloud_package(self, widget=None, *, interactive=False, **kwargs):
        return await self.credential_workflow.import_cloud_package(
            interactive=interactive or widget is not None, choose_if_missing=widget is None)

    async def clear_cloud(self, widget=None, **kwargs):
        if self.cloud_busy or self.cloud_client is None:
            return
        client, origin = self.cloud_client, self.navigation_generation
        generation = getattr(client, 'generation', 0)
        if widget is not None:
            if not await prompt_confirm(self.main_window, 'Forget all saved credentials?',
                    'WARNING: This removes ALL saved and session credentials, retained credential ZIPs, and encrypted open/recent file lists from this device. '
                    'Every associated remote will disappear from Cloud. You must import the packages again to reconnect. This cannot be undone.\n\n'
                    'Cloud files and local folders will not be deleted.'):
                return
            if (self.cloud_busy or self.cloud_client is not client or self.navigation_generation != origin
                    or getattr(client, 'generation', 0) != generation):
                return
        self.set_cloud_busy(True)
        try:
            if not self.clear_private_reader():
                return
            self.clear_private_catalog()
            from ...mobile.service import native_service
            from ...credentials.mobile.retention import NativeCredentialForget
            from ...credentials.mobile.loading import run_credentials
            await run_credentials(native_service(self.cloud_client).credentials.forget,
                NativeCredentialForget(lambda: self.retained_packages(for_forget=True), self.app.credential_document_lists.root))
            self.cloud_crypt_remotes = set()
            self.set_loaded_remote_names([])
            self.cloud_entries.items = []
            self.cloud_rows = {}
            self.cloud_open_remote = None
            self.cloud_password.value = ''
            if hasattr(self, 'credential_unlock_password'):
                self.credential_unlock_password.value = ''
            self.credential_workflow.cancel_import()
            self.cloud_selected_zip.text = 'No ZIP selected'
            self.cloud_import_message.text = import_hint('Choose a ZIP, then enter its password and tap Unlock.')
            self.cloud_package.text = 'Credential package: none'
            self.preferences.save(remote_packages='[]')
            self.session_credential_packages = []
            self.app.credential_document_lists.forget_memory()
            self.app.folder_controller().discovery.invalidate()
            if hasattr(self.app, 'folder_list'):
                self.app.update_folder_list(self.app.folder_choices())
            self.cloud_status.value = 'Saved and session credentials and encrypted document lists forgotten. Private downloads remain available.'
        except Exception:
            self.cloud_status.value = 'Some credential cleanup failed. Access may already be locked and saved data partly removed. Unlock the device and retry forgetting.'
        finally:
            self.set_cloud_busy(False)
