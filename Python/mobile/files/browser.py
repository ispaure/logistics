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
from pathlib import PurePosixPath
from threading import Event
from weakref import WeakSet, ref
import toga
from ..ui.control_icons import apply_icon
from toga.style import Pack
from toga.style.pack import CENTER, COLUMN, ROW
from commonUtils.ui.native_browser.recycled import RecycledBrowser, BrowserPresentation
from ..ui.appearance import list_button
from ..ui.appearance import surface, template_icon, selection_row
from .browser_location import (
    BrowserStatusLabel as BrowserStatusLabel,
    FolderLocationHeader as FolderLocationHeader,
    FolderNameLabel as FolderNameLabel,
    browser_command as browser_command,
    provider_session_only as provider_session_only,
)
from ..ui.bundled_icons import icon
from ..workspaces.style import (
    ENTRY_ICON_SIZE, ENTRY_ICON_MARGIN,
)


def middle_filename(button):
    """Let the native label fit the middle ellipsis without changing identity."""
    backend = type(button._impl).__module__
    if backend.startswith('toga_iOS.'):
        button._impl.native.titleLabel.lineBreakMode = 5  # NSLineBreakByTruncatingMiddle
        button._impl.native.accessibilityLabel = button.text
    elif backend.startswith('toga_android.'):
        from android.text import TextUtils
        button._impl.native.setSingleLine(True)
        button._impl.native.setEllipsize(TextUtils.TruncateAt.MIDDLE)
        button._impl.native.setContentDescription(button.text)


def wrapped_filename(button):
    """Match the File Browser's two-line title and retain the full accessible name."""
    from ..ui.appearance import accessible_name

    accessible_name(button, button.text)
    impl = button._impl
    backend = type(impl).__module__
    if backend.startswith('toga_iOS.'):
        label = impl.native.titleLabel
        label.numberOfLines = 2
        label.lineBreakMode = 4  # NSLineBreakByTruncatingTail
    elif backend.startswith('toga_android.'):
        from android.text import TextUtils

        impl.native.setSingleLine(False)
        impl.native.setMaxLines(2)
        impl.native.setEllipsize(TextUtils.TruncateAt.END)


def entry_icon(directory, *, landing_page=False):
    """A consistent folder/file glyph for ordinary and Notes Library rows."""
    kind = 'folder_document' if directory and landing_page else 'files' if directory else 'documents'
    image = template_icon(toga.ImageView(icon(kind),
        style=Pack(width=ENTRY_ICON_SIZE, height=ENTRY_ICON_SIZE,
                   margin_left=ENTRY_ICON_MARGIN, margin_right=ENTRY_ICON_MARGIN)))
    image.browser_entry_kind = 'folder_document' if directory and landing_page else 'folder' if directory else 'file'
    surface(image, radius=0, background='transparent', foreground='file_icon',
            outlined=False, eink_outlined=False)
    return image


def tile_entry_icon(directory):
    image = entry_icon(directory)
    image.style.update(width=64, height=64, margin_left=0, margin_right=0)
    if type(image._impl).__module__.startswith('toga_iOS.'):
        from rubicon.objc import ObjCClass
        symbol = ObjCClass('UIImage').systemImageNamed('folder.fill' if directory else 'doc')
        if symbol is not None:
            image._impl.native.image = symbol.imageWithRenderingMode(2)
    return image


def breadcrumb_separator():
    """A passive, theme-tinted File Browser chevron."""
    image = template_icon(toga.ImageView(icon('breadcrumb_chevron'), style=Pack(width=14, height=14)))
    surface(image, radius=0, background='transparent', foreground='muted',
            outlined=False, eink_outlined=False)
    backend = type(image._impl).__module__
    if backend.startswith('toga_iOS.'):
        image._impl.native.isAccessibilityElement = False
    elif backend.startswith('toga_android.'):
        from android.view import View
        image._impl.native.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO)
    return image


def highlight_entry(widget, selected):
    if not isinstance(widget, toga.Button):
        selection_row(widget, selected)
        return
    surface(widget, radius=8, background='hover' if selected else 'surface',
            foreground='muted' if getattr(widget, 'browser_hidden', False) else 'text',
            outlined=False, eink_outlined=selected, eink_selected=selected)


