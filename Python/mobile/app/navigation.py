"""Platform-independent destination state; native widgets are presentation only."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.native.navigation_state import NavigationState as DestinationState

DESTINATIONS = ('home', 'files', 'documents', 'chat', 'settings')


def navigation_owner(host):
    return getattr(host, 'workspace_owner', None) or host.window.app


DESTINATION_ITEMS = (
    ('home', 'Home', 'house', 'home'),
    ('files', 'Workspaces', 'square.grid.2x2', 'ic_menu_mapmode'),
    ('documents', 'Documents', 'doc.on.doc', 'ic_menu_edit'),
    ('chat', 'Chat', 'bubble.left.and.bubble.right', 'ic_dialog_email'),
    ('settings', 'Settings', 'gearshape', 'ic_menu_preferences'),
)

# Generated directly from desktop.shell.sidebar.DestinationIcon; both platforms tint
# the same transparent artwork in mobile/ui/assets/. Regenerate with
# mobile_build/build_support/generate_navigation_icons.py.
DESTINATION_ICON_NAMES = {key: 'nav_' + key for key in DESTINATIONS}


def sync_feature_destinations(app):
    """Keep logical tab indices stable while hiding unavailable destinations."""
    host = app.native_host
    available = app.feature_enabled('lm')
    host._feature_destinations = {'chat': available}
    if not available and host.state.destination == 'chat':
        app.show_home()
    item = host.root.content[host.destinations.index('chat')]
    if item.enabled != available:
        changing, host.changing = host.changing, True
        try:
            # UIKit omits disabled OptionItems, retaining their controllers.
            item.enabled = available
        finally:
            host.changing = changing
    sync_android_destination_visibility(host)


def sync_android_destination_visibility(host):
    adapter = host.adapter
    if adapter is None or not hasattr(adapter, 'bottom'):
        return
    features = getattr(host, '_feature_destinations', {})
    # Native OptionItems read the currently mounted menu. A newly constructed
    # rail starts enabled, so retain feature policy independently of that view.
    states = [features[key] if key in features else item.enabled
              for key, item in zip(host.destinations, host.root.content)]
    for index, enabled in enumerate(states):
        for bar in (adapter.bottom, adapter.rail):
            if bar is not None:
                native = bar.getMenu().getItem(index)
                # Material menu setters request layout even for unchanged
                # enabled values. Repeating them prevents startup from settling.
                if native.isEnabled() != enabled:
                    native.setEnabled(enabled)
                if native.isVisible() != enabled:
                    native.setVisible(enabled)


def eink_selection_indicator(bar, enabled, original=None):
    """Make monochrome selection visible without changing native geometry."""
    if enabled:
        if original is None:
            original = (bar.isItemActiveIndicatorEnabled(),
                        bar.getItemActiveIndicatorWidth(), bar.getItemActiveIndicatorHeight(),
                        bar.getItemActiveIndicatorShapeAppearance())
        # MaterialComponents themes can disable indicators entirely. A white
        # checked icon needs an explicitly enabled backing in both presentations.
        bar.setItemActiveIndicatorEnabled(True)
        return original
    if original is not None:
        active, width, height, shape = original
        bar.setItemActiveIndicatorShapeAppearance(shape)
        bar.setItemActiveIndicatorWidth(width)
        bar.setItemActiveIndicatorHeight(height)
        bar.setItemActiveIndicatorEnabled(active)
    return None


def install_destination_icons(host):
    """Install app-owned glyphs on Android bottom bars and wide-screen rails."""
    if host.adapter is not None and hasattr(host.adapter, 'navigation'):
        install_apple_destination_icons(host)
        return
    adapter = host.adapter
    if adapter is None or not hasattr(adapter, 'bottom'):
        return
    install_android_navigation_appearance(host)
    from ..ui.bundled_icons import ICONS
    from android.util import Base64
    from android.graphics import BitmapFactory
    from android.graphics.drawable import BitmapDrawable
    resources = adapter.impl.native.getResources()
    for destination, name in DESTINATION_ICON_NAMES.items():
        data = Base64.decode(ICONS[name], Base64.DEFAULT)
        bitmap = BitmapFactory.decodeByteArray(data, 0, len(data))
        # Bundled 3x artwork has a logical size of 24 dp at every density.
        bitmap.setDensity(480)
        drawable = BitmapDrawable(resources, bitmap)
        index = host.destinations.index(destination)
        for bar in (adapter.bottom, adapter.rail):
            if bar is not None:
                bar.getMenu().getItem(index).setIcon(drawable.getConstantState().newDrawable().mutate())


def create_android_destination_rail(host):
    """Build the app rail without changing the shared navigation adapter contract."""
    adapter = host.adapter
    from android.view import ContextThemeWrapper
    from com.google.android.material import R as MaterialR
    from java import jclass
    context = ContextThemeWrapper(adapter.impl._native_activity,
        MaterialR.style.Theme_MaterialComponents_DayNight)
    rail = jclass('io.github.ispaure.logisticsmobile.DestinationRailView')(
        context, host.destinations.index('settings') + 1)
    for index, label in enumerate(host.labels):
        item = rail.getMenu().add(0, index + 1, index, label)
        icon = adapter.bottom.getMenu().getItem(index).getIcon()
        item.setIcon(icon.getConstantState().newDrawable().mutate())
        item.setContentDescription(label)
    return rail


def install_android_navigation_appearance(host):
    """Keep Android chrome compact, including rails first created by a resize."""
    adapter = host.adapter
    if getattr(adapter, '_logistics_appearance_installed', False):
        return
    original = adapter.set_mode

    def compact_chrome():
        # Ordinary screens own their headings. Document routes explicitly opt
        # into a custom native bar containing their title and existing actions.
        bar = adapter.impl._native_activity.getSupportActionBar()
        if bar is not None and bar.isShowing() and not getattr(adapter, '_reader_action_bar_active', False):
            bar.hide()
        if adapter.rail is not None:
            from android.view import Gravity
            adapter.rail.setMenuGravity(Gravity.TOP)
        if getattr(navigation_owner(host), '_document_tabs_hidden', False):
            adapter.impl.native_navigationview.setVisibility(8)

    def set_mode(mode):
        previous = adapter.mode
        if mode == 'rail' and adapter.rail is None:
            adapter.rail = create_android_destination_rail(host)
        original(mode)
        if adapter.mode != previous:
            sync_android_destination_visibility(host)
            compact_chrome()
            from ..ui.appearance.theme import refresh_android_navigation
            refresh_android_navigation(host)

    adapter.set_mode = set_mode
    adapter._logistics_appearance_installed = True
    # The shared host may already have mounted its default tablet rail before
    # application appearance is installed. Rebind through its normal route-safe
    # transition so OptionItem references and keyboard ownership follow the view.
    if adapter.rail is not None:
        mounted = adapter.mode == 'rail'
        if mounted:
            original('bottom')
        # Saved E Ink geometry belongs to the old native instance.
        getattr(adapter, '_eink_bar_styles', {}).pop(1, None)
        adapter.rail = None
        adapter.rail = create_android_destination_rail(host)
        if mounted:
            original('rail')
    compact_chrome()


class NavigationState(DestinationState):
    def __init__(self, destination='home'):
        super().__init__(DESTINATIONS, destination=destination)


def install_apple_destination_icons(host):
    """Retain real Toga icons so rebuilt tab items cannot restore its star.

    Toga 0.5.7 recreates UITabBarItem from OptionItem.icon when a title or icon
    changes. Assigning only navigation.tabBarItem.image leaves that model empty.
    Render native artwork to tiny cache PNGs and give each OptionItem an Icon;
    UIKit then keeps the same template image through its normal update path.
    """
    from pathlib import Path
    import toga
    from rubicon.objc import ObjCClass, Block, objc_id
    from toga_iOS.libs import UIGraphicsImageRenderer, CGSize, CGRect
    from toga_iOS.images import nsdata_to_bytes
    from ..ui.bundled_icons import ICONS

    cache = Path(navigation_owner(host).paths.cache) / 'navigation-icons-v2'
    cache.mkdir(parents=True, exist_ok=True)
    renderer = UIGraphicsImageRenderer.alloc().initWithSize(CGSize(24, 24))
    scale = int(renderer.format.scale)
    for key, item in zip(host.destinations, host.root.content):
        data = ObjCClass('NSData').alloc().initWithBase64EncodedString(
            ICONS[DESTINATION_ICON_NAMES[key]], options=0)
        image = ObjCClass('UIImage').imageWithData(data)
        if image is None:
            raise ValueError('Missing navigation artwork: ' + key)

        def draw(context):
            ratio = min(24 / float(image.size.width), 24 / float(image.size.height))
            width, height = float(image.size.width) * ratio, float(image.size.height) * ratio
            image.drawInRect(CGRect(((24 - width) / 2, (24 - height) / 2), (width, height)))

        path = cache / f'{key}@{scale}x.png'
        path.write_bytes(nsdata_to_bytes(renderer.PNGDataWithActions(Block(draw, None, objc_id))))
        icon = toga.Icon(path)
        icon._impl.native = icon._impl.native.imageWithRenderingMode(2)
        item.icon = icon
    refresh_apple_tab_items(host)
    install_apple_destination_layout(host)


def install_apple_destination_layout(host):
    """Reproject destination items after UIKit settles its bar axis on launch.

    The initial icon installation can run before the tab controller is attached
    and has inherited the inner display's vertical-bar trait. Rebuilding items
    only then leaves that presentation with stale geometry until a rotation.
    """
    from ..platform.ios.toolbar import vertical_edge
    from ..platform.ios.destination_rail import DestinationRail
    adapter = host.adapter
    adapter.destination_rail = rail = DestinationRail(host)
    container = host.window._impl.container
    original = container.on_native_layout
    pending = False
    projected = None

    def signature():
        from commonUtils.ui.native.keyboard import native_value
        view = adapter.controller.view
        window = native_value(view.window)
        if window is None or min(view.bounds.size.width, view.bounds.size.height) <= 0:
            return None
        return (window.ptr.value, vertical_edge(adapter.controller))

    def refresh():
        nonlocal pending, projected
        pending = False
        adapter.destination_projection_pending = False
        if host.adapter is not adapter:
            return
        rail.layout()
        current = signature()
        if current is None or current == projected:
            return
        # Commit before rebuilding: refresh_tabs can synchronously lay out again.
        projected = current
        changing, host.changing = host.changing, True
        try:
            refresh_apple_tab_items(host)
            if current[1] and not adapter.tabs_hidden():
                # UIKit can report a visible vertical bar with all five items
                # but no rendered controls on cold launch. Reapply visibility
                # after attachment/edge settlement to materialize that bar.
                # Preserve reader/fullscreen and keyboard-owned hidden states.
                adapter.controller.setTabBarHidden(True, animated=False)
                adapter.controller.setTabBarHidden(False, animated=False)
            restore_apple_selection(host)
        finally:
            host.changing = changing

    def layout(value):
        nonlocal pending
        original(value)
        if host.adapter is adapter and not pending:
            pending = True
            adapter.destination_projection_pending = True
            navigation_owner(host).loop.call_soon(refresh)

    container.on_native_layout = layout
    layout(container)


def refresh_apple_tab_items(host):
    """Give the wrapped controllers fresh items after final titles/icons exist.

    iOS 26 can retain the original OptionContainer label's compressed geometry
    when its item is reused by a navigation controller. Selection remeasures it,
    but rebuilding these five app-owned items avoids requiring any selection.
    """
    from rubicon.objc import ObjCClass
    adapter = host.adapter
    for index, (navigation, title) in enumerate(zip(adapter.navigation, host.labels)):
        image = navigation.tabBarItem.image
        navigation.title = title
        navigation.tabBarItem = ObjCClass('UITabBarItem').alloc().initWithTitle(
            title, image=image, tag=index)
        navigation.tabBarItem.accessibilityLabel = title
    adapter.impl.refresh_tabs()
    from services.skins import media
    from ..platform.ios.ink_controls import paint_tabs
    if media.current().profile.high_contrast:
        paint_tabs(host, True)


def apple_destination(host, controller):
    """A tab can expose a workspace wrapper, not its inner navigation stack."""
    return next((key for key, container in zip(host.destinations, host.adapter.impl.sub_containers)
        if container.controller.ptr.value == controller.ptr.value), None)


def apple_reselect_handled(app, tabs, selected):
    """Run a second tap on a tab with pushed pages through the route owner.

    UIKit answers that tap with its own animated pop to the tab's root. Our
    reselection pops and releases the same pages without animation, and the
    two together leave the released page's empty view covering the root:
    Settings then stays blank. Returning True tells the delegate to decline
    UIKit's selection so only the route owner changes the stack.
    """
    current = tabs.selectedViewController
    if app is None or current is None or current.ptr.value != selected.ptr.value:
        return False
    host = app.native_host
    destination = apple_destination(host, selected)
    if destination is None:
        return False
    try:
        depth = host.adapter.route_depth(host.adapter.navigation_for(destination))
    except ValueError:
        return False
    if not depth:
        return False
    host.root.on_select(native_selection=True, native_destination=destination)
    return True


def restore_apple_selection(host):
    """Reapply the committed route through the host's current tab controllers."""
    changing = host.changing
    try:
        host.activate(host.state.destination)
    finally:
        host.changing = changing


