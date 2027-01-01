"""Keep the loading view visible until UIKit places the first workspace."""

import asyncio

from commonUtils.ui.native.keyboard import native_value


class AppleStartupCover:
    _FRAME = 1 / 60
    _WAIT = .5

    def __init__(self, app):
        self.app = app
        self.window = app.main_window._impl.native
        self.overlay = self.window.snapshotViewAfterScreenUpdates(False)
        if self.overlay is None:
            return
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
        return (destination, controller.ptr.value, native_geometry(view), vertical_edge(controller),
                getattr(app, '_fold_geometry', None), getattr(app, '_ios_window_occlusions', None))

    async def ready(self):
        if self.overlay is None:
            return
        self.restack()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._WAIT
        previous, stable = None, 0
        while self.app.active_host and loop.time() < deadline:
            await asyncio.sleep(self._FRAME)
            current = self.geometry() if self.app.active_host else None
            stable = stable + 1 if current is not None and current == previous else 0
            if stable == 2:
                return
            previous = current

    def dispose(self):
        if self.overlay is not None:
            self.overlay.removeFromSuperview()
            self.overlay = None
