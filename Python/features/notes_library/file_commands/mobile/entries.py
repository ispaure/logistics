"""Creating and moving library entries from the mobile browser."""

import asyncio
import posixpath
from pathlib import PurePosixPath
from threading import Event
from textwrap import fill
from ...core.path_changes import MutationResult
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.runtime.operations import drain_worker


class EntryCommands:
    """Create documents and folders and move entries, keeping history and rows in step."""

    async def refresh_imports(self, paths):
        """Refresh the nearest listed ancestor, including newly created attachment folders."""
        folders = set()
        for path in paths:
            folder = posixpath.dirname(path)
            while folder and folder != self.root and folder not in self.folders:
                folder = posixpath.dirname(folder)
            folders.add(folder)
        for folder in sorted(folders):
            if self.valid():
                await self.load_folder(folder)
        if self.valid():
            self.refresh_library_indexes()

    def selected_parent(self):
        selected = self.selected_path
        if selected in self.folders or selected in self.expanded:
            return selected
        rows = (row for entries in self.folders.values() for row in entries)
        if any(row['path'] == selected and row['directory'] for row in rows) or any(
                row['path'] == selected and row['directory'] for row in self.search_rows):
            return selected
        return posixpath.dirname(selected) if selected else self.root

    async def _create_document(self, name, extension, parent, *, current):
        if self.file_command_busy or not current():
            return
        self.file_command_busy = True
        try:
            path = await asyncio.to_thread(self.library.create, name, parent, extension=extension,
                                          cancelled=lambda: not current())
            if not self.valid():
                return
            await self.load_folder(parent)
            if not self.valid():
                return
            self.invalidate_search_interfaces()
            if self.search.value:
                self.search_changed()
            if current() and self.present():
                self.clear_file_action()
                if await self.open_note(path) and extension == 'md':
                    await self.open_editor()
        finally:
            self.file_command_busy = False

    async def _create_folder(self, name, parent):
        self.file_command_busy = True
        try:
            await asyncio.to_thread(self.library.create_folder, name, parent,
                                    cancelled=lambda: not self.valid())
            if not self.valid():
                return False
            self.document.cancel_open()
            paths = set(self.folders) | {parent, self.root}
            self.folders.clear()
            for path in sorted(paths):
                await self.load_folder(path)
            if not self.valid():
                return False
            self.refresh_library_indexes()
            return True
        finally:
            self.file_command_busy = False

    async def move_entry_to(self, source, destination):
        if not self.valid() or self.file_command_busy or not self.library.supports('rename'):
            return False
        self.file_command_busy = True
        article_enabled = self.article.enabled
        side = self.sidebar.side
        origin = self.host.destination()
        action_view = getattr(self, 'file_action_view', None)
        from contextlib import ExitStack
        moving = ExitStack()

        def current_view():
            return self.valid() and self.host.destination() == origin and (
                action_view is None or (self.file_action_current(action_view) and self.host.view_current(action_view)))

        try:
            source, destination = self.contained(source), self.contained(destination)
            for path in (source, destination):
                moving.callback(self.host.hold_document(self.provider, path, subtree=True))
            moving_open = bool(self.path and (self.path == source or self.path.startswith(source + '/')))
            if self.embedded is not None and not await self.prepare_leave():
                return False
            if not current_view():
                return False
            self._moving_entry = True
            self.article.enabled = False
            self.document.cancel_open()
            cancel = Event()
            worker = self._move_worker = asyncio.create_task(self._move_and_reconcile(
                source, destination, moving_open=moving_open, side=side, current_view=current_view,
                cancelled=lambda: cancel.is_set() or not self.valid()))
            try:
                return await asyncio.shield(worker)
            except asyncio.CancelledError:
                # The worker may have committed already. Keep the guard until
                # the provider and browser have finished applying its result.
                cancel.set()
                await drain_worker(worker)
                raise
        except OperationCancelled:
            return False
        except (OSError, ValueError) as error:
            if current_view():
                self.notice.text = fill(str(error)[:180], width=28)
            return False
        finally:
            self._move_worker = None
            moving.close()
            self._moving_entry = False
            self.article.enabled = article_enabled
            self.file_command_busy = False

    def _publish_entry_move(self, source, destination, *, cancelled):
        change = self.library.move_with_change(source, destination, cancelled=cancelled,
                                               visible=self.host.folder_visible)
        mutation = MutationResult(change, reference_errors=list(change.reference_errors))
        for before, after in change.reference_moves():
            try:
                self.host.relocate_references(self.provider, before, after)
            except (OSError, ValueError):
                mutation.reference_errors.append('Some saved references could not be updated.')
        return mutation

    async def _move_and_reconcile(self, source, destination, *, moving_open, side, current_view, cancelled):
        mutation = await asyncio.to_thread(self._publish_entry_move, source, destination, cancelled=cancelled)
        if not self.valid():
            return False

        change = mutation.change
        reopen = moving_open or self.path in change.rewritten or bool(self.embedded and self.embedded.dirty)
        if reopen:
            self.document.retire_editor()
        self.history, self.history_index = change.history(self.history, self.history_index)
        self.document.positions = change.positions(self.positions)
        self.document.path, self.selected_path = change.remap(self.path), change.destination
        new_parent = posixpath.dirname(change.destination)
        self.expanded = {change.remap(path) for path in self.expanded} | {new_parent}
        paths = {change.remap(path) for path in self.folders} | {
            self.root, posixpath.dirname(change.source), new_parent}
        self.folders.clear()
        self.folder_pages.clear()
        for path in sorted(paths):
            await self.load_folder(path)
            if not self.valid():
                return False

        if reopen and self.path is not None:
            await self._open_note(self.path, remember=False)
        if not self.valid():
            return False
        if side is not None and current_view():
            self.sidebar.show(side)
        self.refresh_library_indexes()
        self.refresh_reader_actions()
        self.notice.text = ' '.join(['Moved ' + PurePosixPath(change.destination).name + '.',
                                     *dict.fromkeys(mutation.reference_errors)])
        return True