def sync_browser_population(app, body=None):
    """Run previews and retained search only for the visible browser routes."""
    privacy = getattr(app, 'screen_privacy', None)
    body = body if body is not None else getattr(app, 'body', None)
    ready = (body is not None and privacy is not None and not privacy.disposed
             and not getattr(privacy, '_folder_work_paused', False)
             and getattr(app, 'scene_active', True) is not False and app.active_host)
    from ..app.routes import contains
    visible = set()
    if ready:
        # The native split controller can publish its outer layout as app.body.
        # The top destination route still owns the visible library viewport.
        routes = getattr(app, 'routes', None)
        route = routes.body() if routes is not None else body
        for root in (body, route):
            visible.update(browser for browser in mounted_file_browsers(root)
                           if not browser.closed and hasattr(browser, 'set_previews_visible'))
    for browser in visible.union(getattr(app, '_preview_file_browsers', ())):
        browser.set_previews_visible(browser in visible)
    app._preview_file_browsers = visible
    hub = getattr(app, '_hub_controller', None)
    if hub is not None:
        hub.search.sync_visibility((body, route) if ready else ())
    if not ready:
        return
    paused = getattr(privacy, '_paused_file_browsers', ())
    for browser in tuple(paused):
        if browser.closed or contains(body, browser.widget):
            paused.discard(browser)
            browser.resume_search_work()
    notes = getattr(app, 'vault_browser', None)
    if notes is not None and notes._index_work_suspended and contains(body, notes.view):
        notes.resume_index_work()


def mounted_file_browsers(widget):
    browser = getattr(widget, '_file_browser_owner', None)
    if browser is not None:
        yield browser
        return
    if isinstance(widget, toga.ScrollContainer) and widget.content is not None:
        yield from mounted_file_browsers(widget.content)
    else:
        for child in widget.children:
            yield from mounted_file_browsers(child)


def frame_returned_files(app, destination):
    """Frame the file each revealed browser opened, after its reader closed."""
    routes = getattr(app, 'routes', None)
    if routes is None:
        return
    for browser in mounted_file_browsers(routes.body(destination)):
        if not browser.closed and hasattr(browser, 'frame_return'):
            browser.frame_return()


def pause_file_browser_searches(app):
    """Fence workers of mounted browsers and retained source/picker views."""
    body = getattr(app, 'body', None)
    browsers = set(mounted_file_browsers(body)) if body is not None else set()
    browsers.update(getattr(app, name, None) for name in ('file_browser', 'remote_browser'))
    browsers.update(getattr(app, '_preview_file_browsers', ()))
    picker = getattr(app, '_editor_picker', None)
    browsers.add(getattr(picker, 'editor_browser', None))
    adaptive = getattr(app, 'adaptive', None)
    browsers.update(drawer.browser for drawer in getattr(adaptive, 'browsers', {}).values())
    paused = {browser for browser in browsers if isinstance(browser, FileBrowser) and not browser.closed}
    for browser in paused:
        browser.pause_search_work()
    return paused


def schedule_visible_file_browser_refresh(app):
    """Refresh the mounted browser through its existing listing workflow."""
    def refresh_action(widget):
        action = getattr(widget, '_refresh_file_listing', None)
        if action is not None:
            return action
        if isinstance(widget, toga.ScrollContainer) and widget.content is not None:
            return refresh_action(widget.content)
        for child in widget.children:
            if (action := refresh_action(child)) is not None:
                return action
        return None

    body = getattr(app, 'body', None)
    action = refresh_action(body) if body is not None else None
    if action is not None:
        generation = app.navigation_generation
        async def refresh():
            privacy = app.screen_privacy
            if (app.active_host and app.body is body and not privacy.disposed
                    and app.navigation_generation == generation
                    and not privacy.inactive and not privacy.interrupted and not privacy.resume_locked
                    and getattr(app, 'scene_active', True) is not False
                    and not getattr(app, '_storage_changing', False)
                    and refresh_action(body) == action):
                await action()

        app.loop.create_task(refresh())


