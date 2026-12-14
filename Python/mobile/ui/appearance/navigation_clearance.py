"""Bottom clearance that keeps the active screen above a floating destination bar."""


def reserve_navigation(app, *, view=None):
    """Reserve only the measured floating-bar overlap, for the active screen."""
    adapter = app.native_host.adapter
    if adapter is None or not hasattr(adapter, 'navigation'):
        # Android: a route ending in a document area reaches the display edge.
        from ...documents.area import android_route
        android_route(app, view)
        return
    if view is None:
        body = app.routes.body()
        if not body.children:
            return
        from ..scroll_edges import refresh_scroll_panel
        view = body if refresh_scroll_panel(body) else body.children[0]
    # Chat owns composer clearance; fullscreen comics hide their navigation.
    # Readers with controls still need room above a floating destination bar.
    if (view is getattr(app, 'chat_view', None) or getattr(view, '_comic_fullscreen', False)
            or getattr(view, '_reader_fullscreen', False) or getattr(view, '_neural_view_canvas', False)):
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
        from features.lm.conversations.mobile.presentation import (
            COMPOSER_BOTTOM_GAP,
            navigation_clearance,
        )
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

    from ...reading.reader_edges import footer_bottom_extension
    extension = footer_bottom_extension(view, home_bottom)
    # Documents draw beneath the Home indicator: notebooks and embedded
    # canvases keep their own controls clear, and a document area gives its
    # content the covered height as a scroll inset (mobile/documents/area.py).
    from ...documents.area import edge_document, release, reserve
    base = view._navigation_margin
    if not edge_document(view):
        release(view)
        extra = max(extra, remaining_clearance(bottom - extension, safe_bottom))
    elif reserve(view, max(extra, remaining_clearance(bottom, safe_bottom))):
        # The area reaches the edge itself; a route margin would lift it again.
        base = extra = 0
    from ..scroll_edges import sync_bottom
    if sync_bottom(view, inset=container.bottom_inset, overlap=extra):
        return
    margin = base + extra
    if view.style.margin_bottom != margin:
        view.style.margin_bottom = margin
