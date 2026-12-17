"""A shrinking breadcrumb viewport that reveals its end after native layout."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga


class BreadcrumbScroll(toga.ScrollContainer):
    # Native Toga scroll views default to a 100-unit intrinsic minimum. Four
    # adjacent controls need this viewport to yield that space on narrow phones.
    _MIN_WIDTH = 0
    _MIN_HEIGHT = 0

    def __init__(self, *args, **kwargs):
        self._pending_end = None
        self._end_generation = 0
        self._needs_end = False
        super().__init__(*args, **kwargs)
        if type(self._impl).__module__.startswith('toga_iOS.'):
            # Keep ownership of horizontal drags even when the path fits.
            self._impl.native.alwaysBounceHorizontal = True
            self.on_scroll = self.update_edge_fade
        elif type(self._impl).__module__.startswith('toga_android.'):
            native = self._impl.hScrollView
            native.setHorizontalFadingEdgeEnabled(True)
            native.setFadingEdgeLength(self._impl.scale_in(8))

    def update_edge_fade(self, widget=None, **kwargs):
        if not type(self._impl).__module__.startswith('toga_iOS.'):
            return
        from commonUtils.ui.native.panning_title import apple_title_class
        native = self._impl.native
        offset = float(native.contentOffset.x)
        remaining = float(native.contentSize.width - native.bounds.size.width) - offset
        apple_title_class().updateFadeMaskForLayer(native.layer, leading=offset > 1, trailing=remaining > 1)

    def cancel_pending_end(self):
        self._end_generation += 1
        self._needs_end = False
        if self._pending_end is not None:
            self._pending_end.cancel()
            self._pending_end = None

    def apple_split_layout(self):
        """Keep the trail's layout and scroll anchor in the pane animation."""
        native = self._impl.native
        offset = float(native.contentOffset.x)
        at_end = self._needs_end or self.max_horizontal_position - offset <= 1

        def layout():
            self.content.refresh()
            maximum = self.max_horizontal_position
            from rubicon.objc import NSMakePoint
            native.setContentOffset(NSMakePoint(maximum if at_end else min(max(0, offset), maximum), 0), animated=False)
            native.layoutIfNeeded()
            self.update_edge_fade()

        return layout

    def _layout_ready(self):
        backend = type(self._impl).__module__
        if backend.startswith('toga_android.'):
            native, content = self._impl.native, self._impl.native_content
            if native.isLayoutRequested() or content.isLayoutRequested():
                return False
            density = native.getResources().getDisplayMetrics().density
            width, content_width = native.getWidth() / density, content.getWidth() / density
        elif backend.startswith('toga_iOS.'):
            native = self._impl.native
            width, content_width = float(native.bounds.size.width), float(native.contentSize.width)
        else:
            return True
        expected = max(width, self.content.layout.width)
        return (width > 0 and abs(width - self.layout.content_width) <= 1
                and abs(content_width - expected) <= 1)

    def retry_end(self, loop, *, valid):
        """Resume an unmounted request on a later presentation refresh."""
        if self._needs_end and self._pending_end is None:
            self.reveal_end(loop, valid=valid)

    def reveal_end(self, loop, *, valid):
        """Wait for measured content; retire stale requests on navigation/close."""
        self.cancel_pending_end()
        self._needs_end = True
        generation = self._end_generation
        def reveal(attempt=0):
            self._pending_end = None
            if generation != self._end_generation:
                return
            if not valid():
                self._needs_end = False
                return
            if not self._layout_ready():
                # Yield to UIKit/Android layout instead of clamping to a stale
                # zero maximum on the first asyncio turn. Bound retries to avoid
                # retaining a hidden/unmounted viewport indefinitely.
                if attempt < 60:
                    self._pending_end = loop.call_later(1 / 60, reveal, attempt + 1)
                return
            self._needs_end = False
            self.horizontal_position = self.max_horizontal_position
            self.update_edge_fade()
        self._pending_end = loop.call_soon(reveal)
