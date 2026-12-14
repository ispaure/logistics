"""File actions on mobile: holding a row, the actions chooser, Move, Copy and Delete."""

from services.mobile_prompts import confirm as prompt_confirm
import asyncio
import posixpath
from pathlib import PurePosixPath
import toga
from services.mobile_sizes import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN
from features.notes_library.files import operations as file_operations
from ...core.path_changes import PathChange
from ...better_canvas.members import split_board_path
from .destination import LibraryDestination
from services.documents.authoring.document_dialogs import DocumentDialog, DocumentTypeDialog


_hold_class = None


class FileActions:
    """Offer a row's file actions and run Move, Copy and Delete."""

    def bind_file_hold(self, button, path, *, directory=False):
        def show():
            if self.valid():
                self.host.loop.create_task(self.file_actions(path))
        button.notes_file_actions = show
        if hasattr(self, 'file_drag') and self.library.supports('rename'):
            self.file_drag.bind(button, path, source=False, target=directory)
        backend = type(button._impl).__module__
        if backend.startswith('toga_iOS.'):
            from rubicon.objc import ObjCClass, SEL, objc_method
            global _hold_class
            if _hold_class is None:
                class NotesFileHold(ObjCClass('NSObject')):
                    @objc_method
                    def hold_(self, gesture) -> None:
                        if int(gesture.state) == 1:
                            self.invoke()
                _hold_class = NotesFileHold
            target = _hold_class.alloc().init()
            target.invoke = show
            gesture = ObjCClass('UILongPressGestureRecognizer').alloc().initWithTarget(target, action=SEL('hold:'))
            button._impl.native.addGestureRecognizer(gesture)
            button._notes_hold = (target, gesture)
        elif backend.startswith('toga_android.'):
            from android.view import View
            from java import dynamic_proxy
            class Hold(dynamic_proxy(View.OnLongClickListener)):
                def onLongClick(self, native):
                    show()
                    return True
            button._notes_hold = Hold()
            button._impl.native.setOnLongClickListener(button._notes_hold)

    def release_file_hold(self, button):
        if hasattr(self, 'file_drag'):
            self.file_drag.unbind(button)
            icon = getattr(button, '_notes_drag_icon', None)
            if icon is not None:
                self.file_drag.unbind(icon)
                button._notes_drag_icon = None
        binding = getattr(button, '_notes_hold', None)
        backend = type(button._impl).__module__
        if binding is not None and backend.startswith('toga_iOS.'):
            target, gesture = binding
            button._impl.native.removeGestureRecognizer(gesture)
            target.invoke = lambda: None
        elif binding is not None and backend.startswith('toga_android.'):
            button._impl.native.setOnLongClickListener(None)
        button._notes_hold = None
        button.notes_file_actions = lambda: None

    async def file_actions(self, path):
        if not self.valid() or self.file_command_busy or self.sidebar.action_choice is not None:
            return
        if split_board_path(path)[1] is not None:
            return  # Notes and files stored in a board are managed on the board.
        if not await self.validate_search_entry(path):
            return
        request = self.file_action_request = getattr(self, 'file_action_request', 0) + 1
        side, epoch, destination = self.sidebar.side, self.epoch, self.host.destination()
        try:
            playlist_note = await asyncio.to_thread(self.library.playlist_note, path)
        except (OSError, ValueError):
            playlist_note = None
        if (not self.valid() or self.epoch != epoch or self.file_action_request != request
                or self.host.destination() != destination or self.file_command_busy
                or self.sidebar.action_choice is not None):
            return
        self.selected_path = path
        choices = []
        if playlist_note is not None:
            choices.append(('Add to playlist…', 'playlist'))
        if self.library.supports('rename'):
            choices.extend([('Rename…', 'rename'), ('Move…', 'move')])
        if all(self.library.supports(action) for action in ('create', 'rename', 'delete')):
            choices.append(('Copy…', 'copy'))
        if self.library.supports('delete'):
            choices.append(('Delete…', 'delete'))
        if not choices:
            return
        dialog = DocumentTypeDialog(choices=choices)
        dialog.title, dialog.message = PurePosixPath(path).name, 'Choose a file action.'
        action = await self.sidebar.choose_action(dialog, self.view.window, apple_native=True)
        if (not self.valid() or self.epoch != epoch or self.file_action_request != request
                or self.host.destination() != destination):
            return
        if action == 'rename':
            self.selected_path = path
            self.manage_entry(move=True, return_side=side)
        elif action == 'move':
            await self.move_picker(path, return_side=side)
        elif action == 'copy':
            self.copy_entry_form(path, return_side=side)
        elif action == 'delete':
            await self.delete_entry(path)
        elif action == 'playlist':
            await self.playlist_panel.add_note(playlist_note)

    def show_file_action(self, view, *, route, title, return_side=None):
        if not self.valid() or self.file_command_busy:
            return False
        self.clear_file_action()
        self.file_action_side = self.sidebar.side if return_side is None else return_side
        self.file_action_view = view
        self.file_action_destination = self.destination
        self.sidebar.show_detail()
        if self.host.show_view(view, destination=self.destination, route=route, title=title):
            return True
        side = self.file_action_side
        self.clear_file_action()
        if side is not None and self.valid():
            self.sidebar.show(side)
        return False

    def file_action_current(self, view=None):
        current = getattr(self, 'file_action_view', None)
        return (self.valid() and current is not None and (view is None or view is current)
                and self.host.destination() == self.file_action_destination)

    def return_from_file_action(self, widget=None, *, view=None, **kwargs):
        if self.file_command_busy or not self.file_action_current(view):
            return
        side = getattr(self, 'file_action_side', None)
        self.clear_file_action()
        self.present()
        if side is not None:
            self.sidebar.show(side)

    def clear_file_action(self):
        if getattr(self, 'neural_view', None) is not None:
            self.neural_view.close()
        self.clear_folder_chooser()
        self.file_action_request = getattr(self, 'file_action_request', 0) + 1
        self.file_action_view = None
        self.file_action_side = None
        self.file_action_destination = None

    def clear_folder_chooser(self):
        chooser = getattr(self, 'folder_chooser', None)
        self.folder_chooser = None
        if chooser is not None:
            chooser.retire()

    async def move_selected(self, widget=None, **kwargs):
        if self.selected_path is not None:
            await self.move_picker(self.selected_path)

    async def move_picker(self, source, *, return_side=None):
        if not self.valid() or self.file_command_busy or not self.library.supports('rename'):
            return False
        source = self.contained(source)
        basename = PurePosixPath(source).name

        async def move(folder, chooser):
            target = posixpath.join(folder, basename)
            if await self.move_entry_to(source, target):
                self.return_from_file_action(view=chooser.view)
            else:
                return self.notice.text

        chooser = LibraryDestination(self, title='Move ' + basename, primary='Move here',
            eligible=lambda folder: folder != posixpath.dirname(source) and self.library.supports('rename'),
            submit=move, cancel=lambda: self.return_from_file_action(view=chooser.view),
            warning='Links are not rewritten.', exclude=source)
        if not self.show_file_action(chooser.view, route='notes-move', title='Move', return_side=return_side):
            chooser.retire()
            return False
        self.folder_chooser = chooser
        await chooser.navigate('')
        return chooser.view

    def copy_entry_form(self, path, *, return_side=None):
        from services.documents.mutations import copy_path
        default = posixpath.relpath(copy_path(path, directory=self.library.provider.entry(path)['directory']), self.root or '.')
        name = self.host.presentation.filename_input(value=default, directory=self.library.provider.entry(path)['directory'], style=Pack(height=BUTTON_HEIGHT))
        status = toga.Label('Copy beside the source, or choose another path. Existing files are kept.')
        button = toga.Button('Copy', style=Pack(height=BUTTON_HEIGHT))
        async def submit(widget=None, **kw):
            if self.file_command_busy or not self.file_action_current(form):
                return
            self.file_command_busy = True
            button.enabled = False
            try:
                target = await asyncio.to_thread(file_operations.copy, self.library, path,
                    None if name.value == default else posixpath.join(self.root, name.value),
                    cancelled=lambda: not self.valid())
                if self.valid():
                    await self.load_folder(posixpath.dirname(target))
                    self.refresh_library_indexes()
                    self.file_command_busy = False
                    self.return_from_file_action(view=form)
            except (OSError, ValueError) as error:
                status.text = str(error)[:180]
            finally:
                self.file_command_busy = False
                button.enabled = True
        button.on_press = submit
        form = toga.Box(children=[toga.Label('Copy ' + PurePosixPath(path).name), name, status, button,
            toga.Button('Cancel', on_press=lambda w: self.return_from_file_action(view=form), style=Pack(height=BUTTON_HEIGHT))],
            style=Pack(direction=COLUMN, margin=16))
        self.show_file_action(form, route='notes-copy', title='Copy', return_side=return_side)

    async def delete_entry(self, path):
        if not self.valid() or self.file_command_busy:
            return
        epoch, request, destination = self.epoch, getattr(self, 'file_action_request', 0), self.host.destination()
        def current():
            return (self.valid() and not self.file_command_busy and self.epoch == epoch
                    and getattr(self, 'file_action_request', 0) == request and self.host.destination() == destination)
        change = PathChange(deleted=path)
        removed = change.removes
        async def confirm_save():
            dialog = DocumentDialog('Save document changes?', 'Save this document before leaving it.',
                                    discard_label='Discard changes')
            return await self.sidebar.choose_action(dialog, self.view.window)
        if self.path and removed(self.path):
            confirm = confirm_save if self.sidebar.side is not None else None
            if not await self.prepare_leave(confirm=confirm):
                return
        if not current():
            return
        title = 'Delete ' + PurePosixPath(path).name + '?'
        message = 'Permanently delete this item and its contents? Links are not rewritten.'
        if self.sidebar.side is not None:
            answer = await self.sidebar.choose_action(DocumentDialog(title, message, delete=True), self.view.window)
            confirmed = answer is True or answer == 'delete'
        else:
            confirmed = await prompt_confirm(self.view.window, title, message)
        if not confirmed or not current():
            return
        self.file_command_busy = True
        release = None
        try:
            release = self.host.hold_document(self.provider, path, subtree=True)
            from commonUtils.runtime.operations import drain_worker
            worker = asyncio.create_task(asyncio.to_thread(
                file_operations.remove, self.library, path, cancelled=lambda: not self.valid()))
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                await drain_worker(worker)
                raise
            if not self.valid():
                return
            try:
                await asyncio.to_thread(self.host.relocate_references, self.provider, path, None)
            except (OSError, ValueError, PermissionError):
                self.notice.text = 'Deleted; some saved references could not be updated.'
            self.history, retained_index = change.history(self.history, self.history_index)
            self.search_rows = [row for row in self.search_rows if not removed(row['path'])]
            self.document.positions = change.positions(self.positions)
            self.expanded = {current for current in self.expanded if not removed(current)}
            self.folders = {current: rows for current, rows in self.folders.items() if not removed(current)}
            if self.path and removed(self.path):
                self._search_return = self._document_return_side = None
                path_to_release = self.clear_document()
                await self.document.release_media(path_to_release)
                if not self.valid():
                    return
            self.selected_path = None
            await self.load_folder(posixpath.dirname(path))
            self.refresh_library_indexes()
            self.history_index = retained_index if self.path in self.history else -1
            self.back_button.enabled = self.history_index > 0
            self.forward_button.enabled = self.history_index < len(self.history) - 1
            self.refresh_reader_actions()
            self.refresh_chrome()
            self.host.render()
            if self.panel_tab == 'Calendar':
                self.refresh_calendar()
        except (OSError, ValueError) as error:
            if self.valid():
                self.notice.text = str(error)[:180]
        finally:
            if release:
                release()
            self.file_command_busy = False
