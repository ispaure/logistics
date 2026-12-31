"""Compact Logistics presentation over the shared native browser."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from collections import OrderedDict
from threading import Event

import toga
from toga.style import Pack
from toga.style.pack import COLUMN

from commonUtils.ui.native_browser.recycled import RecycledBrowser

from ..browser_location import (
    BrowserStatusLabel,
    FolderLocationHeader,
)
from .completion import BrowserRowCompletion
from .presentation import LogisticsBrowserPresentation
from .search import BrowserSearch
from .tiles import BrowserTileLayout


class FileBrowser(BrowserSearch, BrowserTileLayout, BrowserRowCompletion, RecycledBrowser):
    """The Logistics file browser: listings, selection, item menus and the location header.

    Search, tile layout and reading-progress completion come from the mixins in the bases.
    """

    document_reveal_return = None
    COMPLETION_HEIGHT = 18
    TILE_ROW_HEIGHT = RecycledBrowser.TILE_ROW_HEIGHT + COMPLETION_HEIGHT

    def refresh_entries(self, rows):
        """Replace a directory snapshot while retaining its location and viewport."""
        from commonUtils.runtime.browsing import folder_tree
        from services.documents.collection_drive import visible_transfer_rows

        provider = self.search_provider
        self.refresh_folder(folder_tree(provider, self.search_directory, visible_transfer_rows(provider, rows)))

    def refresh_folder(self, folder):
        from commonUtils.runtime.browsing import BrowseEntry, BrowseTree

        root = folder.root
        if self.tree is not self.folder_tree:
            # A search may display descendants as well as current-folder rows.
            # Keep those descendants while reconciling the changed parent.
            entries = [folder.entries[key] for key in folder.children[root]]
            entries.extend(entry for entry in self.tree.entries.values()
                           if entry.identity != root and entry.identity.parent != root)
            tree = BrowseTree(BrowseEntry(root, root.name, True), max_entries=len(entries) + 1)
            tree.set_children(root, entries)
        else:
            tree = folder
        self.folder_tree = folder
        self.set_tree(tree, preserve=True)

    def __init__(self, *, folder_visible=None, local_search=None, inline_search=False, host=None, **kwargs):
        self.on_check_entry = None
        self.inline_search = inline_search
        self.checked_entries = set()
        self._resource_provider = None
        self._release_resource = lambda: None
        self._completion_pending = OrderedDict()
        self._completion_task = self._completion_current = None
        self._completion_generation = 0
        from functools import partial

        from ..recycled_list import RecycledFileList
        self.folder_visible = folder_visible
        host = host or toga.App.app
        # A browser open on a legacy rclone remote empties when Show Legacy is turned off.
        self.location_visible = getattr(host, 'location_visible', None)
        if local_search is None and getattr(host, 'private_root', None) is not None:
            from ..device_name_cache import FILENAME_DATABASE
            from ..local_search import LocalSearch
            local_search = LocalSearch(host.private_root / 'Cache' / FILENAME_DATABASE,
                                       shared_filenames=True)
        self.local_search = local_search
        self._index_cancel = Event()
        self._index_error = None
        self._index_started = False
        self._submitted_search_epoch = -1
        self._sorted_search_epoch = -1
        self._search_suspended = False
        self._index_hint = object()
        if local_search is not None:
            kwargs['resource_search'] = local_search.search
        super().__init__(presentation=LogisticsBrowserPresentation(),
                         list_factory=partial(RecycledFileList, title_lines=2, icon_size=48),
                         inline_details=False, **kwargs)
        self._app = host
        from commonUtils.ui.native.presentation import allow_label_to_shrink
        self._search_location_caption = toga.Label('', style=Pack(font_size=12, margin_bottom=2, display='none'))
        allow_label_to_shrink(self._search_location_caption)
        allow_label_to_shrink(self.page_label)
        self._search_status = toga.Box(children=[self._search_location_caption, self.page_label],
                                       style=Pack(direction=COLUMN))
        self.widget._clear_return_selection = self.clear_selection
        self.widget._file_browser_owner = self
        self._watch_tile_width()


    RETURN_FRAME_SECONDS = 1.5

    def frame_entry(self, entry):
        """Center an entry in List or Tiles as far as the scroll range allows."""
        if self.mode == 'List':
            index = self._list_indices.get(entry.identity)
            if index is None:
                return False
            self.native_list.center_row(index)
            return True
        index = next((i for i, item in enumerate(self._tile_entries) if item.identity == entry.identity), None)
        if index is None:
            return False
        viewport = self._tile_scroll.layout.content_height or self._app.main_window.size.height or 640
        position = max(0, int((index // self.tile_columns + .5) * self.TILE_ROW_HEIGHT - viewport / 2))
        maximum = self._tile_scroll.max_vertical_position
        if maximum > 0:
            position = min(position, maximum)
        self._update_tile_window(position)
        if not self._restore_apple_tile_position(position):
            self.vertical_position = position
        return True

    def frame_return(self):
        """After a document closes, frame the file it opened without selecting it."""
        identity, self._return_frame = getattr(self, '_return_frame', None), None
        if identity is None or self.closed:
            return False
        if self.selected == identity:
            self.clear_selection()
        self._framing = identity
        self._framing_until = self._loop.time() + self.RETURN_FRAME_SECONDS
        framed = self.apply_return_frame()
        # Route restoration, native layout and the visible-folder refresh may
        # each settle the viewport after this call; frame again afterwards.
        self._loop.call_soon(self.apply_return_frame)
        self._loop.call_later(.3, self.apply_return_frame)
        return framed

    def apply_return_frame(self):
        identity = getattr(self, '_framing', None)
        if identity is None or self.closed or self.tree is None:
            return False
        if self._loop.time() > self._framing_until:
            self._framing = None
            return False
        entry = self.tree.entries.get(identity)
        return entry is not None and self.frame_entry(entry)

    def set_tree(self, tree, *, preserve=False):
        result = super().set_tree(tree, preserve=preserve)
        self.apply_return_frame()
        return result

    def scroll_to_entry(self, entry):
        if self.mode == 'List':
            index = self._list_indices.get(entry.identity)
            if index is not None and index not in self._visible_rows():
                self.vertical_position = index * self.native_list.appearance.row_height
            return
        index = next((i for i, item in enumerate(self._tile_entries) if item.identity == entry.identity), None)
        if index is None:
            return
        position = (index // self.tile_columns) * self.TILE_ROW_HEIGHT
        self._update_tile_window(position)
        if not self._restore_apple_tile_position(position):
            self.vertical_position = position


    async def _select_pressed(self, entry, widget, **kwargs):
        if self.on_check_entry is None:
            # Both List rows and Tiles cards open files here; remember which
            # one to frame when its document closes.
            self._return_frame = None if entry.container else entry.identity
            return await super()._select_pressed(entry, widget, **kwargs)
        if self.closed or self.navigation_busy or not self._entry_current(entry):
            return
        entry = await self.validate_cached_entry(entry)
        if entry is not None and self._entry_current(entry) and self.on_check_entry is not None:
            self.on_check_entry(entry)

    def highlight_selection(self):
        super().highlight_selection()
        if self.mode == 'List':
            self.native_list.show_checked_rows(self.on_check_entry is not None,
                (self._list_indices[identity] for identity in self.checked_entries & self._list_indices.keys()))

    def clear_selection(self):
        """Retire contextual selection without rebuilding the retained listing."""
        self.selected = None
        for child in list(self.info.children):
            self.info.remove(child)
        self.highlight_selection()
        if self.on_selected is not None:
            result = self.on_selected(None)
            if asyncio.iscoroutine(result):
                self._spawn(result)

    def back_action(self):
        """Choose one browser-local Back step; the route owns invoking it."""
        if self.on_check_entry is not None and hasattr(self, 'finish_selection'):
            return self.finish_selection
        if self.search.value:
            return lambda: setattr(self.search, 'value', '')
        if self.search_open:
            return self.close_search
        if self.history.previous() is not None:
            return self.go_back
        return None

    def set_entries(self, provider, directory, rows, *, location=None):
        from services.documents.collection_drive import visible_transfer_rows
        super().set_entries(provider, directory, visible_transfer_rows(provider, rows), location=location)

    def set_folder(self, provider, directory, tree, *, location=None):
        changed = provider is not self._resource_provider
        release = (provider.acquire() if hasattr(provider, 'acquire') else lambda: None) if changed else None
        self._index_cancel.set()
        self._index_cancel = Event()
        self._index_error = None
        self._index_started = False
        try:
            super().set_folder(provider, directory, tree, location=location)
        except BaseException:
            if release is not None:
                release()
            raise
        if changed:
            previous = self._release_resource
            self._resource_provider, self._release_resource = provider, release
            previous()
        self._foreground_folder(not self._search_suspended)
        if self.search_open and not self._search_suspended:
            self._start_local_index()
            if self.search.value:
                self.query_changed()


    def stop(self):
        self.document_reveal_return = None
        self._completion_pending.clear()
        header = getattr(self, 'location_bar', None)
        if header is not None:
            header.clear_location()
        self.stop_local_search()
        super().stop()
        self._search_suspended = False
        self._release_resource()
        self._resource_provider = None
        self._release_resource = lambda: None


    location_header = FolderLocationHeader

    status_label = BrowserStatusLabel

    def attach_location_header(self, status, parent_button):
        for action in (self.search_button,):
            if action.parent is not None:
                action.parent.remove(action)
        self.location_bar = self.location_header(status, parent_button,
            actions=(self.search_button,))
        # The visible control follows the same state history as Android Back.
        fallback = parent_button.on_press
        def back(widget=None, **kwargs):
            routes = getattr(self._app, 'routes', None)
            if routes is not None and not routes.apple:
                return routes.system_back()
            # Toga's retained handler already binds this button as its first
            # argument; forwarding it again breaks native Apple callbacks.
            return fallback(**kwargs)
        parent_button.on_press = back
        # The explicit Back control replaces the generic browser history row.
        if self.navigation_controls in self.widget.children:
            self.widget.remove(self.navigation_controls)
        return self.location_bar

    @property
    def entries(self):
        if self._render_entries is not None:
            return self._render_entries
        if (self.search.value and self.tree is not None and self.tree is not self.folder_tree
                and self._sorted_search_epoch != self.search_epoch):
            rows = [self.tree.entries[key] for key in self.tree.children.get(self.tree.root, ())]
        else:
            rows = super().entries
        provider = getattr(self, 'search_provider', None)
        remote = getattr(getattr(provider, 'provider', provider), 'remote', None)
        if self.location_visible is not None and isinstance(remote, str) and not self.location_visible(workspace=remote):
            return []
        if self.folder_visible is None:
            return rows
        return [entry for entry in rows if self.folder_visible(
            entry.payload.get('path', entry.label), directory=entry.container)]


    def show_item_menu(self, actions, anchor=None):
        from ...ui.action_menu import show_browser_actions
        return show_browser_actions(self, actions, anchor)

    def _row_context_commands(self, entry, anchor):
        if anchor is not None and getattr(self, '_item_commands', None) is not None:
            native = anchor()
            if native is not None:
                return self.show_item_menu(self._item_commands(entry.payload), native)
            return None  # The recycled button left the screen while the row was being validated.
        return super()._row_context_commands(entry, anchor)

    def install_item_commands(self, commands):
        self._item_commands = commands
        self.on_item_actions = lambda row: self.show_item_menu(commands(row))
        if self.native_list.factory.DetailedList.__module__.startswith('toga_iOS.'):
            self.native_list.menu_provider = lambda row: self.native_item_menu(row.entry, row.epoch)

    async def native_item_menu(self, entry, epoch):
        if (self.closed or self.navigation_busy or self.on_check_entry is not None
                or epoch != self.epoch or not self._entry_current(entry)):
            return []
        entry = await self.validate_cached_entry(entry)
        if entry is None or not self._entry_current(entry):
            return []
        await self.select(entry)
        if (self.selected != entry.identity or not self._entry_current(entry)
                or self.navigation_busy or self.on_check_entry is not None or epoch != self.epoch):
            return []
        from ...ui.action_menu import BrowserActions, ios_menu_sections
        self.dismiss_item_menu()
        menu = self._item_menu = BrowserActions(self, self._item_commands(entry.payload))
        return ios_menu_sections(menu.actions, menu.invoke, menu.blocks)
