"""Semantic colours for the pinned native backends, without changing document data."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import weakref
from commonUtils.ui.native.appearance import (
    SurfacePainter, SurfaceStyle, DynamicAppleColors,
    accessible_name as accessible_name, set_android_background as _set_android_background,
)
from toga.colors import BLACK
from .palette import LIGHT, DARK, argb, android_palette, eink_enabled

_installed = set()
_widgets = weakref.WeakSet()
_surfaces = weakref.WeakKeyDictionary()
_template_icons = weakref.WeakSet()
_android_boxes = weakref.WeakSet()
_android_webviews = weakref.WeakSet()
_android_backgrounds = weakref.WeakSet()
_accent_controls = weakref.WeakSet()


_apple_palette = DynamicAppleColors(lambda dark: DARK if dark else LIGHT)
_apple_accent = (LIGHT['accent'], DARK['accent'])


def apple_color(role):
    return _apple_palette.color(role)


def paint_webview_background(view):
    """Show the window colour behind a web view until its page draws.

    A new native web view is white until its first frame, which flashes on a
    dark theme while a notebook, board or note is built.
    """
    impl = getattr(view, '_impl', None)
    # Private and inline-video views subclass the platform's backend in our modules.
    backend = view.factory.WebView.__module__ if impl is not None else ''
    if backend.startswith('toga_iOS.'):
        # A dynamic colour, so it follows light and dark by itself.
        impl.native.opaque = False
        impl.native.backgroundColor = apple_color('window')
        impl.native.scrollView.backgroundColor = apple_color('window')
    elif backend.startswith('toga_android.'):
        _android_backgrounds.add(impl)
        _paint_android_webview(impl)


def _paint_android_webview(impl):
    if eink_enabled():
        impl.native.setBackgroundColor(argb('#ffffff'))
    else:
        dark = impl.native.getResources().getConfiguration().uiMode & 0x30 == 0x20
        impl.native.setBackgroundColor(argb(android_palette(dark)['window']))


def paint_accent_control(impl):
    """Tint native controls without touching file/folder image assets."""
    import toga
    backend = type(impl).__module__
    if backend.startswith('toga_iOS.'):
        impl.native.tintColor = apple_color('accent')
        if isinstance(impl.interface, toga.Switch):
            impl.native_switch.onTintColor = apple_color('accent')
    elif backend.startswith('toga_android.'):
        if isinstance(impl.interface, toga.ProgressBar):
            paint_eink_progress(impl)
        elif isinstance(impl.interface, toga.Switch) and not eink_enabled():
            from android import R
            from android.content.res import ColorStateList
            colors = android_palette(impl.native.getResources().getConfiguration().uiMode & 0x30 == 0x20)
            impl.native.setThumbTintList(ColorStateList([[R.attr.state_checked], []],
                [argb(colors['accent']), argb(colors['muted'])]))
            impl.native.setTrackTintList(ColorStateList([[R.attr.state_checked], []],
                [(argb(colors['accent']) & 0xffffff) | 0x55000000, argb(colors['border'])]))


def _prepare_surface_button(impl):
    paint_eink_button(impl, outlined=False)


def _finish_android_surface(impl):
    if eink_enabled() and getattr(impl, '_list_row', False):
        from android.content.res import ColorStateList
        # A visible native focus and press highlight for flat rows.
        ripple = 0x66ffffff if getattr(impl, '_surface_eink_selected', False) else 0x66000000
        impl.native.getBackground().setColor(ColorStateList.valueOf(ripple))
    size = getattr(impl, '_android_surface_size', None)
    if size is not None:
        from android.graphics.drawable import LayerDrawable
        from android.view import Gravity
        from commonUtils.ui.native.appearance import set_android_background
        background = LayerDrawable([impl.native.getBackground()])
        extent = impl.scale_in(size)
        background.setLayerSize(0, extent, extent)
        background.setLayerGravity(0, Gravity.CENTER)
        set_android_background(impl.native, background)
    if hasattr(impl, '_control_drawable'):
        from .control_icons import tint_android
        tint_android(impl)


_surface_painter = SurfacePainter(palette=lambda dark: android_palette(dark),
    apple_color=lambda role: apple_color(role), high_contrast=lambda: eink_enabled(),
    prepare_button=_prepare_surface_button, after_paint=_finish_android_surface)


def batch_surfaces():
    return _surface_painter.batch()


def paint_surface(impl, radius):
    background, foreground, outlined = getattr(impl, '_surface_roles', ('surface', None, True))
    button = hasattr(impl.interface, 'on_press')
    eink_outlined = getattr(impl, '_surface_eink_outlined', None)
    if eink_outlined is None:
        eink_outlined = outlined or (button and not getattr(impl, '_list_row', False))
    border = 'control_border' if button and outlined else 'border'
    glass = False
    if type(impl).__module__.startswith('toga_iOS.'):
        bar = getattr(impl, '_native_bar_control', False)
        glass = getattr(impl, '_native_glass_control', False) and not bar
        if bar or glass:
            background, outlined, radius = 'transparent', False, 0
    inset = getattr(impl, '_content_inset',
                    8 if background != 'transparent' and not getattr(impl.interface, 'control_icon', None) else 0)
    if eink_enabled() and getattr(impl, '_surface_eink_selected', False) and foreground:
        foreground = 'text'
    style = SurfaceStyle(radius=radius, background=background, foreground=foreground,
        outlined=outlined, border=border, glass=glass, content_inset=inset,
        trailing_inset=getattr(impl, '_content_trailing_inset', inset),
        high_contrast_outlined=eink_outlined,
        high_contrast_selected=getattr(impl, '_surface_eink_selected', False),
        accessory=getattr(impl, '_settings_accessory', None))
    _surface_painter.paint(impl, style)


def template_icon(widget):
    from commonUtils.ui.native.presentation import template_icon as native_template_icon
    native_template_icon(widget)
    if type(widget._impl).__module__.startswith('toga_android.'):
        _template_icons.add(widget._impl)
        from android import R
        from android.content.res import ColorStateList
        widget._impl.native.setImageTintList(ColorStateList.valueOf(widget._impl.get_theme_color(R.attr.textColorPrimary)))
    return widget


def action_button(button, *, destructive=False, secondary=False):
    """Apply the command role while retaining native disabled and focus states."""
    role = 'destructive' if destructive else 'secondary' if secondary else 'primary'
    button.action_role = role
    button._impl._action_role = button.action_role
    _widgets.add(button._impl)
    foreground = {'destructive': 'destructive', 'secondary': 'text', 'primary': 'accent'}[role]
    return surface(button, radius=8, foreground=foreground, outlined=role == 'secondary')


def outline_command(impl):
    """Default for native buttons; rows and selections can override explicitly.

    Called during backend creation, before the interface has its _impl assigned.
    Do not set _row_hint: list_button must still install its shrinking row hint.
    """
    impl._surface_roles = ('surface', 'text', False)
    _surfaces[impl] = 8
    paint_surface(impl, 8)


def list_button(button):
    """Keep native row sizing/alignment and the app's filled surface."""
    from commonUtils.ui.native.presentation import list_button as native_list_button
    native_list_button(button)
    if button._impl in _surfaces:
        paint_surface(button._impl, _surfaces[button._impl])
    return button


