"""Logistics reader gestures and Back policy over destination-local routes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import inspect
import weakref

import toga

from commonUtils.ui.native.keyboard import native_value
from commonUtils.ui.native.multi_pane import layout_now
from commonUtils.ui.native.routes import Routes


_settings_route_delegate = None


def settings_route_delegate():
    """Project the Settings root bar while UIKit is still animating Back."""
    global _settings_route_delegate
    if _settings_route_delegate is None:
        from ctypes import c_bool
        from commonUtils.ui.native.routes import apple_delegate
        from rubicon.objc import objc_id, objc_method, send_super

        class LogisticsRouteDelegate(apple_delegate()):
            @objc_method
            def navigationController_willShowViewController_animated_(self, navigation, controller, animated: bool) -> None:
                send_super(__class__, self, 'navigationController:willShowViewController:animated:',
                           navigation, controller, animated, restype=None, argtypes=[objc_id, objc_id, c_bool])
                owner = self.owner
                if owner is not None:
                    owner.prepare_settings_return(navigation, controller, animated)
                    owner.prepare_settings_sidebar(navigation, controller, animated)
                    owner.paint_transition(navigation, controller, animated)
                    owner.folders.prepare_transition(navigation, controller, animated)
                    owner.prepare_workspace_return(navigation, controller, animated)

        _settings_route_delegate = LogisticsRouteDelegate
    return _settings_route_delegate


def contains(root, widget):
    if widget is None:
        return False
    if root is widget:
        return True
    if isinstance(root, toga.ScrollContainer) and root.content is not None:
        return contains(root.content, widget)
    return any(contains(child, widget) for child in root.children)


def panel_back(root):
    """Find the Back action of an active panel with its own drill-down."""
    action = getattr(root, '_panel_back', None)
    if action is not None:
        return action
    for child in reversed(list(root.children)):
        action = panel_back(child)
        if action is not None:
            return action
    return None


def dismiss_scoped_form(app, view):
    """Return from an active form to the retained screen below it."""
    adaptive = app.adaptive
    if adaptive.detail_routes and contains(adaptive.detail_routes[-1][1], view):
        adaptive.trim_details(len(adaptive.detail_routes) - 1)
        if adaptive.detail_routes:
            app.body = adaptive.detail_routes[-1][1]
            app.route_changed(app.body)
        else:
            adaptive.show_list()
        return True
    if contains(app.routes.body(), view):
        return app.routes.back()
    return False


class MobileRoutes(Routes):
    def __init__(self, app, *args, **kwargs):
        self.app = app
        self.back_task = None
        self._retired = False
        self._installation = object()
        self.origins = {}
        self._selection_returns = {}
        self.settings_return_navigation = None
        self.workspace_return = None
        from ..files.folder_navigation import FolderNavigation
        self.folders = FolderNavigation(self)
        super().__init__(*args, **kwargs)
        for panel in self.roots.values():
            panel._route_scroll_panel = True

    def uninstall(self):
        if not self._retired:
            for screens in self.screens.values():
                for _, panel, _ in reversed(screens):
                    for child in tuple(panel.children):
                        retire = getattr(child, '_retire_search_route', None)
                        if retire is not None:
                            retire()
                        drawer = getattr(child, '_document_library_drawer', None)
                        if drawer is not None:
                            drawer.retire_library()
            self._retired = True
            self.settings_return_navigation = None
            self.workspace_return = None
            self.retire_credential_import()
            task, self.back_task = self.back_task, None
            if (task is not None and not task.done()
                    and not (isinstance(task, asyncio.Task) and task.cancelling())):
                # Cancel once: a repeated native cleanup must not interrupt a
                # feature callback that is still draining its worker in finally.
                task.cancel()
        volume = getattr(self, 'volume_pages', None)
        if volume is not None:
            volume.dispose()
            self.volume_pages = None
        task = self.folders.task
        if task is not None and not task.done():
            task.cancel()
        for destination, route in list(self.folders.screens):
            self.folders.forget(destination, route)
        super().uninstall()

    def show(self, view, *, destination=None, route=None, title='', root=False):
        # Preview and Edit are modes of the retained document screen.
        route = 'editor' if route == 'preview' else route
        origin = self.host.state.destination
        target = destination or origin
        if root and target == 'files':
            for name in ('file_browser', 'remote_browser'):
                browser = getattr(self.app, name, None)
                if browser is not None:
                    browser.document_reveal_return = None
        folder = getattr(view, '_folder_screen', None)
        if self.apple and target in ('files', 'home') and not root and folder is not None and route in ('browser', 'remote-browser', 'workspace-browser'):
            self.folders.present(folder, target)
            return
        if self.apple and not root:
            # Capture before removing a loading route. Replacing that route
            # must not overwrite the folder's original retained viewport.
            self.folders.capture_viewport(target)
        screens = self.screens[target]
        previous_library = None
        if route == 'document-library-folder':
            for name, panel, _ in screens:
                if name == route and panel.children[0] is not view:
                    previous_library = panel.children[0]._document_library_drawer
                    break
        if screens and screens[-1][0].startswith('file-loading:'):
            # The ready reader replaces its loading route. Back goes straight
            # to the retained Home, Documents or workspace screen.
            self.trim(target, len(screens) - 1)
        self.retire_other_presentations(view, target, route)
        top = screens[-1] if screens else None
        if origin == target == 'settings' and self.apple and not root and top is None:
            self.app.settings_navigation.remember_sidebar_top()
        super().show(view, destination=destination, route=route, title=title, root=root)
        if target == 'settings' and not root and screens and screens[-1] is not top:
            self.settle_settings_push()
        if previous_library is not None:
            previous_library.retire_library()
        if (not root and route is not None and target != origin
                and route not in ('browser', 'remote-browser', 'workspace-status', 'workspace-browser',
                                  'document-library-folder')):
            # Opening a file/help page is a navigation action. Merely selecting
            # another tab does not call show and must not create this return edge.
            self.origins[target, route] = origin

    def retire_other_presentations(self, view, target, route):
        presentations = [view]
        owner = getattr(self.app, 'editor_view', None)
        if route == 'editor' and owner is not None:
            modes = [getattr(owner, 'document_view', None), getattr(owner, 'preview_box', None)]
            if view in modes:
                presentations = [mode for mode in modes if mode is not None]
        # Session widgets have one native parent. Moving a retained document
        # between tabs retires its old presentation, preserving the screens
        # underneath rather than leaving an empty route behind.
        for previous, screens in self.screens.items():
            if previous == target:
                continue
            index = next((index for index, (_, panel, _) in enumerate(screens)
                          if any(mode in panel.children for mode in presentations)), None)
            if index is not None:
                self.trim(previous, index)
                if view.parent is not None:
                    view.parent.remove(view)
                self.render(previous)
        # iOS Documents keeps readers in a separate secondary stack. Retire
        # that presentation too before moving its widget to another tab.
        if target != 'documents':
            details = getattr(self.app.adaptive, 'detail_routes', ())
            index = next((i for i, (_, panel, _) in enumerate(details)
                          if any(mode in panel.children for mode in presentations)), None)
            if index is not None:
                self.app.adaptive.trim_details(index)
                if view.parent is not None:
                    view.parent.remove(view)

    def retire_destination_picker(self, destination):
        """Retire an earlier form without losing folders opened above it."""
        screens = self.screens[destination]
        removed = [screen for screen in screens if screen[0] == 'text-destination']
        if not removed:
            return
        retained = [screen for screen in screens if screen[0] != 'text-destination']
        changing = self.changing
        self.changing = True
        try:
            if self.apple:
                adapter = self.host.adapter
                root = adapter.containers[self.host.destinations.index(destination)][1]
                adapter.navigation_for(destination).setViewControllers(
                    [root, *(pane.controller for _, _, pane in retained)], animated=False)
            screens[:] = retained
            self.host.state.routes[destination] = [route for route, _, _ in retained]
            for _, _, pane in removed:
                if pane is not None:
                    self.host.adapter.release_pane(pane)
        finally:
            self.changing = changing
        self.origins.pop((destination, 'text-destination'), None)
        self.folders.forget(destination, 'text-destination')
        if any(self._selection_returns.get(destination) is panel for _, panel, _ in removed):
            self._selection_returns[destination] = self.body(destination)
        self.render(destination)

    def trim(self, destination, count, *, native=True):
        search_retirements = [child._retire_search_route
            for _, panel, _ in self.screens[destination][count:]
            for child in panel.children if hasattr(child, '_retire_search_route')]
        library_retirements = [child._document_library_drawer
            for _, panel, _ in self.screens[destination][count:]
            for child in panel.children if hasattr(child, '_document_library_drawer')]
        self.retire_notes_routes(self.screens[destination][count:])
        removed = [screen[0] for screen in self.screens[destination][count:]]
        if {'import-credentials', 'import-credentials-password'}.intersection(removed):
            self.retire_credential_import()
        if any(route in ('browser', 'remote-browser', 'workspace-browser')
               or route.startswith(('folder:', 'notes-library:')) for route in removed):
            # A retained browser may reopen the same folder after Back. Its
            # Notes choice belongs to the visit, not the browser's lifetime.
            for name in ('file_browser', 'remote_browser'):
                browser = getattr(self.app, name, None)
                if browser is not None:
                    browser._notes_location = None
        super().trim(destination, count, native=native)
        for retire in search_retirements:
            retire()
        for drawer in library_retirements:
            drawer.retire_library()
        for route in removed:
            self.origins.pop((destination, route), None)
            self.folders.forget(destination, route)
        if removed:
            self._selection_returns[destination] = self.body(destination)
            self.reveal(destination)

    def reveal(self, destination):
        """Let the page Back returned to refresh itself (``_on_revealed``)."""
        screens = self.screens[destination]
        if not screens:
            return
        hooks = [child._on_revealed for child in screens[-1][1].children if callable(getattr(child, '_on_revealed', None))]
        if not hooks:
            return
        import asyncio

        def run():
            if self._retired or not self.screens[destination] or self.screens[destination][-1] is not screens[-1]:
                return
            for hook in hooks:
                hook()
        try:
            asyncio.get_running_loop().call_soon(run)
        except RuntimeError:
            run()

    def retire_notes_routes(self, routes):
        library = getattr(self.app, 'notes_library_browser', None)
        if library is None:
            return
        action = getattr(library, 'file_action_view', None)
        chooser = getattr(library, 'folder_chooser', None)
        library_view = getattr(library, 'view', None)
        if any(contains(panel, action) or contains(panel, library_view) for _, panel, _ in routes):
            library.clear_file_action()
        elif chooser is not None and any(contains(panel, chooser.view) for _, panel, _ in routes):
            library.clear_folder_chooser()

    def retire_credential_import(self):
        owner = self.app.__dict__.get('_cloud_controller')
        if owner is not None:
            owner.credential_workflow.cancel_import()

    def render(self, destination):
        self.body(destination)._route_scroll_panel = True
        super().render(destination)
        self.flush_return_selection(destination)

    def flush_return_selection(self, destination):
        panel = self._selection_returns.pop(destination, None)
        if panel is self.body(destination):
            self.clear_return_selection(destination)

    def clear_return_selection(self, destination):
        """A returned screen keeps its viewport but starts without a selection."""
        self.clear_view_selection(self.body(destination))

    @staticmethod
    def clear_view_selection(view):
        """Clear only transient selections explicitly owned by this subtree."""
        def clear(view):
            callback = getattr(view, '_clear_return_selection', None)
            if callback is not None:
                callback()
                return
            if isinstance(view, toga.ScrollContainer) and view.content is not None:
                clear(view.content)
            else:
                for child in view.children:
                    clear(child)
        clear(view)

    def return_to(self, destination):
        if self.app.select_destination(destination) is not False:
            self.host.activate(destination)
            adaptive = self.app.adaptive
            if (destination == 'documents' and adaptive.split is not None
                    and adaptive.in_detail and adaptive.detail_routes):
                self.app.route_changed(adaptive.detail_routes[-1][1])
            else:
                self.render(destination)

    def back(self):
        if self._retired:
            return False
        body = self.body()
        if (action := panel_back(body)) is not None:
            return self.invoke_back(action) if self.guard() else True
        scene_browser = getattr(self.app, '_scene_browser', None)
        if scene_browser is not None and contains(body, scene_browser.browser.widget):
            action = scene_browser.browser.back_action()
            if action is not None:
                return self.invoke_back(action)
        search = next((getattr(child, '_search_route', None) for child in body.children
                       if hasattr(child, '_search_route')), None)
        if search is not None:
            search.close()
            return True
        for child in body.children:
            folder = getattr(child, '_search_folder', None)
            if folder is not None and folder.on_check_entry is not None:
                return self.invoke_back(folder.back_action())
        browser = getattr(self.app, 'file_browser', None)
        if (browser is not None and browser.on_check_entry is not None
                and contains(self.body(), browser.widget)):
            return self.invoke_back(browser.back_action())
        library = getattr(self.app, 'notes_library_browser', None)
        chooser = getattr(library, 'folder_chooser', None)
        if chooser is not None and contains(body, chooser.view):
            if chooser.browser.search_open:
                return self.invoke_back(chooser.browser.close_search)
            if chooser.back is not None:
                if self.guard():
                    chooser.return_to_name()
                return True
        neural_view = getattr(library, 'neural_view', None)
        if neural_view is not None and contains(body, neural_view.view):
            # The Neural view replaces the article's page; Back shows that page again.
            neural_view.back()
            return True
        if library is not None and contains(self.body(), getattr(library, 'file_action_view', None)):
            if not self.guard():
                return True
            # File forms return to their originating pane for toolbar Back
            # and the Android system-Back fallback alike.
            library.return_from_file_action()
            return True
        picker = getattr(self.app, '_editor_picker', None)
        if picker is not None and picker.visible(self.body()):
            if getattr(picker.creation_layout, 'template_panel', None) is not None:
                picker.creation_layout.close_templates()
            elif (picker.location_panel is not None and picker.panel is picker.location_panel and not picker.cloud_busy
                    and not picker.creation_layout.paired):
                picker.show_creation_name()
            else:
                picker.cancel_text_destination()
            return True
        screens = self.screens[self.host.state.destination]
        if screens and screens[-1][0].startswith(('private-close:', 'close:')):
            self.app.keep_reader_editing(screens[-1][0].split(':')[1])
            return True
        tool = self.app.reader_tool_back(self.body())
        if tool is not None:
            tool()
            self.app.adaptive.render()
            return True
        key = self.app.visible_reader()
        if key is not None:
            self.app.request_reader_close(key)
            return True
        destination = self.host.state.destination
        screens = self.screens[destination]
        count = len(screens)
        origin = self.origins.get((destination, screens[-1][0])) if screens else None
        handled = super().back()
        if len(screens) < count:
            self.folders.restore(destination)
        if origin is not None and len(screens) < count:
            self.return_to(origin)
        if self.apple and len(screens) < count and screens:
            expected = screens[-1][0]
            installation = self._installation
            def restore():
                if not self._retired and self._installation is installation:
                    self.folders.restore_viewport(destination, expected)
            self.app.loop.call_soon(restore)
        return handled

    def retire_private_search_folders(self):
        for destination, screens in self.screens.items():
            index = next((i for i, (_, panel, _) in enumerate(screens)
                          if any(getattr(child, '_private_search_folder', False) for child in panel.children)), None)
            if index is not None:
                self.trim(destination, index)
                if self.host.state.destination == destination:
                    self.render(destination)

    def install(self):
        self._installation = object()
        self._retired = False
        if self.host.adapter is None:
            return super().install()
        if self.apple:
            adapter = self.host.adapter
            self.delegate = settings_route_delegate().alloc().init()
            self.delegate.owner = self
            for navigation in adapter.navigation:
                navigation.delegate = self.delegate
            adapter.controller.moreNavigationController.delegate = self.delegate
        else:
            from java import dynamic_proxy
            from io.github.ispaure.commonutils import NavigationBack

            class Listener(dynamic_proxy(NavigationBack.Listener)):
                def __init__(self, owner):
                    super().__init__()
                    self.owner = weakref.ref(owner)

                def onBackRequested(self):
                    owner = self.owner()
                    return owner.system_back() if owner is not None else False

            self.listener = Listener(self)
            self.back_callback = NavigationBack.install(self.host.adapter.impl._native_activity, self.listener)
            from ..platform.android.volume_pages import VolumePages
            self.volume_pages = VolumePages(self.app)
        self.selection_changed()
        if self.on_render is not None:
            self.on_render()

    def prepare_settings_sidebar(self, navigation, controller, animated):
        """On a wide Settings Back, the revealed page gets the sidebar first.

        The one category sidebar lives in the top page; left there, the page
        UIKit slides in shows full width and only gains its sidebar once the
        pop ends. Move it now, and hold a still snapshot above the transition so
        the categories stay put while only the detail column slides.
        """
        if not animated or self._retired or self.changing or not self._uikit():
            return
        nav = getattr(self.app, 'settings_navigation', None)
        adapter = self.host.adapter
        if (nav is None or not getattr(nav, 'wide', False)
                or adapter.destination_for_navigation(navigation) != 'settings'):
            return
        screens = self.screens['settings']
        if not screens:
            return
        root = adapter.containers[self.host.destinations.index('settings')][1]
        if controller == root:
            target = nav.panes
        else:
            target = next((panel for _, panel, pane in screens[:-1]
                           if pane is not None and pane.controller == controller), None)
        if target is None or nav.sidebar.parent is target:
            return  # A push, or a page the sidebar already belongs to.
        self.finish_settings_sidebar()
        outgoing = navigation.topViewController
        native = getattr(getattr(nav.sidebar, '_impl', None), 'native', None)
        if not hasattr(native, 'snapshotViewAfterScreenUpdates'):
            native = None
        if native is not None and outgoing is not None:
            snapshot = native.snapshotViewAfterScreenUpdates(False)
            if snapshot is not None:
                # Hold the still sidebar above both sliding pages, so only the
                # right-hand detail moves; the real sidebar slides in beneath it.
                host = navigation.view
                snapshot.frame = native.convertRect(native.bounds, toView=host)
                host.addSubview(snapshot)
                self._sidebar_snapshot = snapshot
        size = native.frame.size if native is not None else None
        # The revealed page is laid out beside the sidebar before the slide,
        # and the outgoing page keeps the sidebar's place while it leaves.
        nav.prepare_return(target, outgoing_size=(size.width, size.height) if size is not None else None)
        self._sidebar_moved = True

    def settle_settings_push(self):
        """Give a just-pushed Settings page its bar and final layout before UIKit draws it.

        UIKit would otherwise draw the new page once at its pre-push state:
        without its navigation bar, and with its scroll content at a stale
        width, so a wide window cut the detail column's buttons short until
        the next run-loop turn applied both.
        """
        if self._retired or not self._uikit():
            return
        _, panel, pane = self.screens['settings'][-1]
        if pane is None:
            return
        adapter = self.host.adapter
        # The route's own render runs a turn later, and even then defers the
        # bar; the push has mounted the page, so apply both now.
        self.app.adaptive.render('settings')
        self.app.adaptive.sync_destination_bar('settings')
        native_value(adapter.navigation_for('settings').view).layoutIfNeeded()
        adapter.layout_content(pane)
        layout_now(panel)
        if self.app.settings_navigation.fit_sidebar_top(panel):
            layout_now(panel)

    def finish_settings_sidebar(self):
        """Drop the Back snapshot; True when the sidebar was moved for it."""
        snapshot, self._sidebar_snapshot = getattr(self, '_sidebar_snapshot', None), None
        if snapshot is not None:
            snapshot.removeFromSuperview()
        nav = getattr(self.app, 'settings_navigation', None)
        if nav is not None:
            nav.finish_return()
        moved, self._sidebar_moved = getattr(self, '_sidebar_moved', False), False
        return moved

    def _uikit(self):
        return type(getattr(self.app, '_impl', None)).__module__.startswith('toga_iOS.')

    def paint_transition(self, navigation, controller, animated):
        """Paint every layer UIKit shows during a push or Back in the window colour.

        Folder screens paint their own (``FolderNavigation.prepare_transition``);
        without this, Settings and other pages slide over UIKit's default,
        slightly darker background, which clips at the rail when it ends.
        """
        if not animated or self._retired or not self._uikit():
            return
        adapter = self.host.adapter
        destination = adapter.destination_for_navigation(navigation)
        if destination is None or destination in ('home', 'files'):
            return
        from ..ui.appearance.surfaces import apple_color
        color = apple_color('window')
        adapter.outer_navigation.view.backgroundColor = color
        adapter.controller.view.backgroundColor = color
        native_value(navigation.view).backgroundColor = color
        container, _ = adapter.containers[self.host.destinations.index(destination)]
        container.native.backgroundColor = color
        root = self.roots[destination]._impl
        root._default_background_color = color
        root.native.backgroundColor = color
        for _, panel, pane in self.screens[destination]:
            impl = getattr(panel, '_impl', None)
            if impl is not None:
                impl._default_background_color = color
                impl.native.backgroundColor = color
            if pane is not None and getattr(pane, 'native', None) is not None:
                pane.native.backgroundColor = color
        native_value(controller.view).backgroundColor = color
        coordinator = (native_value(navigation.transitionCoordinator)
                       or native_value(controller.transitionCoordinator))
        if coordinator is not None:
            native_value(coordinator.containerView).backgroundColor = color

    def prepare_settings_return(self, navigation, controller, animated):
        if (not animated or self._retired or self.changing or self.host.changing
                or self.host.state.destination != 'settings' or not self.screens['settings']
                or getattr(self.app, '_reader_chrome_hidden', False)):
            return
        adapter = self.host.adapter
        root = adapter.containers[self.host.destinations.index('settings')][1]
        if navigation == adapter.navigation_for('settings') and controller == root and not navigation.isNavigationBarHidden():
            self.settings_return_navigation = navigation
            navigation.setNavigationBarHidden(True, animated=True)

    def native_popped(self, navigation):
        if self.finish_settings_sidebar():
            # A finished Back reflows anyway; a cancelled one puts it back.
            nav = getattr(self.app, 'settings_navigation', None)
            if nav is not None:
                import asyncio
                try:
                    asyncio.get_running_loop().call_soon(nav.reflow)
                except RuntimeError:
                    nav.reflow()
        if self.settings_return_navigation == navigation:
            self.settings_return_navigation = None
            root = self.host.adapter.containers[self.host.destinations.index('settings')][1]
            # An interactive Back gesture may finish on its outgoing category.
            if navigation.topViewController != root and navigation.isNavigationBarHidden():
                navigation.setNavigationBarHidden(False, animated=False)
        if self._retired or self.changing or self.host.changing:
            return
        returning = self.workspace_return
        if returning is not None and navigation == returning[0]:
            _, root, bar_hidden = returning
            self.workspace_return = None
            if navigation.topViewController != root:
                if bool(navigation.isNavigationBarHidden()) != bar_hidden:
                    navigation.setNavigationBarHidden(bar_hidden, animated=False)
                from ..reading.reader_chrome import sync_document_tabs
                sync_document_tabs(self.app, self.body('files'), destination='files',
                                   fullscreen=getattr(self.app, '_reader_chrome_hidden', False))
        destination = self.host.adapter.destination_for_navigation(navigation)
        if destination is None:
            return
        screens = self.screens[destination]
        count = len(screens)
        previous = screens[-1][0] if screens else ''
        library = getattr(self.app, 'notes_library_browser', None)
        action_view = getattr(library, 'file_action_view', None)
        action_side = (getattr(library, 'file_action_side', None)
                       if action_view is not None and contains(self.body(destination), action_view) else None)
        origin = self.origins.get((destination, screens[-1][0])) if screens else None
        super().native_popped(navigation)
        popped = len(screens) < count
        if (popped and action_side is not None and library.valid()
                and self.host.state.destination == destination and contains(self.body(destination), library.view)):
            library.sidebar.show(action_side)
        if popped and previous == 'text-destination':
            picker = getattr(self.app, '_editor_picker', None)
            if picker is not None:
                picker.cancel_text_destination(dismissed=True)
        if (len(screens) == count - 1
                and previous.startswith(('private-close:', 'close:'))):
            # UIKit's own Back button bypasses back(); cancelling a close
            # prompt must retire the pending exit intent through the same path.
            self.app.keep_reader_editing(previous.split(':')[1])
        if popped:
            self.folders.restore(destination)
        if origin is not None and len(screens) < count:
            self.return_to(origin)
        # UIKit can re-enable its pop recognizers when a push completes too.
        # Reapply reader ownership after the navigation delegate has returned.
        expected = screens[-1][0] if popped and screens else None
        installation = self._installation
        def reflow():
            if self._retired or self._installation is not installation:
                return
            self.app.adaptive.render()
            if expected is not None:
                # UIKit and the native reader bars can move a retained table's
                # offset during the final layout without changing its bounds.
                self.folders.restore_viewport(destination, expected)
        self.app.loop.call_soon(reflow)

    def prepare_workspace_return(self, navigation, controller, animated):
        if (not animated or self._retired or self.changing or self.host.changing
                or self.host.state.destination != 'files' or not self.screens['files']
                or getattr(self.app.adaptive, 'file_columns', None) is not None):
            return
        adapter = self.host.adapter
        container, root = adapter.containers[self.host.destinations.index('files')]
        if (controller != root or navigation != adapter.navigation_for('files')
                or not self.roots['files'].children):
            return
        view = self.roots['files'].children[0]
        if not hasattr(view, '_workspaces_source_row'):
            return
        self.workspace_return = navigation, root, bool(navigation.isNavigationBarHidden())
        # UIKit exposes the root during an interactive pop, before didShow
        # updates the route stack. Lay out the retained controls in that frame.
        from ..reading.reader_chrome import set_document_tabs_hidden
        from .destination_header import sync_native_host
        from ..platform.ios.toolbar import sync_screen
        set_document_tabs_hidden(self.app, False)
        sync_native_host(self.app, view, 'files', preparing_return=True)
        sync_screen(self.app, view, 'files', returning_to=root)
        adapter.controller.tabBar.setNeedsLayout()
        adapter.layout_content(container)
        root.view.layoutIfNeeded()

    def sync_back(self, destination=None):
        if not self._retired and self.back_callback is not None:
            destination = destination or self.host.state.destination
            # At Home's root, leave the callback disabled so Android owns exit
            # and its back-to-home preview. Tab selection never creates history.
            video = getattr(self.app, 'video_player', None)
            self.back_callback.setEnabled((video is not None and not video.closed and not video.hidden)
                                          or destination != 'home' or bool(self.screens[destination]))

    def selection_changed(self):
        super().selection_changed()
        self.sync_back()

    def invoke_back(self, callback):
        if self._retired:
            return False
        self.app.mark_navigation()
        result = callback()
        if inspect.isawaitable(result):
            # Schedule the callback itself so cancellation before its first
            # step cannot strand an unawaited coroutine inside a wrapper.
            task = self.back_task = asyncio.ensure_future(result, loop=self.app.loop)
            def complete(completed):
                if self.back_task is completed:
                    self.back_task = None
                    if not self._retired:
                        self.sync_back()
            task.add_done_callback(complete)
        self.sync_back()
        return True

    def system_back(self):
        """Dismiss transient UI, retrace the visible panel, then Home, then OS.

        Toolbar Back/Cancel still call Routes.back directly: cancelling a form
        must pop that form rather than consume a retained browser's history.
        Native dialogs, popup menus and the IME keep Android's own dismissal.
        """
        if self._retired:
            return False
        if self.back_task is not None:
            return True
        video = getattr(self.app, 'video_player', None)
        if video is not None and not video.closed and not video.hidden:
            return self.invoke_back(video.close)
        if not self.guard():
            return True
        app, destination = self.app, self.host.state.destination
        body = self.body()
        # Resolve in visible dismissal order. Each helper returns None when it
        # has no applicable target and preserves the result of a direct route pop.
        for dismiss in (self._back_from_search, self._back_from_overlay,
                        self._back_from_workspace_chrome, self._back_from_feature_panels,
                        self._back_from_folder_browsers):
            handled = dismiss(body, destination)
            if handled is not None:
                return handled

        action = app.reader_back_action(body)
        if action is not None:
            return self.invoke_back(action)

        key = app.visible_reader()
        if key is not None:
            return self.invoke_back(lambda: app.request_reader_close(key))

        if self.screens[destination]:
            cancel = getattr(app, '_cancel_transfer_review', None)
            if cancel is not None and contains(body, getattr(app, '_transfer_review_view', None)):
                cancel()
            return self.back()
        if destination != 'home':
            return self.invoke_back(lambda: self.return_to('home'))
        return False

    def _back_from_search(self, body, _destination):
        for child in body.children:
            folder = getattr(child, '_search_folder', None)
            if folder is not None and folder.on_check_entry is not None:
                return self.invoke_back(folder.back_action())

        if any(hasattr(child, '_search_route') or hasattr(child, '_search_folder') for child in body.children):
            return self.back()

    def _back_from_overlay(self, _body, _destination):
        app = self.app
        for overlay in tuple(getattr(app, '_speech_overlays', ())):
            if overlay.panel.overlay is overlay:
                overlay.panel.hide()
                return True

    def _back_from_workspace_chrome(self, body, destination):
        app = self.app
        adaptive = app.adaptive
        view = body.children[0] if body.children else None
        if (not adaptive.wide and adaptive.menu_open.get(destination, False)
                and getattr(view, '_workspace_frame', None) is not None):
            return self.invoke_back(lambda: adaptive.toggle(destination))
        if (destination == 'chat' and contains(body, getattr(app, 'chat_view', None))
                and adaptive.width() < 640 and app.chat_drawer_open):
            return self.invoke_back(app.toggle_chat_conversations)

    def _back_from_feature_panels(self, body, destination):
        app = self.app
        if (action := panel_back(body)) is not None:
            return self.invoke_back(action)
        picker = getattr(app, '_editor_picker', None)
        if picker is not None:
            action = picker.system_back_action(body, dismiss_route=self.back)
            if action == self.back:
                return self.back()
            if action is not None:
                return self.invoke_back(action)

        tablet = getattr(getattr(app, '_folder_controller', None), 'tablet_panel', None)
        if (destination == 'files' and not self.screens['files'] and tablet is not None
                and tablet.snapshot is not None and tablet.folder and contains(body, tablet.view)):
            return self.invoke_back(tablet.up)

        # Search is presentation state, not a reason to leave an editor.
        for owner in app.text_views.values():
            search = owner.search
            if contains(body, search.box):
                return self.invoke_back(owner.toggle_search)

        for name in ('documentation', 'notes_library_browser'):
            owner = getattr(app, name, None)
            if owner is None or not contains(body, owner.view):
                continue
            action = owner.back_action()
            if action is not None:
                return self.invoke_back(action)

        archive = getattr(app, '_archives', None)
        if archive is not None and (action := archive.back_action()) is not None:
            return self.invoke_back(action)

    def _back_from_folder_browsers(self, body, destination):
        app = self.app
        adaptive = app.adaptive
        drawer = adaptive.browsers.get(destination)
        if drawer is not None and contains(body, drawer.browser_widget):
            action = drawer.back_action()
            if action is not None:
                return self.invoke_back(action)

        for browser_name, path_name, parent in (
                ('file_browser', 'file_path', app.parent_file_folder),
                ('remote_browser', 'cloud_path', app.parent_cloud)):
            browser = getattr(app, browser_name, None)
            if browser is None or not contains(body, browser.widget):
                continue
            if browser_name == 'file_browser' and browser.on_check_entry is not None:
                return self.invoke_back(browser.back_action())
            reveal = getattr(browser, 'document_reveal_return', None)
            if (reveal is not None and browser.location == reveal[0]
                    and not browser.search.value and not browser.search_open):
                browser.document_reveal_return = None
                return self.invoke_back(reveal[1])
            if (browser_name == 'file_browser' and not browser.search.value and not browser.search_open
                    and (app.file_storage.value, app.file_path)
                    == getattr(app.files_view, '_folder_entry_location', None)
                    and browser.history.current in (None, (app.file_storage.value, app.file_path))):
                return self.invoke_back(app.show_workspaces)
            action = browser.back_action()
            if action is not None:
                return self.invoke_back(action)
            # A direct Workspaces shortcut may have no earlier folder visit.
            if getattr(app, path_name, ''):
                async def ascend(browser=browser, parent=parent, path_name=path_name):
                    previous = getattr(app, path_name, '')
                    await parent()
                    if getattr(app, path_name, '') != previous:
                        # Ascending from a direct shortcut must not create a
                        # Back entry into the child we have just left.
                        browser.history.locations[:] = browser.history.locations[-1:]
                return self.invoke_back(ascend)
