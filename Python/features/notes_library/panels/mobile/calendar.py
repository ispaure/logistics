"""The mobile Calendar panel: daily notes by month."""

from services.mobile_prompts import choose as prompt_choose, confirm as prompt_confirm
import asyncio
import calendar
import posixpath
from datetime import date
import toga
from services.mobile_sizes import BUTTON_HEIGHT, COMPACT_BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN, ROW
from commonUtils.runtime.operations import OperationCancelled
from features.notes_library.files import operations as file_operations
from services.documents.authoring.document_dialogs import DocumentTypeDialog

CAPTION_FONT = 10
_CALENDAR_LOADING = 'Finding daily notes…'


class CalendarPanel:
    """Find daily notes, draw the month and open or create a day's note."""

    def refresh_calendar(self, widget=None, **kwargs):
        if not self.valid() or self.panel_tab != 'Calendar':
            return
        if self._index_work_suspended:
            self._resume_calendar = True
            return
        self._resume_calendar = False
        self.calendar_generation += 1
        generation = self.calendar_generation
        if self.calendar_task is not None:
            self.calendar_task.cancel()
        self.calendar_entries = None
        self.render_calendar(_CALENDAR_LOADING)
        self.calendar_task = self.host.loop.create_task(self._scan_daily_notes(generation))

    async def _scan_daily_notes(self, generation):
        def cancelled():
            return not self.valid() or generation != self.calendar_generation

        try:
            entries = await asyncio.to_thread(file_operations.daily_notes, self.library,
                visible=self.host.folder_visible, cancelled=cancelled)
            if not cancelled():
                self.calendar_entries = entries
                self.render_calendar()
        except (OperationCancelled, asyncio.CancelledError):
            return
        except (OSError, ValueError) as error:
            if not cancelled():
                self.render_calendar('Could not find daily notes: ' + str(error)[:120])

    def render_calendar(self, status=''):
        if not self.valid() or self.panel_tab != 'Calendar':
            return
        self.calendar_content.clear()
        month = self.calendar_month
        self.calendar_content.add(self._calendar_navigation(month))
        grid = self._calendar_grid(month)
        message = _CALENDAR_LOADING if self.calendar_entries is None else '• Daily note exists · tap to open'
        self.calendar_content.add(grid,
            toga.Label(status or message, style=Pack(font_size=CAPTION_FONT)),
            toga.Button('Refresh daily notes', on_press=self.refresh_calendar, style=Pack(height=BUTTON_HEIGHT)))
        self.sidebar.refresh_gestures()

    def _calendar_navigation(self, month):
        title = toga.Label(month.strftime('%B %Y'), style=Pack(flex=1, text_align='center'))

        def move(offset):
            if not self.valid() or self.panel_tab != 'Calendar':
                return
            year, month_index = divmod(month.year * 12 + month.month - 1 + offset, 12)
            if 1 <= year <= 9999:
                self.calendar_month = date(year, month_index + 1, 1)
                self.render_calendar()

        icon_button = self.host.presentation.icon_button
        return toga.Box(children=[
            icon_button('back', 'Previous month', on_press=lambda w: move(-1)),
            title, icon_button('forward', 'Next month', on_press=lambda w: move(1))],
            style=Pack(direction=ROW, align_items='center'))

    def _calendar_grid(self, month):
        grid = toga.Box(style=Pack(direction=COLUMN))
        grid.add(toga.Box(children=[toga.Label(day, style=Pack(flex=1, text_align='center',
            font_size=CAPTION_FONT)) for day in ('M', 'T', 'W', 'T', 'F', 'S', 'S')],
            style=Pack(direction=ROW)))
        for week in calendar.monthcalendar(month.year, month.month):
            row = toga.Box(style=Pack(direction=ROW))
            for day in week:
                cell = self._calendar_day(month, day) if day else toga.Box(style=Pack(flex=1))
                row.add(cell)
            grid.add(row)
        return grid

    def _calendar_day(self, month, day):
        key = date(month.year, month.month, day).isoformat()
        exists = bool((self.calendar_entries or {}).get(key))

        async def choose(widget=None, key=key, **kw):
            await self.open_daily_note(key)

        button = toga.Button(str(day) + ('•' if exists else ''), on_press=choose,
            enabled=self.calendar_entries is not None and not self.file_command_busy,
            style=Pack(flex=1, height=COMPACT_BUTTON_HEIGHT, font_size=CAPTION_FONT,
                       font_weight='bold' if key == date.today().isoformat() else 'normal'))
        button.daily_date = key
        return button

    async def open_daily_note(self, key):
        if self.daily_opening:
            return False
        self.daily_opening = True
        try:
            return await self._open_daily_note(key)
        finally:
            self.daily_opening = False

    async def _open_daily_note(self, key):
        if not self.valid() or self.file_command_busy or self.calendar_entries is None:
            return False
        # A scan must complete before offering creation, including nested duplicates.
        paths = self.calendar_entries.get(key, [])
        if paths:
            if len(paths) > 1:
                dialog = DocumentTypeDialog(choices=[(posixpath.relpath(path, self.root or '.'), path) for path in paths])
                dialog.title, dialog.message = 'Choose daily note', key
                path = await prompt_choose(self.view.window, dialog)
                if path not in paths or not self.valid():
                    return False
            else:
                path = paths[0]
            return await self.open_note(path)
        if not self.library.supports('create'):
            self.render_calendar('This library is read-only. Choose a day with an existing note.')
            return False
        if not await prompt_confirm(self.view.window, 'Create daily note?',
                'Create ' + key + '.md at the top level of the library?') or not self.valid():
            return False
        if not await self.prepare_leave():
            return False
        self.file_command_busy = True
        try:
            path = await asyncio.to_thread(self.library.create, key, self.root,
                cancelled=lambda: not self.valid())
            if not self.valid():
                return False
            if self.calendar_entries is not None:
                self.calendar_entries.setdefault(key, []).append(path)
            if self.panel_tab == 'Calendar':
                self.refresh_calendar()
            await self.load_folder(self.root)
            return await self.open_note(path)
        except (OSError, ValueError) as error:
            if self.valid():
                self.render_calendar(str(error)[:180])
            return False
        finally:
            self.file_command_busy = False
            if self.valid() and self.panel_tab == 'Calendar' and self.calendar_entries is not None:
                self.render_calendar()
