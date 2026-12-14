"""Notes Library sidebar panels with compact commands below the tabs."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import choose as prompt_choose, confirm as prompt_confirm

import asyncio
import calendar
import posixpath
from datetime import date
from dataclasses import dataclass
from pathlib import PurePosixPath
import toga
from services.mobile_sizes import BUTTON_HEIGHT, COMPACT_BUTTON_HEIGHT, SECTION_GAP
from toga.style import Pack
from services.mobile_busy import busy_bar
from toga.style.pack import COLUMN, ROW
from commonUtils.runtime.operations import OperationCancelled
from features.notes_library import library_files
from ..core.path_changes import PathChange
from ..better_canvas.members import split_board_path
from .library_destination import LibraryDestination
from ..playlists.mobile.panel import PlaylistPanel
from services.documents.authoring.document_dialogs import DocumentDialog, DocumentTypeDialog


# Design sizes in native pt/sp. Only Toga widget styles use the host conversion.
FILENAME_SIZE = 15
TAB_SIZE = 13
PATH_SIZE = 12
ENTRY_ICON_SIZE = 18
CAPTION_FONT = 10
# Expand all lists unloaded folders sequentially; bound remote libraries.
EXPAND_ALL_FOLDER_LOADS = 200

_FILE_NAMES_SCOPE = 'Search in File Names'
_DOCUMENTS_SCOPE = 'Search within Documents'
_SEARCH_FIELDS = ('search_rows', 'search_status', 'search_paused', 'search_query')
_ROW_FIELDS = ('_row_cache', 'shown', '_rows_message', '_more_rows')
_CALENDAR_LOADING = 'Finding daily notes…'


def _row_panel_state(rows, scroll):
    return dict(rows=rows, scroll=scroll, _row_cache={}, shown=50,
                _rows_message=None, _more_rows=None)


def _search_interface_state(control):
    # Search terms can be file names, fragments or operators. Keep the native
    # editor from marking them up as misspellings or in-progress suggestions.
    backend = type(control._impl).__module__
    native = getattr(control._impl, 'native', None)
    if backend.startswith('toga_iOS.'):
        native.autocorrectionType = 1  # UITextAutocorrectionTypeNo
        native.spellCheckingType = 1  # UITextSpellCheckingTypeNo
    elif backend.startswith('toga_android.'):
        from android.text import InputType
        native.setInputType(native.getInputType() | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS)
    return dict(control=control, search_rows=[], search_status='',
                search_paused=False, search_query=None)


@dataclass(frozen=True)
class SearchReturn:
    scope: str
    query: str
    selected: str
    position: float


class LibraryPanels:
    def init_panels(self):
        self.panel_tab = 'Files'
        self.calendar_month = date.today().replace(day=1)
        self.calendar_entries = None
        self.calendar_generation = 0
        self.calendar_task = None
        self._index_work_suspended = False
        self._resume_calendar = False
        self.file_command_busy = False
        self.daily_opening = False

        self._build_files_panel()
        self._build_search_panel()
        self.tree.clear()
        self.tree.style.margin = 0
        self.host.presentation.surface(self.tree, radius=0, background='alternate', outlined=False)
        tabs = self._build_panel_tabs()
        self.calendar_content = toga.Box(style=Pack(direction=COLUMN, flex=1))
        self.calendar_scroll = toga.ScrollContainer(
            content=self.calendar_content, horizontal=False, style=Pack(flex=1))
        self.playlist_panel = PlaylistPanel(self)
        self.sidebar.set_files_scrolls(self.calendar_scroll, self.playlist_panel.scroll, *(
            getattr(state['rows'], 'native_list', state['scroll']) for state in self._row_panels.values()
        ))
        self._mount_panel_layout(tabs)
        from ..neural_view.mobile.page import install_neural_view_button
        install_neural_view_button(self)
        self.search_mode.items = [_DOCUMENTS_SCOPE, _FILE_NAMES_SCOPE]
        self.search_mode.value = _FILE_NAMES_SCOPE
        self.search_mode.on_change = self.search_scope_changed
        self.sync_search_scope()

    def _build_files_panel(self):
        children = list(self.tree.children)
        self.files_content = toga.Box(children=[], style=Pack(direction=COLUMN, flex=1))
        for child in children[2:]:
            self.tree.remove(child)
            if child not in (self.search, self.search_mode):
                self.files_content.add(child)
        self.rows_scroll = self.files_content.children[0]
        self._row_panel = 'Files'
        self._row_panels = {'Files': _row_panel_state(self.rows, self.rows_scroll)}

    def _build_search_panel(self):
        filename_rows = self.new_panel_rows()
        filename_scroll = self.panel_rows_view(filename_rows)
        self._row_panels[_FILE_NAMES_SCOPE] = _row_panel_state(filename_rows, filename_scroll)
        self._search_scope = _FILE_NAMES_SCOPE
        document_rows = self.new_panel_rows()
        self._row_panels[_DOCUMENTS_SCOPE] = _row_panel_state(document_rows, self.panel_rows_view(document_rows))
        self.search_query = None
        self._search_interfaces = {
            _FILE_NAMES_SCOPE: _search_interface_state(self.search),
            _DOCUMENTS_SCOPE: _search_interface_state(toga.TextInput(
                placeholder='Search in documents', on_change=self.search_changed, style=Pack(height=BUTTON_HEIGHT))),
        }
        self.search.placeholder = 'Search file names'
        self.search_scope = toga.Box(style=Pack(direction=ROW))
        self.search_scope_buttons = {}
        for label, value in (('In documents', _DOCUMENTS_SCOPE), ('File names', _FILE_NAMES_SCOPE)):
            def choose(widget=None, value=value, **kwargs):
                self.search_mode.value = value
            button = toga.Button(label, on_press=choose,
                style=Pack(flex=1, height=COMPACT_BUTTON_HEIGHT, font_size=self.host.style_font(TAB_SIZE)))
            self.search_scope_buttons[value] = button
            self.search_scope.add(button)
        self.search_content = toga.Box(children=[self.search, self.search_scope, filename_scroll],
            style=Pack(direction=COLUMN, flex=1, gap=4))

    def _build_panel_tabs(self):
        self.panel_tabs = {}
        self.panel_tab_indicators = {}
        tabs = self.host.presentation.surface(toga.Box(style=Pack(direction=ROW)),
            radius=0, background='transparent', outlined=False)
        for name in ('Files', 'Search', 'Calendar', 'Playlist'):
            def select(widget=None, name=name, **kw):
                if self.panel_tab != name:
                    self.select_panel_tab(name)
            button = toga.Button(name, on_press=select,
                style=Pack(height=46, font_size=self.host.style_font(TAB_SIZE)))
            self.panel_tabs[name] = button
            indicator = toga.Box(style=Pack(height=2))
            self.panel_tab_indicators[name] = indicator
            tabs.add(toga.Box(children=[button, indicator], style=Pack(direction=COLUMN, flex=1)))
            self.style_panel_tab(name, name == self.panel_tab)
        return tabs

    def _mount_panel_layout(self, tabs):
        # Keep the tab strip mounted while changing panels. The commands move
        # with Files, so switching tabs only replaces content below the strip.
        self.panel_body = toga.Box(children=[self.files_content], style=Pack(direction=COLUMN, flex=1))
        for content in (self.rows_scroll, self.search_content, self.calendar_scroll):
            content.style.margin_left = content.style.margin_right = 4
            content.style.margin_top = 8
        # Symmetric flex spaces make Pack allocate the complete pane width.
        # Justify alone leaves a fixed-width command row at its intrinsic width.
        self.panel_actions = toga.Box(children=[toga.Box(style=Pack(flex=1))],
            style=Pack(direction=ROW, gap=4, justify_content='center'))
        self.files_content.insert(0, self.panel_actions)
        self.tree.add(tabs, self.panel_body)

    def remember_search_interface(self):
        state = self._search_interfaces[self._search_scope]
        for field in _SEARCH_FIELDS:
            state[field] = getattr(self, field)

    def search_scope_changed(self, widget=None, **kwargs):
        if not self.valid():
            return
        scope = self.search_mode.value
        if scope == self._search_scope:
            return
        self.release_search_focus()
        self._retire_search_task()
        self.remember_search_interface()
        self._search_scope = scope
        state = self._search_interfaces[scope]
        self.search = state['control']
        for field in _SEARCH_FIELDS:
            setattr(self, field, state[field])
        if self.panel_tab == 'Search':
            self.select_panel_rows(scope)
        self.search_content.clear()
        self.search_content.add(self.search, self.search_scope, self._row_panels[scope]['scroll'])
        self.sync_search_scope()
        if self.panel_tab == 'Search':
            self.render_tree()
            self.resume_search_interface()
        self.sidebar.refresh_gestures()

    def resume_search_interface(self):
        if not self._index_work_suspended and (self.search_paused or self.search_query != (self.search.value or '')):
            self.search_changed()

    def _retire_search_task(self):
        self.search_generation += 1
        if self.search_task is not None and not self.search_task.done():
            self.search_paused = True
            self.search_task.cancel()
        self.search_task = None

    def pause_index_work(self):
        if self._index_work_suspended or self.cancelled.is_set():
            return
        self._index_work_suspended = True
        library_files.clear_focus(self.library)
        self._retire_search_task()
        tree_task = getattr(self, 'tree_task', None)
        if self.panel_tab == 'Search' and tree_task is not None and not tree_task.done():
            self.search_paused = True
            tree_task.cancel()
        self.calendar_generation += 1
        if self.calendar_task is not None and not self.calendar_task.done():
            self._resume_calendar = self.panel_tab == 'Calendar'
            self.calendar_task.cancel()
        self.calendar_task = None

    def resume_index_work(self):
        if not self._index_work_suspended or not self.valid():
            return
        self._index_work_suspended = False
        library_files.focus(self.library)
        self.resume_visible_index_work()

    def resume_visible_index_work(self):
        if (self._index_work_suspended or not self.valid()
                or not (self.sidebar.expanded or self.sidebar.side == 'files')):
            return
        if self.panel_tab == 'Search' and self.search_paused:
            self.resume_search_interface()
        elif self.panel_tab == 'Calendar' and self._resume_calendar:
            self.refresh_calendar()

    def release_search_focus(self):
        # Release the keyboard before UIKit detaches its first responder.
        impl = self.search._impl
        if type(impl).__module__.startswith('toga_iOS.'):
            impl.native.resignFirstResponder()

    def invalidate_search_interfaces(self):
        for state in self._search_interfaces.values():
            state['search_query'] = None
        self.search_query = None

    def remember_panel_rows(self):
        state = self._row_panels[self._row_panel]
        for field in _ROW_FIELDS:
            state[field] = getattr(self, field, state[field])

    def select_panel_rows(self, name):
        if name == self._row_panel:
            return
        task = getattr(self, 'tree_task', None)
        if task is not None and not task.done():
            task.cancel()
        self.remember_panel_rows()
        self._row_panel = name
        state = self._row_panels[name]
        self.rows, self.rows_scroll = state['rows'], state['scroll']
        for field in _ROW_FIELDS:
            if state[field] is not None:
                setattr(self, field, state[field])
            elif hasattr(self, field):
                delattr(self, field)

    def dispose_panel_rows(self):
        self.remember_panel_rows()
        for state in self._row_panels.values():
            for row in state['_row_cache'].values():
                for button in row.children:
                    if hasattr(button, 'vault_path'):
                        self.release_file_hold(button)
            state['_row_cache'].clear()
            if getattr(state['rows'], 'recycled', False):
                state['rows'].dispose()
            else:
                state['rows'].clear()
            state['_rows_message'] = state['_more_rows'] = None
        self._row_cache = {}
        for field in ('_rows_message', '_more_rows'):
            if hasattr(self, field):
                delattr(self, field)

    def sync_search_scope(self):
        for value, button in getattr(self, 'search_scope_buttons', {}).items():
            self.host.tab_style(button, self.search_mode.value == value)

    def style_panel_tab(self, name, selected):
        button = self.panel_tabs[name]
        self.host.tab_style(button, selected)
        self.host.presentation.surface(button, radius=0, background='transparent',
            foreground='accent' if selected else 'muted', outlined=False, eink_outlined=False)
        self.host.presentation.surface(self.panel_tab_indicators[name], radius=0,
            background='accent' if selected else 'transparent', outlined=False, eink_outlined=False)

    def install_panel_actions(self):
        """Reuse the library's existing commands, keeping the tree viewport clear."""
        presentation = self.host.presentation
        actions = [('file_add', 'New document', self.new_note, 'create'),
                   ('folder_add', 'New folder', lambda widget=None, **kw: self.manage_entry(folder=True), 'create'),
                   ('collapse', 'Collapse all folders', self.toggle_folders, None)]
        for icon, label, callback, capability in actions:
            if capability is None or self.library.supports(capability):
                button = presentation.icon_button(icon, label, on_press=callback)
                foreground = 'file_icon' if capability == 'create' else 'muted'
                presentation.surface(button, radius=0, background='transparent', foreground=foreground, outlined=False)
                self.panel_actions.add(button)
        self.folder_toggle_button, self.folder_toggle_mode = button, 'collapse'
        # The Neural view command sits to the right of the folder toggle.
        presentation.surface(self.neural_view_button, radius=0, background='transparent', foreground='muted', outlined=False)
        self.panel_actions.add(self.neural_view_button)
        self.panel_actions.add(toga.Box(style=Pack(flex=1)))
        self.sync_folder_toggle()

    async def browse_library_root(self, widget=None, **kwargs):
        if not self.valid():
            return
        await self.reveal_folder(self.root)

    def folders_collapsed(self):
        """True when folders exist below the root and none of them is open."""
        return not (self.expanded - {self.root}) and any(
            row['directory'] for row in self.folders.get(self.root, ()))

    def sync_folder_toggle(self):
        button = getattr(self, 'folder_toggle_button', None)
        mode = 'expand' if self.folders_collapsed() else 'collapse'
        if button is None or mode == self.folder_toggle_mode:
            return
        self.folder_toggle_mode = mode
        self.host.presentation.apply_icon(
            button, mode, 'Expand all folders' if mode == 'expand' else 'Collapse all folders',
            preserve_layout=True)

    def toggle_folders(self, widget=None, **kwargs):
        if getattr(self, 'folder_toggle_mode', 'collapse') == 'expand':
            self.expand_folders()
        else:
            self.collapse_folders()

    def collapse_folders(self, widget=None, **kwargs):
        self.expand_generation = getattr(self, 'expand_generation', 0) + 1
        if not self.valid():
            return
        self.expanded = {self.root}
        self.boards = {}
        self.render_tree()

    def expand_folders(self, widget=None, **kwargs):
        if not self.valid():
            return
        self.expand_generation = generation = getattr(self, 'expand_generation', 0) + 1
        task = self.host.loop.create_task(self._expand_folders(generation))
        self.expand_task = task
        return task

    async def _expand_folders(self, generation):
        """Open every folder, listing unloaded ones sequentially within a bound."""
        loads = EXPAND_ALL_FOLDER_LOADS
        while self.valid() and generation == self.expand_generation:
            self.expanded |= {row['path'] for rows in self.folders.values()
                              for row in rows if row['directory']}
            pending = next((path for path in sorted(self.expanded)
                            if path not in self.folders and path not in self.loading), None)
            if pending is None or loads <= 0:
                break
            loads -= 1
            if not await self.load_folder(pending):
                # Leave an unreadable folder closed rather than retrying it.
                self.expanded.discard(pending)
        if self.valid() and generation == self.expand_generation:
            self.render_tree()

    def select_panel_tab(self, name):
        if not self.valid() or name not in self.panel_tabs:
            return
        if self.panel_tab == 'Search' and name != 'Search':
            self.release_search_focus()
        if name in ('Files', 'Search'):
            self.select_panel_rows(self._search_scope if name == 'Search' else name)
        self.panel_tab = name
        self._mount_panel_tab(name)

        if name != 'Search':
            self._retire_search_task()
        if name != 'Calendar':
            self.calendar_generation += 1
            self._resume_calendar = False
            if self.calendar_task is not None:
                self.calendar_task.cancel()
        self.render_tree()  # Cancel unfinished row rendering even for tabs without rows.
        if name == 'Calendar':
            self.refresh_calendar()
        elif name == 'Search':
            self.resume_search_interface()
        elif name == 'Playlist':
            self.playlist_panel.activate()
        self.sidebar.refresh_gestures()

    def _mount_panel_tab(self, name):
        content = {
            'Files': self.files_content,
            'Search': self.search_content,
            'Calendar': self.calendar_scroll,
            'Playlist': self.playlist_panel.widget,
        }[name]
        self.playlist_panel.sync_pick_prompt(name)
        if self.panel_body.children != [content]:
            self.panel_body.clear()
            self.panel_body.add(content)
        for tab in self.panel_tabs:
            self.style_panel_tab(tab, tab == name)

    async def open_selected_note(self, path, *, row_path=None):
        if not await self.validate_search_entry(row_path or path):
            return
        context = None
        if self.panel_tab == 'Search' and self.sidebar.side == 'files' and not self.sidebar.expanded:
            context = SearchReturn(self._search_scope, self.search.value or '', row_path or path,
                                   self.search_position())
        if split_board_path(path)[1] is None and await self.playlist_panel.choose_note(path):
            return
        if context is not None:
            self.release_search_focus()
            await self.open_note(path, search_return=context)
        else:
            await self.open_note(path)

    async def validate_search_entry(self, path):
        """Check a clicked cached row independently of the background search."""
        action = self._search_action_generation = getattr(self, '_search_action_generation', 0) + 1
        row = next((row for row in self.search_rows if row['path'] == path), None)
        if row is None or not row.get('cached'):
            return True
        generation = self.search_generation
        try:
            current = await asyncio.to_thread(self.library.entry, path)
        except (OSError, ValueError) as error:
            current, message = None, 'This result is no longer available: ' + str(error)[:120]
        else:
            message = 'This item changed. The search results are being updated.'
        if (not self.valid() or generation != self.search_generation
                or action != self._search_action_generation):
            return False
        if current is None or current['directory'] != row['directory']:
            self._dismissed_cached_paths.add(path)
            self.search_rows = [entry for entry in self.search_rows if entry['path'] != path]
            self.search_status = message
            self.render_tree(preserve_viewport=True)
            return False
        row.update(current)
        row.pop('cached', None)
        return True

    def search_position(self):
        return self.rows.vertical_position if getattr(self.rows, 'recycled', False) else self.rows_scroll.vertical_position

    def restore_search_position(self, position):
        if getattr(self.rows, 'recycled', False):
            self.rows.vertical_position = position
        else:
            self.rows_scroll.vertical_position = min(position, self.rows_scroll.max_vertical_position)

    def restore_search(self, context):
        if (self.panel_tab == 'Search' and self._search_scope == context.scope
                and (self.search.value or '') == context.query):
            self.selected_path = context.selected
            self.update_tree_selection()
            self.restore_search_position(context.position)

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
            entries = await asyncio.to_thread(library_files.daily_notes, self.library,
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

    def update_tree_selection(self):
        if getattr(self.rows, 'recycled', False):
            self.rows.select_path()
            return
        # Opening changes only selection. Keep the detached native file rows
        # instead of rebuilding up to fifty buttons on the opening path.
        for row in self.rows.children:
            button = next((child for child in row.children if hasattr(child, 'vault_path')), None)
            if button is not None:
                selected = button.vault_path == self.selected_path
                if getattr(row, '_notes_selected', None) != selected:
                    self.style_tree_selection(row, button, selected)

    def style_tree_selection(self, row, button, selected):
        self.host.highlight_entry(row, selected)
        self.host.presentation.surface(row, radius=8 if selected else 0,
            background='notes_selection' if selected else 'transparent',
            outlined=False, eink_outlined=selected, eink_selected=selected)
        self.host.presentation.surface(button, radius=0, background='transparent',
            foreground='text', outlined=False, eink_outlined=False, eink_selected=selected)
        row._notes_selected = selected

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
                target = await asyncio.to_thread(library_files.copy, self.library, path,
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
                library_files.remove, self.library, path, cancelled=lambda: not self.valid()))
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

    def dispose_panels(self):
        self.playlist_panel.close()
        self.search_mode.on_change = None
        for state in self._search_interfaces.values():
            state['control'].on_change = None
            state['control'].value = ''
            state['search_rows'].clear()
            state['search_status'] = ''
        self.clear_file_action()
        self.calendar_generation += 1
        if self.calendar_task is not None:
            self.calendar_task.cancel()
        self.calendar_entries = None
        self.calendar_content.clear()