async def refresh_download_directory(app, destination, target):
    """Refresh retained listings of the published parent, including storage aliases."""
    from ..documents.mutations import path_relative_to_mutation

    parent = target.rpartition('/')[0]
    drawers = tuple(getattr(app.adaptive, 'browsers', {}).values())
    listings = (getattr(app, '_folder_listing', None), *(drawer.listing for drawer in drawers))

    def matches(provider, folder):
        try:
            return path_relative_to_mutation(provider, folder, destination, parent) == ''
        except (OSError, ValueError):
            return False

    await asyncio.gather(*(listing.settle_matching_read(matches) for listing in listings if listing is not None))
    files = getattr(app, 'file_browser', None)

    async def refresh(browser, provider, folder, current, publish):
        if browser is None or browser.closed or browser.folder_tree is None or not matches(provider, folder):
            return
        tree, location = browser.folder_tree, browser.location
        try:
            rows = await asyncio.to_thread(browser.search_provider.list, folder)
        except (OSError, ValueError):
            # A concurrent lock or storage change owns any error presentation.
            return
        if (app.active_host and current() and not browser.closed
                and browser.folder_tree is tree and browser.location == location):
            publish(rows)

    tasks = []
    provider = getattr(app, 'file_provider', None)
    if files is not None and provider is not None:
        file_location = app.file_storage.value, app.file_location.value
        if file_location == getattr(app, 'file_loaded_location', None):
            def current():
                return (app.file_browser is files and app.file_provider is provider
                        and (app.file_storage.value, app.file_location.value) == file_location)

            def publish(rows):
                from .manager.files_ui import FilesUI
                app.file_rows = FilesUI.file_browser_rows(rows, provider)
                app.set_file_items(list(app.file_rows))
                files.refresh_entries(rows)

            tasks.append(refresh(files, provider, file_location[1], current, publish))
    for drawer in drawers:
        location = drawer.storage.value, drawer.folder
        if drawer.browser.location != location:
            continue
        def current_drawer(drawer=drawer, location=location, generation=drawer.generation):
            return (drawer.generation == generation and (drawer.storage.value, drawer.folder) == location)
        tasks.append(refresh(drawer.browser, drawer.provider, drawer.folder,
                             current_drawer, drawer.browser.refresh_entries))
    await asyncio.gather(*tasks)


class LogisticsBrowserPresentation(BrowserPresentation):
    command = staticmethod(apply_icon)
    command_style = staticmethod(browser_command)
    entry_icon = staticmethod(tile_entry_icon)
    style_button = staticmethod(list_button)
    middle_filename = staticmethod(middle_filename)
    highlight = staticmethod(highlight_entry)

    def file_icon(self, folder):
        from .recycled_list import file_list_icon
        return file_list_icon(folder)

