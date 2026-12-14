"""Reading-progress completion shown under visible list rows and tiles, loaded lazily."""

from weakref import WeakSet


class BrowserRowCompletion:
    """Queue and publish completion percentages for the rows currently on screen."""

    def _show_completion(self):
        return (not self.closed and self.on_item_actions is not None and self.search_provider is not None
                and self.native_list.factory.DetailedList.__module__.startswith(('toga_iOS.', 'toga_android.')))

    def _publish_list_rows(self):
        if self._show_completion():
            self.native_list.observe_rows = True
        super()._publish_list_rows()

    def _visible_rows(self):
        impl = self.native_list._impl
        if type(impl).__module__.endswith('_android'):
            first, last = impl.native.getFirstVisiblePosition(), impl.native.getLastVisiblePosition()
            return range(max(0, first), min(len(self._list_entries), last + 1))
        if type(impl).__module__.endswith('_ios'):
            paths = impl.native.indexPathsForVisibleRows
            return sorted(int(path.row) for path in paths) if paths is not None else ()
        return ()

    def _row_visible(self, row):
        super()._row_visible(row)
        self._queue_row_completion(row)

    def _queue_row_completion(self, row):
        from ...hubs.controls import completion_caption

        def publish(percent):
            row.accessory_caption = completion_caption(percent) if percent is not None else ('', 'muted')

        self._queue_completion(row.entry, row, publish,
            lambda: (self.mode == 'List' and row.epoch == self.epoch
                     and self._list_rows.get(row.entry.identity) is row))

    def _queue_completion(self, entry, control, publish, current):
        if entry.container or not self._show_completion():
            return
        generation = self._completion_generation
        if getattr(control, '_completion_generation', None) == generation:
            return
        key = id(control), generation
        if key == self._completion_current or key in self._completion_pending:
            return
        from commonUtils.runtime.resources.selection import ResourceSelection

        from ...documents.completion import file_target

        provider = self.search_provider
        if isinstance(provider, ResourceSelection):
            provider = provider.provider
        app = self._app
        target = file_target(app, provider, entry.payload)
        if target is None:
            return
        if not hasattr(app, '_completion_browsers'):
            app._completion_browsers = WeakSet()
        app._completion_browsers.add(self)

        def active():
            return (app.active_host and not self.closed and generation == self._completion_generation
                    and current())

        def finish(percent):
            control._completion_generation = generation
            publish(percent)

        self._completion_pending[key] = target, active, finish
        if len(self._completion_pending) > 24:
            self._completion_pending.popitem(last=False)
        if self._completion_task is None or self._completion_task.done():
            self._completion_task = self._spawn(self._load_completion(app))

    async def _load_completion(self, app):
        from ...documents.completion import load_percentage

        while self._completion_pending and not self.closed:
            key, (target, active, finish) = self._completion_pending.popitem(last=False)
            self._completion_current = key
            try:
                if active():
                    percent = await load_percentage(app, target, active=active)
                    if active():
                        finish(percent)
            finally:
                self._completion_current = None

    def refresh_completion(self):
        if not self._show_completion():
            return
        self._completion_generation += 1
        self._completion_pending.clear()
        if self.mode == 'List':
            for index in self._visible_rows():
                self._queue_row_completion(self.native_list.data[index])
        else:
            for entry, card, *_ in self._tile_cards.values():
                self._queue_tile_completion(entry, card)
