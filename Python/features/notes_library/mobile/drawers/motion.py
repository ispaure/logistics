"""Native motion for Notes drawers and the persistent Files pane."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from types import SimpleNamespace

SPLIT_DURATION = .28


def slide_in(overlay, direction, *, eink):
    backend = type(overlay.panel._impl).__module__
    if eink or not backend.startswith(('toga_iOS.', 'toga_android.')):
        return
    from commonUtils.ui.native.transitions import begin_page_slide, finish_page_slide
    # Animate the overlay container so the whole drawer moves as one panel.
    native = (overlay.container.native if overlay.container is not None
              and hasattr(overlay.container, 'native') else overlay.panel._impl.native)
    impl = type('DrawerImpl', (), {'__module__': backend})()
    impl.native = native
    proxy = SimpleNamespace(_impl=impl)
    begin_page_slide(proxy, direction)
    finish_page_slide(proxy, direction)


def _apple_pane_container(view, eink):
    impl = view._impl
    if eink or not type(impl).__module__.startswith('toga_iOS.') or impl.native.window is None:
        return None
    from ctypes import CDLL, c_bool
    reduced = CDLL(None).UIAccessibilityIsReduceMotionEnabled
    reduced.restype = c_bool
    return None if reduced() else impl.container.native


def _animate_apple_layout(container, apply, layout_detail=None, finish=None):
    from rubicon.objc import Block, ObjCClass
    from ctypes import c_bool

    container.layoutIfNeeded()

    def layout():
        apply()
        container.layoutIfNeeded()
        if layout_detail is not None:
            layout_detail()

    ObjCClass('UIView').animateWithDuration(SPLIT_DURATION, delay=0, options=(1 << 2) | (1 << 1),
        animations=Block(layout, None), completion=Block(lambda completed: finish() if completed else None, None, c_bool)
        if finish is not None else None)


def resize_panes(view, apply, *, eink=False):
    container = _apple_pane_container(view, eink)
    if container is not None:
        _animate_apple_layout(container, apply)
    else:
        apply()


def change_split(view, sidebar, apply, *, opening, width, gap, eink, breadcrumbs=None,
                 layout_canvas=None, finish_canvas=None, finish=None):
    """Animate the split allocation so the document can lay out at its new width."""
    container = _apple_pane_container(view, eink)
    if container is not None:
        layout_breadcrumbs = (breadcrumbs.apple_split_layout()
                              if breadcrumbs is not None and breadcrumbs.parent is not None else None)

        def layout_detail():
            if layout_breadcrumbs is not None:
                layout_breadcrumbs()
            if layout_canvas is not None:
                layout_canvas()

        def complete():
            if finish is not None:
                finish()
            if finish_canvas is not None:
                finish_canvas()

        hidden_margin = -(width + sidebar.style.margin_right + gap)
        if opening:
            # Toga mounts a Box and its controls as siblings in the native
            # container. Start the whole pane outside the allocation using Pack.
            entering = sidebar.parent is not view
            if entering:
                sidebar.style.margin_left = hidden_margin
                apply()
                container.layoutIfNeeded()

            def expand():
                if not entering:
                    apply()
                sidebar.style.margin_left = 0

            _animate_apple_layout(container, expand, layout_detail, complete)
        else:
            def collapse():
                sidebar.style.margin_left = hidden_margin
                apply(retain_files=True)

            _animate_apple_layout(container, collapse, layout_detail, complete)
        return
    if not eink and type(view._impl).__module__.startswith('toga_android.'):
        _prepare_android_split(view, sidebar)
    if opening:
        sidebar.style.margin_left = 0
    apply()


def _prepare_android_split(view, sidebar):
    from android.provider import Settings
    from android.transition import ChangeBounds, Slide, TransitionManager, TransitionSet
    from android.view import Gravity

    native = view._impl.container.native
    resolver = native.getContext().getContentResolver()
    if not native.isLaidOut() or Settings.Global.getFloat(resolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1.0) == 0:
        return
    slide = Slide(Gravity.LEFT)
    pending = [sidebar]
    while pending:
        widget = pending.pop()
        slide.addTarget(widget._impl.native)
        pending.extend(widget.children)
    transition = TransitionSet().addTransition(ChangeBounds()).addTransition(slide)
    transition.setDuration(round(SPLIT_DURATION * 1000))
    TransitionManager.beginDelayedTransition(native, transition)


def slide_out(overlay, direction, *, eink):
    if overlay.container is None and overlay.popup is None:
        return 0
    if eink:
        return 0
    backend = type(overlay.panel._impl).__module__
    duration = .22
    if backend.startswith('toga_iOS.'):
        from ctypes import CDLL, c_bool
        from rubicon.objc import ObjCClass
        reduced = CDLL(None).UIAccessibilityIsReduceMotionEnabled
        reduced.restype = c_bool
        if reduced():
            return 0
        native = overlay.container.native
        animation = ObjCClass('CABasicAnimation').animationWithKeyPath('transform.translation.x')
        animation.fromValue = 0
        animation.toValue = direction * (float(native.bounds.size.width) + 24)
        animation.duration = duration
        animation.fillMode = 'forwards'
        animation.removedOnCompletion = False
        animation.timingFunction = ObjCClass('CAMediaTimingFunction').functionWithName('easeIn')
        native.layer.removeAnimationForKey('commonutils.page')
        native.layer.addAnimation(animation, forKey='logistics.drawer.exit')
        return duration
    if backend.startswith('toga_android.'):
        from android.provider import Settings
        from android.view.animation import TranslateAnimation
        native = overlay.popup.getContentView()
        if Settings.Global.getFloat(native.getContext().getContentResolver(), Settings.Global.ANIMATOR_DURATION_SCALE, 1.0) == 0:
            return 0
        animation = TranslateAnimation(1, 0.0, 1, float(direction), 1, 0.0, 1, 0.0)
        animation.setDuration(round(duration * 1000))
        animation.setFillAfter(True)
        native.startAnimation(animation)
        return duration
    return 0
