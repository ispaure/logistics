"""Window-level system-region wakeups for every native navigation bar."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from weakref import ref
from mobile.ui.metrics import ROW_GAP


def native_geometry(native):
    """Geometry in the current window, including equal-size window moves.

    Never use a screen/model size or a previously retained tab's allocation.
    The window frame matters for system Split View even when its size is stable.
    """
    if native is None:
        return ()
    bounds, safe = getattr(native, 'bounds', None), getattr(native, 'safeAreaInsets', None)
    if bounds is None or safe is None:
        return ()
    window = getattr(native, 'window', None)
    window = window() if callable(window) else window
    frame = native.convertRect(bounds, toView=window) if window is not None else bounds
    window_frame = getattr(window, 'frame', None)
    def rect(value):
        return (float(value.origin.x), float(value.origin.y),
                float(value.size.width), float(value.size.height))
    return (rect(frame), tuple(float(getattr(safe, side, 0)) for side in ('top', 'left', 'bottom', 'right')),
            rect(window_frame) if window_frame is not None else ())


def content_column_top(container, window):
    """Return the top inset for a column beside system controls."""
    native = container.native
    origin = native.convertRect(native.bounds, toView=window).origin
    top = max(0, float(window.safeAreaInsets.top) - float(origin.y))
    responds = getattr(native, 'respondsToSelector', None)
    if responds is None:
        return top
    from rubicon.objc import SEL
    selector = SEL('reservedRegionsOfKind:options:')
    if not responds(selector):
        return top
    from .reader_chrome import occlusion_geometry
    left, right = container.left_inset, float(native.bounds.size.width) - container.right_inset
    # UIKit may omit a trailing rail's regions from a leading child view.
    # Read the whole window, then compare its regions in the column's space.
    window_supports_regions = getattr(window, 'respondsToSelector', None)
    regions = occlusion_geometry(window) if window_supports_regions and window_supports_regions(selector) else ()
    if regions:
        regions = tuple((x - float(origin.x), y - float(origin.y), width, height)
                        for x, y, width, height in regions)
    else:
        regions = occlusion_geometry(native)
    # A window-wide rectangular inset can describe a status/activity cluster
    # entirely inside the excluded side rail. When UIKit reports that top
    # cluster wholly outside the content column, reclaim its rectangular row.
    # Retain hardware clearance for missing or content-intersecting geometry.
    top_regions = [(x, width) for x, y, width, height in regions
                   if width > 0 and height > 0 and y <= top and y + height > 0]
    if top_regions and all(x + width <= left or x >= right for x, width in top_regions):
        # Reclaim the hardware band without moving content above the window.
        top = max(0, -float(origin.y))
    return control_top_clearance(regions, left, right, top)


def compact_content_top(container):
    """Reclaim an empty rectangular band beside a vertical system rail.

    Horizontal title/Back bars retain UIKit's safe area. Reader title headers
    and Home's measured header have their own shared policies below this one.
    """
    from .toolbar import vertical_edge
    controller = getattr(container, 'controller', None)
    if controller is None or not vertical_edge(controller):
        return False
    navigation = getattr(controller, 'navigationController', None)
    navigation = navigation() if callable(navigation) else navigation
    if hasattr(controller, 'navigationBar'):
        navigation = controller
    content = getattr(navigation, 'topViewController', controller)
    item = getattr(content, 'navigationItem', None)
    if (navigation is not None and not navigation.isNavigationBarHidden() and item is not None
            and (item.titleView is not None or item.prompt or item.title)):
        return False
    window = getattr(container.native, 'window', None)
    window = window() if callable(window) else window
    if window is None:
        return False
    top = content_column_top(container, window)
    if abs(container.top_inset - top) <= .5:
        return False
    container.top_inset = top
    return True


def observe_window_occlusions(app, native, *, fallback=None):
    """Read inside root layout, independently of toolkit size notifications.

    The toolkit's window callback suppresses equal-size notifications. An
    expanding media Island does not resize the window, and need not lay out
    an unchanged leaf container. Query the root here so UIKit also tracks this
    root's dependency on reserved regions.
    """
    from .reader_chrome import occlusion_geometry
    regions = occlusion_geometry(native)
    if not regions and fallback is not None and fallback != native:
        regions = occlusion_geometry(fallback)
    if app is None or not getattr(app, 'active_host', False):
        return
    adapter = app.native_host.adapter
    if adapter is None:
        app._ios_window_occlusions = None
        return
    from ...ui.fold_layout import is_iphone_duo
    from .ink_controls import status_regions
    traits = getattr(native, 'traitCollection', None)
    style = getattr(traits, 'userInterfaceStyle', None)
    status = status_regions(native) if is_iphone_duo() else ()
    state = (regions, native_geometry(native), style, status)
    owner = getattr(app, '_ios_window_occlusion_owner', None)
    if owner is not None and owner() is adapter and getattr(app, '_ios_window_occlusions', None) == state:
        return
    app._ios_window_occlusion_owner = ref(adapter)
    app._ios_window_occlusions = state
    if getattr(app, '_ios_occlusion_refresh_pending', False):
        return
    app._ios_occlusion_refresh_pending = True

    def refresh():
        app._ios_occlusion_refresh_pending = False
        if not getattr(app, 'active_host', False):
            app._ios_window_occlusions = None
            return
        host = app.native_host
        adapter = host.adapter
        if adapter is None:
            app._ios_window_occlusions = None
            return
        navigation = list(getattr(adapter, 'navigation', ()))
        # UIKit can move a destination into More's navigation controller. Its
        # live owner is not necessarily in the original controller array.
        for destination in getattr(host, 'destinations', ()):
            navigation.append(adapter.navigation_for(destination))
        outer = getattr(adapter, 'outer_navigation', None)
        if outer is not None:
            navigation.append(outer)
        secondary = getattr(getattr(app, 'adaptive', None), 'secondary', None)
        if secondary is not None:
            navigation.append(secondary)
        seen = set()
        from ...ui.appearance.theme import paint_apple_navigation
        for controller in navigation:
            pointer = getattr(controller, 'ptr', None)
            key = pointer.value if pointer is not None else id(controller)
            if key in seen:
                continue
            seen.add(key)
            # Invalidate the owner as well as its bar. Recreating button groups
            # alone does not establish that the navigation layout was updated.
            # Retain all live items, menu providers and UIKit's own placement.
            reserve_bar_clearance(controller)
            paint_apple_navigation(controller)
            controller.view.setNeedsLayout()
            controller.navigationBar.setNeedsLayout()
            if hasattr(controller, 'setNeedsUpdateOfVerticalBarConfiguration'):
                controller.setNeedsUpdateOfVerticalBarConfiguration()
            # UIKit may already be rotating this hierarchy. Invalidate the
            # bars without forcing a nested native layout pass.
        tabs = getattr(adapter, 'controller', None)
        if tabs is not None:
            tabs.view.setNeedsLayout()
            tabs.tabBar.setNeedsLayout()
        from .ink_controls import paint_status
        paint_status(host)
        style = app._ios_window_occlusions[2]
        previous = getattr(app, '_ios_painted_interface_style', None)
        app._ios_painted_interface_style = style
        if previous is not None and style != previous:
            app.refresh_native_theme()
        app.resize_workspace()

    app.loop.call_soon(refresh)


def control_top_clearance(regions, left, right, safe_top, *, target=44, gap=ROW_GAP):
    """Reserve the full top cluster intersecting a column of touch targets.

    Include detached activity bubbles as well as the camera region. The next
    target must fit below every intersecting region; unrelated columns and
    regions farther down the screen do not consume top clearance.
    """
    top = max(0, safe_top)
    pending = [(y, y + height) for x, y, width, height in regions
               if width > 0 and height > 0 and x < right and x + width > left
               and y + height > 0]
    for start, end in sorted(pending):
        if start < top + target:
            top = max(top, end + gap)
    return top


def reserve_bar_clearance(controller):
    """Let UIKit place native items; configure only its compression preference.

    Reserved regions belong to custom content layout. Native navigation bars
    already avoid system activity and own overflow. Never add a camera/Island
    inset to them; clear only a contribution left by the older app policy.
    """
    from .toolbar import vertical_edge
    from rubicon.objc import SEL
    content = getattr(controller, 'topViewController', None)
    if content is not None:
        item = content.navigationItem
        if item.respondsToSelector(SEL('setVerticalBarCompressionBehavior:')):
            # UIKit's PrefersTabBar lets vertical toolbar items overflow first.
            behavior = 2 if vertical_edge(content) else 0
            if int(item.verticalBarCompressionBehavior) != behavior:
                item.verticalBarCompressionBehavior = behavior
    previous = getattr(controller, '_logistics_occlusion_top', 0)
    if not previous:
        return False
    from rubicon.objc import UIEdgeInsets
    insets = controller.additionalSafeAreaInsets
    # Assigning native insets can synchronously call layout again.
    controller._logistics_occlusion_top = 0
    controller.additionalSafeAreaInsets = UIEdgeInsets(
        max(0, float(insets.top) - previous), insets.left, insets.bottom, insets.right)
    return True
