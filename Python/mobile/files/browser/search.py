"""Browser search: the inline search panel, local filename index and suspended search work."""

import asyncio
from threading import Event

import toga


class BrowserSearch:
    """Open and close search, run local filename indexing and pause or resume search work."""

    async def _search_subfolders(self, epoch, cancelled):
        # Online search filters the loaded listing; recursive I/O is explicit.
        if self._search_suspended or getattr(self.search_provider, 'remote_storage', False):
            return
        if self.closed or epoch != self.search_epoch or cancelled.is_set():
            return
        self._submitted_search_epoch = epoch
        self._show_search_location()
        await super()._search_subfolders(epoch, cancelled)

    def _show_search_location(self):
        from ..local_search import search_location_label
        from ..local_sources import PhoneFiles, device_files_label

        name = (device_files_label(self._app) if type(self.search_provider) is PhoneFiles
                else self.location[0] if isinstance(self.location, tuple) and self.location else '')
        caption = self._search_location_caption
        caption.text = search_location_label(name, self.search_provider)
        caption.style.display = 'pack' if name else 'none'

    def search_progress_text(self, result, visible_count):
        from ..local_search import filename_scan_label

        if result.cached:
            return f'{visible_count:,} cached matches · Checking against storage…'
        return (f'{filename_scan_label(result.cache_phase)} '
                f'{visible_count:,} found · {result.scanned:,} checked')

    def _start_local_index(self):
        provider = self.search_provider
        if (not self._search_suspended and not self._index_started and provider is not None and self.local_search is not None
                and self.local_search.supports(provider)):
            self._index_started = True
            self._index_cancel = Event()
            self._spawn(self._prepare_local_search(provider, self.search_directory, self._index_cancel))

    def query_changed(self, widget=None, **kwargs):
        if hasattr(self, '_search_location_caption') and not self.search.value:
            self._search_location_caption.style.display = 'none'
        if widget is self.sort:
            self._sorted_search_epoch = self.search_epoch
        if not self._search_suspended or widget is self.sort:
            super().query_changed(widget, **kwargs)

    async def _prepare_local_search(self, provider, directory, cancelled):
        from commonUtils.runtime.operations import OperationCancelled
        try:
            await asyncio.to_thread(self.local_search.prepare, provider, directory,
                                    cancelled=cancelled.is_set)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        except OperationCancelled:
            return
        except Exception as error:
            if not cancelled.is_set():
                self._index_error = str(error)
                self.page_label.text = 'Search index update failed: ' + self._index_error[:80]
            return
        if (not self.closed and not cancelled.is_set() and self.search.value
                and self._submitted_search_epoch == self.search_epoch):
            # A waiting typeahead will read the reconciled index. Replay only
            # if this text was already submitted, without a second typing delay.
            self._queue_query(delay=0)

    def stop_local_search(self):
        self._index_cancel.set()
        self.search_cancelled.set()
        self._foreground_folder(False)

    def _foreground_folder(self, active):
        cache = getattr(self.local_search, 'cache', None)
        if cache is None:
            return
        from services.directory_index import focus
        provider = self.search_provider
        paths = ((provider.root / provider.relative(self.search_directory),)
                 if active and provider is not None and self.local_search.supports(provider) else ())
        focus(cache.database, self._index_hint, paths)

    def pause_search_work(self):
        if self._search_suspended or self.closed:
            return
        self._search_suspended = True
        self.stop_local_search()
        self.search_epoch += 1
        self.searching = False
        self._index_started = False

    def resume_search_work(self):
        if not self._search_suspended or self.closed:
            return
        self._search_suspended = False
        self._foreground_folder(True)
        if self.search_open:
            self._start_local_index()
            if self.search.value:
                self.query_changed()

    @property
    def search_open(self):
        return self.search_panel.parent is not None

    def toggle_search(self, widget=None, **kwargs):
        if self.search_open:
            self.close_search()
        else:
            self.open_search()

    def open_search(self, widget=None, **kwargs):
        if getattr(self, '_search_navigation', None) is not None:
            return self._search_navigation
        if not self.inline_search and self.on_check_entry is None and self.widget.parent is not None:
            from ..search_panels import FileSearchRoute
            panel = FileSearchRoute(self)
            panel.show()
            return panel
        return self._open_inline_search()

    def _open_inline_search(self, *, standalone=False):
        if not self.search_open:
            header = None if standalone else getattr(self, 'location_bar', None)
            if header is None or getattr(header, 'native_actions', None) is None:
                # Inline folder titles/status remain above the expanding search.
                # The browser body is mounted immediately beneath that header.
                self.widget.insert(0, self.search_panel)
            else:
                toolbar = getattr(header, 'native_actions', header)
                if toolbar is not header and toolbar.parent is None:
                    header.add(toolbar)
                self.search_panel.style.flex = 1
                self._search_toolbar = toolbar
                self._search_toolbar_children = list(toolbar.children)
                for child in self._search_toolbar_children:
                    toolbar.remove(child)
                # UIKit keeps the folder title and actions in its native bar.
                toolbar.add(self.search_panel)
                for child in self._search_toolbar_children:
                    if child not in (header.parent_button, header.caption, self.search_button) and not (
                            type(child) is toga.Box and not child.children):
                        toolbar.add(child)
        if self._search_status not in self.widget.children:
            self.widget.insert(0 if hasattr(self, '_search_toolbar') else 1, self._search_status)
        self.search.focus()
        self._start_local_index()

    def close_search(self, widget=None, **kwargs):
        panel = getattr(self, '_search_navigation', None)
        if panel is not None and panel.active:
            return panel.close()
        return self._close_inline_search()

    def _close_inline_search(self):
        if type(self.search._impl).__module__.startswith('toga_iOS.'):
            # Release keyboard ownership before detaching the focused field.
            self.search._impl.native.resignFirstResponder()
        self._index_cancel.set()
        self._index_started = False
        self.search.value = ''
        if self.search_open:
            self.search_panel.parent.remove(self.search_panel)
        toolbar = getattr(self, '_search_toolbar', None)
        if toolbar is not None:
            for child in list(toolbar.children):
                toolbar.remove(child)
            toolbar.add(*self._search_toolbar_children)
            if not toolbar.children and toolbar.parent is not None:
                toolbar.parent.remove(toolbar)
            self.search_panel.style.flex = 0
            del self._search_toolbar, self._search_toolbar_children
        if self._search_status in self.widget.children:
            self.widget.remove(self._search_status)