def install_apple_selection(app):
    """Commit user navigation only after UIKit has selected its controller.

    Toga's tab-bar callback can precede selection by more than a Python loop
    turn. UITabBarControllerDelegate is authoritative on iPhone and iPad;
    programmatic activate() already owns its selection.
    """
    host = app.native_host
    if host.adapter is None or not hasattr(host.adapter, 'navigation'):
        return
    pending = None
    native_notifications = hasattr(host.adapter, 'controller')

    def selected(widget, *, native_selection=False, native_destination=None, **kwargs):
        nonlocal pending
        if host.changing:
            return
        if native_notifications and not native_selection:
            # The tab-bar signal can report the previous controller. Only the
            # controller delegate supplies an authoritative user selection.
            return
        if pending is not None:
            pending.cancel()
            pending = None
        current = widget.current_tab
        destination = native_destination or (host.destinations[current.index] if current is not None else None)
        if destination is None:
            return
        generation = app.navigation_generation

        def complete():
            nonlocal pending
            pending = None
            if not app.active_host or app.navigation_generation != generation:
                return
            # Capture the chosen destination in the native callback. A delayed
            # layout can rebuild items before Python runs; rereading current_tab
            # here would navigate back to Home and consume the first tap.
            if host.on_select is None or host.on_select(destination) is not False:
                host.state.select(destination)
            restore_apple_selection(host)
            if host.adapter is not None:
                controller = host.adapter.controller
                if native_notifications and native_selection:
                    # Apply the toolkit refresh after the route has set its
                    # toolbar, instead of forcing both the old and new layout.
                    if hasattr(host.adapter, 'navigation_for'):
                        app.adaptive.sync_destination_bar(host.state.destination)
                    controller.refreshContent()
                else:
                    controller.view.setNeedsLayout()
                    controller.view.layoutIfNeeded()
            app.resize_workspace()
        pending = app.loop.call_soon(complete)

    host.root.on_select = selected
    if native_notifications:
        # Both phone bars and iPad sidebars report committed selections here.
        # Keep the delegate alive independently of UIKit's weak reference.
        delegate = apple_selection_delegate().alloc().init()
        delegate.owner = app
        host.adapter.controller.delegate = delegate
        app._apple_tab_selection_delegate = delegate



_apple_selection_delegate = None


def apple_selection_delegate():
    """Authoritative post-selection callbacks for phone tabs and iPad sidebars."""
    global _apple_selection_delegate
    if _apple_selection_delegate is None:
        from rubicon.objc import ObjCClass, objc_method, objc_property

        class LogisticsTabSelectionDelegate(ObjCClass('NSObject')):
            owner = objc_property(object, weak=True)

            @objc_method
            def tabBarController_shouldSelectViewController_(self, controller, selected) -> bool:
                return not apple_reselect_handled(self.owner, controller, selected)

            @objc_method
            def tabBarController_didSelectViewController_(self, controller, selected) -> None:
                app = self.owner
                if app is not None:
                    host = app.native_host
                    destination = apple_destination(host, selected)
                    if destination is not None:
                        host.root.on_select(native_selection=True, native_destination=destination)

        _apple_selection_delegate = LogisticsTabSelectionDelegate
    return _apple_selection_delegate
