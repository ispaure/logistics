"""Mobile Notes document transitions and accepted reader publications."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import re
from pathlib import PurePosixPath
from time import perf_counter
from urllib.parse import unquote, urlsplit
from uuid import uuid4
import toga
from toga.style import Pack
from toga.style.pack import COLUMN
from commonUtils.runtime.operations import check_cancelled
from commonUtils.ui.native.inline_html import set_inline_html
from ...better_canvas.members import split_board_path
from ...core.documents import MAX_PREVIEW_HTML, document_kind
from ...core.extensions import document_type, property_types
from .inline_video import PAUSE_VIDEOS, install_controls, open_native_video, video_embed
from .progress import LibraryOpening
from .markdown import MarkdownOpening, READER_BASE
from .data_views import DataViews
from .embedded import EmbeddedEditors


class LibraryDocuments(MarkdownOpening, DataViews, EmbeddedEditors):
    def __init__(self, browser):
        self.browser = browser
        self.epoch = 0
        self.path = self.embedded = None
        self.release_document = lambda: None
        self._page = None
        self.editing = False
        self.positions = {}
        self._open_timing = None
        self._media_open_epoch = self._media_open_path = None
        self._media_open_pending = False
        self._load_marker = self._load_task = None
        self._loaded = False

        self.web = browser.access.webview(max_bytes=MAX_PREVIEW_HTML,
            on_navigation_starting=self.follow_link, on_webview_load=self.page_loaded,
            style=Pack(flex=1))
        browser.host.presentation.bind_font(self.web, 'markdown', web=True)
        # Every library document (page, editor, board, preview) mounts here;
        # the area gives each the same display-edge behaviour.
        from services.documents.mobile_views import document_area
        self.article = document_area(toga.Box(style=Pack(direction=COLUMN, flex=1)))
        self.page_loading = LibraryOpening(self.article, self.cancel_open)
        from commonUtils.ui.native.markdown_search import MarkdownPageSearch
        self.page_search = MarkdownPageSearch(self.web, self.article, valid=self.reading)
        self.speech = browser.host.speech(self.web, self.article,
            document_title=lambda: browser.access.title(self.path),
            privacy_gate=browser.access.speech_gate, valid=self.reading)
        self.speech.button.enabled = False
        self.speech.button.on_press = browser.show_read_aloud

    def reading(self):
        return self.browser.valid() and self.path is not None and not self.editing

    @property
    def base(self):
        return self._page.base if self._page is not None else READER_BASE

    @property
    def data_views_loading(self):
        return self._page is not None and self._page.views.loading

    def _has_page(self, page):
        return page is not None and page is self._page and self.reading()

    def _has_dom(self, page, marker):
        return self._has_page(page) and self._load_marker == marker

    async def wait_readable(self, path, current):
        """Wait for the admitted DOM and generated content before mapping speech."""
        from commonUtils.ui.native.text_size import native_backend
        native = native_backend(self.web).startswith(('toga_iOS.', 'toga_android.'))
        deadline = self.browser.host.loop.time() + 10
        page = self._page
        while current() and self._has_page(page) and self.path == path:
            if (self._loaded or not native) and not page.views.loading:
                return True
            if self.browser.host.loop.time() >= deadline:
                return False
            await asyncio.sleep(.02)
        return False

    def accepts(self, epoch):
        return self.browser.valid() and self.epoch == epoch

    def cancel_open(self, widget=None, **kwargs):
        self.epoch += 1
        self.page_loading.finish()
        return self.epoch

    def publish_html(self, base, html):
        marker = uuid4().hex
        html += '<!--logistics-note:' + marker + '-->'
        self.browser.access.validate_preview(html, MAX_PREVIEW_HTML)
        set_inline_html(self.web, base, html)
        self.cancel_page_load()
        self._load_marker = marker
        self._loaded = False

    def cancel_page_load(self):
        if self._load_task is not None:
            self._load_task.cancel()
            self._load_task = None

    def blank_reader(self):
        self.cancel_page_load()
        self._page = None
        self._load_marker = None
        self._loaded = False
        self.page_search.loading()
        self.page_search.hide()
        self.page_search.query.value = ''
        set_inline_html(self.web, self.base, '<!doctype html><html><body></body></html>')

    def clear(self):
        path = self.path
        self.retire_page()
        self.blank_reader()
        return path

    def retire_page(self):
        self.cancel_open()
        self.cancel_page_load()
        self.browser.cancel_links()
        self._clear_page_videos()
        if self._page is not None:
            self._page.views.close()
        self.speech.close()
        self.speech.button.enabled = False
        self.retire_editor()
        self.path = None
        self.release_document()
        self.release_document = lambda: None
        self._page, self._load_marker = None, None
        self._open_timing = None

    async def release_media(self, path):
        if path is not None:
            await asyncio.to_thread(self.browser.library.discard_media, path,
                active=lambda: path != self.path and not (self._media_open_pending and path == self._media_open_path))

    def dispose(self):
        self.retire_page()
        self.page_search.dispose()
        self.positions.clear()
        from services.documents.mobile_views import retire_webview
        retire_webview(self.web)

    async def document_error(self, title, error):
        if self.browser.valid():
            await self.browser.host.show_error(title, str(error))

    async def prepare_leave(self, *, save=False, confirm=None, epoch=None):
        browser = self.browser
        epoch = self.epoch if epoch is None else epoch
        editor = self.embedded
        def current():
            return self.accepts(epoch) and self.embedded is editor

        if editor is None:
            return current()
        if editor.busy and getattr(editor, 'kind', None) != 'notebook':
            browser.notice.text = 'Wait for the document operation to finish.'
            return False
        try:
            await editor.flush()
            if not current():
                return False
            if editor.busy:
                browser.notice.text = 'Wait for the document operation to finish.'
                return False
            if save:
                return await editor.save() and current()
            if not editor.dirty:
                return True
            if getattr(editor, 'autosave_on_leave', False):
                return await editor.save() and current()
            confirm = confirm or browser.host.confirm
            if confirm is None:
                return False
            choice = await confirm()
            if not current():
                return False
            if choice == 'save':
                return await editor.save() and current()
            return choice == 'discard'
        except (OSError, ValueError) as error:
            if current():
                browser.notice.text = str(error)
            return False


    def retire_editor(self):
        if hasattr(self.browser, 'file_drag'):
            self.browser.file_drag.document_drop.detach()
        if self.embedded is not None:
            formatted = getattr(self.embedded, 'formatted', None)
            if formatted is not None and self.path is not None:
                self.positions[self.path] = formatted.scroll_top
            self.embedded.dispose()
            self.embedded = None
        self.editing = False
        if self.browser.session is not None:
            self.browser.session.dirty = False
        from .autosave import refresh_save
        refresh_save(self.browser)


    def mark_open_timing(self, stage, epoch):
        timing = self._open_timing
        if timing is not None and timing['epoch'] == epoch:
            timing['stages_ms'][stage] = round((perf_counter() - timing['started']) * 1000, 2)
            self.browser.host.open_timing({key: value for key, value in timing.items() if key != 'started'})


    async def open_video_file(self, path, *, epoch=None):
        def current():
            return self.browser.valid() if epoch is None else self.accepts(epoch)

        async def pause():
            surfaces = [self.web]
            formatted = getattr(self.embedded, 'formatted', None)
            if formatted is not None:
                surfaces.append(formatted.view)
            for surface in surfaces:
                await surface.evaluate_javascript(PAUSE_VIDEOS)

        return await open_native_video(self.browser, path, pause=pause, close_speech=self.speech.close,
                                       current=current)


    async def open_note(self, path, *, epoch, remember=True, fragment="", resolve_link=False):
        try:
            # A notebook stored in a board holds the board file it is saved into.
            release = self.browser.host.hold_document(
                self.browser.provider, self.browser.contained(split_board_path(path)[0])) if not resolve_link else None
        except (ValueError, OSError) as error:
            await self.document_error('Could not open document', error)
            return False
        try:
            return await self._open_note(path, epoch, remember, fragment, resolve_link)
        finally:
            if release:
                release()

    async def _open_note(self, path, epoch, remember, fragment, resolve_link):
        started = perf_counter()
        if not await self.prepare_leave(epoch=epoch):
            return False
        if not resolve_link:
            kind = document_kind(path)
            if kind != 'markdown':
                return await self._open_other_document(path, kind, epoch=epoch, remember=remember)
        return await self._open_markdown_or_link(path, epoch=epoch, remember=remember,
                                                fragment=fragment, resolve_link=resolve_link, started=started)

    async def _open_other_document(self, path, kind, *, epoch, remember):
        from features.notes_library.files.previews import is_video_file
        if is_video_file(path):
            return await self.open_video_file(path, epoch=epoch)
        if kind is None:
            from ...files.mobile.preview import LibraryFilePreview
            return await self.open_embedded(path, LibraryFilePreview.open, remember=remember, epoch=epoch)
        added = document_type(kind) if kind not in ('canvas', 'text') else None
        if kind == 'canvas' or added is not None and added.mobile_editor is not None:
            if kind == 'canvas':
                from ...canvas.mobile.editor import LibraryCanvas as Editor
            else:
                Editor = added.mobile_editor()
            return await self.open_embedded(path, Editor.open, remember=remember, epoch=epoch)
        opener = self.open_text if kind == 'text' else self.open_canvas
        return await opener(path, remember=remember, epoch=epoch)


    def note_preview(self, text, path, base, *, active=False, cancelled=lambda: False):
        from commonUtils.ui.native.markdown_preview import VideoPlaceholder
        from services.documents.markdown_media import video_reference

        videos = {}
        images = self.browser.library.image_source(path, cancelled=cancelled, batch=True)

        def media(target):
            check_cancelled(cancelled)
            if not video_reference(target):
                return images(target)
            key = uuid4().hex
            videos[key] = target
            return 'video/mp4', VideoPlaceholder(key)

        types = property_types(self.browser.library, writable=False, cancelled=cancelled)
        html = self.browser.host.preview(text, image_source=media, properties=True, property_types=types)
        html = self.data_view_html(html, active=active, base=base)
        def video_button(match):
            key = match[1]
            filename = PurePosixPath(unquote(urlsplit(videos[key]).path)).name
            return video_embed(match[0], base, key, filename)

        html = re.sub(r'<video controls\b[^>]*\bdata-video-key="([0-9a-f]+)"[^>]*>[^<]*</video>',
                      video_button, html)
        if videos:
            html = install_controls(html, uuid4().hex, worker=active)
        self.browser.access.validate_preview(html, MAX_PREVIEW_HTML)
        return html, videos


    async def remember_position(self):
        from commonUtils.ui.native.text_size import native_backend
        page = self._page
        if not self._has_page(page) or not native_backend(self.web).startswith(('toga_iOS.', 'toga_android.')):
            return
        path, marker = self.path, self._load_marker
        try:
            position = await asyncio.wait_for(self.web.evaluate_javascript('window.scrollY'), timeout=.25)
            if self._has_dom(page, marker) and self.path == path and isinstance(position, (int, float)):
                self.positions[path] = max(0, int(position))
        except Exception:
            # A retired page has no position to retain. Reading still owns the
            # original note and no source content crosses this presentation path.
            return


