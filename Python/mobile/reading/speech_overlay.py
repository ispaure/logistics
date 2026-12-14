"""Native floating speech and chapter surfaces outside the document layout tree."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

_apple_dismissal = None


def apple_dismissal_class():
    global _apple_dismissal
    if _apple_dismissal is None:
        from rubicon.objc import ObjCClass, ObjCProtocol, objc_method
        from commonUtils.ui.native.keyboard import native_value

        class LogisticsSpeechDismissal(ObjCClass('NSObject'), protocols=(ObjCProtocol('UIGestureRecognizerDelegate'),)):
            @objc_method
            def outsideTap_(self, gesture) -> None:
                if self.overlay is not None:
                    self.overlay.panel.hide()

            @objc_method
            def gestureRecognizer_shouldRecognizeSimultaneouslyWithGestureRecognizer_(self, gesture, other) -> bool:
                return True

            @objc_method
            def gestureRecognizer_shouldReceiveTouch_(self, gesture, touch) -> bool:
                if self.overlay is None or self.overlay.container is None:
                    return False
                native = self.overlay.container.native
                anchor = getattr(getattr(self.overlay.anchor, '_impl', None), 'native', None)
                view = native_value(touch.view)
                while view is not None:
                    if view == native or (anchor is not None and view == anchor):
                        return False
                    if self.overlay.passthrough_controls and view.isKindOfClass(ObjCClass('UIControl')):
                        return False
                    view = native_value(view.superview)
                return True

        _apple_dismissal = LogisticsSpeechDismissal
    return _apple_dismissal


class SpeechOverlay:
    def __init__(self, panel, owner, app, *, anchor=None, leading=False, full_height=False, label=None, passthrough_controls=False, dim=False, edge_panel=False, android_radius=0, centered=False, width_limit=320, opposite_gutter=None):
        self.leading = leading
        self.full_height = full_height or leading
        self.label = label
        self.passthrough_controls = passthrough_controls
        self.dim = dim
        self.edge_panel = edge_panel
        self.android_radius = android_radius
        self.centered = centered
        self.width_limit = width_limit
        self.opposite_gutter = opposite_gutter
        self.backdrop = None
        self.owner = owner
        self.anchor = anchor
        self.panel = panel
        self.reposition = lambda: None
        self.container = self.popup = None
        self.dismissal = self.outside_tap = self.window = None
        backend = type(panel._impl).__module__
        if app is not None:
            panel.app, panel.window = app, app.main_window
        if backend.startswith('toga_iOS.'):
            self.apple(app)
        elif backend.startswith('toga_android.'):
            self.android(owner)
        if app is not None:
            from weakref import WeakSet
            if not hasattr(app, '_speech_overlays'):
                app._speech_overlays = WeakSet()
            app._speech_overlays.add(self)
        # The dummy backend retains the same detached panel for host UI tests.

    def apple(self, app):
        from rubicon.objc import CGRect, ObjCClass, SEL
        from toga_iOS.container import Container
        window = app.main_window._impl.native
        self.container = Container(on_refresh=lambda c: None)
        native = self.container.native
        native.backgroundColor = ObjCClass('UIColor').secondarySystemBackgroundColor()
        native.layer.cornerRadius = 16
        if self.edge_panel:
            native.clipsToBounds = True
        native.layer.shadowOpacity = .25
        native.layer.shadowRadius = 8
        native.accessibilityLabel = self.label or ('Chapters' if self.leading else 'Read aloud controls')
        if self.dim:
            self.backdrop = ObjCClass('UIView').alloc().initWithFrame(window.bounds)
            from ..privacy.screen_privacy import native_value
            self.backdrop.backgroundColor = native_value(ObjCClass('UIColor'), 'blackColor').colorWithAlphaComponent(.35)
            self.backdrop.autoresizingMask = 2 | 16
            window.addSubview(self.backdrop)
            native.accessibilityViewIsModal = True

        self.last_size = None

        def layout(container):
            bounds = window.bounds.size
            insets = window.safeAreaInsets
            left, top = float(insets.left), float(insets.top + 52)
            right, bottom = float(bounds.width - insets.right), float(bounds.height - insets.bottom - 12)
            if self.edge_panel:
                # Let the drawer surface and its viewport reach the window
                # edge. Keep the home-indicator clearance inside the scroll.
                top, bottom = float(insets.top), float(bounds.height)
                container.bottom_inset = 0
            if self.full_height:
                # Window safe areas do not include a child navigation bar. Use
                # the actual document allocation so drawers avoid Duo's shared
                # status/actions strip as well as the ordinary top/bottom bars.
                owner = self.owner._impl.native
                frame = owner.convertRect(owner.bounds, toView=window)
                safe = owner.safeAreaInsets
                if not self.edge_panel and frame.size.width > 0 and frame.size.height > 0:
                    left = max(left, float(frame.origin.x + safe.left))
                    right = min(right, float(frame.origin.x + frame.size.width - safe.right))
                    top = max(top, float(frame.origin.y + safe.top))
                    bottom = min(bottom, float(frame.origin.y + frame.size.height - safe.bottom))
                from ..platform.ios.reader_chrome import occlusion_geometry
                # UIKit observes this read during layout, including live-activity
                # growth that leaves the window's rectangular safe area unchanged.
                for x, y, width, height in occlusion_geometry(window):
                    if y < bottom and y + height > top:
                        if x >= (left + right) / 2:
                            right = min(right, x)
                        elif x + width <= (left + right) / 2:
                            left = max(left, x + width)
            width = max(1, min(self.width_limit, right - left - self.horizontal_clearance(apple=True)))
            height = (max(1, bottom - top - (0 if self.edge_panel else 12))
                      if self.full_height else self.panel.overlay_height)
            gutter = 0 if self.edge_panel else 12
            x = left + gutter if self.leading else right - width - gutter
            if self.centered:
                top = float(insets.top)
                bottom = float(bounds.height - insets.bottom)
                height = min(height, max(1, bottom - top - 24))
                top += (bottom - top - height) / 2
                x = (left + right - width) / 2
            frame = CGRect((x, top), (width, height))
            if native.frame != frame:
                native.frame = frame
            size = (width, height, float(insets.bottom) if self.edge_panel else 0)
            if self.last_size != size:
                self.last_size = size
                if self.edge_panel:
                    from ..ui.scroll_edges import sync_bottom
                    sync_bottom(self.panel, overlap=float(insets.bottom))
                self.panel.refresh()

        self.reposition = lambda: layout(self.container)
        native.autoresizingMask = 2  # flexible left margin; remeasure on rotation
        self.container.on_native_layout = layout
        self.container.content = self.panel._impl
        window.addSubview(native)
        layout(self.container)
        self.window = window
        self.dismissal = apple_dismissal_class().alloc().init()
        self.dismissal.overlay = self
        self.outside_tap = ObjCClass('UITapGestureRecognizer').alloc().initWithTarget(
            self.dismissal, action=SEL('outsideTap:'))
        self.outside_tap.delegate = self.dismissal
        # Consume dismissal taps, including native navigation-bar copies of the
        # speaker button, so their touch-up cannot reopen the dismissed panel.
        self.outside_tap.cancelsTouchesInView = True
        window.addGestureRecognizer(self.outside_tap)

    def horizontal_clearance(self, *, apple=False):
        if self.opposite_gutter is not None:
            return self.opposite_gutter
        if apple and self.edge_panel:
            return 44
        return 56 if self.dim else 24

    def android(self, owner):
        from android.graphics.drawable import ColorDrawable
        from android.view import Gravity
        from android.widget import FrameLayout, PopupWindow
        from toga_android.container import Container
        from java import dynamic_proxy
        from ..ui.palette import argb, eink_enabled
        context = owner._impl.native.getContext()
        def edge_bounds():
            from android.graphics import Rect
            bounds = Rect()
            owner._impl.native.getWindowVisibleDisplayFrame(bounds)
            return bounds
        root = FrameLayout(context)
        self.container = Container()
        self.container.init_container(root)
        width = min(self.container.scale_in(self.width_limit),
                    (owner._impl.native.getRootView().getWidth() if self.full_height else
                     context.getResources().getDisplayMetrics().widthPixels) - self.container.scale_in(self.horizontal_clearance()))
        height = (max(1, owner._impl.native.getRootView().getHeight() - self.container.scale_in(120))
                  if self.full_height else self.container.scale_in(self.panel.overlay_height))
        if self.edge_panel:
            height = max(1, edge_bounds().height())
        elif self.centered:
            height = min(height, max(1, edge_bounds().height() - self.container.scale_in(24)))
        self.container.set_content(self.panel._impl)
        self.container.resize_content(width, height)
        self.popup = PopupWindow(root, width, height, True)
        # Use the current theme's surface color, including dark mode.
        from android.util import TypedValue
        value = TypedValue()
        context.getTheme().resolveAttribute(16842801, value, True)  # colorBackground
        high_contrast = eink_enabled()
        radius = self.container.scale_in(self.android_radius)
        color = argb('#ffffff') if high_contrast else value.data
        if self.android_radius or high_contrast:
            from android.graphics.drawable import GradientDrawable
        if self.android_radius:
            from android.view import ViewOutlineProvider
            background = GradientDrawable()
            background.setColor(color)
            background.setCornerRadius(radius)
            root.setBackground(background)
            root.setOutlineProvider(ViewOutlineProvider.BACKGROUND)
            root.setClipToOutline(True)
            self.popup.setBackgroundDrawable(ColorDrawable(0))
        else:
            self.popup.setBackgroundDrawable(ColorDrawable(color))
        if high_contrast:
            edge = GradientDrawable()
            edge.setColor(0)
            edge.setCornerRadius(radius)
            edge.setStroke(max(1, self.container.scale_in(1)), argb('#000000'))
            # A foreground keeps the single edge visible over scroll content.
            root.setForeground(edge)
        self.popup.setElevation(0 if high_contrast else self.container.scale_in(12))
        self.popup.setOutsideTouchable(True)
        overlay = self

        class Dismissal(dynamic_proxy(PopupWindow.OnDismissListener)):
            def onDismiss(self):
                overlay.panel.hide()

        self.dismissal = Dismissal()
        self.popup.setOnDismissListener(self.dismissal)
        if self.leading:
            self.popup.setAnimationStyle(0)  # Host owns drawer motion and E Ink policy.
        self.popup.showAtLocation(owner._impl.native, Gravity.CENTER if self.centered else
                                  Gravity.TOP | (Gravity.LEFT if self.leading else Gravity.END),
                                  0 if self.edge_panel else self.container.scale_in(12),
                                  edge_bounds().top if self.edge_panel else 0 if self.centered else self.container.scale_in(96))
        if self.dim:
            from android.view import WindowManager
            decor = root.getRootView()
            params = decor.getLayoutParams()
            params.flags |= WindowManager.LayoutParams.FLAG_DIM_BEHIND
            params.dimAmount = .35
            context.getSystemService('window').updateViewLayout(decor, params)
        if self.edge_panel:
            from ..ui.scroll_edges import sync_bottom
            sync_bottom(self.panel)
        self.panel.refresh()

        def reposition():
            if self.container is None:
                return
            width = min(self.container.scale_in(self.width_limit),
                    (owner._impl.native.getRootView().getWidth() if self.full_height else
                     context.getResources().getDisplayMetrics().widthPixels) - self.container.scale_in(self.horizontal_clearance()))
            height = (max(1, owner._impl.native.getRootView().getHeight() - self.container.scale_in(120))
                      if self.full_height else self.container.scale_in(self.panel.overlay_height))
            if self.edge_panel:
                height = max(1, edge_bounds().height())
            if self.centered:
                height = min(height, max(1, edge_bounds().height() - self.container.scale_in(24)))
            self.container.resize_content(width, height)
            if self.edge_panel:
                self.popup.update(0, edge_bounds().top, width, height)
            else:
                self.popup.update(width, height)
        self.reposition = reposition

    def close(self):
        self.reposition = lambda: None
        if self.backdrop is not None:
            self.backdrop.removeFromSuperview()
            self.backdrop = None
        if self.outside_tap is not None:
            self.window.removeGestureRecognizer(self.outside_tap)
            self.outside_tap.delegate = None
            self.dismissal.overlay = None
            self.outside_tap = self.window = None
        if self.popup is not None:
            self.popup.setOnDismissListener(None)
            self.popup.dismiss()
            self.popup = None
        self.dismissal = None
        if self.container is not None:
            if hasattr(self.container, 'clear_content'):
                self.container.clear_content()
            else:
                self.container.content = None
                self.container.native.removeFromSuperview()
            self.container = None
        if self.edge_panel:
            from ..ui.scroll_edges import sync_bottom
            sync_bottom(self.panel)
