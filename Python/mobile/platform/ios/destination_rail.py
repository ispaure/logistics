"""A leading destination rail for iPhones without a native vertical tab bar."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from weakref import ref

from .toolbar import vertical_edge

RAIL_WIDTH = 56
ITEM_SIZE = 44
ITEM_GAP = 4


def uses_leading_rail(*, phone, duo, landscape, native_edge):
    return phone and not duo and landscape and not native_edge


def clear_landscape_gutters(width, left, right, sensor_x, regions):
    """Return the mirrored safe-area margin that has no hardware or system UI."""
    if not left or not right or abs(left - right) > 1:
        return 0, 0
    if sensor_x <= left and not any(x + w > width - right for x, _, w, _ in regions):
        return 0, right
    if sensor_x >= width - right and not any(x < left for x, _, _, _ in regions):
        return left, 0
    return 0, 0


class DestinationRail:
    @property
    def app(self):
        from ...app.navigation import navigation_owner
        return navigation_owner(self.host)

    def __init__(self, host):
        from rubicon.objc import Block, ObjCClass, objc_id

        self.host = host
        self.adapter = host.adapter
        self.parent = self.adapter.controller.view
        insets = self.adapter.controller.additionalSafeAreaInsets
        self.left_inset, self.right_inset = insets.left, insets.right
        self.active = False
        self.state = None
        self.clear_gutters = (0, 0)
        self.native_set_hidden = self.adapter.set_keyboard_tabs_hidden
        self.adapter.set_keyboard_tabs_hidden = self.set_tabs_hidden
        self.view = ObjCClass('UIView').alloc().init()
        self.view.setHidden(True)
        self.view.clipsToBounds = True
        self.parent.addSubview(self.view)
        self.buttons = []
        reference = ref(self)
        for destination, label in zip(host.destinations, host.labels):
            def select(_, key=destination):
                owner = reference()
                if owner is not None:
                    owner.app.loop.call_soon(owner.select, key)
            handler = Block(select, None, objc_id)
            action = ObjCClass('UIAction').actionWithHandler(handler)
            button = ObjCClass('UIButton').buttonWithType(1)
            button.addAction(action, forControlEvents=1 << 13)  # primary action
            button.accessibilityLabel = label
            button.accessibilityIdentifier = 'destination-' + destination
            button.layer.cornerRadius = 14
            self.view.addSubview(button)
            self.buttons.append((button, handler))

    def close(self):
        controller = self.adapter.controller
        self.active = False
        self.adapter.set_keyboard_tabs_hidden = self.native_set_hidden
        insets = controller.additionalSafeAreaInsets
        insets.left, insets.right = self.left_inset, self.right_inset
        controller.additionalSafeAreaInsets = insets
        self.view.removeFromSuperview()

    def select(self, destination):
        app = self.app
        if self.active and app.active_host:
            app.routes.return_to(destination)
            self.layout()
            app.resize_workspace()

    def set_tabs_hidden(self, modern, hidden):
        self.native_set_hidden(modern, hidden or self.active)
        if self.active:
            self.layout()

    def hardware_gutters(self, window):
        from rubicon.objc import CGPoint
        from .reader_chrome import occlusion_geometry

        # The screen's fixed coordinate space is portrait. Project its top
        # edge into the window to locate the sensor after either rotation.
        fixed = window.screen.fixedCoordinateSpace
        origin, size = fixed.bounds.origin, fixed.bounds.size
        point = window.convertPoint(CGPoint(origin.x + size.width / 2, origin.y),
                                    fromCoordinateSpace=fixed)
        safe = window.safeAreaInsets
        return clear_landscape_gutters(float(window.bounds.size.width), float(safe.left),
                                       float(safe.right), float(point.x), occlusion_geometry(window))

    def content_insets(self, native):
        """Release only UIKit's mirrored margin; keep the rail and local insets."""
        safe = native.safeAreaInsets
        left, right = self.clear_gutters
        if left or right:
            window = self.host.window._impl.native
            frame = native.convertRect(native.bounds, toView=window)
            left = max(0, left - max(0, float(frame.origin.x)))
            right = max(0, right - max(0, float(window.bounds.size.width
                                               - frame.origin.x - frame.size.width)))
        return max(0, float(safe.left) - left), max(0, float(safe.right) - right)

    def layout(self):
        from rubicon.objc import CGRect, ObjCClass, SEL
        from ...ui.appearance.surfaces import apple_color
        from ...ui.fold_layout import is_iphone_duo
        from services.skins import media

        controller = self.adapter.controller
        if self.host.adapter is not self.adapter:
            return
        bounds = self.parent.bounds.size
        if min(bounds.width, bounds.height) <= 0 or self.parent.window is None:
            return
        edge = vertical_edge(controller)
        is_duo = is_iphone_duo()
        contrast = media.current().profile.high_contrast
        duo_rail = bool(is_duo and contrast and edge in (1, 2))
        leading = uses_leading_rail(phone=int(ObjCClass('UIDevice').currentDevice.userInterfaceIdiom) == 0,
            duo=is_duo, landscape=bounds.width > bounds.height, native_edge=edge)
        side = ('right' if edge == 2 else 'left') if duo_rail else 'left' if leading else None
        active = side is not None
        app = self.app
        hidden = (getattr(app, '_document_tabs_hidden', False)
                  or (self.adapter.keyboard_visible and self.host.chrome.context is None))
        visible = active and not hidden
        insets = controller.additionalSafeAreaInsets
        own_left, own_right = float(insets.left - self.left_inset), float(insets.right - self.right_inset)
        safe = self.parent.safeAreaInsets
        window = self.host.window._impl.native
        status = None
        if duo_rail:
            from .ink_controls import window_status_frame
            status = window_status_frame(window, edge)
        gutters = self.hardware_gutters(window) if leading else (0, 0)
        left = max(0, float(safe.left) - own_left - gutters[0])
        visible_items = tuple(self.host.root.content[i].enabled for i in range(len(self.buttons)))
        selected = self.host.state.destination
        signature = (side, visible, left, gutters, float(safe.top), float(safe.bottom), bounds.height, bounds.width,
                     visible_items, selected, contrast, status, int(self.parent.traitCollection.userInterfaceStyle))
        if signature == self.state:
            return
        self.state = signature
        changed_axis, self.active = active != self.active, active
        gutter_changed = gutters != self.clear_gutters
        self.clear_gutters = gutters
        self.view.setHidden(not visible)
        extra_left = RAIL_WIDTH if visible and side == 'left' else 0
        extra_right = RAIL_WIDTH if visible and side == 'right' else 0
        if (own_left, own_right) != (extra_left, extra_right):
            insets.left, insets.right = self.left_inset + extra_left, self.right_inset + extra_right
            controller.additionalSafeAreaInsets = insets
        if changed_axis:
            modern = bool(controller.respondsToSelector(SEL('setTabBarHidden:animated:')))
            self.native_set_hidden(modern, active or hidden)
        if gutter_changed:
            app.loop.call_soon(self.reflow_content)
        if not visible:
            return
        if duo_rail:
            safe = window.safeAreaInsets
            height = max(ITEM_SIZE, sum(visible_items) * (ITEM_SIZE + ITEM_GAP) + 4)
            left = float(safe.left) if side == 'left' else bounds.width - RAIL_WIDTH - float(safe.right)
            if status is not None:
                x, y, width, height_of_status = status
                cluster = window.convertRect(CGRect((x, y), (width, height_of_status)), toView=self.parent)
                left = min(bounds.width - RAIL_WIDTH - 4,
                           max(4, cluster.origin.x + (cluster.size.width - RAIL_WIDTH) / 2))
            top = max(float(safe.top), bounds.height - float(safe.bottom) - height - 12)
        else:
            top = safe.top
            height = bounds.height - safe.top - safe.bottom
        self.view.frame = CGRect((left, top), (RAIL_WIDTH, height))
        self.view.backgroundColor = apple_color('surface')
        self.view.layer.cornerRadius = RAIL_WIDTH / 2 if duo_rail else 0
        self.view.layer.borderWidth = 1 if contrast else 0
        if contrast:
            self.view.layer.borderColor = apple_color('control_border').resolvedColorWithTraitCollection(
                self.parent.traitCollection).CGColor
        self.parent.bringSubviewToFront(self.view)
        y = 4
        for index, ((button, _), enabled) in enumerate(zip(self.buttons, visible_items)):
            button.setHidden(not enabled)
            if not enabled:
                continue
            current = self.host.destinations[index] == selected
            item = self.host.root.content[index]
            button.setImage(item.icon._impl.native, forState=0)
            highlighted = current and contrast
            button.layer.cornerRadius = ITEM_SIZE / 2 if duo_rail else 14
            button.tintColor = apple_color('on_selection' if highlighted else 'accent' if current else 'text')
            button.backgroundColor = apple_color(
                'selection' if highlighted else 'transparent' if duo_rail else 'hover' if current else 'surface')
            button.accessibilityTraits = 1 | (4 if current else 0)
            if self.host.destinations[index] == 'settings':
                y = max(y, self.view.bounds.size.height - ITEM_SIZE - 4)
            button.frame = CGRect(((RAIL_WIDTH - ITEM_SIZE) / 2, y), (ITEM_SIZE, ITEM_SIZE))
            y += ITEM_SIZE + ITEM_GAP

    def reflow_content(self):
        if self.host.adapter is self.adapter:
            app = self.app
            if not app.active_host:
                return
            for child in app.routes.body().children:
                container = getattr(child._impl, 'container', None)
                if container is not None:
                    self.adapter.layout_content(container)
            app.adaptive.render()