def described_button(button, description):
    """Put a smaller italic description inside a native two-line button."""
    list_button(button)
    button.description = description
    text = button.text + '\n' + description
    start = len(button.text) + 1
    backend = type(button._impl).__module__
    if backend.startswith('toga_iOS.'):
        from rubicon.objc import ObjCClass, NSRange
        native = button._impl.native
        font = ObjCClass('UIFont')
        title = ObjCClass('NSMutableAttributedString').alloc().initWithString(text,
            attributes={'NSFont': native.titleLabel.font})
        title.addAttribute('NSFont', value=font.italicSystemFontOfSize(12),
                           range=NSRange(start, len(description)))
        native.titleLabel.numberOfLines = 2
        native.setAttributedTitle(title, forState=0)
        native.accessibilityHint = description
    elif backend.startswith('toga_android.'):
        native = button._impl.native
        from android.graphics import Typeface
        from android.text import SpannableString, Spanned
        from android.text.style import AbsoluteSizeSpan, StyleSpan
        title = SpannableString(text)
        for span in (StyleSpan(Typeface.ITALIC), AbsoluteSizeSpan(12, True)):
            title.setSpan(span, start, len(text), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        native.setSingleLine(False)
        native.setMaxLines(2)
        native.setText(title)
        native.setContentDescription(text[:start - 1] + '. ' + description)
    return button


def selection_row(row, selected, controls=(), *, eink_outlined=None):
    """Paint a selection and its child targets as one readable surface.

    Declared child roles keep ordinary theme colors, while high contrast uses
    the same inverted foreground for every selected title and template icon.
    """
    surface(row, radius=8, background='hover' if selected else 'surface',
            outlined=False, eink_outlined=selected if eink_outlined is None else eink_outlined,
            eink_selected=selected)

    def descendants(parent):
        for child in parent.children:
            roles = getattr(child._impl, '_surface_roles', None)
            if roles is not None and roles[1]:
                yield child, roles[1]
            yield from descendants(child)

    targets = dict(descendants(row))
    targets.update((control, role) for control, role in controls if control is not None)
    for control, foreground in targets.items():
        surface(control, radius=0, background='transparent', foreground=foreground,
                outlined=False, eink_outlined=False, eink_selected=selected)
    return row


def hierarchy_row_style(row, selected=False):
    """One quiet browser-style row for contents and documentation trees."""
    from ..workspaces.style import folder_row, folder_name
    folder_row(row)
    folder_name(row.title_button)
    selection_row(row, selected, ((row.title_button, 'text'), (row.disclosure, 'muted')))
    row.title_button.style.font_weight = 'bold' if selected else 'normal'
    backend = type(row.title_button._impl).__module__
    if backend.startswith('toga_iOS.'):
        row.title_button._impl.native.accessibilityTraits = 1 | (4 if selected else 0)
    elif backend.startswith('toga_android.'):
        row.title_button._impl.native.setSelected(selected)
    return row


def reserve_navigation(app, *, view=None):
    """Reserve only the measured floating-bar overlap, for the active screen."""
    adapter = app.native_host.adapter
    if adapter is None or not hasattr(adapter, 'navigation'):
        # Android: a route ending in a document area reaches the display edge.
        from ..documents.area import android_route
        android_route(app, view)
        return
    if view is None:
        body = app.routes.body()
        if not body.children:
            return
        from .scroll_edges import refresh_scroll_panel
        view = body if refresh_scroll_panel(body) else body.children[0]
    # Chat owns composer clearance; fullscreen comics hide their navigation.
    # Readers with controls still need room above a floating destination bar.
    if (view is getattr(app, 'chat_view', None) or getattr(view, '_comic_fullscreen', False)
            or getattr(view, '_reader_fullscreen', False) or getattr(view, '_graph_canvas', False)):
        return
    container = view._impl.container
    if container is None or container.native.bounds.size.height <= 0:
        return
    if getattr(view, '_reading_frame', False):
        view._navigation_margin = view._reading_frame_owner.margin
    elif not hasattr(view, '_navigation_margin'):
        view._navigation_margin = view.style.margin_bottom
    extra = 0
    bar = adapter.controller.tabBar
    hidden = adapter.tabs_hidden() if hasattr(adapter, 'tabs_hidden') else bool(bar.isHidden())
    if not hidden:
        window = app.main_window._impl.native
        viewport = container.native.convertRect(container.native.bounds, toView=window)
        bounds = bar.convertRect(bar.bounds, toView=window)
        from features.lm.mobile.presentation import COMPOSER_BOTTOM_GAP, navigation_clearance
        extra = navigation_clearance(float(viewport.origin.y + container.top_inset),
            float(viewport.origin.y + viewport.size.height - container.bottom_inset),
            float(bounds.origin.y), float(bounds.size.height), bar_width=float(bounds.size.width)) - COMPOSER_BOTTOM_GAP
    # A vertical bar can leave the root container's bottom inset at zero
    # while the window still reserves a Home-indicator strip. Foreground rows
    # must honor that strip independently of the destination bar's axis.
    window = app.main_window._impl.native
    viewport = container.native.convertRect(container.native.bounds, toView=window)
    bottom = float(viewport.origin.y + viewport.size.height - container.bottom_inset)
    home_bottom = float(window.safeAreaInsets.bottom)
    safe_bottom = float(window.bounds.size.height) - home_bottom
    from commonUtils.ui.readers.layout import remaining_clearance
    from ..reading.reader_edges import footer_bottom_extension
    extension = footer_bottom_extension(view, home_bottom)
    # Documents draw beneath the Home indicator: notebooks and embedded
    # canvases keep their own controls clear, and a document area gives its
    # content the covered height as a scroll inset (mobile/documents/area.py).
    from ..documents.area import edge_document, release, reserve
    base = view._navigation_margin
    if not edge_document(view):
        release(view)
        extra = max(extra, remaining_clearance(bottom - extension, safe_bottom))
    elif reserve(view, max(extra, remaining_clearance(bottom, safe_bottom))):
        # The area reaches the edge itself; a route margin would lift it again.
        base = extra = 0
    from .scroll_edges import sync_bottom
    if sync_bottom(view, inset=container.bottom_inset, overlap=extra):
        return
    margin = base + extra
    if view.style.margin_bottom != margin:
        view.style.margin_bottom = margin


def surface(widget, *, radius=12, background='surface', foreground=None, outlined=False,
            eink_outlined=None, eink_selected=False):
    """Paint a native surface, with automatic E Ink outlines for commands."""
    # Overflow is a neutral command even inside accent-coloured browser bars.
    if getattr(widget, 'control_icon', None) in {'more', 'overflow'}:
        foreground = 'text'
    if eink_outlined is None and outlined:
        eink_outlined = True
    widget._impl._surface_roles = (background, foreground, outlined)
    widget._impl._surface_eink_outlined = eink_outlined
    widget._impl._surface_eink_selected = eink_selected
    if foreground and hasattr(widget, 'on_press'):
        widget._impl._row_hint = True
    _surfaces[widget._impl] = radius
    paint_surface(widget._impl, radius)
    return widget


def select_apple_item(impl, index, item, *, select):
    """Refresh UIPickerView's row count before choosing from a replaced source."""
    impl.native_picker.reloadAllComponents()
    return select(impl, index, item)


def commit_apple_selection(picker, row):
    """Close the input field's picker before a user selection changes routes."""
    item = picker.interface.items[row]
    picker.native.text = picker.interface._title_for_item(item)
    # UITextField owns first-responder status; UIPickerView is its inputView.
    picker.native.resignFirstResponder()
    picker.interface.on_change()


def show_android_dialog(impl, host_window, future, *, show):
    """Give intervention alerts a consistent scrim across Android themes."""
    if impl.native is not None:
        from android.view import WindowManager
        window = impl.native.getWindow()
        if window is not None:
            window.addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
            window.setDimAmount(0.5)
    return show(impl, host_window, future)


def install_appearance(app):
    """Install each backend's application policy once per process."""
    backend = type(app._impl).__module__
    if backend in _installed:
        return
    if backend.startswith('toga_iOS.'):
        _install_ios_appearance(app)
    elif backend.startswith('toga_android.'):
        _install_android_appearance(app)
    else:
        return
    _installed.add(backend)


def _install_ios_appearance(app):
    from toga_iOS.widgets.switch import Switch
    original_switch_create = Switch.create
    def create_switch(impl):
        original_switch_create(impl)
        _accent_controls.add(impl)
        paint_accent_control(impl)
    Switch.create = create_switch
    from ..platform.ios.reader_chrome import install
    install()
    from rubicon.objc import ObjCInstance, objc_method, send_super, objc_id
    import toga_iOS.widgets.box as box_module
    # CALayer stores a resolved CGColor. Refresh card strokes when UIKit
    # changes traits, while dynamic text/background colours update themselves.
    class LogisticsSurfaceView(box_module.TogaView):
        @objc_method
        def traitCollectionDidChange_(self, previous: objc_id) -> None:
            send_super(__class__, self, 'traitCollectionDidChange:', previous, argtypes=[objc_id])
            impl = self.impl
            if impl in _surfaces:
                paint_surface(impl, _surfaces[impl])
            callback = getattr(impl.interface, '_notebook_thumbnail_appearance_changed', None) if impl else None
            if callback is not None and (not previous
                    or ObjCInstance(previous).userInterfaceStyle != self.traitCollection.userInterfaceStyle):
                callback()
    box_module.TogaView = LogisticsSurfaceView
    import toga_iOS.widgets.scrollcontainer as scroll_module

    class LogisticsScrollView(scroll_module.TogaScrollView):
        @objc_method
        def refreshContent(self) -> None:
            # Toga queues this selector during layout. UIKit may retain
            # the view after its weak Python interface has been collected.
            interface = self.interface
            if interface is not None and interface.content is not None:
                interface.content.refresh()

        @objc_method
        def scrollViewDidScroll_(self, scroll_view) -> None:
            interface = self.interface
            if interface is not None:
                interface.on_scroll()

    scroll_module.TogaScrollView = LogisticsScrollView
    from ctypes import c_bool
    from rubicon.objc.types import CGPoint
    import toga_iOS.widgets.button as button_module

    class LogisticsActionButton(button_module.TogaButton):
        @objc_method
        def traitCollectionDidChange_(self, previous: objc_id) -> None:
            send_super(__class__, self, 'traitCollectionDidChange:', previous, argtypes=[objc_id])
            # UIKit resolves dynamic colors itself. The layer border is a
            # static CGColor; refresh it without replacing button configuration
            # and title state while UIKit is processing the trait transition.
            if self.impl in _surfaces and self.layer.borderWidth:
                color = apple_color('control_border').resolvedColorWithTraitCollection(self.traitCollection)
                self.layer.borderColor = color.CGColor

        @objc_method
        def pointInside_withEvent_(self, point: CGPoint, event: objc_id) -> bool:
            inside = send_super(__class__, self, 'pointInside:withEvent:', point, event,
                                restype=c_bool, argtypes=[CGPoint, objc_id])
            if not inside or self.impl is None:
                return bool(inside)
            # The visible boundary is the touch target, including its edges.
            outlined = getattr(self.impl, '_surface_roles', (None, None, False))[2]
            filled = getattr(self.impl, '_surface_roles', ('transparent',))[0] != 'transparent'
            if (filled or outlined or getattr(self.impl, '_row_hint', False) or self.bounds.size.width <= 52
                    or self.configuration is not None):
                return True
            title = self.titleRectForContentRect(self.bounds)
            left, right = title.origin.x, title.origin.x + title.size.width
            if self.imageForState(0) is not None:
                image = self.imageRectForContentRect(self.bounds)
                left = min(left, image.origin.x)
                right = max(right, image.origin.x + image.size.width)
            # Plain text still needs a complete 44-point target. Keep it
            # inside the button so adjacent commands never steal touches.
            center = (left + right) / 2
            half = max(22, (right - left) / 2 + 2)
            return max(0, center - half) <= point.x <= min(self.bounds.size.width, center + half)

    button_module.TogaButton = LogisticsActionButton
    original_create_button = button_module.Button.create
    def create_action_button(impl):
        original_create_button(impl)
        outline_command(impl)
        from rubicon.objc import SEL
        impl.native.removeTarget(impl.native, action=SEL('onPress:'), forControlEvents=1)
        impl.native.addTarget(impl.native, action=SEL('onPress:'), forControlEvents=1 << 6)
    button_module.Button.create = create_action_button
    from toga_iOS.widgets.base import Widget
    from toga_iOS.widgets.button import Button
    original_background = Widget.set_background_color
    def set_background(impl, value):
        if value is None and isinstance(impl, (TextInput, MultilineTextInput, Selection)):
            impl._default_background_color = apple_color('surface')
        original_background(impl, value)
        if impl in _surfaces:
            paint_surface(impl, _surfaces[impl])
    Widget.set_background_color = set_background
    original_button_color = Button.set_color
    def button_color(impl, value):
        if impl in _surfaces:
            paint_surface(impl, _surfaces[impl])
            return
        if value is None:
            impl.native.tintColor = apple_color('accent')
        original_button_color(impl, value)
    Button.set_color = button_color
    from toga_iOS.widgets.label import Label
    from toga_iOS.widgets.textinput import TextInput
    from toga_iOS.widgets.multilinetextinput import MultilineTextInput
    import toga_iOS.widgets.selection as selection_module

    class LogisticsPickerView(selection_module.TogaPickerView):
        @objc_method
        def pickerView_didSelectRow_inComponent_(
                self, picker_view: objc_id, row: int, component: int) -> None:
            commit_apple_selection(self, row)

    selection_module.TogaPickerView = LogisticsPickerView
    Selection = selection_module.Selection
    original_select_item = Selection.select_item
    def select_item(impl, index, item):
        return select_apple_item(impl, index, item, select=original_select_item)
    Selection.select_item = select_item
    for cls in (Label, TextInput, MultilineTextInput, Selection):
        original = cls.set_color
        def set_color(impl, value, previous=original):
            if isinstance(impl, Label) and impl in _surfaces and impl._surface_roles[1]:
                impl.native.textColor = apple_color(impl._surface_roles[1])
                return
            if value not in (None, BLACK):
                return previous(impl, value)
            impl.native.textColor = apple_color('text')
            placeholder = getattr(impl, 'placeholder_label', None)
            if placeholder is not None:
                placeholder.textColor = apple_color('muted')
                placeholder.alpha = 1.0
        cls.set_color = set_color
    for cls in (TextInput, MultilineTextInput, Selection):
        original = cls.create
        def create(impl, previous=original):
            previous(impl)
            _accent_controls.add(impl)
            impl.native.backgroundColor = apple_color('surface')
            if not isinstance(impl, Selection):
                impl.native.tintColor = apple_color('accent')
            if isinstance(impl, MultilineTextInput):
                # The navigation host already reserves keyboard/safe areas.
                # UIKit's automatic text-view insets can exceed a compact
                # editor's height; iOS 26's scroll-edge veil then covers its
                # text while typing. Keep scrolling inside the measured box.
                impl.native.contentInsetAdjustmentBehavior = 2  # never
                from rubicon.objc import SEL
                for edge in ('topEdgeEffect', 'bottomEdgeEffect'):
                    if impl.native.respondsToSelector(SEL(edge)):
                        getattr(impl.native, edge).hidden = True
        cls.create = create


def _install_android_appearance(app):
    from toga_android.dialogs import BaseDialog
    original_show_dialog = BaseDialog.show
    def show_dialog(impl, host_window, future):
        return show_android_dialog(impl, host_window, future, show=original_show_dialog)
    BaseDialog.show = show_dialog
    from android import R
    from android.content.res import ColorStateList
    from toga_android.widgets.label import TextViewWidget
    from toga_android.widgets.progressbar import ProgressBar
    from toga_android.widgets.selection import Selection
    from toga_android.widgets import button as android_button
    from toga_android.widgets.label import Label
    from toga_android.widgets.textinput import TextInput
    from com.google.android.material import R as MaterialR
    from android.text import TextUtils
    from travertino.size import at_least
    from toga_android.widgets.base import Widget
    from toga_android.widgets.switch import Switch
    from android.view import View
    from java import dynamic_proxy

    class ButtonClick(dynamic_proxy(View.OnClickListener)):
        def __init__(self, button_impl):
            super().__init__()
            # The native Button retains its Java listener. A strong reference
            # back to the implementation leaves the entire widget graph alive.
            self.button = weakref.ref(button_impl)

        def onClick(self, _view):
            button = self.button()
            if button is not None:
                button.interface.on_press()

    # Match the weak back-reference used by Toga's Android text and scroll
    # callbacks. The pinned Button.create still resolves this listener here.
    android_button.TogaOnClickListener = ButtonClick
    Button = android_button.Button
    original_theme_color = Widget.get_theme_color
    roles = {R.attr.colorBackground: 'window', MaterialR.attr.colorSurface: 'surface',
             R.attr.colorButtonNormal: 'surface', R.attr.textColorPrimary: 'text',
             R.attr.textColorSecondary: 'muted', R.attr.colorControlNormal: 'border',
             R.attr.colorAccent: 'accent'}
    def theme_color(impl, attribute):
        role = roles.get(attribute)
        if role is None:
            return original_theme_color(impl, attribute)
        colors = android_palette(impl.native.getResources().getConfiguration().uiMode & 0x30 == 0x20)
        return argb(colors[role])
    Widget.get_theme_color = theme_color
    original_create = Button.create
    original_rehint = Button.rehint
    def create_button(impl):
        original_create(impl)
        outline_command(impl)
        impl.native.setAllCaps(False)
        impl.native.setSingleLine(True)
        impl.native.setEllipsize(TextUtils.TruncateAt.END)
    def rehint_button(impl):
        original_rehint(impl)
        if not impl._icon:
            natural = impl.interface.intrinsic.width.value
            impl.interface.intrinsic.width = at_least(44 if impl.interface.style.flex else min(natural, 256))
    Button.create = create_button
    Button.rehint = rehint_button
    original_progress_create = ProgressBar.create
    def create_progress(impl):
        original_progress_create(impl)
        _accent_controls.add(impl)
        paint_eink_progress(impl)
    ProgressBar.create = create_progress
    original = TextViewWidget.set_color
    def set_color(impl, value):
        _widgets.add(impl)
        restore_eink_button(impl)
        if isinstance(impl, Label) and impl in _surfaces and impl._surface_roles[1]:
            paint_surface(impl, _surfaces[impl])
            return
        if not eink_enabled() and value not in (None, BLACK):
            return original(impl, value)
        impl.native.setTextColor(impl.get_theme_color(R.attr.textColorPrimary))
        if isinstance(impl, TextInput):
            impl.native.setHintTextColor(impl.get_theme_color(R.attr.textColorSecondary))
            surface = impl.get_theme_color(MaterialR.attr.colorSurface)
            accent = impl.get_theme_color(R.attr.colorAccent)
            normal = impl.get_theme_color(R.attr.colorControlNormal)
            impl.native.setBackgroundTintList(ColorStateList([[R.attr.state_focused], []], [accent, normal]))
            impl.native_toplevel.setBackgroundColor(surface)
        if isinstance(impl, Switch):
            paint_eink_switch(impl)
            _accent_controls.add(impl)
            paint_accent_control(impl)
        if isinstance(impl, Button):
            attribute = MaterialR.attr.colorSurface if getattr(impl, '_list_row', False) else R.attr.colorButtonNormal
            impl.native.setBackgroundTintList(ColorStateList.valueOf(impl.get_theme_color(attribute)))
            if impl in _surfaces:
                paint_surface(impl, _surfaces[impl])
            elif eink_enabled():
                paint_eink_button(impl)
    TextViewWidget.set_color = set_color
    def selection_color(impl, value):
        _widgets.add(impl)
        impl.native.setBackgroundTintList(ColorStateList.valueOf(impl.get_theme_color(R.attr.textColorSecondary)))
        child = impl.native.getChildAt(0)
        if child is not None:
            child.setTextColor(impl.get_theme_color(R.attr.textColorPrimary))
    Selection.set_color = selection_color
    from toga_android.widgets.box import Box
    original_box_background = Box.set_background_color
    def box_background(impl, value):
        _android_boxes.add(impl)
        if eink_enabled():
            impl.native_toplevel.setBackgroundColor(argb('#ffffff'))
        else:
            original_box_background(impl, value)
    Box.set_background_color = box_background
    from toga_android.widgets.webview import WebView
    from ..platform.android.markdown_font import install_font_responses
    install_font_responses()
    original_content = WebView.set_content
    from ..platform.android.inline_html import load_inline_html
    def web_content(impl, root_url, content):
        from .palette import eink_html
        from ..platform.android.markdown_font import style_markdown
        _android_webviews.add(impl)
        content = eink_html(style_markdown(content, impl=impl))
        max_bytes = getattr(impl.interface, 'max_html_bytes', 2 * 1024 * 1024)
        if getattr(impl.interface, 'private_configured', False) and len(content.encode('utf-8')) > max_bytes:
            raise ValueError('Private HTML exceeds the memory-only limit after appearance styling.')
        load_inline_html(impl, root_url, content, fallback=original_content)
    WebView.set_content = web_content


def native_theme_configuration(app):
    """Only Android configuration values which change the native palette."""
    if type(app._impl).__module__.startswith('toga_android.'):
        configuration = app._impl.native.getApplicationContext().getResources().getConfiguration()
        return int(configuration.uiMode) & 0x30
    return None


def refresh_appearance(app):
    """Recolour live chrome without replacing editors or transfer owners."""
    # UIKit caches dynamic providers by traits; a new accent also needs a new
    # provider when the system appearance itself has not changed.
    global _apple_palette, _apple_accent
    accent = (LIGHT['accent'], DARK['accent'])
    if type(app._impl).__module__.startswith('toga_iOS.') and accent != _apple_accent:
        _apple_palette = DynamicAppleColors(lambda dark: DARK if dark else LIGHT)
        _apple_accent = accent
    if type(app._impl).__module__.startswith('toga_android.'):
        from .palette import set_android_system_dark
        set_android_system_dark(native_theme_configuration(app) == 0x20)
    for impl in list(_accent_controls):
        paint_accent_control(impl)
    picker = getattr(app, 'accent_controls', None)
    if picker is not None:
        picker.preview_color()
    from ..reading.page_animation import sync_preferences
    sync_preferences(app)
    from ..reading.reader_progress import refresh_progress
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
        if hasattr(app, 'chat_view'):
            app.sync_chat_appearance()
        return
    if not type(app._impl).__module__.startswith('toga_android.'):
        return
    from android import R
    from toga_android.widgets.selection import Selection
    from android.content.res import ColorStateList
    from .control_icons import refresh_icons
    refresh_icons()
    for impl in list(_template_icons):
        impl.native.setImageTintList(ColorStateList.valueOf(impl.get_theme_color(R.attr.textColorPrimary)))
    from .palette import eink_script
    from java import jclass
    dark = native_theme_configuration(app) == 0x20
    colors = android_palette(dark)
    jclass('io.github.ispaure.logisticsmobile.SystemChrome').paint(app._impl.native,
        argb(colors['window']), argb(colors['surface']), eink_enabled() or not dark)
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
            from ..platform.android.reader_chrome import sync
            sync(app, body.children[0], host.state.destination)


def refresh_android_navigation(host):
    """Apply the same checked-icon treatment to bottom bars and late-created rails."""
    if host is None or host.adapter is None:
        return
    from android import R
    from ..app.navigation import eink_selection_indicator
    from android.content.res import ColorStateList
    from com.google.android.material import R as MaterialR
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
                bar.setItemActiveIndicatorColor(ColorStateList.valueOf(argb('#000000')))
                bar.setItemRippleColor(ColorStateList.valueOf(0))
                bar.setElevation(0)
                bar.setItemIconTintList(ColorStateList([[R.attr.state_checked], []], [argb('#ffffff'), foreground]))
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
                bar.setRailDividerColor(argb('#000000') if eink_enabled() else 0)


def configure_android_eink(app):
    """Android is a single-activity host; other platforms keep their own themes."""
    if type(app._impl).__module__.startswith('toga_android.'):
        from java import jclass
        jclass('io.github.ispaure.logisticsmobile.BooxWindow').configure(app._impl.native)
        from .palette import set_eink_enabled
        enabled = app.preferences.values['android_eink'] == 'true'
        set_eink_enabled(enabled)
        from commonUtils.ui.native.panning_title import set_android_title_motion_suppressed
        set_android_title_motion_suppressed(enabled)
        # This activity handles uiMode changes; do not recreate document owners.
        delegate = app._impl.native.getDelegate()
        mode = 1 if enabled else -1  # MODE_NIGHT_NO / MODE_NIGHT_FOLLOW_SYSTEM
        if delegate.getLocalNightMode() != mode:
            delegate.setLocalNightMode(mode)


def restore_eink_button(impl):
    saved = getattr(impl, '_eink_button_style', None)
    if saved is not None and not eink_enabled():
        background, animator, elevation = saved
        _set_android_background(impl.native, background)
        impl.native.setStateListAnimator(animator)
        impl.native.setElevation(elevation)
        del impl._eink_button_style


def paint_eink_button(impl, *, outlined=True):
    from android.graphics.drawable import GradientDrawable
    from android.content.res import ColorStateList
    if not hasattr(impl, '_eink_button_style'):
        impl._eink_button_style = impl.native.getBackground(), impl.native.getStateListAnimator(), impl.native.getElevation()
    filled = getattr(impl, '_action_role', None) == 'primary'
    background = '#000000' if filled else '#ffffff'
    drawable = GradientDrawable()
    drawable.setColor(argb(background))
    drawable.setCornerRadius(impl.scale_in(_surfaces.get(impl, 8)))
    if outlined and not getattr(impl, '_eink_borderless', False):
        drawable.setStroke(max(1, impl.scale_in(1)), argb('#000000'))
    _set_android_background(impl.native, drawable)
    impl.native.setBackgroundTintList(ColorStateList.valueOf(argb(background)))
    impl.native.setTextColor(argb('#ffffff' if filled else '#000000'))
    impl.native.setStateListAnimator(None)
    impl.native.setElevation(0)


def paint_eink_switch(impl):
    if eink_enabled():
        if not hasattr(impl, '_eink_switch_style'):
            impl._eink_switch_style = (impl.native.getThumbDrawable(), impl.native.getTrackDrawable(),
                impl.native.getThumbTintList(), impl.native.getTrackTintList())
        from android.graphics.drawable import GradientDrawable
        thumb, track = GradientDrawable(), GradientDrawable()
        thumb.setColor(argb('#000000'))
        thumb.setSize(impl.scale_in(20), impl.scale_in(24))
        track.setColor(argb('#ffffff'))
        track.setStroke(max(1, impl.scale_in(1)), argb('#000000'))
        track.setSize(impl.scale_in(44), impl.scale_in(24))
        impl.native.setThumbTintList(None)
        impl.native.setTrackTintList(None)
        impl.native.setThumbDrawable(thumb)
        impl.native.setTrackDrawable(track)
        impl.native.jumpDrawablesToCurrentState()
    elif hasattr(impl, '_eink_switch_style'):
        thumb, track, thumb_tint, track_tint = impl._eink_switch_style
        impl.native.setThumbDrawable(thumb)
        impl.native.setTrackDrawable(track)
        impl.native.setThumbTintList(thumb_tint)
        impl.native.setTrackTintList(track_tint)
        del impl._eink_switch_style


def paint_eink_progress(impl):
    """Tint the native indicator in place, preserving its geometry and state."""
    native = impl.native
    if eink_enabled():
        if hasattr(impl, '_eink_progress_tints'):
            return
        from android.content.res import ColorStateList
        impl._eink_progress_tints = (native.getProgressTintList(), native.getProgressBackgroundTintList(),
                                     native.getIndeterminateTintList())
        fill = ColorStateList.valueOf(argb('#000000'))
        track = ColorStateList.valueOf(argb('#767676'))
        native.setProgressTintList(fill)
        native.setProgressBackgroundTintList(track)
        native.setIndeterminateTintList(fill)
    elif hasattr(impl, '_eink_progress_tints'):
        fill, track, indeterminate = impl._eink_progress_tints
        native.setProgressTintList(fill)
        native.setProgressBackgroundTintList(track)
        native.setIndeterminateTintList(indeterminate)
        del impl._eink_progress_tints
