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
        if action == 'backup':
            from ....files.backup import run
            work = self._begin_work()
            work.mutation = True
            try:
                self._begin_transfer_progress(work)
                await run(self, work, self.editor_provider(work.location[0]))
            except OperationCancelled:
                self.save_as_status.value = 'Backup stopped. Compare again to see remaining items.'
            except (OSError, ValueError) as error:
                if self._accepts(work):
                    self.save_as_status.value = str(error)[:250]
            finally:
                self._finish_work(work)
            return
        if action in ('move-selection', 'copy-selection'):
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

    def _begin_transfer_progress(self, work):
        from commonUtils.runtime.progress import CoalescedProgress
        work.awake = self.app.acquire_awake_lease()
        def update(values, unused):
            self.update_move_progress(values)
            if work.batch is not None:
                work.batch.status = self.save_as_status.value.splitlines()[0]

        work.progress = CoalescedProgress(self.app.loop, update,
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

    async def complete_move(self):
        work = self._begin_work()
        work.mutation = True
        self.save_as_name.enabled = False
        self.save_as_status.value = 'Moving… Keep this screen open, or use Cancel to stop.'
        plan = None
        try:
            self._begin_transfer_progress(work)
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
            from ....files.transfer_queue import begin
            begin(self.app, work, provider)
            request = FileOperationRequest('move', source, action.path, target, destination,
                                           plaintext_approved=source.private and not provider.private,
                                           expected_revision=action.expected_revision)
            from ....files.transfer_plan import conflict
            request = await conflict(self.app, request, provider, work, lambda: self._accepts(work), {})
            if request is None or not self._accepts(work):
                self.save_as_status.value = 'Skipped. Source unchanged.'
                return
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
        copying = action.kind == 'copy-selection'
        verb, activity = ('Copy', 'Copying') if copying else ('Move', 'Moving')
        failures = []
        from ....files.transfer_plan import conflict
        finished, choices, skipped = set(), {}, 0
        try:
            label, folder = work.location
            provider = self.editor_provider(label)
            plaintext = action.provider.private and not provider.private
            if plaintext:
                confirmed = await prompt_confirm(self.app.main_window,
                    f'{verb} to unencrypted storage?', 'The destination will contain decrypted files. Continue?')
                if not confirmed or not self._accepts(work):
                    return
            destination = FileDestination(self.app.private_root, work.client, provider, work.credential_generation)
            from ....files.transfer_queue import begin
            begin(self.app, work, provider)
            self._begin_transfer_progress(work)
            for index, (source, revision) in enumerate(action.entries, 1):
                if not self._accepts(work) or work.cancel.is_set():
                    break
                item = f'item {index} of {len(action.entries)}'
                self.save_as_status.value = f'{activity} {item}…'

                def progress(**values):
                    work.progress.publish(dict(values, item=item, verb=verb.lower()))

                name = source.rpartition('/')[2]
                request = FileOperationRequest('copy-to' if copying else 'move', action.provider, source,
                    '/'.join(filter(None, (folder, name))), destination,
                    plaintext_approved=plaintext, expected_revision=revision)
                plan = None
                try:
                    request = await conflict(self.app, request, provider, work, lambda: self._accepts(work),
                                             choices, multiple=index < len(action.entries))
                    if not self._accepts(work) or work.cancel.is_set():
                        break
                    if request is None:
                        skipped += 1
                        finished.add(source)
                        continue
                    if not copying:
                        plan = await prepare_document_mutation(self.app, request, progress=progress)

                    def completed(result):
                        work.committed = True
                        finished.add(source)
                        if plan is not None:
                            plan.apply(result)

                    def execute(cancelled):
                        if copying:
                            return request.execute(cancelled, progress=progress)
                        return plan.execute(cancelled)

                    await retiring_work(execute, work.cancel, completed=completed)
                except OperationCancelled:
                    break
                except (OSError, ValueError) as error:
                    failures.append(f'{name}: {error}')
                finally:
                    if plan is not None:
                        plan.release()
            if work.batch is not None:
                work.batch.finish(not failures and len(finished) == len(action.entries),
                                  tuple(entry for entry in action.entries if entry[0] not in finished))
            if work.owner_operation is self.operation and self.active_host:
                if work.cancel.is_set():
                    self.save_as_status.value = f'{verb} stopped. Inspect both folders.'
                elif self._accepts(work) and failures:
                    self.save_as_status.value = '\n'.join(failures)
                    if finished:
                        remaining = tuple(entry for entry in action.entries if entry[0] not in finished)
                        self.operation = replace(self.operation, destination_action=replace(action, entries=remaining))
                elif self._accepts(work):
                    self._finish_work(work)
                    self.clear()
                    notice = f'{verb} finished.' + (f' {skipped} skipped.' if skipped else '')
                    if action.on_complete is not None:
                        self.return_from_destination_picker()
                        await action.on_complete(notice)
                    else:
                        await self.app.show_files()
                        await self.app.browse_files()
                        self.app.file_status.value = notice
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
        if values.get('total_files'):
            phase += f" · {values['files']} / {values['total_files']} files verified"
        if values.get('item'):
            phase += ' · ' + values['item']
        verb = values.get('verb', 'move')
        self.save_as_status.value = phase + f'\nKeep this screen open. Cancel stops the {verb} safely.'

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
