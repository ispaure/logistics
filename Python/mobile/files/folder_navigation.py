"""Folder ancestry in UIKit's destination-local navigation stacks."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from threading import Event

import toga
from toga.style import Pack
from toga.style.pack import COLUMN
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.ui.native.routes import Routes
from commonUtils.runtime.operations import drain_worker


@dataclass
class FolderScreen:
    view: object
    browser: object
    navigate: object
    source: str
    path: str
    kind: str
    query: str = ''
    selected: object = None
    scroll: int = 0
    preview: object = None
    snapshot: object = None
    base: int = 0
    scope: str = ''
    root_title: str = ''
    private: bool = field(init=False)
    scroll_mode: str = field(init=False)

    def __post_init__(self):
        provider = getattr(self.browser, 'search_provider', None)
        provider = getattr(provider, 'provider', provider)
        self.private = self.kind == 'remote-browser' or getattr(provider, 'private', False)
        self.scroll_mode = getattr(self.browser, 'mode', 'List')
        if self.root_title:
            return
        if getattr(provider, 'private', False) and not getattr(provider, 'remote_storage', False):
            self.root_title = getattr(provider, 'remote', self.source)
        else:
            self.root_title = self.source

    @property
    def title(self):
        return PurePosixPath(self.path).name if self.path else self.root_title

    @property
    def route(self):
        return f'folder:{self.kind}:{self.scope}:{self.source!r}:{self.path!r}'

    @property
    def restored_scroll(self):
        return self.scroll if self.scroll_mode == getattr(self.browser, 'mode', 'List') else 0


def _folder_ancestry(source, path, entry_location):
    paths = ['']
    for part in PurePosixPath(path).parts:
        paths.append('/'.join(filter(None, (paths[-1], part))))
    entry_source, entry_path = entry_location
    if entry_source == source and entry_path in paths:
        # A Workspaces shortcut defines its own root.
        paths = paths[paths.index(entry_path):]
    locations = [(source, path) for path in paths]
    if (entry_source, entry_path, source) == ('Shared files', '', 'Local files'):
        # Local is a child of Shared files in iOS Documents, across providers.
        locations.insert(0, ('Shared files', ''))
    return locations


def _retained_ancestry(desired_routes, current_routes, base):
    keep = base
    for wanted, current in zip(desired_routes, current_routes[base:]):
        if wanted != current:
            break
        keep += 1
    return keep


class FolderPreview:
    """Read-only parent contents, ready before UIKit begins an interactive pop."""
    def __init__(self, app, entry, *, captured=False):
        from .browser.file_browser import FileBrowser
        from .browser_view import LocalFileBrowser
        self.app, self.entry = app, entry
        self.provider = entry.browser.search_provider
        live = getattr(entry.view, '_folder_screen', None)
        if (entry.kind == 'browser' and entry.source == 'Shared files'
                and live is not None and live.source == 'Local files'):
            # Back crosses from the managed collection into its shared parent.
            self.provider = app.file_provider_for(entry.source)
        owner = getattr(self.provider, 'provider', self.provider)
        self.private = entry.kind == 'remote-browser' or getattr(owner, 'private', False)
        self.client = getattr(app, 'cloud_client', None)
        self.generation = getattr(self.client, 'generation', None)
        browser_type = LocalFileBrowser if isinstance(entry.browser, LocalFileBrowser) else FileBrowser
        self.browser = browser_type(folder_visible=app.folder_path_visible, preview=False)
        self.browser.mode = entry.browser.mode
        self.status = self.browser.status_label('Opening folder…')
        parent = toga.Button('')
        header = self.browser.attach_location_header(self.status, parent)
        header.remove(parent)
        header.use_native_title()
        self.browser.search_button.enabled = False
        header.update_provider(entry.path, owner, name=entry.title)
        if entry.kind == 'remote-browser':
            source_header = entry.browser.location_bar
            remote, encrypted, unlocked, session_only = source_header._identity_key
            header.update(entry.path, remote=remote, encrypted=encrypted, unlocked=unlocked,
                          session_only=session_only, name=entry.title, provider=self.provider)
        self.view = toga.Box(children=[header, self.browser.scroll_container()],
                             style=Pack(direction=COLUMN, flex=1, margin=12))
        self.sidebar_snapshot = None
        frame = getattr(entry.view, '_workspace_frame', None)
        sidebar = getattr(frame, 'folder_master', None)
        if sidebar is not None and app.adaptive.wide:
            from toga.style.pack import ROW
            content = self.view
            content.style.margin = 0
            content.style.margin_left = 16
            left = toga.Box(style=Pack(width=sidebar.style.width, flex=0))
            self.view = toga.Box(children=[left, content], style=Pack(direction=ROW, flex=1, margin=12))
            self.sidebar_snapshot = native_snapshot(sidebar)
            if self.sidebar_snapshot is not None:
                left._impl.native.addSubview(self.sidebar_snapshot)
                self.sidebar_snapshot.frame = left._impl.native.bounds
        from ..ui.scroll_edges import fill_bottom
        fill_bottom(self.view, self.browser.native_list, self.browser._tile_scroll)
        self.task = None
        self.cancelled = Event()
        if captured:
            # Keep an actual list in the parent controller before the live
            # browser moves into its child. No disk/network refresh is needed.
            self.browser.search.on_change = None
            self.browser.search.value = entry.query
            self.browser.sort.value = entry.browser.sort.value
            self.browser.set_tree(entry.browser.tree)
            self.status.value = ''
        else:
            header.folder_location = None
            self.task = app.loop.create_task(self.prepare())

    async def prepare(self):
        owned = None
        release = None
        try:
            if self.cancelled.is_set():
                return
            if not hasattr(self.provider, 'list'):
                if self.entry.kind != 'remote-browser':
                    return
                from features.rclone.mobile.service import native_service
                from features.rclone.remote.access import NativeRemoteLocation
                self.provider = owned = native_service(self.client).remotes.open(
                    NativeRemoteLocation(self.entry.source, generation=self.generation))
            if hasattr(self.provider, 'acquire'):
                release = self.provider.acquire()
            worker = asyncio.create_task(asyncio.to_thread(
                self.provider.list, self.entry.path, cancelled=self.cancelled.is_set))
            try:
                rows = await asyncio.shield(worker)
            except asyncio.CancelledError:
                self.cancelled.set()
                await drain_worker(worker)
                raise
            if (self.cancelled.is_set() or not self.app.active_host or (self.private and (
                    self.client is not getattr(self.app, 'cloud_client', None)
                    or self.generation != getattr(self.client, 'generation', None)))):
                return
            self.browser.set_entries(self.provider, self.entry.path, rows)
            owned = None
            from services.documents.storage import display_path
            self.browser.location_bar.folder_location = display_path(self.provider, self.entry.path)
            self.status.value = ''
        except OperationCancelled:
            return
        except (OSError, ValueError, AttributeError):
            if not self.cancelled.is_set():
                self.status.value = 'Return to this folder to refresh.'
        finally:
            if release is not None:
                release()
            elif owned is not None:
                owned.close()

    def close(self):
        if self.cancelled.is_set():
            return
        self.cancelled.set()
        if self.sidebar_snapshot is not None:
            self.sidebar_snapshot.removeFromSuperview()
            self.sidebar_snapshot = None
        self.browser.stop()
        self.app.loop.create_task(self.browser.close())


def native_snapshot(panel):
    if not type(panel._impl).__module__.startswith('toga_iOS.'):
        return None
    native = panel._impl.native
    if native.bounds.size.width <= 0 or native.bounds.size.height <= 0:
        return None
    native.layoutIfNeeded()
    snapshot = native.snapshotViewAfterScreenUpdates(False)
    if snapshot is not None:
        snapshot.frame = native.bounds
        snapshot.autoresizingMask = 18  # flexible width and height
        snapshot.userInteractionEnabled = False
    return snapshot


def clear_snapshot(entry):
    if entry.snapshot is not None:
        entry.snapshot.removeFromSuperview()
        entry.snapshot = None


def record(app, view, browser, kind, source, path, navigate, *, root_title=''):
    """Publish only successfully loaded locations; failed listings keep the stack."""
    view._folder_screen = FolderScreen(view, browser, navigate, source, path, kind,
                                      base=getattr(view, '_folder_return_count', 0),
                                      scope=getattr(view, '_folder_scope', ''), root_title=root_title)
    routes = getattr(app, 'routes', None)
    if routes is None or not routes.apple or routes.folders.restoring:
        return
    destination = app.native_host.state.destination
    if destination in ('files', 'home') and view in routes.body(destination).children:
        routes.show(view, destination=destination, route=kind)


class FolderNavigation:
    def __init__(self, routes):
        self.routes = routes
        self.screens = {}
        self.restoring = 0
        self.task = None

    def capture_viewport(self, destination=None):
        destination = destination or self.routes.host.state.destination
        screens = self.routes.screens[destination]
        entry = self.screens.get((destination, screens[-1][0])) if screens else None
        if entry is None or entry.view not in screens[-1][1].children:
            return
        entry.query = entry.browser.search.value
        entry.selected = entry.browser.selected
        scroll = getattr(entry.browser, '_scroll', None)
        entry.scroll = scroll.vertical_position if scroll is not None else 0
        entry.scroll_mode = getattr(entry.browser, 'mode', 'List')

    def restore_viewport(self, destination, expected=None):
        screens = self.routes.screens[destination]
        if not screens or (expected is not None and screens[-1][0] != expected):
            return
        entry = self.screens.get((destination, screens[-1][0]))
        if entry is None or entry.view not in screens[-1][1].children:
            return
        scroll = getattr(entry.browser, '_scroll', None)
        # A file just closed from this folder is framed instead of restoring
        # the scroll offset captured when it opened.
        framed = getattr(entry.browser, 'apply_return_frame', lambda: False)()
        if scroll is not None and not framed:
            scroll.vertical_position = min(entry.restored_scroll, scroll.max_vertical_position)

    def capture(self):
        routes = self.routes
        destination = routes.host.state.destination
        screens = routes.screens[destination]
        entry = self.screens.get((destination, screens[-1][0])) if screens else None
        if entry is not None:
            clear_snapshot(entry)
            self.paint_canvas(destination)
            if not getattr(getattr(entry.browser, 'thumbnails', None), 'private', False):
                entry.snapshot = native_snapshot(screens[-1][1])
            entry.query = entry.browser.search.value
            entry.selected = entry.browser.selected
            scroll = getattr(entry.browser, '_scroll', None)
            entry.scroll = scroll.vertical_position if scroll is not None else 0
            entry.scroll_mode = getattr(entry.browser, 'mode', 'List')
            if getattr(entry.browser, 'tree', None) is not None:
                if entry.preview is not None:
                    entry.preview.close()
                entry.preview = FolderPreview(routes.app, entry, captured=True)

    def paint_canvas(self, destination=None, *, retire_snapshots=False):
        routes = self.routes
        if not routes.apple or not type(getattr(routes.app, '_impl', None)).__module__.startswith('toga_iOS.'):
            return
        from ..ui.appearance.surfaces import apple_color

        color = apple_color('window')
        adapter = routes.host.adapter
        # UIKit composites the tab controller, navigation controller, and
        # destination root during a pop. Any of them can show through at the
        # safe-area edge even when both folder panels have the right color.
        adapter.outer_navigation.view.backgroundColor = color
        adapter.controller.view.backgroundColor = color
        targets = (destination,) if destination is not None else ('home', 'files')
        for target in targets:
            adapter.navigation_for(target).view.backgroundColor = color
            container, _ = adapter.containers[routes.host.destinations.index(target)]
            container.native.backgroundColor = color
            root = routes.roots[target]._impl
            root._default_background_color = color
            root.native.backgroundColor = color
            for route, panel, pane in routes.screens[target]:
                entry = self.screens.get((target, route))
                if entry is None or pane is None:
                    continue
                panel._impl._default_background_color = color
                panel._impl.native.backgroundColor = color
                pane.native.backgroundColor = color
                if retire_snapshots:
                    clear_snapshot(entry)

    def prepare_transition(self, navigation, controller, animated):
        routes = self.routes
        if not animated or routes.changing or routes.host.changing:
            return
        destination = routes.host.adapter.destination_for_navigation(navigation)
        if destination not in ('home', 'files'):
            return
        if not any((destination, route) in self.screens for route, _, _ in routes.screens[destination]):
            return
        self.paint_canvas(destination)
        for route, panel, pane in routes.screens[destination]:
            if pane is not None and pane.controller == controller:
                entry = self.screens.get((destination, route))
                if entry is not None:
                    self.prepare_preview(entry, panel)
                break
        from commonUtils.ui.native.keyboard import native_value
        from ..ui.appearance.surfaces import apple_color
        color = apple_color('window')
        native_value(controller.view).backgroundColor = color
        coordinator = (native_value(navigation.transitionCoordinator)
                       or native_value(controller.transitionCoordinator))
        if coordinator is not None:
            native_value(coordinator.containerView).backgroundColor = color

    def prepare_preview(self, entry, panel):
        """Make the incoming folder agree with the live browser before Back."""
        preview = entry.preview
        if preview is None or preview.browser.mode == entry.browser.mode:
            return
        preview.browser.mode = entry.browser.mode
        if preview.browser.tree is not None:
            preview.browser.render()
            panel.refresh()
            preview.browser.vertical_position = entry.restored_scroll
        clear_snapshot(entry)

    def forget(self, destination, route):
        entry = self.screens.pop((destination, route), None)
        if entry is not None:
            clear_snapshot(entry)
            if entry.preview is not None:
                entry.preview.close()

    def invalidate_private(self):
        for entry in self.screens.values():
            if not entry.private:
                continue
            clear_snapshot(entry)
            if entry.preview is not None:
                entry.preview.close()
                entry.preview.status.value = 'Connection locked. Reopen this folder.'

    def present(self, info, destination):
        routes = self.routes
        if self.restoring and self.task is not None:
            self.task.cancel()
        # The browser has one native widget owner. Ancestor controllers retain
        # locations and receive that view when Back or an interactive pop lands.
        if info.view.parent is not None:
            info.view.parent.remove(info.view)
        locations = _folder_ancestry(info.source, info.path,
                                     getattr(info.view, '_folder_entry_location', (None, None)))
        desired = [FolderScreen(info.view, info.browser, info.navigate, source, path, info.kind,
                                base=info.base, scope=info.scope,
                                root_title=info.root_title if source == info.source else '')
                   for source, path in locations]
        screens = routes.screens[destination]
        keep = _retained_ancestry((entry.route for entry in desired), [route for route, _, _ in screens], info.base)
        if keep < len(screens):
            routes.trim(destination, keep)
        for entry in desired:
            self._mount_folder_screen(info, destination, entry)
        self._restore_folder_chrome(info, destination)

    def _mount_folder_screen(self, info, destination, entry):
        routes = self.routes
        route = entry.route
        tip = (entry.source, entry.path) == (info.source, info.path)
        key = destination, route
        if tip:
            self.forget(destination, route)
        retained = self.screens.setdefault(key, entry)
        if retained is not entry:
            retained.view, retained.browser, retained.navigate = info.view, info.browser, info.navigate
            retained.root_title = entry.root_title

        panel = next((panel for current, panel, _ in routes.screens[destination] if current == route), None)
        if panel is not None:
            if tip:
                Routes.show(routes, info.view, destination=destination, route=route, title=entry.title)
            elif retained.preview is not None and not panel.children:
                panel.add(retained.preview.view)
                panel.refresh()
                retained.preview.browser.vertical_position = retained.restored_scroll
            return

        if tip:
            view = info.view
        elif hasattr(info.browser, 'search_provider'):
            retained.preview = FolderPreview(routes.app, retained)
            view = retained.preview.view
        else:
            view = toga.Box(children=[toga.Label('Opening folder…')], style=Pack(flex=1))
        # The previous item supplies UIKit's Back button for this folder.
        # Keep the native chevron and pop gestures without breadcrumb text.
        if type(getattr(routes.app, '_impl', None)).__module__.startswith('toga_iOS.'):
            from rubicon.objc import SEL
            previous = routes.host.adapter.content_controller(destination).navigationItem
            if previous.respondsToSelector(SEL('setBackButtonDisplayMode:')):
                previous.backButtonDisplayMode = 2  # UINavigationItemBackButtonDisplayModeMinimal
        Routes.show(routes, view, destination=destination, route=route, title=entry.title)

    def _restore_folder_chrome(self, info, destination):
        routes = self.routes
        self.paint_canvas(destination)
        for route, panel, _ in routes.screens[destination]:
            retained = self.screens.get((destination, route))
            if retained is not None and retained.snapshot is not None:
                if (retained.source, retained.path) != (info.source, info.path):
                    panel._impl.native.addSubview(retained.snapshot)
                else:
                    clear_snapshot(retained)
        from .folder_title import mount
        for route, _, container in routes.screens[destination]:
            retained = self.screens.get((destination, route))
            if retained is None or container is None:
                continue
            browser = (retained.preview.browser if retained.preview is not None
                       and (retained.source, retained.path) != (info.source, info.path) else retained.browser)
            header = getattr(browser, 'location_bar', None)
            if header is not None:
                title = retained.title
                mount(header, container.controller, title)
        header = getattr(info.browser, 'location_bar', None)
        if header is not None:
            if header.parent_button in header.children:
                header.remove(header.parent_button)
            native_title = getattr(header, 'use_native_title', None)
            if native_title is not None:
                native_title()

    def restore(self, destination):
        routes = self.routes
        screens = routes.screens[destination]
        routes.flush_return_selection(destination)
        if not screens:
            return
        entry = self.screens.get((destination, screens[-1][0]))
        if entry is None:
            return
        entry.selected = None

        def mount_live_header():
            header = getattr(entry.browser, 'location_bar', None)
            container = screens[-1][2]
            if header is not None and container is not None:
                from .folder_title import mount
                mount(header, container.controller, entry.title)
        if entry.view in screens[-1][1].children:
            mount_live_header()
            self.restore_viewport(destination)
            if routes.host.state.destination == destination:
                from .browser.mounted import schedule_visible_file_browser_refresh
                schedule_visible_file_browser_refresh(routes.app)
            return
        if self.task is not None and not self.task.done():
            self.task.cancel()
        panel = screens[-1][1]
        self.prepare_preview(entry, panel)
        # Keep the retained parent preview visible throughout the transition
        # and the fresh listing; never replace it with an empty controller.
        loading = toga.Label('Opening folder…')
        expected = screens[-1][0]

        async def load():
            self.restoring += 1
            try:
                entry.browser.search.value = ''
                opened = await entry.navigate((entry.source, entry.path))
                if (not routes.app.active_host or not screens or screens[-1][0] != expected):
                    return
                if opened is False:
                    clear_snapshot(entry)
                    for child in list(panel.children):
                        panel.remove(child)
                    loading.text = 'Could not open folder. Go Back and try again.'
                    panel.add(loading)
                    return
                if entry.view.parent is not None:
                    entry.view.parent.remove(entry.view)
                entry.browser.search.value = entry.query
                entry.browser.clear_selection()
                for child in list(panel.children):
                    panel.remove(child)
                panel.add(entry.view)
                clear_snapshot(entry)
                if routes.host.state.destination == destination:
                    routes.render(destination)
                mount_live_header()
                self.restore_viewport(destination, expected)
            except (OSError, ValueError, KeyError):
                clear_snapshot(entry)
                for child in list(panel.children):
                    panel.remove(child)
                panel.add(loading)
                loading.text = 'Could not open folder. Go Back and try again.'
            finally:
                self.restoring -= 1
        self.task = routes.app.loop.create_task(load())
