"""Tile grid layout: column reflow on width changes, the tile window and tile cards."""

from weakref import ref

import toga
from toga.style import Pack
from toga.style.pack import CENTER, COLUMN, ROW


class BrowserTileLayout:
    """Reflow tile columns with the browser width and build tile cards with completion badges."""

    def _watch_tile_width(self):
        impl = self._tile_scroll._impl
        set_bounds = type(impl).set_bounds
        browser, target = ref(self), ref(impl)
        last_width = 0

        def resize(x, y, width, height):
            nonlocal last_width
            set_bounds(target(), x, y, width, height)
            if width > 0 and width != last_width:
                last_width = width
                owner = browser()
                if owner is not None and not owner.closed:
                    owner._loop.call_soon(owner._reflow_tile_columns, width)

        impl.set_bounds = resize

    def _reflow_tile_columns(self, width):
        if self.closed or self.mode != 'Tiles':
            return
        columns = 4 if width >= 720 else 3 if width >= 456 else 2
        if columns != self.tile_columns:
            row, offset = divmod(max(0, self.vertical_position), self.TILE_ROW_HEIGHT)
            first = int(row) * self.tile_columns
            self.tile_columns = columns
            position = (first // columns) * self.TILE_ROW_HEIGHT + offset
            self._rebuild_tile_window(position)
            self._restore_apple_tile_position(position)

    def _rebuild_tile_window(self, position):
        if not self._tile_row_views:
            return
        # Layout changes retire the visible cards. The listing and any
        # contextual details it owns are still current.
        restore = getattr(self, '_tile_restore', None)
        if restore is not None:
            restore.cancel()
        self._tile_updating = True
        try:
            for row in self._tile_row_views.values():
                self._tile_rows.remove(row)
            self._tile_row_views.clear()
            for identity in tuple(self._tile_cards):
                self._retire_tile(identity)
            self._tile_range = None
        finally:
            self._tile_updating = False
        self._update_tile_window(position)

    def _restore_apple_tile_position(self, position):
        impl = self._tile_scroll._impl
        if not type(impl).__module__.startswith('toga_iOS.'):
            return False
        from rubicon.objc import CGPoint

        # Toga animates scroll assignments. A reflow or mode switch must be
        # settled before a subsequent tap captures the first visible tile.
        restore = getattr(self, '_tile_restore', None)
        if restore is not None:
            restore.cancel()
        impl.native.layoutIfNeeded()
        position = min(position, self._tile_scroll.max_vertical_position)
        impl.native.setContentOffset(CGPoint(0, position), animated=False)
        return True

    def _tile_card(self, entry):
        card = super()._tile_card(entry)
        card.children[0].style.update(direction=COLUMN, align_items=CENTER, justify_content=CENTER)
        if self._show_completion():
            from ...hubs.controls import make_completion_badge

            card._completion_badge = make_completion_badge()
            card._completion_strip = toga.Box(
                children=[toga.Box(style=Pack(flex=1)), card._completion_badge],
                style=Pack(direction=ROW, height=self.COMPLETION_HEIGHT))
            card.insert(0, card._completion_strip)
            self._queue_tile_completion(entry, card)
        return card

    def _queue_tile_completion(self, entry, card):
        from ...hubs.controls import paint_completion_badge

        def publish(percent):
            badge = card._completion_badge
            if percent is None:
                badge.text = ''
            else:
                paint_completion_badge(badge, percent)

        self._queue_completion(entry, card, publish,
            lambda: self.mode == 'Tiles' and self.entry_rows.get(entry.identity) is card)

    def _retire_tile(self, identity):
        card = self.entry_rows[identity]
        strip = getattr(card, '_completion_strip', None)
        if strip is not None:
            card.remove(strip)
        super()._retire_tile(identity)
