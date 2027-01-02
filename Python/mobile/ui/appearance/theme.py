"""Theme changes: recolouring live chrome, Android navigation bars and E Ink mode."""

from ..palette import android_palette, argb, eink_enabled
from services.skins import media
from .surfaces import (
    _accent_controls,
    _android_backgrounds,
    _android_boxes,
    _android_webviews,
    _apple_webviews,
    _apple_template_images,
    _paint_android_webview,
    _surfaces,
    _template_icons,
    _widgets,
    apple_color,
    paint_accent_control,
    paint_apple_template_icon,
    paint_surface,
    refresh_apple_palette,
)


def native_theme_configuration(app):
    """Only Android configuration values which change the native palette."""
    if type(app._impl).__module__.startswith('toga_android.'):
        configuration = app._impl.native.getApplicationContext().getResources().getConfiguration()
        return int(configuration.uiMode) & 0x30
    return None


def refresh_appearance(app):
    """Recolour live chrome without replacing editors or transfer owners."""
    if type(app._impl).__module__.startswith('toga_iOS.'):
        refresh_apple_palette()
    if type(app._impl).__module__.startswith('toga_android.'):
        from ..palette import set_android_system_dark
        set_android_system_dark(native_theme_configuration(app) == 0x20)
    for impl in list(_accent_controls):
        paint_accent_control(impl)
    picker = getattr(app, 'accent_controls', None)
    if picker is not None:
        picker.preview_color()
    from ...reading.page_animation import sync_preferences
    sync_preferences(app)
    from ...reading.reader_progress import refresh_progress
    refresh_progress()
    snow = getattr(app, 'seasonal_snow', None)
    if snow is not None:
        snow.refresh()
    for listing in tuple(getattr(app, '_recycled_file_lists', ())):
        listing.refresh_palette()
    if type(app._impl).__module__.startswith('toga_iOS.'):
        host = getattr(app, 'native_host', None)
        window = getattr(app, '_main_window', None)
        if host is not None and window is not None:
            from .skin_refresh import configure
            configure(app)
            apply_apple_bars(host)
            color = apple_color('window')
            window._impl.native.backgroundColor = color
            window._impl.native.tintColor = apple_color('accent')
            window._impl.container.native.backgroundColor = color
            for body in host.bodies.values():
                body._impl._default_background_color = color
                body._impl.native.backgroundColor = color
            if host.adapter is not None:
                for navigation in host.adapter.navigation:
                    navigation.view.backgroundColor = color
                    navigation.navigationBar.tintColor = apple_color('accent')
                host.adapter.controller.tabBar.tintColor = apple_color('accent')
            routes = getattr(app, 'routes', None)
            if routes is not None:
                routes.folders.paint_canvas(retire_snapshots=True)
        for impl, radius in list(_surfaces.items()):
            paint_surface(impl, radius)
        for impl in list(_widgets):
            if type(impl).__module__.startswith('toga_iOS.'):
                impl.set_color(impl.interface.style.color)
        for impl in list(_apple_template_images):
            paint_apple_template_icon(impl)
        for impl in list(_apple_webviews):
            if not getattr(impl.interface, '_document_retired', False):
                impl.native.backgroundColor = apple_color('window')
                impl.native.scrollView.backgroundColor = apple_color('window')
        if hasattr(app, 'chat_view'):
            app.sync_chat_appearance()
        if host is not None and host.adapter is not None:
            routes = getattr(app, 'routes', None)
            if routes is not None:
                destination = host.state.destination
                body = routes.body(destination)
                if body.children:
                    from ...documents.navigation_bar_items import sync_reader_toolbar
                    from ...platform.ios.toolbar import sync_screen
                    view = body.children[0]
                    sync_reader_toolbar(app, view, destination)
                    sync_screen(app, view, destination)
        return
    if not type(app._impl).__module__.startswith('toga_android.'):
        return
    from android import R
    from android.content.res import ColorStateList
    from toga_android.widgets.selection import Selection

    from ..control_icons import refresh_icons
    refresh_icons()
    for impl in list(_template_icons):
        impl.native.setImageTintList(ColorStateList.valueOf(impl.get_theme_color(R.attr.textColorPrimary)))
    from java import jclass

    from ..palette import eink_script
    dark = native_theme_configuration(app) == 0x20
    colors = android_palette(dark)
    jclass('io.github.ispaure.logisticsmobile.SystemChrome').paint(app._impl.native,
        argb(colors['window']), argb(colors['surface']), not dark)
    for impl in list(_android_boxes):
        impl.set_background_color(impl.interface.style.background_color)
    for impl in list(_android_backgrounds):
        if not getattr(impl.interface, '_document_retired', False):
            _paint_android_webview(impl)
    for impl in list(_android_webviews):
        if not (getattr(impl.interface, 'private_closed', False)
                or getattr(impl.interface, '_document_retired', False)):
            impl.native.evaluateJavascript(eink_script(), None)
    for impl in list(_widgets):
        impl.set_color(impl.interface.style.color)
        if isinstance(impl, Selection):
            impl.adapter.notifyDataSetChanged()
    for impl, radius in list(_surfaces.items()):
        paint_surface(impl, radius)
    host = getattr(app, 'native_host', None)
    window = getattr(app, '_main_window', None)
    if host is not None and window is not None:
        from .skin_refresh import configure
        configure(app)
        colour = host.root._impl.get_theme_color(R.attr.colorBackground)
        host.root._impl.native.setBackgroundColor(colour)
        window._impl.container.native_content.setBackgroundColor(colour)
        from android.graphics.drawable import ColorDrawable
        bar = app._impl.native.getSupportActionBar()
        if bar is not None:
            bar.setBackgroundDrawable(ColorDrawable(colour))
            from android.text import SpannableString, Spanned
            from android.text.style import ForegroundColorSpan
            from androidx.appcompat import R as AppCompatR
            foreground = host.root._impl.get_theme_color(R.attr.textColorPrimary)
            title = SpannableString(window.title)
            title.setSpan(ForegroundColorSpan(foreground), 0, title.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            bar.setTitle(title)
            toolbar = app._impl.native.findViewById(AppCompatR.id.action_bar)
            if toolbar is not None and toolbar.getOverflowIcon() is not None:
                toolbar.getOverflowIcon().mutate().setTint(foreground)

    refresh_android_navigation(host)
    if host is not None and getattr(host.adapter, '_reader_action_bar_active', False):
        body = app.routes.body()
        if body.children:
            from ...platform.android.reader_chrome import sync
            sync(app, body.children[0], host.state.destination)


def paint_apple_navigation(controller):
    """Keep vertical navigation backing clear of the content heading."""
    from ...platform.ios.toolbar import bar_traits, vertical_edge

    bar = controller.navigationBar
    vertical = bool(vertical_edge(controller) or vertical_edge(getattr(controller, 'topViewController', None)))
    profile = media.current().profile
    traits = bar_traits(controller)
    ink_style = (profile.simulate, profile.tone, traits.userInterfaceStyle) if profile.high_contrast and traits else None
    mode = ('clear' if vertical else 'solid', ink_style) if vertical or ink_style else None
    previous = getattr(controller, '_logistics_bar_surface', None)
    if previous is not None and previous[0] == mode:
        return
    if mode is None:
        if previous is not None:
            bar.standardAppearance, bar.scrollEdgeAppearance = previous[1]
            controller._logistics_bar_surface = None
        return
    from rubicon.objc import ObjCClass

    original = previous[1] if previous is not None else (bar.standardAppearance, bar.scrollEdgeAppearance)
    appearance = ObjCClass('UINavigationBarAppearance').alloc().init()
    if vertical:
        appearance.configureWithTransparentBackground()
    else:
        appearance.configureWithOpaqueBackground()
        appearance.backgroundColor = apple_color('surface')
        appearance.shadowColor = apple_color('border')
    if ink_style is not None:
        from ...platform.ios.ink_controls import flat_symbol

        chevron = ObjCClass('UIImage').systemImageNamed('chevron.backward')
        indicator = flat_symbol(chevron, traits, size=44)
        appearance.setBackIndicatorImage(indicator, transitionMaskImage=indicator)
    controller._logistics_bar_surface = mode, original
    bar.standardAppearance = appearance
    bar.scrollEdgeAppearance = appearance


def apply_apple_bars(host):
    """Apply the current skin to the retained iOS navigation chrome."""
    from rubicon.objc import ObjCClass
    from ...platform.ios.ink_controls import paint_back, paint_status, paint_tabs
    from ...platform.ios.toolbar import refresh_inline_appearance

    active = media.current().profile.high_contrast
    adapter = host.adapter
    if adapter is None:
        return
    for controller in adapter.navigation:
        paint_apple_navigation(controller)
        paint_back(controller)
    bar = adapter.controller.tabBar
    original = getattr(adapter, '_skin_tab_style', None)
    if active:
        if original is None:
            adapter._skin_tab_style = bar.standardAppearance, bar.scrollEdgeAppearance
        appearance = ObjCClass('UITabBarAppearance').alloc().init()
        appearance.configureWithOpaqueBackground()
        appearance.backgroundColor = apple_color('surface')
        appearance.shadowColor = apple_color('border')
        appearance.selectionIndicatorTintColor = apple_color('transparent')
        bar.standardAppearance = appearance
        bar.scrollEdgeAppearance = appearance
    elif original is not None:
        bar.standardAppearance, bar.scrollEdgeAppearance = original
        adapter._skin_tab_style = None
    paint_tabs(host, active)
    paint_status(host)
    refresh_inline_appearance()
    rail = getattr(adapter, 'destination_rail', None)
    if rail is not None:
        rail.layout()


def refresh_android_navigation(host):
    """Apply the same checked-icon treatment to bottom bars and late-created rails."""
    if host is None or host.adapter is None:
        return
    from android import R
    from android.content.res import ColorStateList
    from com.google.android.material import R as MaterialR

    from ...app.navigation import eink_selection_indicator
    skin = android_palette()
    impl = host.root._impl
    foreground = impl.get_theme_color(R.attr.textColorPrimary)
    accent = impl.get_theme_color(R.attr.colorAccent)
    background = impl.get_theme_color(MaterialR.attr.colorSurface)
    colours = ColorStateList([[R.attr.state_checked], []], [accent, foreground])
    if not hasattr(host.adapter, '_eink_bar_styles'):
        host.adapter._eink_bar_styles = {}
    for index, bar in enumerate((host.adapter.bottom, host.adapter.rail)):
        if bar is not None:
            saved = host.adapter._eink_bar_styles
            if eink_enabled() and index not in saved:
                saved[index] = (bar.getItemActiveIndicatorColor(), bar.getItemRippleColor(),
                                bar.getElevation(), eink_selection_indicator(bar, True))
            if eink_enabled():
                bar.setItemActiveIndicatorColor(ColorStateList.valueOf(argb(skin['selection'])))
                bar.setItemRippleColor(ColorStateList.valueOf(0))
                bar.setElevation(0)
                bar.setItemIconTintList(ColorStateList([[R.attr.state_checked], []], [argb(skin['on_selection']), foreground]))
                bar.setItemTextColor(ColorStateList.valueOf(foreground))
            else:
                if index in saved:
                    indicator, ripple, elevation, geometry = saved.pop(index)
                    eink_selection_indicator(bar, False, geometry)
                    bar.setItemActiveIndicatorColor(indicator)
                    bar.setItemRippleColor(ripple)
                    bar.setElevation(elevation)
                bar.setItemIconTintList(colours)
                bar.setItemTextColor(colours)
                bar.setItemActiveIndicatorColor(ColorStateList.valueOf(
                    (accent & 0xffffff) | 0x22000000))
            bar.setBackgroundColor(background)
            if index == 1 and hasattr(bar, 'setRailDividerColor'):
                bar.setRailDividerColor(argb(skin['selection']) if eink_enabled() else 0)


def configure_android_eink(app):
    """Resolve the mobile skin and update Android's native contrast settings."""
    preferences = media.MediaPreferences.mobile(app.preferences.values)
    media.configure(preferences)
    if type(app._impl).__module__.startswith('toga_iOS.'):
        refresh_apple_palette()
    if type(app._impl).__module__.startswith('toga_android.'):
        from java import jclass
        jclass('io.github.ispaure.logisticsmobile.BooxWindow').configure(app._impl.native)
        from ..palette import set_eink_enabled
        enabled = preferences.profile.high_contrast
        set_eink_enabled(enabled)
        from commonUtils.ui.native.panning_title import (
            set_android_title_motion_suppressed,
        )
        set_android_title_motion_suppressed(enabled)
        # This activity handles uiMode changes; do not recreate document owners.
        delegate = app._impl.native.getDelegate()
        if delegate.getLocalNightMode() != -1:  # MODE_NIGHT_FOLLOW_SYSTEM
            delegate.setLocalNightMode(-1)
