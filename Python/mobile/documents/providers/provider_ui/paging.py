"""Reading provider document pages: page loads, page moves, bookmarks and speech chapters."""

import asyncio

from ....reading.reader_controls import schedule_swipe
from .labels import private_label


def speech_session_valid(owner):
    if not owner.active_host or owner.crypt_reader is None:
        return False
    try:
        check = getattr(owner, 'document_access', None)
        if check is not None:
            check()
    except ValueError:
        return False
    return True


def _provider_page_direction(view, kind, index):
    """Preserve spread-half and reading-direction semantics across page changes."""
    from ....reading.page_animation import page_direction
    if (kind in {'spread', 'image'} and view.crypt_reader.kind in {'.cbz', '.zip'}
            and view.crypt_content.children):
        previous_index = getattr(view, '_provider_displayed_index', None)
        half = view.crypt_reader.comic_navigation.prepared[1] if kind == 'spread' else 0
        return page_direction(None if previous_index is None else previous_index + getattr(view, '_provider_displayed_half', 0) / 2,
            index + half / 2,
            right_to_left=getattr(view.crypt_reader, 'right_to_left', False))
    elif view.crypt_reader.kind in {'.epub', '.pdf'} and view.crypt_content.children:
        return page_direction(getattr(view, '_provider_displayed_index', None), index)
    return 0


