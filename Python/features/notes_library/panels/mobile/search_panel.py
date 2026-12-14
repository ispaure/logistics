"""The mobile Search panel's scope, field state and return to a clicked result."""

import asyncio
from dataclasses import dataclass
from features.notes_library.files import operations as file_operations
from ...better_canvas.members import split_board_path

_SEARCH_FIELDS = ('search_rows', 'search_status', 'search_paused', 'search_query')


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


class SearchPanel:
    """Keep the Search panel's scope, query and position, and pause index work while it is hidden."""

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
        file_operations.clear_focus(self.library)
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
        file_operations.focus(self.library)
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

    def sync_search_scope(self):
        for value, button in getattr(self, 'search_scope_buttons', {}).items():
            self.host.tab_style(button, self.search_mode.value == value)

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
