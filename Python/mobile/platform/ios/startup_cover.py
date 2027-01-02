"""Keep the loading view visible until UIKit places the first workspace."""

import asyncio

from commonUtils.ui.native.keyboard import native_value


class AppleStartupCover:
    _FRAME = 1 / 60
    _WAIT = .85
    _SETTLE = .12

    def __init__(self, app):
        self.app = app
        self.window = app.main_window._impl.native
        self.overlay = self.window.snapshotViewAfterScreenUpdates(False)
        if self.overlay is None:
            from rubicon.objc import ObjCClass
            from ...ui.appearance.surfaces import apple_color
            self.overlay = ObjCClass('UIView').alloc().initWithFrame(self.window.bounds)
            self.overlay.backgroundColor = apple_color('window')
        self.overlay.frame = self.window.bounds
        self.overlay.autoresizingMask = 18  # flexible width and height
        self.overlay.userInteractionEnabled = True
        self.overlay.accessibilityViewIsModal = True
        self.overlay.isAccessibilityElement = True
        self.overlay.accessibilityLabel = 'Opening your workspace…'
        self.restack()

    def restack(self):
        if self.overlay is not None:
            if native_value(self.overlay.superview) != self.window:
                self.window.addSubview(self.overlay)
            self.window.bringSubviewToFront(self.overlay)

    def geometry(self):
        from .system_occlusions import native_geometry
        from .toolbar import vertical_edge

        app = self.app
        adapter = app.native_host.adapter
        if adapter is None or getattr(adapter, 'destination_projection_pending', False):
            return None
        if (app.adaptive.layout_pending or any(getattr(app, key, False) for key in (
                '_host_resize_scheduled', '_viewport_resize_pending', '_fold_refresh_pending',
                '_ios_occlusion_refresh_pending'))):
            return None
        destination = app.native_host.state.destination
        controller = adapter.content_controller(destination)
        view = controller.view
        if native_value(view.window) is None or min(view.bounds.size.width, view.bounds.size.height) <= 0:
            return None
        detail = None
        if destination == 'home' and not app.routes.screens['home']:
            hub = getattr(app, '_hub_controller', None)
            sections = getattr(hub, 'home_sections', None)
            if sections is not None:
                detail = self.hub_geometry(sections)
                if detail is None:
                    return None
        return (destination, controller.ptr.value, native_geometry(view), vertical_edge(controller), detail,
                getattr(app, '_fold_geometry', None), getattr(app, '_ios_window_occlusions', None))

    @staticmethod
    def hub_geometry(sections):
        """Confirm that packed and actual pane widths agree before showing Home."""
        section_width = float(sections._impl.native.bounds.size.width)
        if section_width <= 0 or abs(section_width - getattr(sections, '_layout_width', 0)) > 3:
            return None
        allocation = getattr(sections, '_pane_allocation', None)
        expected = (section_width,) if allocation is None else (allocation.leading, allocation.trailing)
        scrolls = (sections.leading_scroll, sections.trailing_scroll) if sections.paired else (sections.leading_scroll,)
        measured = []
        for scroll, size in zip(scrolls, expected):
            frame = scroll._impl.native.bounds.size
            extent = frame.height if allocation is not None and allocation.axis == 'column' else frame.width
            if min(frame.width, frame.height) <= 0 or abs(extent - size) > 3:
                return None
            measured.append((float(frame.width), float(frame.height)))
        return tuple(measured)

    async def ready(self):
        self.restack()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._WAIT
        previous, stable_since = None, loop.time()
        while self.app.active_host and loop.time() < deadline:
            await asyncio.sleep(self._FRAME)
            self.restack()
            current = self.geometry() if self.app.active_host else None
            if current is None or current != previous:
                stable_since = loop.time()
            elif loop.time() - stable_since >= self._SETTLE:
                return
            previous = current
        if self.app.active_host:
            self.app.resize_workspace()
            self.window.layoutIfNeeded()
            # Give the last physical layout a draw turn while still covered.
            await asyncio.sleep(2 * self._FRAME)

    def dispose(self):
        if self.overlay is not None:
            self.overlay.removeFromSuperview()
            self.overlay = None