_hold_class = None


class LibraryOpening:
    """Retain the current page while a cancellable full-pane opening runs."""
    def __init__(self, article, cancel):
        self.article = article
        self.cancel = cancel
        self.active = False
        self.panel = None
        self.retained = []

    def start(self, path, *, finding=False):
        self.finish()
        self.active = True
        article = self.article
        self.retained = list(article.children)
        article.clear()
        self.spinner = busy_bar()
        self.filename = toga.Label(PurePosixPath(path).name, style=Pack(font_size=18, text_align='center'))
        self.status = toga.Label('Finding file…' if finding else 'Opening document…',
                                 style=Pack(text_align='center', margin_top=12))
        content = toga.Box(children=[
            self.filename,
            self.spinner,
            self.status,
            toga.Button('Cancel', on_press=self.cancel, style=Pack(height=BUTTON_HEIGHT, margin_top=SECTION_GAP))],
            style=Pack(direction=COLUMN, margin=32))
        self.panel = toga.Box(children=[toga.Box(style=Pack(flex=1)), content,
            toga.Box(style=Pack(flex=1))], style=Pack(direction=COLUMN, flex=1))
        article.add(self.panel)
        self.spinner.start()

    def opening(self, path):
        if self.active:
            self.filename.text = PurePosixPath(path).name
            self.status.text = 'Opening document…'

    def finish(self):
        if not self.active:
            return
        self.active = False
        self.spinner.stop()
        self.filename.text = self.status.text = ''
        if self.panel.parent is self.article:
            self.article.remove(self.panel)
            for child in self.retained:
                self.article.add(child)
        self.retained.clear()
        self.panel = None
