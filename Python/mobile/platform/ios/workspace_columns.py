"""Keep Workspaces' retained sidebar outside UIKit's folder transition area."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from types import SimpleNamespace

from commonUtils.ui.native.objc_properties import set_hidden

_controller_class = None


def columns_controller():
    global _controller_class
    if _controller_class is None:
        from rubicon.objc import ObjCClass, objc_method, objc_property, send_super

        class LogisticsWorkspaceColumns(ObjCClass('UIViewController')):
            owner = objc_property(object, weak=True)

            @objc_method
            def viewDidLayoutSubviews(self) -> None:
                send_super(__class__, self, 'viewDidLayoutSubviews')
                if self.owner is not None:
                    self.owner.layout()

        _controller_class = LogisticsWorkspaceColumns
    return _controller_class


class WorkspaceColumns:
    def __init__(self, workspace, master):
        self.closed = False
        from toga_iOS.container import ControlledContainer
        self.workspace, self.master = workspace, master
        self.app = workspace.app
        self.adapter = self.app.native_host.adapter
        self.index = self.app.native_host.destinations.index('files')
        self.navigation = self.adapter.navigation[self.index]
        self.navigation_autoresizing = self.navigation.view.autoresizingMask
        self.controller = columns_controller().alloc().init()
        self.controller.view.autoresizingMask = 18  # flexible width and height
        from rubicon.objc import ObjCClass
        item = self.navigation.tabBarItem
        self.controller.tabBarItem = ObjCClass('UITabBarItem').alloc().initWithTitle(
            item.title, image=item.image, tag=self.index)
        self.controller.tabBarItem.accessibilityLabel = item.accessibilityLabel
        self.sidebar = ControlledContainer(on_refresh=lambda value: None,
                                          on_native_layout=self.layout_sidebar)
        from ...files.drawer import detach
        detach(master.main)
        if (prompt := getattr(master, 'folder_placeholder', None)) is not None:
            detach(prompt)
        master.main.style.flex = 1
        del master.main.style.width
        del master.main.style.height
        import toga
        from toga.style import Pack
        from toga.style.pack import COLUMN
        self.sidebar_box = toga.Box(children=[master.main],
            style=Pack(direction=COLUMN, flex=1, margin=12))
        from ...ui.scroll_edges import fill_bottom
        fill_bottom(self.sidebar_box, *master.view()._bottom_scrolls)
        self.sidebar_box.app, self.sidebar_box.window = self.app, self.app.main_window
        self.sidebar.content = self.sidebar_box._impl
        from ...ui.appearance.surfaces import apple_color
        self.sidebar.native.backgroundColor = apple_color('window')
        self.controller.view.backgroundColor = apple_color('window')
        # Replace the tab's controller before reparenting navigation. Modern
        # UIKit tabs retain their child association even after an empty list.
        self.root_container = self.adapter.impl.sub_containers[self.index]
        self.old_root_layout = self.root_container.on_native_layout
        self.root_container.controller = self.controller
        self.root_container.on_native_layout = self.layout_root
        self.adapter.impl.refresh_tabs()
        for child in (self.sidebar.controller, self.navigation):
            if child.parentViewController is not None:
                child.willMoveToParentViewController(None)
                child.view.removeFromSuperview()
                child.removeFromParentViewController()
            self.controller.addChildViewController(child)
            child.view.autoresizingMask = 0
            self.controller.view.addSubview(child.view)
            child.didMoveToParentViewController(self.controller)
        # UIKit may lay out the replacement tab while it is being installed.
        # Let the detail prompt mount only after both child frames have owners.
        self.controller.owner = self
        self.layout()
        self.app.native_host.activate(self.app.native_host.state.destination)

    @property
    def side_by_side(self):
        targets = getattr(self, '_layout_targets', None)
        return targets is not None and targets[1][0] > targets[0][0] and targets[1][1] == 0

    def heading_host(self):
        """Host the shared root title above both native columns."""
        if not hasattr(self, '_heading_container'):
            import toga
            from toga.style import Pack
            from toga.style.pack import COLUMN
            from toga_iOS.container import Container

            self._heading_box = toga.Box(style=Pack(direction=COLUMN))
            self._heading_box.app, self._heading_box.window = self.app, self.app.main_window
            self._heading_container = Container(on_refresh=lambda value: None)
            self._heading_container.content = self._heading_box._impl
            native = self._heading_container.native
            native.autoresizingMask = 0
            set_hidden(native)
            self.controller.view.addSubview(native)
        return self._heading_box

    def layout_heading(self, top_inset):
        self._heading_bottom = 0
        container = getattr(self, '_heading_container', None)
        if container is None:
            return
        header = next(iter(self._heading_box.children), None)
        if header is None:
            set_hidden(container.native)
            return
        from rubicon.objc import CGRect
        native = self.controller.view
        safe = native.safeAreaInsets
        container.left_inset, container.right_inset = safe.left, safe.right
        container.top_inset = top_inset
        bottom = top_inset + header.style.margin_top + header.style.height
        self._heading_bottom = bottom + 4
        container.native.frame = CGRect((0, 0), (native.bounds.size.width, bottom))
        # Both columns keep their normal scroll owners below the shared heading.
        self.controller.view.bringSubviewToFront(container.native)
        self._heading_box.refresh()
        set_hidden(container.native, self.app.routes.screens['files'])

    def layout_sidebar(self, container, *, insets_only=False):
        if self.closed:
            return
        # navigationController can resolve to the window's outer navigation
        # controller through the tab hierarchy. This column owns its own frame.
        previous_insets = (container.top_inset, container.bottom_inset,
                           container.left_inset, container.right_inset) if insets_only else None
        safe = container.native.safeAreaInsets
        container.top_inset, container.bottom_inset = safe.top, safe.bottom
        container.left_inset, container.right_inset = safe.left, safe.right
        from .system_occlusions import compact_content_top
        compact_content_top(container)
        from ...app.destination_header import compact_content_top as compact_header
        compact_header(container)
        if heading_bottom := getattr(self, '_heading_bottom', 0):
            container.top_inset = max(container.top_inset, heading_bottom - self.sidebar_box.style.margin_top)
        if previous_insets == (container.top_inset, container.bottom_inset,
                               container.left_inset, container.right_inset):
            return
        from ...workspaces.folder_actions import reflow_folder_notice
        reflow_folder_notice(self.app, float(container.native.bounds.size.width - safe.left - safe.right) - 24)
        if container.content is not None:
            container.content.interface.refresh()
        self.align_prompt()
        from ...ui.appearance.navigation_clearance import reserve_navigation
        reserve_navigation(self.app, view=self.sidebar_box)

    def layout_root(self, container):
        if self.closed:
            return
        # The tab exposes the wrapper, but its retained root content belongs to
        # the inner navigation controller. Never temporarily change controller:
        # Toga can synchronously refresh the tab list during content layout.
        container.native.frame = self.navigation.view.bounds
        safe = container.native.safeAreaInsets
        container.top_inset, container.bottom_inset = safe.top, safe.bottom
        container.left_inset, container.right_inset = safe.left, safe.right
        from .system_occlusions import compact_content_top
        compact_content_top(container)
        if not self.app.routes.screens['files']:
            container.top_inset = max(container.top_inset, getattr(self, '_heading_bottom', 0))
        if container.content is not None:
            container.content.interface.refresh()
        self.align_prompt()

    def align_prompt(self):
        """Match the source row across the independently laid out native columns."""
        prompt = getattr(self.master, 'folder_placeholder', None)
        if prompt is None or prompt.parent is not self.master.row or not hasattr(self, '_layout_targets'):
            return
        source = self.master.view()._workspaces_source_row
        _, detail = self._layout_targets
        offset = 0
        if detail[1] == 0:
            source_top = self.sidebar.top_inset + source.layout.absolute_content_top
            detail_top = self.root_container.top_inset + self.master.row.layout.absolute_content_top
            offset = round(source_top - detail_top)
        if prompt.style.margin_top != offset:
            prompt.style.margin_top = offset

    def layout(self):
        if self.closed:
            return
        from rubicon.objc import CGRect
        from ...ui.fold_layout import panes
        from dataclasses import replace
        from ...ui.fold_layout import division, has_fold
        native = self.controller.view
        from .system_occlusions import observe_window_occlusions, reserve_bar_clearance
        window = getattr(native, 'window', None)
        window = window() if callable(window) else window
        if window is not None:
            observe_window_occlusions(self.app, window, fallback=native)
            reserve_bar_clearance(self.navigation)
        parent = native.superview
        parent = parent() if callable(parent) else parent
        if parent is not None and parent.bounds.size.width > 0 and parent.bounds.size.height > 0:
            # UIKit can leave a nonzero keyboard-era frame on a custom tab
            # controller. The actual native parent owns its final allocation.
            native.frame = parent.bounds
        bounds, safe = native.bounds, native.safeAreaInsets
        width = float(bounds.size.width - safe.left - safe.right)
        height = float(bounds.size.height)
        if width <= 0 or height <= 0:
            return
        from ...reading.reader_lifecycle import document_stack
        # Readers share the folder navigation stack, but not its browser column.
        # Include loading and reader child routes so opening tools never brings
        # the workspace sidebar back over an active document.
        routes = self.app.routes.screens['files']
        document = document_stack(routes)
        set_hidden(self.sidebar.controller.view, document)
        if hasattr(self, '_heading_container'):
            set_hidden(self._heading_container.native, bool(routes) or not self._heading_box.children)
        # Fold queries use the full owning container, before allocating panes.
        impl = type('ColumnsImpl', (), {'__module__': 'toga_iOS.container'})()
        impl.native = native
        widget = SimpleNamespace(_impl=impl)
        fold = division(self.app, widget)
        foldable = has_fold(self.app, widget)
        if fold is not None:
            fold = replace(fold, x=fold.x - float(safe.left))
        allocation = panes(width, height, fold=fold, browser_priority=foldable,
                           leading_fraction=.4 if foldable else None)
        if allocation.axis == 'row':
            frames = (CGRect((safe.left, 0), (allocation.leading, height)),
                      CGRect((safe.left + allocation.leading + allocation.gap, 0),
                             (allocation.trailing + safe.right, height)))
        else:
            frames = (CGRect((safe.left, 0), (width, allocation.leading)),
                      CGRect((0, allocation.leading + allocation.gap),
                             (bounds.size.width, allocation.trailing)))
        if document:
            frames = (frames[0], CGRect((0, 0), (bounds.size.width, height)))
        # Native navigation must reach the window edge to participate in Duo's
        # vertical bar. Its content container applies safe areas afterward;
        # insetting the navigation controller itself turns it into an interior
        # pane and can strand its actions across the top.
        targets = tuple((float(frame.origin.x), float(frame.origin.y),
                         float(frame.size.width), float(frame.size.height)) for frame in frames)
        previous = getattr(self, '_layout_targets', None)
        if targets == previous:
            # The window occlusion observer can wake Workspaces without a
            # sidebar layout callback or any change in the pane allocation.
            if not document:
                self.layout_sidebar(self.sidebar, insets_only=True)
            return
        self._layout_targets = targets
        children = (self.sidebar.controller, self.navigation)
        from ctypes import CDLL, c_bool
        from services.skins import media
        reduced = CDLL(None).UIAccessibilityIsReduceMotionEnabled
        reduced.restype = c_bool
        animate = (previous is not None and native.window is not None
                   and not media.current().profile.simulate and not reduced())
        if animate:
            for child in children:
                layer = child.view.layer.presentationLayer()
                if layer is not None:
                    child.view.frame = layer.frame

        def apply():
            for child, frame in zip(children, frames):
                child.view.frame = frame
            if previous is None:
                self.master.mount_native_folder_prompt()
            if not document:
                self.layout_sidebar(self.sidebar)
            # Toga commits constraints, so lay out descendants in this same
            # animation transaction rather than reading stale native frames.
            for child in children:
                child.view.layoutIfNeeded()

        if animate:
            from rubicon.objc import ObjCClass, Block
            self.animation = Block(apply, None)
            ObjCClass('UIView').animateWithDuration(.28, delay=0, options=(1 << 2) | (1 << 1),
                animations=self.animation, completion=None)
        else:
            apply()

    def close(self):
        if self.closed:
            return
        # UIKit can synchronously deliver layout while containment changes.
        # Retire these callbacks before detaching either child controller.
        self.closed = True
        self.adapter.controller.setViewControllers([], animated=False)
        for child in (self.navigation, self.sidebar.controller):
            child.willMoveToParentViewController(None)
            child.view.removeFromSuperview()
            child.removeFromParentViewController()
        self.navigation.view.autoresizingMask = self.navigation_autoresizing
        from ...files.drawer import detach
        detach(self.master.main)
        if (prompt := getattr(self.master, 'folder_placeholder', None)) is not None:
            detach(prompt)
        if hasattr(self, '_heading_container'):
            self._heading_box.clear()
            self._heading_container.content = None
            self._heading_container.native.removeFromSuperview()
            self._heading_box.window, self._heading_box.app = None, None
        self.sidebar.content = None
        self.master.row.add(self.master.main)
        self.sidebar_box.window, self.sidebar_box.app = None, None
        self.root_container.controller = self.navigation
        self.root_container.on_native_layout = self.old_root_layout
        self.adapter.impl.refresh_tabs()
        self.app.native_host.activate(self.app.native_host.state.destination)
        # Rubicon's weak Python property does not accept None. Its weakref
        # expires with this owner; closed callbacks already return above.


def sync(workspace):
    """Wrap only wide Apple Workspaces; resizing never changes route history."""
    if not type(workspace.app._impl).__module__.startswith('toga_iOS.'):
        return
    adapter = workspace.app.native_host.adapter
    if adapter is None or not hasattr(adapter, 'navigation'):
        return
    root = workspace.app.routes.roots['files']
    view = root.children[0] if root.children else None
    master = getattr(view, '_workspace_frame', None)
    active = getattr(workspace, 'file_columns', None)
    from ...ui.fold_layout import division
    from ...ui.fold_layout import browser_columns
    wide = browser_columns(workspace.content_width('files', margin=0),
        workspace.app.main_window.size.height,
        fold=division(workspace.app, workspace.app.main_window))
    if active is not None and (not wide or active.master is not master):
        active.close()
        workspace.file_columns = active = None
    if not wide or master is None:
        return
    if active is None:
        workspace.file_columns = WorkspaceColumns(workspace, master)
    else:
        active.layout()
