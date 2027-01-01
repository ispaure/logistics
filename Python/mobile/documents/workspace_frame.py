"""One document view framed with its file drawer, header and split panes inside a destination."""

import weakref

import toga
from services.skins.profile import Profile
from toga.style import Pack
from toga.style.pack import CENTER, COLUMN, ROW

from mobile.ui.metrics import BUTTON_HEIGHT

from ..app.navigation import DESTINATION_ITEMS
from ..files.drawer import detach
from ..ui.metrics import TOUCH_TARGET
from .navigation_bar_items import menu_button, mount_native_menu

DESTINATION_LABELS = {key: label for key, label, *_ in DESTINATION_ITEMS}


class WorkspaceFrame:
    def __init__(self, navigation, view, destination):
        self.navigation, self.view, self.destination = navigation, weakref.ref(view), destination
        self.main = toga.Box(style=Pack(direction=COLUMN, flex=1))
        for child in list(view.children):
            if child is getattr(view, 'transfer_banner', None):
                continue
            view.remove(child)
            self.main.add(child)
        self.compact_open = False
        self.menu = menu_button(lambda widget, **kw: navigation.toggle(destination))
        self.caption = toga.Label(destination.title(), style=Pack(flex=1, margin_top=10))
        self.compact_toolbar = getattr(view, '_workspace_toolbar', None)
        self.header = self.compact_toolbar or toga.Box(children=[self.menu, self.caption], style=Pack(direction=ROW, margin_bottom=4))
        if self.compact_toolbar is not None:
            self.header.insert(0, self.menu)
        if destination == 'documents':
            self.pair = toga.Button('Split', on_press=navigation.show_pair_picker, style=Pack(height=BUTTON_HEIGHT))
            self.header.add(self.pair)
        self.row = toga.Box(children=[self.main], style=Pack(direction=ROW, flex=1))
        if destination != 'files' and self.compact_toolbar is None:
            view.add(self.header)
        view.add(self.row)

    def restore(self):
        self.compact_open = False
        self.main.style.margin_left = 0
        self.main.style.margin_top = 0
        self.row.style.direction = ROW
        del self.main.style.height
        del self.row.style.width
        if type(self.main._impl).__module__.startswith('toga_iOS.'):
            self.main._impl.native.userInteractionEnabled = True
        self.main.style.flex = 1
        del self.main.style.width
        columns = getattr(self.navigation, 'file_columns', None)
        if columns is not None and columns.master is self:
            return
        if list(self.row.children) == [self.main]:
            return
        for child in list(self.row.children):
            child.style.margin_top = 0
            del child.style.height
            self.row.remove(child)
        detach(self.main)
        self.row.add(self.main)

    def sync_native_header(self):
        """Use the existing navigation bar's safe area and keep native Back."""
        app = self.navigation.app
        if not app.routes.apple:
            return
        from rubicon.objc import SEL, ObjCClass
        adapter = app.native_host.adapter
        controller = adapter.content_controller(self.destination)
        if self.header in self.view().children:
            self.view().remove(self.header)
            self.header.remove(self.menu)
            if hasattr(self, 'pair') and self.pair in self.header.children:
                self.header.remove(self.pair)
        if self.compact_toolbar is not None:
            detach(self.menu)
            if hasattr(self, 'pair'):
                detach(self.pair)
        if hasattr(self.view(), '_native_reader_buttons'):
            # Reader projection owns Close and Browse as one leading group.
            # Assigning a standalone leftBarButtonItem here removes Close;
            # its unchanged projection cache cannot then restore it.
            from commonUtils.ui.native.appearance import accessible_name
            accessible_name(self.menu, 'Close file browser' if
                self.navigation.menu_open[self.destination] else 'Browse files')
            return
        self.menu.app, self.menu.window = app, app.main_window
        item = controller.navigationItem
        if self.destination == 'files':
            # This destination has no root drawer button. Do not insert and
            # immediately remove one on every native resize/rotation callback.
            if item.leftBarButtonItem is not None:
                item.leftBarButtonItem = None
            return
        item.leftItemsSupplementBackButton = True
        self.native_menu = mount_native_menu(app, self.menu, self.destination)
        if hasattr(self, 'pair'):
            self.pair.app, self.pair.window = app, app.main_window
            if not hasattr(self, 'native_pair'):
                self.native_pair = ObjCClass('UIBarButtonItem').alloc().initWithTitle(
                    'Split', style=0, target=self.pair._impl.native, action=SEL('onPress:'))
            self.native_pair.enabled = self.pair.enabled
            self.native_pair.accessibilityLabel = 'Open beside another document'
            if not hasattr(self.view(), '_native_reader_buttons'):
                item.rightBarButtonItem = self.native_pair if self.pair.enabled else None
        self.native_menu.accessibilityLabel = (
            'Close file browser' if self.navigation.menu_open[self.destination] else 'Browse files')
        self.native_menu.title = self.native_menu.accessibilityLabel

    def begin_transition(self):
        if not type(self.row._impl).__module__.startswith('toga_iOS.'):
            return None
        from ctypes import CDLL, c_bool
        reduce_motion = CDLL(None).UIAccessibilityIsReduceMotionEnabled
        reduce_motion.restype = c_bool
        if reduce_motion():
            return None
        opened = self.navigation.menu_open[self.destination] and not self.navigation.wide
        if opened == self.compact_open:
            return None
        native = self.row._impl.native
        if native.bounds.size.width <= 0:
            return None
        snapshot = native.snapshotViewAfterScreenUpdates(False)
        if snapshot is None:
            return None
        return snapshot, native.bounds, opened

    def finish_transition(self, transition):
        if transition is None:
            return
        from rubicon.objc import Block, ObjCClass
        from rubicon.objc.types import CGRect
        snapshot, bounds, opened = transition
        native = self.row._impl.native
        native.addSubview(snapshot)
        snapshot.frame = bounds
        distance = min(320, max(1, bounds.size.width - 64))
        # The retained page moves right while the newly laid-out drawer is
        # revealed beneath it. Closing reverses the same movement.
        def animate():
            snapshot.frame = CGRect((distance if opened else -distance, 0), (bounds.size.width, bounds.size.height))
        def complete(finished):
            snapshot.removeFromSuperview()
        self.animation_blocks = (Block(animate, None), Block(complete, None, bool))
        ObjCClass('UIView').animateWithDuration(.28, delay=0, options=6 << 16,
            animations=self.animation_blocks[0], completion=self.animation_blocks[1])

    def render(self):
        navigation, destination = self.navigation, self.destination
        opened = navigation.menu_open[destination]
        self.caption.text = 'Browse files' if opened else DESTINATION_LABELS[destination]
        if hasattr(self, 'pair'):
            self.pair.enabled = navigation.wide and navigation.session_view(navigation.app.workspace.active) is not None
            if self.pair.enabled and self.pair not in self.header.children:
                if not navigation.app.routes.apple:
                    self.header.add(self.pair)
            elif not self.pair.enabled and self.pair in self.header.children:
                self.header.remove(self.pair)
        columns = getattr(navigation, 'file_columns', None)
        if columns is not None and destination == 'files':
            return
        left = self._leading_pane(opened)
        if left is None:
            return
        if left is not self.main:
            detach(left)
        if navigation.wide:
            self._render_split(left, opened)
        else:
            self._render_drawer(left)

    def _leading_pane(self, opened):
        """Select retained content without rebuilding its widgets or scroll state."""
        navigation, destination = self.navigation, self.destination
        left = None
        if opened:
            left = navigation.browser(destination).widget
        elif navigation.wide and destination == 'files':
            if getattr(self, 'folder_root', False):
                # Keep a stable two-pane overview before a location is opened.
                self._folder_prompt()
                left = self.main
            elif getattr(self, 'folder_detail', False):
                root = navigation.app.routes.roots['files']
                overview = root.children[0] if root.children else None
                master = getattr(overview, '_workspace_frame', None)
                if master is not None:
                    # Borrow the actual overview: rebuilding it loses scroll
                    # state and overwrites the host's source-control references.
                    self.folder_master = master.main
                    left = self.folder_master
        elif navigation.wide and destination == 'documents':
            view = navigation.session_view(navigation.pinned)
            if view is not None and view is not self.view():
                frame = getattr(view, '_workspace_frame', None)
                left = frame.main if frame else view
        return left

    def _folder_prompt(self):
        if not hasattr(self, 'folder_placeholder'):
            self.folder_placeholder = toga.Box(
                children=[toga.Label('Choose a workspace',
                    style=Pack(height=TOUCH_TARGET + 4, margin=(0, 16), text_align=CENTER))],
                style=Pack(direction=COLUMN, flex=1, align_items=CENTER))
        return self.folder_placeholder

    def mount_native_folder_prompt(self):
        """Fill the allocated native detail pane instead of keeping a Pack split width."""
        prompt = self._folder_prompt()
        del prompt.style.width
        del prompt.style.height
        prompt.style.margin_left = prompt.style.margin_top = 0
        prompt.style.flex = 1
        if prompt not in self.row.children:
            self.row.add(prompt)

    def _render_drawer(self, left):
        """Mount the compact browser while retaining the covered document."""
        available = self.navigation.content_width(self.destination)
        drawer_width = max(1, min(320, available - 64))
        left.style.width, left.style.flex = drawer_width, 0
        self.main.style.width, self.main.style.flex = available, 0
        self.row.insert(0, left)
        if (type(self.row._impl).__module__.startswith('toga_android.')
                and Profile.mobile(self.navigation.app.preferences.values).high_contrast):
            if not hasattr(self, 'drawer_separator'):
                from ..ui.appearance.surfaces import surface
                self.drawer_separator = surface(toga.Box(style=Pack(width=1)), radius=0,
                    background='transparent', outlined=False, eink_outlined=True)
            self.row.insert(1, self.drawer_separator)
        self.row.style.width = available
        self.compact_open = True
        if type(self.row._impl).__module__.startswith('toga_iOS.'):
            self.row._impl.native.clipsToBounds = True
            self.main._impl.native.userInteractionEnabled = False

    def reflow_split(self):
        """Resize an existing pair without detaching focused/scrolling controls."""
        if not self.navigation.wide or (self.destination == 'files' and
                getattr(self.navigation, 'file_columns', None) is not None):
            return False
        left = self._leading_pane(self.navigation.menu_open[self.destination])
        if left is None:
            return False
        right = self.folder_placeholder if left is self.main else self.main
        if list(self.row.children) != [left, right]:
            return False
        before = self.split_frames()
        self._render_split(left, self.navigation.menu_open[self.destination])
        self.animate_split(before)
        return True

    def split_frames(self):
        """Toga flattens Box descendants into the native container's siblings."""
        if not type(self.row._impl).__module__.startswith('toga_iOS.'):
            return ()
        from ctypes import CDLL, c_bool
        reduced = CDLL(None).UIAccessibilityIsReduceMotionEnabled
        reduced.restype = c_bool
        if reduced():
            return ()

        def frames(widget):
            native = widget._impl.native
            layer = native.layer.presentationLayer()
            rect = layer.frame if layer is not None else native.frame
            yield native, (float(rect.origin.x), float(rect.origin.y),
                           float(rect.size.width), float(rect.size.height))
            for child in widget.children:
                yield from frames(child)
        return tuple(frames(self.row))

    def animate_split(self, before):
        if not before:
            return
        from rubicon.objc import Block, CGRect, ObjCClass
        # Pack updates Auto Layout constraints; flush them before reading target
        # frames, otherwise the animation sees the unchanged, pre-layout views.
        self.row._impl.container.native.layoutIfNeeded()
        # Interpolate the actual native
        # controls, including flattened descendants, rather than a Box snapshot.
        changes = []
        for native, previous in before:
            rect = native.frame
            target = (float(rect.origin.x), float(rect.origin.y),
                      float(rect.size.width), float(rect.size.height))
            if target != previous:
                changes.append((native, previous, target))
        if not changes:
            return
        for native, previous, target in changes:
            native.frame = CGRect(previous[:2], previous[2:])

        def animate():
            for native, previous, target in changes:
                native.frame = CGRect(target[:2], target[2:])
        self.split_animation = Block(animate, None)
        # BeginFromCurrentState + AllowUserInteraction: a reversal continues
        # from the visible geometry and never disables the source tabs.
        ObjCClass('UIView').animateWithDuration(.28, delay=0, options=(1 << 2) | (1 << 1),
            animations=self.split_animation, completion=None)

    def _render_split(self, left, opened):
        """Apply the fold-aware allocation to the two retained panes."""
        navigation, destination = self.navigation, self.destination
        view = self.view()
        margin = view.style.margin_left + view.style.margin_right if destination == 'files' else 24
        available = navigation.content_width(destination, margin=margin)
        from ..ui.fold_layout import division, has_fold, panes
        fold = division(navigation.app, self.row)
        foldable = has_fold(navigation.app, self.row)
        priority = (destination == 'files' or opened) and (
            foldable or
            Profile.mobile(navigation.app.preferences.values).high_contrast)
        allocation = panes(available, self.row.layout.content_height or 1,
                           fold=fold, browser_priority=priority,
                           leading_fraction=.4 if priority and foldable else None)
        right = self.folder_placeholder if left is self.main else self.main
        self.row.style.direction = ROW if allocation.axis == 'row' else COLUMN
        for pane, extent in ((left, allocation.leading), (right, allocation.trailing)):
            pane.style.flex = 0
            if allocation.axis == 'row':
                del pane.style.height
                pane.style.width = extent
            else:
                del pane.style.width
                pane.style.height = extent
        right.style.margin_left = allocation.gap if allocation.axis == 'row' else 0
        right.style.margin_top = allocation.gap if allocation.axis == 'column' else 0
        if left is self.main:
            if right not in self.row.children:
                self.row.add(right)
            return
        if left not in self.row.children:
            self.row.insert(0, left)
