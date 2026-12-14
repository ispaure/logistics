"""Completing Move, Download, reMarkable and archive actions at the chosen destination."""

from dataclasses import replace

from commonUtils.runtime.operations import OperationCancelled
from commonUtils.runtime.resources.paths import resource_name
from features.archives.mobile.operations import ACTION_KINDS
from services.mobile_prompts import confirm as prompt_confirm


class PickerDestinationActions:
    """Run the guarded file action the picker was opened for once a destination is chosen."""

    async def complete_destination(self):
        if self.cloud_busy or self.editor_picker_location != (self.save_as_storage.value, self.picker_folder.value):
            return
        action = getattr(self.operation.destination_action, 'kind', '')
        if action in ACTION_KINDS:
            return await self.complete_archive_action()
        if action == 'download':
            return await self.complete_download()
        self.close_destination_search()
        if self.tablet_move_item(self.operation.destination_action) is not None:
            from features.notebooks.remarkable.mobile.tablet import TabletMoveFolders
            if isinstance(self._listed_provider, TabletMoveFolders):
                return await self.complete_tablet_move(self._listed_provider)
        if action == 'move-selection':
            return await self.complete_selected_move()
        if action == 'move':
            return await self.complete_move()

    async def complete_tablet_move(self, folders):
        from ....app.composition.notebooks import tablet_panel
        action = self.operation.destination_action
        item = self.tablet_move_item(action)
        work = self._begin_work()
        work.mutation = True
        self.save_as_status.value = 'Checking the notebook…'

        def valid():
            return (not work.cancel.is_set() and self.active_host
                    and self.app.navigation_generation == work.navigation)

        try:
            work.awake = self.app.acquire_awake_lease()
            moved, notice = await tablet_panel(self.app).move_notebook(folders, work.location[1], item,
                cancel=work.cancel, valid=valid, report=lambda value: setattr(self.save_as_status, 'value', value))
            work.committed = moved
            if not self._accepts(work):
                return
            if not moved:
                self.save_as_status.value = notice
                return
            self._finish_work(work)
            self.clear()
            on_complete = getattr(action, 'on_complete', None)
            if on_complete is not None:
                self.return_from_destination_picker()
                await on_complete(notice)
            else:
                await self.app.show_files()
                await self.app.browse_files()
                self.app.file_status.value = notice
        except Exception as error:
            if self._accepts(work):
                self.save_as_status.value = f'{error}\nCheck both locations before retrying.'
        finally:
            self._finish_work(work)

    async def complete_move(self):
        work = self._begin_work()
        work.mutation = True
        self.save_as_name.enabled = False
        self.save_as_status.value = 'Moving… Keep this screen open, or use Cancel to stop.'
        plan = None
        try:
            from commonUtils.runtime.progress import CoalescedProgress
            work.awake = self.app.acquire_awake_lease()
            work.progress = CoalescedProgress(self.app.loop,
                lambda values, unused: self.update_move_progress(values),
                active=lambda: self._accepts(work), interval=.2)
            # Keep progress visible above the list on the Duo cover screen.
            if self.save_as_status.parent is not self.move_notice:
                self.save_as_status.parent.remove(self.save_as_status)
                self.move_notice.add(self.save_as_status)
            if self.move_progress.parent is None:
                self.move_notice.add(self.move_progress)
            if self.move_notice.parent is None:
                self.panel.insert(0, self.move_notice)
            self.move_progress.max = None
            self.move_progress.start()
            action = self.operation.destination_action
            name = action.path.rpartition('/')[2]
            provider = self.editor_provider(self.save_as_storage.value)
            target = '/'.join(p for p in (self.picker_folder.value, name) if p)
            source = action.provider
            if source.private and not provider.private:
                confirmed = await prompt_confirm(self.app.main_window,
                    'Move to unencrypted storage?',
                    'The destination will contain a decrypted copy. Continue?')
                if not confirmed or not self._accepts(work):
                    if not confirmed and self._accepts(work):
                        self.save_as_status.value = 'Move cancelled.'
                    return
            from ....files.operations import FileDestination, FileOperationRequest
            destination = FileDestination(self.app.private_root, work.client, provider, work.credential_generation)
            request = FileOperationRequest('move', source, action.path, target, destination,
                                           plaintext_approved=source.private and not provider.private,
                                           expected_revision=action.expected_revision)
            # Use the same guarded, verified mutation as other file commands.
            from ....files.operations import retiring_work
            from ...mutations import prepare_document_mutation
            plan = await prepare_document_mutation(self.app, request,
                progress=lambda **values: work.progress.publish(values))
            def completed(result):
                work.committed = True
                plan.apply(result)
            result = await retiring_work(plan.execute, work.cancel, completed=completed)
            if not self._accepts(work):
                return
            self._finish_work(work)
            self.clear()
            await self.app.show_files()
            await self.app.browse_files()
            self.app.file_status.value = result.notice or 'Move finished. Destination verified before removing the source.'
        except Exception as error:
            if work.owner_operation is self.operation and self.active_host and work.cancel.is_set():
                self.save_as_status.value = ('Move stopped after leaving the app or locking the device.'
                    if work.interrupted else 'Move cancelled.') + '\nInspect both locations before retrying.'
            elif self._accepts(work):
                self.save_as_status.value = 'Move failed: ' + str(error)[:250] + '\nRefresh before retrying; inspect both locations.'
        finally:
            try:
                if work.owner_operation is self.operation and self.active_host and work.cancel.is_set():
                    if work.committed:
                        self.save_as_status.value = 'Move completed before it could stop. Refresh to see the destination.'
                    else:
                        self.save_as_status.value = ('Move stopped after leaving the app or locking the device.'
                            if work.interrupted else 'Move cancelled.') + '\nInspect both locations before retrying.'
                if plan is not None:
                    plan.release()
            finally:
                self._finish_work(work)

    async def complete_selected_move(self):
        from ....files.operations import (
            FileDestination,
            FileOperationRequest,
            retiring_work,
        )
        from ...mutations import prepare_document_mutation

        action = self.operation.destination_action
        work = self._begin_work()
        work.mutation = True
        failures = []
        moved = set()
        try:
            label, folder = work.location
            provider = self.editor_provider(label)
            plaintext = action.provider.private and not provider.private
            if plaintext:
                confirmed = await prompt_confirm(self.app.main_window,
                    'Move to unencrypted storage?', 'The destination will contain decrypted files. Continue?')
                if not confirmed or not self._accepts(work):
                    return
            destination = FileDestination(self.app.private_root, work.client, provider, work.credential_generation)
            work.awake = self.app.acquire_awake_lease()
            for index, (source, revision) in enumerate(action.entries, 1):
                if not self._accepts(work) or work.cancel.is_set():
                    break
                self.save_as_status.value = f'Moving item {index} of {len(action.entries)}…'
                name = source.rpartition('/')[2]
                request = FileOperationRequest('move', action.provider, source,
                    '/'.join(filter(None, (folder, name))), destination,
                    plaintext_approved=plaintext, expected_revision=revision)
                plan = None
                try:
                    plan = await prepare_document_mutation(self.app, request)

                    def completed(result):
                        work.committed = True
                        moved.add(source)
                        plan.apply(result)

                    await retiring_work(plan.execute, work.cancel, completed=completed)
                except OperationCancelled:
                    break
                except (OSError, ValueError) as error:
                    failures.append(f'{name}: {error}')
                finally:
                    if plan is not None:
                        plan.release()
            if work.owner_operation is self.operation and self.active_host:
                if work.cancel.is_set():
                    self.save_as_status.value = 'Move stopped. Inspect both folders.'
                elif self._accepts(work) and failures:
                    self.save_as_status.value = '\n'.join(failures)
                    if moved:
                        remaining = tuple(entry for entry in action.entries if entry[0] not in moved)
                        self.operation = replace(self.operation, destination_action=replace(action, entries=remaining))
                elif self._accepts(work):
                    self._finish_work(work)
                    self.clear()
                    if action.on_complete is not None:
                        self.return_from_destination_picker()
                        await action.on_complete('Move finished.')
                    else:
                        await self.app.show_files()
                        await self.app.browse_files()
                        self.app.file_status.value = 'Move finished.'
        except (OSError, ValueError) as error:
            if self._accepts(work):
                self.save_as_status.value = str(error)[:250]
        finally:
            self._finish_work(work)

    async def complete_archive_action(self):
        from ....files.operations import retiring_work
        if not self.app.feature_enabled('archives') or not self.picker_primary.enabled:
            return
        work = self._begin_work()
        work.mutation = True
        action = work.captured_operation.destination_action
        label, folder = work.location
        self.save_as_status.value = 'Working… Use Cancel to stop.'
        try:
            provider = self.editor_provider(label)
            name = self.save_as_name.value
            format = self.archive_format.value if action.kind == 'archive-create' else None
            work.awake = self.app.acquire_awake_lease()

            def completed(result):
                work.committed = True
                if action.kind == 'archive-add':
                    action.workspace.rewritten(result)

            result = await retiring_work(lambda cancelled: action.execute(
                provider, folder, name, format, self.app.private_root, cancelled), work.cancel, completed=completed)
            if not self._accepts(work):
                return
            self._finish_work(work)
            self.clear()
            self.return_from_destination_picker()
            if action.kind == 'archive-add':
                action.workspace.status.text = action.workspace.message
            elif action.kind == 'archive-extract':
                action.workspace.status.text = 'Extracted to ' + result.name
            elif action.on_complete is not None:
                await action.on_complete('Created ' + result.name)
            else:
                await self.app.browse_files()
                self.app.file_status.value = 'Created ' + result.name
        except Exception as error:
            if work.owner_operation is self.operation and self.active_host:
                self.save_as_status.value = ('Archive operation cancelled.' if work.cancel.is_set()
                                             else str(error)[:300])
        finally:
            self._finish_work(work)

    def update_move_progress(self, values):
        done, total = values['done'], values['total']
        phase = values['phase']
        if total is not None and total > 0:
            self.move_progress.stop()
            self.move_progress.max = 100
            self.move_progress.value = min(99, done * 100 / total)
            phase += f' · {min(99, done * 100 // total)}% · {done / 1_000_000:,.1f} / {total / 1_000_000:,.1f} MB'
        else:
            if self.move_progress.max is not None:
                self.move_progress.max = None
                self.move_progress.start()
            if done:
                phase += f' · {done / 1_000_000:,.1f} MB written'
        if values['total_files']:
            phase += f" · {values['files']} / {values['total_files']} files verified"
        self.save_as_status.value = phase + '\nKeep this screen open. Cancel stops the move safely.'

    async def complete_download(self):
        operation = self.operation
        work = self._begin_work()
        destination = None
        owned = False
        try:
            name = resource_name(self.save_as_name.value)
            target = '/'.join(p for p in (self.picker_folder.value, name) if p)
            provider = self.editor_provider(self.save_as_storage.value)
            if not provider.private:
                confirmed = await prompt_confirm(self.app.main_window,
                    'Download to unencrypted storage?',
                    'The selected item will remain readable locally after the connection locks. Continue?')
                if not confirmed:
                    return False
            if not self._accepts(work):
                return False
            destination = provider.reopen() if hasattr(provider, 'reopen') else provider
            owned = destination is not provider
            return await self._handoff_download(work, operation, destination, target)
        except Exception as error:
            if operation is self.operation:
                self.save_as_status.value = 'Download failed: ' + str(error)[:250]
            else:
                self.app.cloud_status.value = 'Download failed: ' + str(error)[:250]
            return False
        finally:
            self._finish_work(work)
            if owned:
                destination.close()

    async def _handoff_download(self, work, operation, destination, target):
        self._finish_work(work)
        # The transfer owns the next screen. Retire the completed form so
        # native Back returns to the retained source folder and viewport.
        route_destination = self.app.native_host.state.destination
        screens = self.app.routes.screens[route_destination]
        picker_index = next((i for i, screen in enumerate(screens)
                             if screen[0] == 'text-destination'), None)
        if picker_index is not None:
            self.app.routes.trim(route_destination, picker_index)
            self.app.routes.render(route_destination)
        self.clear()
        completed = await operation.destination_action.complete(self.app, destination, target)
        if completed:
            from ....files.browser.mounted import refresh_download_directory
            await refresh_download_directory(self.app, destination, target)
        return completed
