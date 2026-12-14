"""Window-local fold geometry from UIKit and Android WindowManager, and the
portable workspace pane allocation it drives (physical divisions override preferences)."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
import weakref


@dataclass(frozen=True)
class Division:
    """An active fold and its included interaction margins, in local points."""
    x: float
    y: float
    width: float
    height: float

    @property
    def vertical(self):
        return self.height > self.width

    def spans(self, width, height):
        # Ignore regions that do not divide this particular container.
        return (self.y <= 1 and self.y + self.height >= height - 1 if self.vertical
                else self.x <= 1 and self.x + self.width >= width - 1)


@dataclass(frozen=True)
class PaneLayout:
    axis: str
    leading: float
    gap: float
    trailing: float


def panes(width, height, *, fold=None, browser_priority=False, leading_fraction=None, gutter=16):
    """Allocate local points, including the whole fold's interaction margins."""
    width, height = max(1, width), max(1, height)
    if fold is not None:
        extent = width if fold.vertical else height
        start, thickness = (fold.x, fold.width) if fold.vertical else (fold.y, fold.height)
        if 0 < start <= start + thickness < extent:
            return PaneLayout('row' if fold.vertical else 'column', start,
                              thickness, extent - start - thickness)
    gap = min(gutter, width / 10)
    usable = width - gap
    # Keep workspace labels usable, without taking half of a broad file browser.
    preferred = max(180, min(320, usable / 3)) if browser_priority else usable / 2
    leading = min(preferred, max(1, usable - 320)) if browser_priority else preferred
    if leading_fraction is not None:
        leading = usable * leading_fraction
    return PaneLayout('row', leading, gap, usable - leading)


def browser_columns(width, height, *, minimum=640, fold=None, allow_portrait=False):
    """Portrait and compact windows browse one pane; landscape may show sources."""
    return bool(fold is not None or width >= minimum and (allow_portrait or width > height >= 500))


def reserved_divisions(widget, *, include_inactive=False):
    """Query in the view's own coordinates."""
    from commonUtils.ui.native.text_size import native_backend
    backend = native_backend(widget)
    if backend.startswith('toga_android.'):
        from toga import App
        geometry = getattr(App.app, '_android_fold_geometry', None)
        view = getattr(widget._impl, 'native', None)
        region = geometry.boundsIn(view) if geometry is not None and view is not None else None
        if region is None:
            return ()
        scale = float(view.getResources().getDisplayMetrics().density)
        return (Division(region.left / scale, region.top / scale, region.width() / scale, region.height() / scale),)
    if not backend.startswith('toga_iOS.'):
        return ()
    native = getattr(widget._impl, 'native', None)
    if native is None or not hasattr(native, 'reservedRegionsOfKind'):
        return ()
    from rubicon.objc import ObjCClass
    kind = ObjCClass('UIViewReservedRegionKind').divisionRegionKind()
    # Use Foundation's array adapter instead of reflecting Swift collection
    # classes from a reentrant UIKit layout callback.
    regions = ObjCClass('NSMutableArray').arrayWithArray(
        native.reservedRegionsOfKind(kind, options=int(include_inactive)))
    return tuple(Division(float(r.frame.origin.x), float(r.frame.origin.y),
                          float(r.frame.size.width), float(r.frame.size.height))
                 for r in regions)


def view_size(widget):
    native = widget._impl.native
    if hasattr(native, 'getWidth'):
        scale = float(native.getResources().getDisplayMetrics().density)
        return native.getWidth() / scale, native.getHeight() / scale
    size = native.bounds.size
    return float(size.width), float(size.height)


def division(owner, widget, *, include_inactive=False):
    """The active fold dividing a container, independent of device orientation."""
    for region in reserved_divisions(widget, include_inactive=include_inactive):
        width, height = view_size(widget)
        start, end, extent = ((region.x, region.x + region.width, width) if region.vertical
                              else (region.y, region.y + region.height, height))
        if region.spans(width, height) and 0 < start <= end < extent:
            return region
    return None


def is_iphone_duo():
    """Identify the Duo before UIKit attaches the Home view to a display."""
    import os
    import sys
    return (sys.platform == 'ios'
            and (os.environ.get('SIMULATOR_MODEL_IDENTIFIER') or os.uname().machine) == 'iPhone19,4')


def has_fold(owner, widget):
    app = getattr(owner, 'app', owner)
    return bool(getattr(app, '_hinge_status', 0) or
                reserved_divisions(widget, include_inactive=True))


