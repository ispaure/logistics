"""Painted native surfaces and the registries of live controls they recolour."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import weakref

from commonUtils.ui.native.appearance import (
    DynamicAppleColors,
    SurfacePainter,
    SurfaceStyle,
)
from commonUtils.ui.native.appearance import (
    accessible_name as accessible_name,
)
from commonUtils.ui.native.appearance import (
    set_android_background as _set_android_background,
)

from ..palette import DARK, LIGHT, android_palette, argb, eink_enabled
from services.skins import high_contrast, media

_widgets = weakref.WeakSet()
_surfaces = weakref.WeakKeyDictionary()
_template_icons = weakref.WeakSet()
_apple_template_images = weakref.WeakKeyDictionary()
_android_boxes = weakref.WeakSet()
_android_webviews = weakref.WeakSet()
_android_backgrounds = weakref.WeakSet()
_apple_webviews = weakref.WeakSet()
_accent_controls = weakref.WeakSet()


_apple_palette = DynamicAppleColors(lambda dark: DARK if dark else LIGHT)
_apple_accent = (LIGHT['accent'], DARK['accent'], media.current().profile)


def refresh_apple_palette():
    """Rebuild the UIKit dynamic palette when the accent changed.

    UIKit caches dynamic providers by traits, so a new accent needs a new
    provider even when the system appearance itself has not changed.
    """
    global _apple_palette, _apple_accent
    profile = media.current().profile
    accent = (LIGHT['accent'], DARK['accent'], profile)
    if accent != _apple_accent:
        _apple_palette = DynamicAppleColors(
            lambda dark: high_contrast.colors(profile, dark) if profile.high_contrast else DARK if dark else LIGHT)
        _apple_accent = accent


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
        # A dynamic colour, so it follows light and dark by itself. Call the
        # setter: Rubicon maps ``opaque`` (getter ``isOpaque``) to no setter on
        # WKWebView, so assigning the attribute left the view opaque and white.
        impl.native.setOpaque_(False)
        try:
            _apple_webviews.add(impl)
        except TypeError:
            # A bridge that cannot be weakly retained still gets the initial paint.
            pass
        impl.native.backgroundColor = apple_color('window')
        impl.native.scrollView.backgroundColor = apple_color('window')
    elif backend.startswith('toga_android.'):
        _android_backgrounds.add(impl)
        _paint_android_webview(impl)


def _paint_android_webview(impl):
    dark = impl.native.getResources().getConfiguration().uiMode & 0x30 == 0x20
    impl.native.setBackgroundColor(argb(android_palette(dark)['window']))


def paint_accent_control(impl):
    """Tint native controls without touching file/folder image assets."""
    import toga
    backend = type(impl).__module__
    if backend.startswith('toga_iOS.'):
        active = media.current().profile.high_contrast
        impl.native.tintColor = apple_color('accent')
        if isinstance(impl.interface, toga.Switch):
            impl.native_switch.onTintColor = apple_color('button_ink' if active else 'accent')
        elif isinstance(impl.interface, toga.ProgressBar):
            impl.native.progressTintColor = apple_color('primary' if active else 'accent')
            impl.native.trackTintColor = apple_color('progress_track' if active else 'alternate')
        else:
            native = impl.native
            native.backgroundColor = apple_color('surface')
            native.layer.cornerRadius = 8 if active else 0
            native.layer.borderWidth = 1 if active else 0
            if active:
                native.layer.borderColor = apple_color('control_border').resolvedColorWithTraitCollection(native.traitCollection).CGColor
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
        from ..control_icons import tint_android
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
    profile = media.current().profile
    border = 'control_border' if outlined and (button or profile.high_contrast) else 'border'
    role = getattr(impl, '_action_role', None)
    selected = getattr(impl, '_surface_eink_selected', False)
    glass = False
    if type(impl).__module__.startswith('toga_iOS.'):
        bar = getattr(impl, '_native_bar_control', False)
        glass = getattr(impl, '_native_glass_control', False) and not bar
        item = getattr(impl.interface, '_native_reader_item', None)
        if bar and item is not None:
            from ...platform.ios.reader_chrome import paint_bar_item
            paint_bar_item(item)
        if profile.high_contrast:
            if not button and getattr(impl, '_surface_eink_outlined', None) is not None:
                outlined = eink_outlined
            circle = glass or (bar and getattr(impl.interface, 'control_icon', None))
            glass = False
            if circle:
                background, foreground, outlined, radius = 'button_paper', 'button_ink', True, 22
            elif button and not getattr(impl, '_list_row', False) and background != 'transparent':
                outlined = True
            if not selected and role in ('primary', 'destructive'):
                background, foreground = (('primary', 'on_selection') if role == 'primary' else
                                           ('destructive_fill', 'on_destructive'))
        elif bar or glass:
            background, outlined, radius = 'transparent', False, 0
    elif profile.high_contrast:
        radius = min(radius, 5)
        if role in ('primary', 'destructive') and not selected:
            background, foreground = (('primary', 'on_selection') if role == 'primary' else
                                       ('destructive_fill', 'on_destructive'))
    inset = getattr(impl, '_content_inset',
                    8 if background != 'transparent' and not getattr(impl.interface, 'control_icon', None) else 0)
    if getattr(impl, '_skin_card', False):
        outlined = eink_outlined = profile.high_contrast
        if outlined:
            background, border = 'surface', 'control_border'
    if profile.high_contrast and getattr(impl, '_skin_card_caption', False):
        background, outlined, eink_outlined = 'transparent', False, False
    if profile.high_contrast and getattr(getattr(impl.interface, 'parent', None), '_skin_toolbar_group', False):
        background, foreground, outlined, eink_outlined = 'transparent', 'button_ink', False, False
    if selected and profile.high_contrast:
        background = 'selection' if background != 'transparent' or button and radius else background
        foreground = 'on_selection' if foreground else None
    elif selected and eink_enabled() and foreground:
        foreground = 'text'
    style = SurfaceStyle(radius=radius, background=background, foreground=foreground,
        outlined=outlined, border=border, glass=glass, content_inset=inset,
        trailing_inset=getattr(impl, '_content_trailing_inset', inset),
        high_contrast_outlined=eink_outlined,
        high_contrast_selected=selected and not profile.high_contrast,
        accessory=getattr(impl, '_settings_accessory', None))
    _surface_painter.paint(impl, style)
    if impl in _apple_template_images:
        paint_apple_template_icon(impl)


def paint_apple_template_icon(impl):
    image = _apple_template_images[impl]
    _, foreground, _ = getattr(impl, '_surface_roles', ('transparent', None, False))
    tint = apple_color(foreground or 'text')
    native = impl.native
    if media.current().profile.high_contrast:
        tint = tint.resolvedColorWithTraitCollection(native.traitCollection)
        native.image = image.imageWithTintColor(tint, renderingMode=1)
    else:
        native.image = image
        native.tintColor = tint


def template_icon(widget):
    from commonUtils.ui.native.presentation import template_icon as native_template_icon
    native_template_icon(widget)
    if type(widget._impl).__module__.startswith('toga_iOS.'):
        _apple_template_images[widget._impl] = widget._impl.native.image
        paint_apple_template_icon(widget._impl)
    elif type(widget._impl).__module__.startswith('toga_android.'):
        _template_icons.add(widget._impl)
        from android import R
        from android.content.res import ColorStateList
        widget._impl.native.setImageTintList(ColorStateList.valueOf(widget._impl.get_theme_color(R.attr.textColorPrimary)))
    return widget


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


def outline_card(card, *captions):
    """Outline the entire card in High Contrast, including its interactive titles."""
    card._impl._skin_card = True
    radius = _surfaces.get(card._impl)
    if radius is None:
        surface(card, radius=8, background='transparent', outlined=False, eink_outlined=False)
    else:
        paint_surface(card._impl, radius)
    for caption in captions:
        impl = caption._impl
        impl._skin_card_caption = True
        if impl in _surfaces:
            paint_surface(impl, _surfaces[impl])
    return card


def restore_eink_button(impl):
    saved = getattr(impl, '_eink_button_style', None)
    if saved is not None and not eink_enabled():
        background, animator, elevation = saved
        _set_android_background(impl.native, background)
        impl.native.setStateListAnimator(animator)
        impl.native.setElevation(elevation)
        del impl._eink_button_style


def paint_eink_button(impl, *, outlined=True):
    from android.content.res import ColorStateList
    from android.graphics.drawable import GradientDrawable
    if not hasattr(impl, '_eink_button_style'):
        impl._eink_button_style = impl.native.getBackground(), impl.native.getStateListAnimator(), impl.native.getElevation()
    filled = getattr(impl, '_action_role', None) == 'primary'
    colors = android_palette()
    background = colors['primary' if filled else 'surface']
    drawable = GradientDrawable()
    drawable.setColor(argb(background))
    drawable.setCornerRadius(impl.scale_in(min(5, _surfaces.get(impl, 8))))
    if outlined and not getattr(impl, '_eink_borderless', False):
        drawable.setStroke(max(1, impl.scale_in(1)), argb(colors['control_border']))
    _set_android_background(impl.native, drawable)
    impl.native.setBackgroundTintList(ColorStateList.valueOf(argb(background)))
    impl.native.setTextColor(argb(colors['on_selection' if filled else 'text']))
    impl.native.setStateListAnimator(None)
    impl.native.setElevation(0)


def paint_eink_switch(impl):
    if eink_enabled():
        if not hasattr(impl, '_eink_switch_style'):
            impl._eink_switch_style = (impl.native.getThumbDrawable(), impl.native.getTrackDrawable(),
                impl.native.getThumbTintList(), impl.native.getTrackTintList())
        from android.graphics.drawable import GradientDrawable
        thumb, track = GradientDrawable(), GradientDrawable()
        colors = android_palette()
        thumb.setColor(argb(colors['primary']))
        thumb.setSize(impl.scale_in(20), impl.scale_in(24))
        track.setColor(argb(colors['surface']))
        track.setStroke(max(1, impl.scale_in(1)), argb(colors['control_border']))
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
        from android.content.res import ColorStateList
        if not hasattr(impl, '_eink_progress_tints'):
            impl._eink_progress_tints = (native.getProgressTintList(), native.getProgressBackgroundTintList(),
                                         native.getIndeterminateTintList())
        colors = android_palette()
        roles = colors['primary'], colors['progress_track']
        if getattr(impl, '_eink_progress_colors', None) == roles:
            return
        fill, track = (ColorStateList.valueOf(argb(value)) for value in roles)
        native.setProgressTintList(fill)
        native.setProgressBackgroundTintList(track)
        native.setIndeterminateTintList(fill)
        impl._eink_progress_colors = roles
    elif hasattr(impl, '_eink_progress_tints'):
        fill, track, indeterminate = impl._eink_progress_tints
        native.setProgressTintList(fill)
        native.setProgressBackgroundTintList(track)
        native.setIndeterminateTintList(indeterminate)
        del impl._eink_progress_tints
        del impl._eink_progress_colors
