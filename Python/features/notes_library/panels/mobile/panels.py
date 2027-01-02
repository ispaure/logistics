"""Notes Library sidebar panels with compact commands below the tabs."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


from datetime import date
import toga
from services.mobile_sizes import BUTTON_HEIGHT, COMPACT_BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN, ROW
from ...playlists.mobile.panel import PlaylistPanel
from .search_panel import SearchPanel, _search_interface_state
from .calendar import CalendarPanel
from .folders import FolderExpansion
from ...file_commands.mobile.actions import FileActions


# Design sizes in native pt/sp. Only Toga widget styles use the host conversion.
FILENAME_SIZE = 15
TAB_SIZE = 13
PATH_SIZE = 12
ENTRY_ICON_SIZE = 18
# Expand all lists unloaded folders sequentially; bound remote libraries.

_FILE_NAMES_SCOPE = 'Search in File Names'
_DOCUMENTS_SCOPE = 'Search within Documents'
_ROW_FIELDS = ('_row_cache', 'shown', '_rows_message', '_more_rows')


def _row_panel_state(rows, scroll):
    return dict(rows=rows, scroll=scroll, _row_cache={}, shown=50,
                _rows_message=None, _more_rows=None)


class LibraryPanels(SearchPanel, CalendarPanel, FolderExpansion, FileActions):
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
        self.host.presentation.surface(self.tree, radius=8, background='alternate',
                                       outlined=False, eink_outlined=True)
        tabs = self._build_panel_tabs()
        self.calendar_content = toga.Box(style=Pack(direction=COLUMN, flex=1))
        self.calendar_scroll = toga.ScrollContainer(
            content=self.calendar_content, horizontal=False, style=Pack(flex=1))
        self.playlist_panel = PlaylistPanel(self)
        self.sidebar.set_files_scrolls(self.calendar_scroll, self.playlist_panel.scroll, *(
            getattr(state['rows'], 'native_list', state['scroll']) for state in self._row_panels.values()
        ))
        self._mount_panel_layout(tabs)
        from ...neural_view.mobile.page import install_neural_view_button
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
                    if hasattr(button, 'tree_path'):
                        self.release_file_hold(button)
                    if getattr(button, '_notes_row_menu', None) is not None:
                        button._notes_row_menu.dispose()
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


    def style_panel_tab(self, name, selected):
        button = self.panel_tabs[name]
        self.host.tab_style(button, selected)
        self.host.presentation.surface(button, radius=5, background='alternate' if selected else 'transparent',
            foreground='accent' if selected else 'muted', outlined=False, eink_outlined=False, eink_selected=selected)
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


