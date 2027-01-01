"""Destination-owned drawers and adaptive document panes over native routes.

The native tab and Back stacks stay authoritative. A pane moves existing widget
owners rather than copying editor buffers or mounting a widget twice.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from typing import NamedTuple
import weakref

import toga
from services.skins.profile import Profile
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN
from ..ui.appearance.controls import list_button
from .layout.adaptive_workspace import AdaptiveWorkspace
from ..files.drawer import FileDrawer, detach
from ..ui.fold_layout import Division
from .workspace_policy import WorkspaceSelection, session_view
from .workspace_frame import WorkspaceFrame
from .navigation_bar_items import mount_native_menu, sync_reader_toolbar


class _WorkspaceLayout(NamedTuple):
    frame_id: int
    wide: bool
    window_width: float
    pinned: str | None
    open_menus: tuple
    frame_width: float
    fold: Division | None
    foldable: bool
    stacked_height: float | None
    content_width: float
    eink_preference: str | None


class WorkspaceNavigation(AdaptiveWorkspace):
    def __init__(self, app):
        super().__init__(app)
        self.frames = weakref.WeakSet()
        self.browsers = {}
        self.menu_open = dict(files=False, documents=False)
        self.selection = WorkspaceSelection()
        self.rendering = False
        self.last_layout = None
        self._pending_destination_bar = None
        self._deferred_render = None

    @property
    def pinned(self):
        return self.selection.pinned

    @pinned.setter
    def pinned(self, value):
        self.selection.pinned = value

    def install(self):
        # Both Apple and Android use the same measured content split, inside
        # their existing native navigation controller, including compact Back.
        self.render()

    @property
    def layout_pending(self):
        return self._deferred_render is not None or self._pending_destination_bar is not None

    def schedule_render(self):
        """Render a native-only route change unless the route already rendered."""
        if self._deferred_render is None:
            self._deferred_render = self.app.loop.call_soon(self._render_deferred)

    def _render_deferred(self):
        self._deferred_render = None
        if getattr(self.app, 'active_host', True):
            self.render()

    def _cancel_deferred_render(self):
        if self._deferred_render is not None:
            self._deferred_render.cancel()
            self._deferred_render = None

    def update_destination_bar(self, destination):
        host = self.app.native_host
        adapter = host.adapter
        if adapter is None or not hasattr(adapter, 'navigation') or host.state.destination != destination:
            return
        # Changing bar visibility forces UIKit layout. Let the route finish
        # mounting its new controller and views before laying out the bar.
        if self._pending_destination_bar is None:
            self.app.loop.call_soon(self._flush_destination_bar)
        self._pending_destination_bar = adapter, destination

    def _flush_destination_bar(self):
        pending, self._pending_destination_bar = self._pending_destination_bar, None
        if pending is None:
            return
        adapter, destination = pending
        host = self.app.native_host
        if host.adapter is adapter and host.state.destination == destination:
            self.sync_destination_bar(destination)

    def sync_destination_bar(self, destination):
        """Reclaim title-only root bars after the screen mounts its actions."""
        adapter = self.app.native_host.adapter
        if (adapter is None or not hasattr(adapter, 'navigation')
                or getattr(self.app, '_reader_chrome_hidden', False)):
            return
        navigation = adapter.navigation_for(destination)
        if (destination == 'settings'
                and getattr(self.app.routes, 'settings_return_navigation', None) == navigation):
            return
        if destination == 'files' and getattr(self.app.routes, 'workspace_return', None) is not None:
            return
        controller = adapter.content_controller(destination)
        item = controller.navigationItem
        body = self.app.routes.body(destination)
        view = body.children[0] if body is not None and body.children else None
        nested = (bool(self.app.routes.screens[destination])
                  or len(list(navigation.viewControllers)) > 1)
        if not nested and not hasattr(view, '_native_reader_buttons') and getattr(item, 'title', None):
            # The shared root header owns the destination title.
            item.title = ''
        if getattr(view, '_reader_top_band_state', None) is not None or getattr(view, '_neural_view_canvas', False):
            if not bool(navigation.isNavigationBarHidden()):
                navigation.setNavigationBarHidden(True, animated=False)
            return
        if not self.app.routes.screens[destination] and hasattr(view, '_destination_actions'):
            heading = getattr(view, '_destination_heading_state', None)
            hidden = not (heading and heading['native_actions'] and view._ios_toolbar_buttons())
            if bool(navigation.isNavigationBarHidden()) != hidden:
                navigation.setNavigationBarHidden(hidden, animated=False)
            return
        # Include both legacy item arrays and modern grouped/overflow actions.
        # Disabled actions still need their toolbar, as do native More/Back routes.
        actions = any(list(getattr(item, name, None) or ()) for name in (
            'leftBarButtonItems', 'rightBarButtonItems', 'leadingItemGroups', 'trailingItemGroups'))
        actions = actions or any(getattr(item, name, None) is not None for name in (
            'pinnedTrailingGroup', 'additionalOverflowItems'))
        close = getattr(view, '_reader_close_button', None)
        inline_close = close is not None and close in getattr(view, '_document_title_controls', ())
        if inline_close:
            from .document_title_bar import side_title_header
            inline_close = side_title_header(view) is not None
        hidden = not (actions or getattr(item, 'prompt', None) or (nested and not inline_close))
        if bool(navigation.isNavigationBarHidden()) != hidden:
            navigation.setNavigationBarHidden(hidden, animated=False)
        if destination == 'settings' and nested and body is not None and body.children:
            from ..settings.titles import sync_route_title
            sync_route_title(body.children[-1], navigation, controller)

    def uninstall(self):
        self._pending_destination_bar = None
        self._cancel_deferred_render()
        columns = getattr(self, 'file_columns', None)
        if columns is not None:
            columns.close()
            self.file_columns = None
        for frame in list(self.frames):
            frame.restore()
        self.last_layout = None

    def width(self):
        window = getattr(self.app, '_main_window', None)
        return window.size.width if window is not None else 0

    def content_width(self, destination, *, margin=24, full=False):
        """Measure the native allocation or its visible Settings detail pane."""
        available = self.width()
        adapter = self.app.native_host.adapter
        if adapter is not None and hasattr(adapter, 'navigation'):
            index = self.app.native_host.destinations.index(destination)
            columns = getattr(self, 'file_columns', None)
            native = (columns.controller.view if destination == 'files' and columns is not None
                      else adapter.navigation[index].view)
            bounds, insets = native.bounds.size, native.safeAreaInsets
            if bounds.width > 0:
                rail = getattr(adapter, 'destination_rail', None)
                left, right = (rail.content_insets(native) if rail is not None and rail.active
                               else (insets.left, insets.right))
                available = float(bounds.width - left - right)
        elif (adapter is not None and getattr(adapter, 'mode', None) == 'rail'
              and adapter.impl.native_navigationview.getVisibility() != 8):
            density = self.app._impl.native.getResources().getDisplayMetrics().density
            available -= float(adapter.impl.native_navigationview.getWidth()) / density
        if not full and destination == 'settings':
            settings = getattr(self.app, 'settings_navigation', None)
            if settings is not None and self.app.routes.screens['settings']:
                available = min(available, settings.detail_width)
        return max(1, int(available) - margin)

    def prepare(self, view, destination, route=None, root=False):
        if destination == 'files' and not root and self.app.routes.apple:
            from ..reading.reader_lifecycle import document_route, document_view
            if document_route(route) or document_view(view):
                from ..app.destination_header import detach_workspace_heading
                detach_workspace_heading(self.app)
        # A retained session can be opened from another tab. Unwrap its old
        # workspace chrome before applying the new destination's presentation.
        frame = getattr(view, '_workspace_frame', None)
        if frame is not None and frame.destination != destination:
            frame.restore()
            detach(frame.menu)
            if hasattr(frame, 'pair'):
                detach(frame.pair)
            detach(frame.row)
            if frame.compact_toolbar is None:
                detach(frame.header)
            for child in list(frame.main.children):
                frame.main.remove(child)
                view.add(child)
            self.frames.discard(frame)
            del view._workspace_frame
        for frame in list(self.frames):
            frame.restore()
        self.last_layout = None
        if (getattr(view, '_workspace_menu', False)
                and getattr(view, '_workspace_menu_destination', None) != destination):
            detach(view._workspace_menu_button)
            del view._workspace_menu_button
            view._workspace_menu = False
        if destination not in ('files', 'documents'):
            if root:
                from ..app.destination_header import prepare
                view = prepare(self.app, view, destination)
            return view
        if root and (isinstance(view, toga.ScrollContainer) or getattr(view, '_hub_sections', False)):
            original = view
            view = toga.Box(children=[original], style=Pack(direction=COLUMN, flex=1))
            # Keep the overview's content available to its existing callers.
            view.content = original.content
        # Focused prompts and reader controls retain their own layout. Main
        # workspaces and each editor get a permanent top-left drawer control.
        eligible = (isinstance(view, toga.Box) and not getattr(view, '_reading_frame', False)
                    and not getattr(view, '_hub_sections', False)
                    and not getattr(view, '_standalone_markdown', False) and
                    not getattr(view, '_documents_overview', False) and
                    not getattr(view, '_documents_browser', False) and
                    (root or route in ('editor', 'browser', 'remote-browser', 'workspace-status', 'workspace-browser')
                     or (route or '').startswith('private:')))
        if eligible and not hasattr(view, '_workspace_frame'):
            view._workspace_frame = WorkspaceFrame(self, view, destination)
            self.frames.add(view._workspace_frame)
        if eligible and destination == 'files':
            view._workspace_frame.folder_root = root
            view._workspace_frame.folder_detail = not root and route in ('browser', 'remote-browser', 'workspace-status', 'workspace-browser')
        menu = getattr(view, '_workspace_menu_button', None)
        if (menu is not None and self.app.routes.apple
                and menu not in getattr(view, '_document_title_controls', ())):
            detach(menu)
        if root:
            from ..app.destination_header import prepare
            view = prepare(self.app, view, destination)
        return view

    def browser(self, destination):
        if destination not in self.browsers:
            self.browsers[destination] = FileDrawer(self, destination)
        return self.browsers[destination]

    def toggle(self, destination):
        # Revealing a menu retains the editor and its draft; file-opening
        # commands keep their own checkpoint guards.
        self.app.mark_navigation()
        self.menu_open[destination] = not self.menu_open[destination]
        drawer = self.browser(destination) if self.menu_open[destination] else None
        self.render(preserve_drawer=True)
        if drawer is not None:
            drawer.extensions = None
            drawer.schedule_refresh()

    def show_browser(self, destination):
        body = self.app.routes.body(destination)
        view = body.children[0] if body.children else None
        if getattr(view, '_workspace_frame', None) is not None:
            self.toggle(destination)
            return
        # Immersive readers and focused prompts keep their existing route.
        drawer = self.browser(destination)
        if destination == 'home':
            self.app.loop.create_task(drawer.show_main_browser(drawer.storage.value,
                folder=drawer.folder, provider=drawer.provider))
            return
        detach(drawer.widget)
        box = toga.Box(children=[toga.Button('Close file browser', on_press=lambda widget, **kw:
            self.app.routes.back(), style=Pack(height=BUTTON_HEIGHT)), drawer.widget],
            style=Pack(direction=COLUMN, flex=1, margin=12))
        self.app.show_view(box, destination=destination, route='workspace-browser', title='Browse files')
        drawer.schedule_refresh()

    def session_view(self, key):
        return session_view(self.app, key)

    def focus_session(self, key):
        current = self.app.workspace.active
        self.selection.focus(key, current, self.session_view)

    def show_pair_picker(self, widget=None, **kwargs):
        current = self.app.workspace.active
        if self.width() < 640 or self.session_view(current) is None or not self.app.checkpoint():
            return
        box = toga.Box(style=Pack(direction=COLUMN, margin=16))
        box.add(toga.Label('Open beside this document', style=Pack(font_size=20, margin_bottom=12)))
        for key in self.selection.candidates(self.app.workspace.sessions, current, self.session_view):
            session = self.app.workspace.sessions[key]
            title = self.app.session_summary(session)[0]
            def choose(widget=None, selected=key, **kw):
                self.pinned = current
                self.menu_open['documents'] = False
                self.app.session_opener(selected)()
            box.add(list_button(toga.Button(title, on_press=choose, style=Pack(height=BUTTON_HEIGHT))))
        if len(box.children) == 1:
            box.add(toga.Label('Open another text or Markdown file first.'))
        def browse(widget=None, **kwargs):
            self.pinned = current
            self.app.session_opener(current)()
            self.show_browser('documents')
        box.add(toga.Button('Browse for another file…', on_press=browse, style=Pack(height=BUTTON_HEIGHT)))
        box.add(toga.Button('Use one document', on_press=self.unpin, style=Pack(height=BUTTON_HEIGHT)))
        self.app.show_view(toga.ScrollContainer(horizontal=False, content=box, style=Pack(flex=1)),
                           destination='documents', route='pair-document', title='Two documents')

    def unpin(self, widget=None, **kwargs):
        self.pinned = None
        self.app.routes.back()
        self.render()

    def render(self, destination=None, *, preserve_drawer=False):
        if self.rendering:
            return
        if destination is None or destination == self.app.native_host.state.destination:
            self._cancel_deferred_render()
        self.rendering = True
        try:
            self._sync_native_allocation(destination)
            self.layout_width = self.width()
            self.wide = self.layout_width >= 640
            from ..ui.action_menu import refresh_document_menus
            refresh_document_menus(self.app)
            self.selection.retire_unavailable(self.session_view)
            target = destination or self.app.native_host.state.destination
            body = self.app.routes.body(target)
            # Settings child routes keep the original page after the category pane.
            view = body.children[-1 if target == 'settings' else 0] if body.children else None
            frame = getattr(view, '_workspace_frame', None)
            fold, foldable = self._measure_workspace(frame)
            self._mount_workspace(frame, fold, foldable)
            self._refresh_workspace_chrome(body, view, frame, destination)
        finally:
            self.rendering = False

    def _sync_native_allocation(self, destination):
        adapter = self.app.native_host.adapter
        if (adapter is not None and type(self.app._impl).__module__.startswith('toga_android.')
                and adapter.impl.native.getWidth() > 0):
            # Retained Android roots can keep an old content minimum after
            # changing tabs. Use the actual allocation, including rail space.
            pixels = adapter.impl.native.getWidth()
            if adapter.mode == 'rail' and adapter.impl.native_navigationview.getVisibility() != 8:
                pixels -= adapter.impl.native_navigationview.getWidth()
            width = adapter.impl.scale_out(pixels)
            key = destination or self.app.native_host.state.destination
            for panel in (self.app.native_host.bodies[key], self.app.routes.body(key)):
                if panel.style.width != width:
                    panel.style.width = width
        rail = getattr(adapter, 'destination_rail', None)
        if rail is not None:
            rail.layout()

    def _measure_workspace(self, frame):
        from ..ui.fold_layout import division, has_fold
        fold = division(self.app, frame.row) if frame is not None else None
        foldable = has_fold(self.app, frame.row) if frame is not None else False
        self.wide = self.wide or fold is not None
        if frame is not None and frame.destination == 'files':
            minimum = 516 if Profile.mobile(self.app.preferences.values).high_contrast else 640
            from ..ui.fold_layout import browser_columns
            self.wide = browser_columns(self.content_width('files', margin=0),
                self.app.main_window.size.height, minimum=minimum, fold=fold,
                allow_portrait=minimum == 516)
        return fold, foldable

    def _mount_workspace(self, frame, fold, foldable):
        from ..platform.ios.workspace_columns import sync
        sync(self)
        from ..workspaces.folder_actions import reflow_folder_notice
        reflow_folder_notice(self.app)
        # Only stacked panes allocate explicit heights. Keyboard/search
        # height changes must not unmount a side-by-side browser: UIKit
        # resigns its search field's first responder when it is detached.
        split_height = frame.row.layout.content_height if fold is not None and not fold.vertical else None
        layout = _WorkspaceLayout(
            id(frame), self.wide, self.layout_width, self.pinned,
            tuple(self.menu_open.items()), frame.row.layout.content_width if frame else 0,
            fold, foldable, split_height, self.content_width(frame.destination) if frame else 0,
            Profile.mobile(self.app.preferences.values).high_contrast,
        )
        if layout != self.last_layout:
            if frame is None or not frame.reflow_split():
                transition = frame.begin_transition() if frame is not None else None
                for item in list(self.frames):
                    item.restore()
                if frame is not None:
                    frame.render()
                    frame.finish_transition(transition)
            self.last_layout = layout

    def _refresh_workspace_chrome(self, body, view, frame, destination):
        if hasattr(self.app, 'documents_sections'):
            self.app.reflow_documents_hub()
        if view is not None:
            self.app.refresh_reader_exit(view)
        if frame is not None:
            frame.sync_native_header()
        elif view is not None and self.app.routes.apple:
            menu = getattr(view, '_workspace_menu_button', None)
            if menu is not None and not hasattr(view, '_native_reader_buttons'):
                mount_native_menu(self.app, menu, destination or self.app.native_host.state.destination)
        from ..reading.reader_chrome import sync_comic_chrome
        sync_comic_chrome(self.app, body, destination=destination)
        if view is not None:
            # Fullscreen restoration can restore the old ActionBar visibility.
            # The incoming route owns the final document-bar state.
            sync_reader_toolbar(self.app, view, destination or self.app.native_host.state.destination)
            from ..app.destination_header import refresh as refresh_root_actions
            refresh_root_actions(self.app, view)
            from ..app.destination_header import sync_native_host
            sync_native_host(self.app, view, destination or self.app.native_host.state.destination)
            from ..platform.ios.toolbar import sync_screen
            sync_screen(self.app, view, destination or self.app.native_host.state.destination)
        if hasattr(self.app, 'render_chat_workspace'):
            self.app.render_chat_workspace()
        self.update_destination_bar(destination or self.app.native_host.state.destination)
        if hasattr(self.app, 'home_sections'):
            self.app.reflow_home()
        from ..ui.appearance.navigation_clearance import reserve_navigation
        reserve_navigation(self.app)
        from ..workspaces.transfer_status import refresh as refresh_sync_status
        refresh_sync_status(self.app, destination)
        dismiss = getattr(view, '_workspace_status_dismiss', None)
        if dismiss is not None:
            self.app.loop.call_soon(dismiss)
        transfer = getattr(view, '_transfer_surface', None)
        if transfer is not None:
            transfer.queue_send()
        status = getattr(view, '_workspace_status_label', None)
        native = transfer.native_fallback if transfer is not None else None
        if status is not None:
            target = destination or self.app.native_host.state.destination
            width = self.content_width(target, margin=0)
            columns = getattr(self, 'file_columns', None)
            if target == 'files' and columns is not None:
                width = float(columns.navigation.view.bounds.size.width) or width
            from commonUtils.ui.native.forms import fit_text
            detail_width = frame.main.style.width if frame is not None else None
            fit_text(status, (detail_width if isinstance(detail_width, (int, float)) else width) - 32)
        if native is not None:
            native.reflow_surface()
        from ..files.browser.mounted import sync_browser_population
        sync_browser_population(self.app, body)

    def diagnostics(self):
        destination = self.app.native_host.state.destination
        opened = self.menu_open.get(destination, False)
        paired = self.wide and destination == 'documents' and self.pinned is not None and not opened
        return dict(layout='two-documents' if paired else 'browser-detail' if self.wide and opened else 'compact',
                    width=self.layout_width, drawer_open=opened, pinned_session=self.pinned)