class ProviderPaging:
    """Load, move between and bookmark pages of the open provider document."""

    def provider_speech_read_allowed(self):
        from services.access_policy import display_allowed
        privacy = self.app.screen_privacy
        gate = self.privacy_gate
        return display_allowed(inactive=privacy.inactive, captured=privacy.captured,
                               locked=(gate is not None and gate.locked) or privacy.resume_locked)

    async def read_provider_speech_chapter(self, reader, index, valid):
        document = self.provider_document()
        current = document.capture()
        gate = self.privacy_gate
        revision = getattr(gate, 'revision', None)

        def allowed():
            return (reader is document.reader and current() and valid() and self.provider_speech_read_allowed()
                    and self.privacy_gate is gate and getattr(gate, 'revision', None) == revision)

        def load():
            if (not self.provider_speech_read_allowed() or self.privacy_gate is not gate
                    or getattr(gate, 'revision', None) != revision):
                raise PermissionError('The current provider session cannot read this chapter.')
            return self.provider_page_content(reader, index)[1]

        progress = getattr(self, '_provider_progress', None)
        if progress is not None and progress.worker is not None:
            await asyncio.wait({progress.task})
        if not allowed() or self.cloud_busy or not document.can_start():
            raise PermissionError('The current provider session cannot read this chapter.')
        operation = document.begin_operation(current)
        try:
            result = await document.read(operation, load)
            if not allowed():
                raise PermissionError('The current provider session cannot read this chapter.')
            return result
        finally:
            document.finish_operation(operation)

    async def read_crypt_page(self, widget=None, *, preserve_speech=False, speech_chapter=None,
                              valid=lambda: True, **kwargs):
        document = self.provider_document()
        current = document.capture()
        reader = self.crypt_reader
        if not current() or self.cloud_busy or reader is None or reader.editable:
            return
        progress = getattr(self, '_provider_progress', None)
        if progress is not None and progress.worker is not None:
            # The progress write briefly owns the same source as the page read.
            # Keep this selection only while the reader and intent remain current.
            selection = self.crypt_page.value
            await asyncio.wait({progress.task})
            if (not current() or self.manager.active is not self
                    or self.crypt_page.value != selection):
                return
        if (not document.can_start() or self.cloud_busy or not valid()
                or (speech_chapter is not None and not self.provider_speech_read_allowed())):
            return
        panel = getattr(self, 'provider_epub_view', None)
        if not preserve_speech and panel is not None and hasattr(panel, 'close_read_aloud'):
            panel.close_read_aloud()
        operation = document.begin_operation(current)
        try:
            self.crypt_read_page.enabled = False
            index = self.crypt_reader.labels.index(self.crypt_page.value)
            if reader.kind != '.pdf':
                self._provider_viewport = self.private_comic_viewport()
            self._provider_comic_mode = self.private_comic_mode()
            self._provider_comic_sharing = self.format_services.comic_sharing()
            self._provider_comic_seam = self.private_comic_seam()
            reader = self.crypt_reader
            progress = getattr(self, '_provider_progress', None)
            if progress is not None:
                progress.sample_surface()
            from ....reading.publication import ReadingPublication
            publication = ReadingPublication.provider(self, self)
            if speech_chapter is not None:
                kind, content = 'epub', speech_chapter
            else:
                kind, content = await document.read(operation, self.provider_page_content, reader, index)
            if not current() or not publication.current() or self.manager.active is not self:
                return
            if not self._show_crypt_content(kind, content):
                if reader.kind == '.pdf':
                    self.crypt_page.value = reader.labels[self._provider_displayed_index]
                return
            self.page_suspended = False
            if reader.kind in {'.pdf', '.cbz', '.zip'}:
                self.crypt_title.text = private_label('Page ' + (reader.comic_navigation.progress_label if hasattr(reader, 'comic_navigation')
                    else f'{index + 1} / {len(reader.labels)}'))
            self.refresh_private_bookmarks()
            self.watch_provider_layout()
            self.watch_provider_epub_width()
            panel = self.provider_epub_view if reader.book is not None else None
            publication.footer(self, comic=reader.kind in {'.cbz', '.zip'}, count=len(reader.labels),
                               index=index, right_to_left=getattr(reader, 'right_to_left', False),
                               chapter=(panel.offset, panel.chapter.length) if panel is not None else None)
            self.previous_page.enabled = reader.book is not None or (reader.comic_navigation.can_previous(index) if hasattr(reader, 'comic_navigation') else index > 0)
            self.next_page.enabled = reader.book is not None or (reader.comic_navigation.next(index) is not None if hasattr(reader, 'comic_navigation') else index + 1 < len(reader.labels))
            if reader.kind == '.pdf':
                from features.reading.pdf.reader.mobile.canvas import sync_pdf_progress
                sync_pdf_progress(self)
        except Exception as error:
            if not current() or self.manager.active is not self:
                return
            self.crypt_title.text = private_label('Cannot read page: ' + str(error)[:200])
            if self.crypt_reader is not None:
                self.crypt_page.value = self.crypt_reader.labels[getattr(self, '_provider_displayed_index', 0)]
            if getattr(self, 'page_suspended', False) and getattr(self, 'crypt_immersive', False):
                # A released fullscreen page has no pixels or controls to tap.
                # Expose the error, retry and Close instead of trapping the user.
                self.toggle_private_reading_mode()
        finally:
            try:
                if current():
                    self.crypt_read_page.enabled = True
            finally:
                document.finish_operation(operation)

    def refresh_private_bookmarks(self):
        index = self.crypt_reader.labels.index(self.crypt_page.value)
        self.crypt_bookmark_selector.on_change = None
        self.provider_bookmark_choices = {}
        if self.crypt_reader.book is not None:
            for chapter, offset in sorted(getattr(self, 'epub_session_bookmarks', set())):
                label = f'{self.crypt_reader.labels[chapter]} · text {offset}'
                self.provider_bookmark_choices[label] = (chapter, offset)
        self.crypt_bookmark_selector.items = ['Bookmarks…',
            *(self.crypt_reader.labels[i] for i in sorted(self.crypt_bookmarks)),
            *self.provider_bookmark_choices]
        self.crypt_bookmark_selector.value = 'Bookmarks…'
        self.crypt_bookmark_selector.on_change = self.select_private_bookmark
        marked = ((index, self.provider_epub_view.offset) in getattr(self, 'epub_session_bookmarks', set())) if self.crypt_reader.book is not None else index in self.crypt_bookmarks
        self.crypt_bookmark_button.text = 'Unbookmark' if marked else 'Bookmark'

    def toggle_private_bookmark(self, widget=None, **kwargs):
        if self.cloud_busy or self.crypt_reader is None or self.crypt_reader.editable:
            return
        index = self.crypt_reader.labels.index(self.crypt_page.value)
        if self.crypt_reader.book is not None:
            offset = self.provider_epub_view.offset
            value = (index, offset)
            if value in self.epub_session_bookmarks:
                self.epub_session_bookmarks.remove(value)
            elif len(self.epub_session_bookmarks) < 200:
                self.epub_session_bookmarks.add(value)
            self.refresh_private_bookmarks()
            progress = getattr(self, "_provider_progress", None)
            if progress is not None:
                progress.bookmarks_changed()
            return
        if index in self.crypt_bookmarks:
            self.crypt_bookmarks.remove(index)
        elif len(self.crypt_bookmarks) < 200:
            self.crypt_bookmarks.add(index)
        self.refresh_private_bookmarks()
        progress = getattr(self, "_provider_progress", None)
        if progress is not None:
            progress.bookmarks_changed()

    def select_private_bookmark(self, widget=None, **kwargs):
        if self.cloud_busy or self.crypt_reader is None:
            return
        try:
            label = self.crypt_bookmark_selector.value
        except IndexError:
            return
        if label in getattr(self, 'provider_bookmark_choices', {}):
            chapter, offset = self.provider_bookmark_choices[label]
            self._provider_epub_target = offset
            self.loop.create_task(self.move_private_page(chapter))
        elif label in self.crypt_reader.labels:
            self.crypt_page.value = label
            self.loop.create_task(self.read_crypt_page())

    def swipe_crypt_page(self, direction):
        if self.crypt_reader is None or self.crypt_reader.editable:
            return
        if getattr(self.crypt_reader, 'kind', None) == '.pdf':
            async def turn(direction):
                if direction > 0:
                    await self.next_private_page()
                else:
                    await self.previous_private_page()
            schedule_swipe(self, direction, right_to_left=False, busy=self.cloud_busy, move=turn)
            return
        if hasattr(self.crypt_reader, 'comic_navigation'):
            schedule_swipe(self, direction, right_to_left=getattr(self.crypt_reader, 'right_to_left', False),
                           busy=self.cloud_busy, move=self.move_provider_comic)
            return
        schedule_swipe(self, direction, position=self.crypt_reader.labels.index(self.crypt_page.value),
                       count=len(self.crypt_reader.labels), right_to_left=getattr(self.crypt_reader, 'right_to_left', False),
                       busy=self.cloud_busy, move=self.move_private_page)

    async def move_private_page(self, index, *, preserve_speech=False, speech_chapter=None, valid=lambda: True):
        if (self.cloud_busy or self.crypt_reader is None or not valid()
                or not 0 <= index < len(self.crypt_reader.labels)):
            return
        reader, previous = self.crypt_reader, self.crypt_page.value
        self.crypt_page.value = reader.labels[index]
        kwargs = {'preserve_speech': True} if preserve_speech else {}
        if speech_chapter is not None:
            kwargs.update(speech_chapter=speech_chapter, valid=valid)
        try:
            await self.read_crypt_page(**kwargs)
        finally:
            if (speech_chapter is not None and self.crypt_reader is reader
                    and self.crypt_page.value == reader.labels[index]
                    and getattr(self, '_provider_displayed_index', None) != index):
                self.crypt_page.value = previous

    async def previous_private_page(self, widget=None, **kwargs):
        if self.crypt_reader is not None and self.crypt_reader.book is not None:
            if self.cloud_busy or getattr(self, 'page_suspended', False):
                return
        document = self.provider_document()
        current = document.capture()
        if not current() or not document.can_start():
            return
        if self.crypt_reader is not None and self.crypt_reader.kind == '.pdf':
            if self.cloud_busy:
                return
            target = self.crypt_reader.pdf_navigation.previous()
            if target is not None:
                await self.move_private_page(target)
            return
        if self.crypt_reader is not None and hasattr(self.crypt_reader, 'comic_navigation'):
            await self.move_provider_comic(-1)
            return
        if hasattr(self, 'provider_epub_view') and self.provider_epub_view.turn(-1):
            return
        if self.crypt_reader is not None:
            await self.move_private_page(self.crypt_reader.labels.index(self.crypt_page.value) - 1)

    async def next_private_page(self, widget=None, **kwargs):
        if self.crypt_reader is not None and self.crypt_reader.book is not None:
            if self.cloud_busy or getattr(self, 'page_suspended', False):
                return
        if self.crypt_reader is not None and self.crypt_reader.kind == '.pdf':
            target = self.crypt_reader.pdf_navigation.next()
            if target is not None:
                await self.move_private_page(target)
            return
        if self.crypt_reader is not None and hasattr(self.crypt_reader, 'comic_navigation'):
            await self.move_provider_comic(1)
            return
        if hasattr(self, 'provider_epub_view') and self.provider_epub_view.turn(1):
            return
        if self.crypt_reader is not None:
            await self.move_private_page(self.crypt_reader.labels.index(self.crypt_page.value) + 1)

    def provider_page_content(self, reader, index):
        if reader.book is not None:
            from features.reading.epub.reader.mobile.content import indexed_chapter
            from features.reading.epub.reader.mobile.typography import options
            return 'epub', indexed_chapter(reader.book, index,
                int(self.preferences.values['epub_font_size']),
                margin=int(self.preferences.values['reading_margin']),
                theme=self.preferences.values['reading_theme'], links=True,
                **options(self.preferences.values))
        if reader.kind == '.pdf':
            from features.reading.pdf.reader.mobile.canvas import PDFNavigation
            if not hasattr(reader, 'pdf_navigation'):
                cancel = self.provider_document().cancel
                reader.pdf_navigation = PDFNavigation(
                    reader.pdf, cancelled=cancel.is_set if cancel is not None else lambda: False)
            return 'pdf', reader.pdf_navigation.load(index)
        if reader.book is not None or reader.editable or getattr(reader, 'image_document', False):
            return reader.page(index)
        from features.reading.comics.reader.mobile.navigation import provider_navigation
        if not hasattr(reader, 'comic_navigation'):
            reader.comic_navigation = provider_navigation(reader)
        viewport = getattr(self, '_provider_viewport', (1, 1))
        return 'spread', reader.comic_navigation.load(index, viewport=viewport,
            mode=getattr(self, '_provider_comic_mode', self.preferences.values['comic_layout']),
            anchor_right=getattr(self, '_provider_comic_seam', None) is not None,
            split_wide=(self.preferences.values.get('comic_split_wide', 'true') == 'true'
                        and not getattr(self, '_provider_comic_sharing', False)))
