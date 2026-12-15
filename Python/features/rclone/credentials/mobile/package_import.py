"""Credential ZIP import: picker admission, epoch-scoped loading, retention and publication."""

import asyncio

from features.rclone.credentials.loading import CredentialBusyError
from features.rclone.credentials.diagnostics import report_failure
from ...mobile.messages import import_hint
from ...mobile.service import native_service
from .loading import NativeCredentialLoad, run_credentials
from .selected_zip import SelectedCredentialZIP


class CredentialPackageImport:
    """Import steps of CredentialWorkflow; every await rechecks the import epoch, client and generation."""

    def cancel_import(self):
        self.state.import_epoch += 1
        self.state.cloud_pending_zip = None
        self.state.import_storage_choice = None
        self.state.import_encrypted = False
        self.cloud._reset_cloud_import_form()

    def _import_scope(self, client):
        epoch = self.state.import_epoch
        origin = self.cloud.navigation_generation

        def current(generation=None):
            return (self.state.import_epoch == epoch
                    and self._current(client, navigation=origin, generation=generation))

        return current

    def _finish_import_work(self, *, current):
        # Import retains the host's busy flag until its admitted work settles.
        self.import_in_progress = False
        self.cloud.set_cloud_busy(False, refresh_credentials=current)

    async def choose_cloud_package(self, *, automatic=False):
        cloud = self.cloud
        client = cloud.cloud_client
        if not cloud.active_host or self.import_in_progress or cloud.cloud_busy or client is None:
            return
        self.cancel_import()
        current = self._import_scope(client)
        generation = getattr(client, 'generation', 0)
        self.import_in_progress = True
        cloud.set_cloud_busy(True)
        picker_cancelled = False
        try:
            selected = await cloud.rclone_ui.pick_document()
            if not current(generation):
                return
            if selected is None:
                picker_cancelled = True
                cloud.cloud_import_message.text = 'No file selected.'
                return
            package = await asyncio.to_thread(SelectedCredentialZIP, *selected)
            encrypted = automatic and await asyncio.to_thread(package.needs_password)
            if not current(generation):
                return
            self.state.cloud_pending_zip = package
            self.state.import_encrypted = encrypted
            cloud.cloud_selected_zip.text = import_hint('Selected ZIP: ' + package.name)
            cloud.cloud_import_message.text = 'Reading credential ZIP…'
        except Exception as error:
            if current(generation):
                cloud.cloud_import_message.text = import_hint('Could not select ZIP: ' + str(error)[:150])
            return
        finally:
            self._finish_import_work(current=current(generation))
            if automatic and picker_cancelled and current(generation):
                cloud._finish_cloud_import()
        if automatic and current(generation):
            if encrypted:
                if cloud._show_cloud_import_password(package) is False:
                    self.cancel_import()
            else:
                await self.import_cloud_package(interactive=True)

    async def import_cloud_package(self, *, interactive=False, choose_if_missing=False):
        cloud = self.cloud
        if not cloud.active_host or self.import_in_progress or cloud.cloud_busy or cloud.cloud_client is None:
            return
        # Retain the direct-call API for native validation clients; the visible
        # Unlock button is enabled only after Choose ZIP succeeds.
        if self.state.cloud_pending_zip is None:
            if not choose_if_missing:
                cloud.cloud_import_message.text = import_hint('Tap Choose credential ZIP first, then enter its password and tap Unlock.')
                return
            await self.choose_cloud_package()
            if self.state.cloud_pending_zip is None:
                return
        selected = self.state.cloud_pending_zip
        password = cloud.cloud_password.value
        cloud.cloud_password.value = ''
        if interactive and self.state.import_encrypted and not password:
            cloud.cloud_import_message.text = 'Enter the ZIP password to continue.'
            return
        client = cloud.cloud_client
        current = self._import_scope(client)
        generation = getattr(client, 'generation', 0)
        self.import_in_progress = True
        cloud.set_cloud_busy(True)
        cloud.cloud_import_message.text = 'Loading remotes…'
        finished = False
        return_to_connections = False
        recovery_identity = None
        try:
            remember = self.state.import_storage_choice if interactive else cloud.cloud_remember.value
            if interactive and remember is None:
                remember = await self.choose_credential_storage(selected.name)
            if not current(generation):
                return
            if remember is None:
                return_to_connections = True
                return
            if interactive:
                self.state.import_storage_choice = remember
            if not self.presentation.prepare_publication():
                cloud.cloud_import_message.text = import_hint('Save or discard your private edits before loading another package.')
                return
            state_identity = None
            try:
                cache = cloud.retained_packages()
                if hasattr(cache, 'state_identity'):
                    state_identity = cache.state_identity(selected.name)
            except (OSError, ValueError):
                # Report retention failure through the existing storage path below.
                pass
            result = await self.loader.load(client,
                NativeCredentialLoad(selected, None, remember=remember, view_current=current,
                                     state_identity=state_identity), password,
                generation=generation, current=current)
            password = None
            if result is None:
                return
            generation = result.generation
            await self._load_crypt_remote_names(valid=lambda: current(generation))
            if not current(generation):
                return
            names = list(result.remotes)
            self.remember_loaded_packages(selected.name, names, session_only=not remember)
            cache_error = ''
            try:
                cache = cloud.retained_packages()
                if cache is not None:
                    from .retention import NativeCredentialRetention
                    remotes = tuple(self.visible_remote_names(self.package_remote_names(selected.name, names)))
                    await run_credentials(native_service(client).credentials.retain,
                        NativeCredentialRetention(cache, selected, remotes, generation, tuple(cloud.cloud_crypt_remotes)),
                        valid=lambda: current(generation))
            except (OSError, ValueError) as error:
                cache_error = ' ZIP not retained; select it again next time. ' + str(error)[:120]
            if not current(generation):
                return
            cloud.set_loaded_remote_names(self.visible_remote_names(names))
            cloud.cloud_package.text = self.loaded_package_label()
            cloud.cloud_location.value = cloud.cloud_path = ''
            cloud.cloud_open_remote = None
            cloud.cloud_rows = {}
            cloud.cloud_entries.items = []
            self.state.cloud_pending_zip = None
            self.state.import_storage_choice = None
            self.state.import_encrypted = False
            cloud.cloud_selected_zip.text = import_hint('Loaded ZIP: ' + selected.name)
            cloud.cloud_import_message.text = import_hint(f'{len(names)} total remote(s) available. Open Workspaces or Browse remote files to choose a remote, then tap Browse folder.' + cache_error)
            cloud.app.credential_document_lists.refresh()
            cloud.cloud_status.value = f'{selected.name} loaded ({"Persistent save" if remember else "Session-Only"}). {len(names)} total remote(s) available. Open Workspaces to browse. No connection has been made yet.'
            if interactive and not remember:
                identity = next((item.get('document_cache_id') for item in getattr(client, 'package_records', ())
                                 if item['package_name'] == selected.name), None)
                if identity is not None:
                    from services.documents.state_migration import previous_password_needed
                    try:
                        if await asyncio.to_thread(previous_password_needed, cloud.app.private_root,
                                                   app=cloud.app, identity=identity):
                            recovery_identity = identity
                    except (OSError, ValueError):
                        pass
            finished = True
        except CredentialBusyError as error:
            if current(generation):
                cloud.cloud_status.value = str(error)
                cloud.cloud_import_message.text = import_hint(str(error))
        except Exception as error:
            if not current():
                return
            report_failure('import credential package', error)
            if current(generation):
                cloud.cloud_status.value = 'Import failed: ' + str(error)[:300]
            # Persistent save can attach the vault and advance the client
            # generation before rejecting an incorrect ZIP password.
            if interactive:
                cloud.cloud_import_message.text = ('Could not unlock this ZIP. Check the password or choose a different file.'
                    if self.state.import_encrypted
                    else 'Could not import this ZIP. Choose a different credential package.\n' + str(error)[:150])
            else:
                cloud.cloud_import_message.text = import_hint('Could not load ZIP. Check the password and tap Unlock again.\n' + str(error)[:150])
        finally:
            password = None
            self._finish_import_work(current=current(generation))
            if interactive and (finished or return_to_connections) and current(generation):
                if not recovery_identity or cloud._show_cloud_history_recovery(
                        selected.name, recovery_identity, client, generation) is False:
                    cloud._finish_cloud_import()
                    cloud.cloud_connections_status.text = selected.name + ' added.' + cache_error if finished else 'Import cancelled.'