def install(app):
    if type(app._impl).__module__.startswith('toga_android.'):
        from java import dynamic_proxy, jclass
        from java.lang import Runnable

        owner = weakref.ref(app)

        class LayoutChange(dynamic_proxy(Runnable)):
            def run(self):
                host = owner()
                if host is not None and getattr(host, 'active_host', False):
                    host.loop.call_soon(host.resize_workspace)

        activity = app._impl.native
        app._android_fold_geometry = jclass('io.github.ispaure.logistics.video.FoldGeometry')(
            activity, activity.getWindow().getDecorView(), LayoutChange())
        return
    if not type(app.main_window._impl).__module__.startswith('toga_iOS.'):
        return
    from rubicon.objc import ObjCClass, ObjCInstance, Block, objc_id
    try:
        interaction = ObjCClass('UIHingeInteraction')
    except NameError:
        return
    owner = weakref.ref(app)

    def refresh():
        host = owner()
        if host is not None:
            host._fold_refresh_pending = False
            native = host.main_window._impl.native
            bounds, safe = native.bounds.size, native.safeAreaInsets
            signature = (getattr(host, '_hinge_status', 0),
                         float(bounds.width), float(bounds.height),
                         float(safe.left), float(safe.right), float(safe.top), float(safe.bottom),
                         reserved_divisions(host.main_window),
                         reserved_divisions(host.main_window, include_inactive=True))
            if signature != getattr(host, '_fold_geometry', None):
                host._fold_geometry = signature
                host.scene_manager.refresh_command(host)
                host.resize_workspace()

    def update(interaction, value):
        host = owner()
        if host is None:
            return
        hinge = ObjCInstance(value).hinge
        host._hinge_status = int(hinge.status) if hinge is not None else 0
        # Geometry can change without a status transition. Coalesce callbacks;
        # consumers use actual reserved regions, never hinge angle or a midpoint.
        if not getattr(host, '_fold_refresh_pending', False):
            host._fold_refresh_pending = True
            host.loop.call_soon(refresh)

    app._hinge_handler = Block(update, None, objc_id, objc_id)
    app._hinge_interaction = interaction.alloc().initWithUpdateHandler(app._hinge_handler)
    app.main_window._impl.native.addInteraction(app._hinge_interaction)


def seam_fraction(owner, widget, *, include_open=False):
    """Compatibility center of an active vertical division, in view coordinates.

    An inactive flat fold never overrides a preferred pane ratio. include_open
    remains accepted for callers written before reserved regions were available.
    """
    region = division(owner, widget)
    if region is None or not region.vertical:
        return None
    width, _ = view_size(widget)
    fraction = (region.x + region.width / 2) / width if width > 0 else 0
    return fraction if 0 < fraction < 1 else None


def seam_gap(owner, widget):
    region = division(owner, widget)
    return region.width if region is not None and region.vertical else 0


def comic_mode(owner, widget):
    return 'double' if seam_fraction(owner, widget) is not None else owner.preferences.values['comic_layout']


def reading_seam(owner, widget):
    """Reserve an active crease; flat readers fit their whole available pane."""
    return seam_fraction(owner, widget)


def page_region(owner, widget):
    """A discrete page sits above an active horizontal fold; controls stay below."""
    region = division(owner, widget)
    if region is None or region.vertical:
        return None
    width, height = view_size(widget)
    if 0 < region.y < height:
        return (0, 0, width, region.y)
    return None


def epub_geometry(widget):
    """Normalized active crease in the reading WebView's local coordinates."""
    region = division(None, widget)
    if region is None or not region.vertical:
        return None
    width, _ = view_size(widget)
    return dict(seam=(region.x + region.width / 2) / width, gap=region.width / width)


def bind_epub_geometry(widget):
    bridge = widget._chapter_bridge
    bridge.geometry_provider = lambda: epub_geometry(widget)
    bridge.refresh_geometry(force=True)


def sync_epub_geometry(app):
    """Hinge callbacks also reflow retained EPUBs without a viewport resize."""
    for name in ('readers', 'private_sessions'):
        manager = getattr(app, name, None)
        for owner in getattr(manager, 'controllers', {}).values():
            panel = getattr(owner, 'provider_epub_view', None)
            widget = getattr(owner, 'epub_view', None) or getattr(panel, 'webview', None)
            bridge = getattr(widget, '_chapter_bridge', None)
            if bridge is not None:
                bridge.refresh_geometry()
