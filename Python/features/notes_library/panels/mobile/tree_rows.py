"""Notes tree projection over the host's viewport-recycled native list."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from toga.style import Pack
from toga.style.pack import COLUMN


class NativeTreeRows:
    recycled = True

    def __init__(self, owner, list_factory):
        self.owner = owner
        self.epoch = 0
        self.closed = False
        self.tasks = set()
        self.menu_blocks = []
        self.row_popup = None
        actions = any(owner.library.supports(action) for action in ('rename', 'delete'))
        self.native_list = list_factory(on_select=self.select,
            primary_action='Actions for' if actions else None, on_primary_action=self.context,
            style=Pack(flex=1))
        self.native_list.tree_actions = self
        if self.native_list.factory.DetailedList.__module__.startswith('toga_iOS.'):
            self.native_list.menu_provider = self.menu_items
        self.status = toga.Label('')
        self.widget = toga.Box(children=[self.native_list],
                               style=Pack(direction=COLUMN, flex=1))

    @property
    def style(self):
        return self.widget.style

    @property
    def vertical_position(self):
        get_position = getattr(self.native_list._impl, 'get_vertical_position', None)
        return get_position() if get_position is not None else 0

    @vertical_position.setter
    def vertical_position(self, position):
        set_position = getattr(self.native_list._impl, 'set_vertical_position', None)
        if set_position is not None:
            set_position(position)

    @property
    def children(self):
        return list(self.native_list.data)

    @property
    def drag_token(self):
        drag = getattr(self.owner, 'file_drag', None)
        return drag.token if drag is not None else None

    def active(self):
        if (self.closed or not self.owner.valid() or getattr(self.owner, 'rows', None) is not self
                or getattr(self.owner, 'panel_tab', None) not in ('Files', 'Search')):
            return False
        sidebar = getattr(self.owner, 'sidebar', None)
        if sidebar is None or not (sidebar.expanded or sidebar.side == 'files'):
            return False
        native = getattr(self.native_list._impl, 'native', None)
        if self.native_list.factory.DetailedList.__module__.startswith('toga_iOS.'):
            if native is None or native.window is None:
                return False
            while native is not None:
                if native.isHidden() or float(native.alpha) <= 0:
                    return False
                parent = native.superview
                native = parent() if callable(parent) else parent
            return True
        return native is None or (native.isAttachedToWindow() and native.isShown())

    def current(self, row):
        return (self.active() and row.epoch == self.epoch and 0 <= row.index < len(self.native_list.data)
                and self.native_list.data[row.index] is row)

    def add(self, *records):
        """Publish one complete lightweight source; native cells bind on demand."""
        self.dismiss_row_popup()
        self.end_drag()
        self.epoch += 1
        self.native_list.updating = True
        try:
            self.native_list.data = [dict(record, epoch=self.epoch, index=index)
                                     for index, record in enumerate(records)]
            self.select_path()
        finally:
            self.native_list.updating = False

    def message(self, value):
        if value:
            if self.status.text != value:
                self.status.text = value
            if self.status.parent is None:
                self.widget.insert(0, self.status)
        elif self.status.parent is self.widget:
            self.widget.remove(self.status)

    def select_path(self):
        index = next((i for i, row in enumerate(self.native_list.data)
                      if row.path == self.owner.selected_path), None)
        self.native_list.select_index(index)

    def spawn(self, coroutine):
        task = self.owner.host.loop.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def select(self, widget, **kwargs):
        # Capture synchronously, before another tap or a source replacement.
        if self.native_list.updating or not self.active():
            return
        row = self.native_list.selection
        if row is not None and self.current(row):
            self.spawn(self.activate(row))

    async def activate(self, row):
        if not self.current(row):
            return
        if row.page is not None:
            await self.owner.open_selected_note(row.page, row_path=row.path)
        elif row.folder and row.searching:
            await self.owner.reveal_folder(row.path)
        elif row.folder:
            await self.owner.toggle_folder(row.path)
        else:
            await self.owner.open_selected_note(row.path)

    def toggle(self, row):
        board = getattr(row, 'board', False)
        if self.current(row) and (row.folder or board) and row.tree_expanded is not None:
            self.spawn(self.expand(row))

    async def expand(self, row):
        if self.current(row):
            # A board opens like a folder, listing the notes and files stored in it.
            toggle = self.owner.toggle_board if getattr(row, 'board', False) else self.owner.toggle_folder
            await toggle(row.path)

    def context(self, widget, row, **kwargs):
        if self.current(row):
            self.spawn(self.actions(row, anchor=kwargs.get('anchor')))

    async def native_commands(self, row):
        commands = await self.owner.row_file_commands(row.path, current=lambda: self.current(row))
        return [(label, run) for label, _, run in commands]

    async def menu_items(self, row):
        commands = await self.native_commands(row)
        self.menu_blocks.clear()
        return self.owner.host.presentation.NativeMenu.row_items(commands, lambda run: self.spawn(run()), self.menu_blocks)

    async def actions(self, row, *, anchor=None):
        if not self.current(row):
            return
        if anchor is None:
            await self.owner.file_actions(row.path)
            return
        commands = await self.native_commands(row)
        native = anchor()
        if commands and self.current(row) and native is not None and native.isShown():
            self.dismiss_row_popup()
            self.row_popup = self.owner.host.presentation.NativeMenu.show_row_popup(
                native, commands, lambda run: self.spawn(run()))

    def dismiss_row_popup(self):
        if self.row_popup is not None:
            popup, _ = self.row_popup
            popup.dismiss()
            popup.setOnMenuItemClickListener(None)
            self.row_popup = None

    def drop_folder(self, x, y):
        """Resolve native list coordinates now, before the source app returns its data."""
        if self.native_list.updating or not self.active() or self.owner.panel_tab != 'Files':
            return None
        native = self.native_list._impl.native
        if self.native_list.factory.DetailedList.__module__.startswith('toga_iOS.'):
            from rubicon.objc import CGPoint
            path = native.indexPathForRowAtPoint(CGPoint(x, y))
            index = int(path.row) if path is not None else -1
        else:
            index = native.pointToPosition(int(x), int(y))
        if index == -1:
            return self.owner.root
        if not 0 <= index < len(self.native_list.data):
            return None
        row = self.native_list.data[index]
        if not self.current(row) or row.member:
            return None
        return row.path if row.folder else row.path.rpartition('/')[0]

    def start_drag(self, row):
        return bool(self.current(row) and not getattr(row, 'member', False) and self.drag_token
                    and self.owner.file_drag.start(row.path))

    def can_drop(self, row):
        return bool(self.current(row) and row.folder and self.drag_token
                    and self.owner.file_drag.destination(row.path) is not None)

    def drop(self, row):
        return bool(self.can_drop(row) and self.owner.file_drag.drop(row.path))

    def end_drag(self):
        drag = getattr(self.owner, 'file_drag', None)
        if drag is not None:
            drag.end()

    def clear(self):
        self.dismiss_row_popup()
        self.menu_blocks.clear()
        self.epoch += 1
        self.native_list.clear()
        self.message('')

    def dispose(self):
        self.closed = True
        for task in tuple(self.tasks):
            task.cancel()
        self.end_drag()
        self.clear()
        self.native_list.tree_actions = None