class FileBrowser(RecycledBrowser):
    document_reveal_return = None
    COMPLETION_HEIGHT = 18
    TILE_ROW_HEIGHT = RecycledBrowser.TILE_ROW_HEIGHT + COMPLETION_HEIGHT

    def refresh_entries(self, rows):
        """Replace a directory snapshot while retaining its location and viewport."""
        from commonUtils.runtime.browsing import BrowseEntry, BrowseTree, provider_entries

        root = self.folder_tree.root
        from services.documents.locations import visible_transfer_rows
        entries = list(provider_entries(self.search_provider, visible_transfer_rows(self.search_provider, rows)))
        folder = BrowseTree(BrowseEntry(root, root.name, True), max_entries=len(entries) + 1)
        folder.set_children(root, entries)
        if self.tree is not self.folder_tree:
            # A search may display descendants as well as current-folder rows.
            # Keep those descendants while reconciling the changed parent.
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
        from .recycled_list import RecycledFileList
        self.folder_visible = folder_visible
        host = host or toga.App.app
        # A browser open on a legacy rclone remote empties when Show Legacy is turned off.
        self.location_visible = getattr(host, 'location_visible', None)
        if local_search is None and getattr(host, 'private_root', None) is not None:
            from .device_name_cache import FILENAME_DATABASE
            from .local_search import LocalSearch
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

    def _watch_tile_width(self):
        impl = self._tile_scroll._impl
        set_bounds = type(impl).set_bounds
        browser, target = ref(self), ref(impl)
        last_width = 0

        def resize(x, y, width, height):
            nonlocal last_width
            set_bounds(target(), x, y, width, height)
            if width > 0 and width != last_width:
                last_width = width
                owner = browser()
                if owner is not None and not owner.closed:
                    owner._loop.call_soon(owner._reflow_tile_columns, width)

        impl.set_bounds = resize

    def _reflow_tile_columns(self, width):
        if self.closed or self.mode != 'Tiles':
            return
        columns = 4 if width >= 720 else 3 if width >= 456 else 2
        if columns != self.tile_columns:
            row, offset = divmod(max(0, self.vertical_position), self.TILE_ROW_HEIGHT)
            first = int(row) * self.tile_columns
            self.tile_columns = columns
            position = (first // columns) * self.TILE_ROW_HEIGHT + offset
            self._rebuild_tile_window(position)
            self._restore_apple_tile_position(position)

    def _rebuild_tile_window(self, position):
        if not self._tile_row_views:
            return
        # Layout changes retire the visible cards. The listing and any
        # contextual details it owns are still current.
        restore = getattr(self, '_tile_restore', None)
        if restore is not None:
            restore.cancel()
        self._tile_updating = True
        try:
            for row in self._tile_row_views.values():
                self._tile_rows.remove(row)
            self._tile_row_views.clear()
            for identity in tuple(self._tile_cards):
                self._retire_tile(identity)
            self._tile_range = None
        finally:
            self._tile_updating = False
        self._update_tile_window(position)

    def _restore_apple_tile_position(self, position):
        impl = self._tile_scroll._impl
        if not type(impl).__module__.startswith('toga_iOS.'):
            return False
        from rubicon.objc import CGPoint

        # Toga animates scroll assignments. A reflow or mode switch must be
        # settled before a subsequent tap captures the first visible tile.
        restore = getattr(self, '_tile_restore', None)
        if restore is not None:
            restore.cancel()
        impl.native.layoutIfNeeded()
        position = min(position, self._tile_scroll.max_vertical_position)
        impl.native.setContentOffset(CGPoint(0, position), animated=False)
        return True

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

    def _show_completion(self):
        return (not self.closed and self.on_item_actions is not None and self.search_provider is not None
                and self.native_list.factory.DetailedList.__module__.startswith(('toga_iOS.', 'toga_android.')))

    def _publish_list_rows(self):
        if self._show_completion():
            self.native_list.observe_rows = True
        super()._publish_list_rows()

    def _visible_rows(self):
        impl = self.native_list._impl
        if type(impl).__module__.endswith('_android'):
            first, last = impl.native.getFirstVisiblePosition(), impl.native.getLastVisiblePosition()
            return range(max(0, first), min(len(self._list_entries), last + 1))
        if type(impl).__module__.endswith('_ios'):
            paths = impl.native.indexPathsForVisibleRows
            return sorted(int(path.row) for path in paths) if paths is not None else ()
        return ()

    def _row_visible(self, row):
        super()._row_visible(row)
        self._queue_row_completion(row)

    def _queue_row_completion(self, row):
        from ..hubs.controls import completion_caption

        def publish(percent):
            row.accessory_caption = completion_caption(percent) if percent is not None else ('', 'muted')

        self._queue_completion(row.entry, row, publish,
            lambda: (self.mode == 'List' and row.epoch == self.epoch
                     and self._list_rows.get(row.entry.identity) is row))

    def _tile_card(self, entry):
        card = super()._tile_card(entry)
        card.children[0].style.update(direction=COLUMN, align_items=CENTER, justify_content=CENTER)
        if self._show_completion():
            from ..hubs.controls import make_completion_badge

            card._completion_badge = make_completion_badge()
            card._completion_strip = toga.Box(
                children=[toga.Box(style=Pack(flex=1)), card._completion_badge],
                style=Pack(direction=ROW, height=self.COMPLETION_HEIGHT))
            card.insert(0, card._completion_strip)
            self._queue_tile_completion(entry, card)
        return card

    def _queue_tile_completion(self, entry, card):
        from ..hubs.controls import paint_completion_badge

        def publish(percent):
            badge = card._completion_badge
            if percent is None:
                badge.text = ''
            else:
                paint_completion_badge(badge, percent)

        self._queue_completion(entry, card, publish,
            lambda: self.mode == 'Tiles' and self.entry_rows.get(entry.identity) is card)

    def _retire_tile(self, identity):
        card = self.entry_rows[identity]
        strip = getattr(card, '_completion_strip', None)
        if strip is not None:
            card.remove(strip)
        super()._retire_tile(identity)

    def _queue_completion(self, entry, control, publish, current):
        if entry.container or not self._show_completion():
            return
        generation = self._completion_generation
        if getattr(control, '_completion_generation', None) == generation:
            return
        key = id(control), generation
        if key == self._completion_current or key in self._completion_pending:
            return
        from commonUtils.runtime.resources.selection import ResourceSelection
        from ..documents.completion import file_target

        provider = self.search_provider
        if isinstance(provider, ResourceSelection):
            provider = provider.provider
        app = self._app
        target = file_target(app, provider, entry.payload)
        if target is None:
            return
        if not hasattr(app, '_completion_browsers'):
            app._completion_browsers = WeakSet()
        app._completion_browsers.add(self)

        def active():
            return (app.active_host and not self.closed and generation == self._completion_generation
                    and current())

        def finish(percent):
            control._completion_generation = generation
            publish(percent)

        self._completion_pending[key] = target, active, finish
        if len(self._completion_pending) > 24:
            self._completion_pending.popitem(last=False)
        if self._completion_task is None or self._completion_task.done():
            self._completion_task = self._spawn(self._load_completion(app))

    async def _load_completion(self, app):
        from ..documents.completion import load_percentage

        while self._completion_pending and not self.closed:
            key, (target, active, finish) = self._completion_pending.popitem(last=False)
            self._completion_current = key
            try:
                if active():
                    percent = await load_percentage(app, target, active=active)
                    if active():
                        finish(percent)
            finally:
                self._completion_current = None

    def refresh_completion(self):
        if not self._show_completion():
            return
        self._completion_generation += 1
        self._completion_pending.clear()
        if self.mode == 'List':
            for index in self._visible_rows():
                self._queue_row_completion(self.native_list.data[index])
        else:
            for entry, card, *_ in self._tile_cards.values():
                self._queue_tile_completion(entry, card)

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
        changed = provider is not self._resource_provider
        release = (provider.acquire() if hasattr(provider, 'acquire') else lambda: None) if changed else None
        self._index_cancel.set()
        self._index_cancel = Event()
        self._index_error = None
        self._index_started = False
        from services.documents.locations import visible_transfer_rows
        try:
            super().set_entries(provider, directory, visible_transfer_rows(provider, rows), location=location)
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

    async def _search_subfolders(self, epoch, cancelled):
        # Online search filters the loaded listing; recursive I/O is explicit.
        if self._search_suspended or getattr(self.search_provider, 'remote_storage', False):
            return
        if self.closed or epoch != self.search_epoch or cancelled.is_set():
            return
        self._submitted_search_epoch = epoch
        self._show_search_location()
        await super()._search_subfolders(epoch, cancelled)

    def _show_search_location(self):
        from .local_search import search_location_label
        from .local_sources import PhoneFiles, device_files_label

        name = (device_files_label(self._app) if type(self.search_provider) is PhoneFiles
                else self.location[0] if isinstance(self.location, tuple) and self.location else '')
        caption = self._search_location_caption
        caption.text = search_location_label(name, self.search_provider)
        caption.style.display = 'pack' if name else 'none'

    def search_progress_text(self, result, visible_count):
        from .local_search import filename_scan_label

        if result.cached:
            return f'{visible_count:,} cached matches · Checking against storage…'
        return (f'{filename_scan_label(result.cache_phase)} '
                f'{visible_count:,} found · {result.scanned:,} checked')

    def _start_local_index(self):
        provider = self.search_provider
        if (not self._search_suspended and not self._index_started and provider is not None and self.local_search is not None
                and self.local_search.supports(provider)):
            self._index_started = True
            self._index_cancel = Event()
            self._spawn(self._prepare_local_search(provider, self.search_directory, self._index_cancel))

    def query_changed(self, widget=None, **kwargs):
        if hasattr(self, '_search_location_caption') and not self.search.value:
            self._search_location_caption.style.display = 'none'
        if widget is self.sort:
            self._sorted_search_epoch = self.search_epoch
        if not self._search_suspended or widget is self.sort:
            super().query_changed(widget, **kwargs)

    async def _prepare_local_search(self, provider, directory, cancelled):
        from commonUtils.runtime.operations import OperationCancelled
        try:
            await asyncio.to_thread(self.local_search.prepare, provider, directory,
                                    cancelled=cancelled.is_set)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        except OperationCancelled:
            return
        except Exception as error:
            if not cancelled.is_set():
                self._index_error = str(error)
                self.page_label.text = 'Search index update failed: ' + self._index_error[:80]
            return
        if (not self.closed and not cancelled.is_set() and self.search.value
                and self._submitted_search_epoch == self.search_epoch):
            # A waiting typeahead will read the reconciled index. Replay only
            # if this text was already submitted, without a second typing delay.
            self._queue_query(delay=0)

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

    def stop_local_search(self):
        self._index_cancel.set()
        self.search_cancelled.set()
        self._foreground_folder(False)

    def _foreground_folder(self, active):
        cache = getattr(self.local_search, 'cache', None)
        if cache is None:
            return
        from services.directory_index import focus
        provider = self.search_provider
        paths = ((provider.root / provider.relative(self.search_directory),)
                 if active and provider is not None and self.local_search.supports(provider) else ())
        focus(cache.database, self._index_hint, paths)

    def pause_search_work(self):
        if self._search_suspended or self.closed:
            return
        self._search_suspended = True
        self.stop_local_search()
        self.search_epoch += 1
        self.searching = False
        self._index_started = False

    def resume_search_work(self):
        if not self._search_suspended or self.closed:
            return
        self._search_suspended = False
        self._foreground_folder(True)
        if self.search_open:
            self._start_local_index()
            if self.search.value:
                self.query_changed()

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

    @property
    def search_open(self):
        return self.search_panel.parent is not None

    def toggle_search(self, widget=None, **kwargs):
        if self.search_open:
            self.close_search()
        else:
            self.open_search()

    def open_search(self, widget=None, **kwargs):
        if getattr(self, '_search_navigation', None) is not None:
            return self._search_navigation
        if not self.inline_search and self.on_check_entry is None and self.widget.parent is not None:
            from .search_panels import FileSearchRoute
            panel = FileSearchRoute(self)
            panel.show()
            return panel
        return self._open_inline_search()

    def _open_inline_search(self, *, standalone=False):
        if not self.search_open:
            header = None if standalone else getattr(self, 'location_bar', None)
            if header is None or getattr(header, 'native_actions', None) is None:
                # Inline folder titles/status remain above the expanding search.
                # The browser body is mounted immediately beneath that header.
                self.widget.insert(0, self.search_panel)
            else:
                toolbar = getattr(header, 'native_actions', header)
                if toolbar is not header and toolbar.parent is None:
                    header.add(toolbar)
                self.search_panel.style.flex = 1
                self._search_toolbar = toolbar
                self._search_toolbar_children = list(toolbar.children)
                for child in self._search_toolbar_children:
                    toolbar.remove(child)
                # UIKit keeps the folder title and actions in its native bar.
                toolbar.add(self.search_panel)
                for child in self._search_toolbar_children:
                    if child not in (header.parent_button, header.caption, self.search_button) and not (
                            type(child) is toga.Box and not child.children):
                        toolbar.add(child)
        if self._search_status not in self.widget.children:
            self.widget.insert(0 if hasattr(self, '_search_toolbar') else 1, self._search_status)
        self.search.focus()
        self._start_local_index()

    def close_search(self, widget=None, **kwargs):
        panel = getattr(self, '_search_navigation', None)
        if panel is not None and panel.active:
            return panel.close()
        return self._close_inline_search()

    def _close_inline_search(self):
        if type(self.search._impl).__module__.startswith('toga_iOS.'):
            # Release keyboard ownership before detaching the focused field.
            self.search._impl.native.resignFirstResponder()
        self._index_cancel.set()
        self._index_started = False
        self.search.value = ''
        if self.search_open:
            self.search_panel.parent.remove(self.search_panel)
        toolbar = getattr(self, '_search_toolbar', None)
        if toolbar is not None:
            for child in list(toolbar.children):
                toolbar.remove(child)
            toolbar.add(*self._search_toolbar_children)
            if not toolbar.children and toolbar.parent is not None:
                toolbar.parent.remove(toolbar)
            self.search_panel.style.flex = 0
            del self._search_toolbar, self._search_toolbar_children
        if self._search_status in self.widget.children:
            self.widget.remove(self._search_status)

    def show_item_menu(self, actions):
        from ..ui.action_menu import show_browser_actions
        return show_browser_actions(self, actions)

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
        from ..ui.action_menu import BrowserActions, ios_menu_sections
        self.dismiss_item_menu()
        menu = self._item_menu = BrowserActions(self, self._item_commands(entry.payload))
        return ios_menu_sections(menu.actions, menu.invoke, menu.blocks)
