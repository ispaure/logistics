"""Running a library search and returning to its results on mobile."""

from commonUtils.search.policy import SEARCH_DEBOUNCE_SECONDS
import asyncio
import posixpath
import toga
from features.notes_library.files import operations as file_operations
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.search.names import search_terms
from commonUtils.search.providers import SearchResult


class SearchResults:
    """Run the Search panel's query and return to its results."""

    def search_changed(self, widget=None, *, preserve_viewport=False, **kwargs):
        if widget is not None and widget is not self.search:
            return
        self.sync_search_scope()
        if (getattr(self, 'panel_tab', 'Files') == 'Files' and widget is self.search
                and search_terms(self.search.value or '')):
            self.select_panel_tab('Search')
            return
        self.cancel_tree_render()
        self.search_generation += 1
        self._dismissed_cached_paths = set()
        self.search_query = None
        if self.search_task is not None:
            self.search_task.cancel()
            self.search_task = None
        if not self.valid():
            return
        terms = search_terms(self.search.value or '')
        if self._index_work_suspended:
            self.search_paused = bool(terms)
            return
        self.search_paused = False
        if terms:
            if getattr(self, 'panel_tab', 'Files') != 'Search':
                self.search_paused = True
                return
            # Keep the current native results untouched until typing settles.
            args = (self.search.value, self.search_generation, self.search_mode.value == 'Search within Documents')
            search = self.run_search(*args, preserve_viewport=True) if preserve_viewport else self.run_search(*args)
            self.search_task = self.host.loop.create_task(search)
        else:
            self.search_rows = []
            self.search_status = ''
            self.search_query = ''
            self.shown = 50
            self.render_tree()

    async def run_search(self, query, generation, include_text, *, preserve_viewport=False):
        def cancelled():
            return generation != self.search_generation or not self.valid()

        discovered = {row['path']: row for row in self.search_rows} if preserve_viewport else {}
        published = False

        def publish(result, finished=False):
            nonlocal discovered, published
            if cancelled():
                return
            if not finished and preserve_viewport:
                return
            dismissed = self._dismissed_cached_paths
            incoming = {row['path']: row for row in result.rows
                        if not result.cached or row['path'] not in dismissed}
            for path in dismissed - incoming.keys():
                discovered.pop(path, None)
            if finished and result.complete:
                discovered = {path: incoming[path] for path in discovered if path in incoming}
            discovered.update(incoming)
            rows = list(discovered.values())
            if not finished and published and rows == self.search_rows:
                return
            keep_position = preserve_viewport or published
            published = True
            self.search_rows = rows
            if finished:
                self.search_status = "" if result.complete else "Some items could not be searched."
                self.search_query = query
            elif result.cached:
                self.search_status = 'Cached results · Checking…'
            if keep_position:
                self.render_tree(preserve_viewport=True)
            else:
                self.render_tree()

        def project(result):
            rows = [dict(row, name=posixpath.basename(row['path'])) for row in result.rows]
            return SearchResult(rows, result.scanned, result.complete, result.errors, cached=result.cached)

        await asyncio.sleep(SEARCH_DEBOUNCE_SECONDS)
        if cancelled():
            return
        file_operations.focus(self.library)
        if not preserve_viewport:
            self.shown = 50
        self.search_status = 'Searching…'
        # A scan with no early matches still needs visible feedback. Updating
        # one status row avoids rebuilding the retained native result list.
        if getattr(self.rows, 'recycled', False):
            self.rows.message(self.search_status)
        else:
            if not hasattr(self, '_rows_message'):
                self._rows_message = toga.Label(self.search_status)
            else:
                self._rows_message.text = self.search_status
            if self._rows_message.parent is not self.rows:
                self.rows.add(self._rows_message)
        # Reuse existing results while the worker finds the new query's matches.
        from time import monotonic
        last_publish = 0
        pending_progress = None
        progress_queued = False
        def deliver_progress():
            nonlocal pending_progress, progress_queued
            latest, pending_progress = pending_progress, None
            progress_queued = False
            if latest is not None:
                publish(latest)
        def progress(result):
            nonlocal last_publish, pending_progress, progress_queued
            now = monotonic()
            if not cancelled() and (result.cached or now - last_publish >= .3):
                last_publish = now
                pending_progress = project(result)
                if not progress_queued:
                    progress_queued = True
                    self.host.loop.call_soon_threadsafe(deliver_progress)
        try:
            def scan():
                return project(file_operations.search(self.library, query, include_text=include_text,
                    visible=self.host.folder_visible, cancelled=cancelled, progress=progress,
                    collapse_folder_notes=True))
            result = await asyncio.to_thread(scan)
        except OperationCancelled:
            return
        except (OSError, ValueError) as error:
            if not cancelled():
                self.search_rows = []
                self.search_status = "Could not search notes: " + str(error)[:120]
                self.render_tree()
        else:
            pending_progress = None
            publish(result, finished=True)

    async def return_to_search(self):
        context = self._search_return
        if context is None or not self.valid():
            return False
        epoch = self.document.cancel_open()
        if not await self.document.prepare_leave(epoch=epoch) or self._search_return is not context:
            return False
        await self.remember_position()
        if not self.document.accepts(epoch) or self._search_return is not context:
            return False

        self._search_return = self._document_return_side = None
        path = self.clear_document()
        self.back_button.enabled = self.forward_button.enabled = False
        self.refresh_reader_actions()
        self.sidebar.show_sidebar()
        self.host.render()
        self.restore_search(context)
        await self.document.release_media(path)
        return True
