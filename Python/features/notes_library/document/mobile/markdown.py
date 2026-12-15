"""Opening a Markdown note in the mobile reader page: preparation, publication, links and page load."""

import asyncio
import posixpath
from dataclasses import dataclass
from functools import partial
from json import dumps
from pathlib import PurePosixPath
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4
from commonUtils.runtime.operations import OperationCancelled
from ...core.documents import MARKDOWN, document_kind
from ...core.extensions import note_type, note_views
from .inline_video import PageVideos


READER_BASE = 'https://markdown.invalid/vault/'


_DOM_MARKER = ("Array.from(document.childNodes)"
               ".find(node => node.nodeType === 8 && node.data.startsWith('logistics-note:'))?.data")


def _script_on_dom(marker, script):
    return f'if ({_DOM_MARKER} === {dumps("logistics-note:" + marker)}) {{ {script} }}'


class _PlainPlan:
    """A note shown as written: no sub-feature generates views in it."""
    blocks = ()

    def __init__(self, source):
        self.source = source

    def render(self, results=None):
        return self.source


class _NoPageViews:
    """Generated views of a page that has none."""
    loading = False

    def start(self, loop, render):
        pass

    def close(self):
        pass


@dataclass(frozen=True)
class _PreparedMarkdown:
    path: str
    base: str
    html: str
    videos: dict[str, str]
    plan: object
    views: object = None


@dataclass(eq=False)
class _ReaderPage:
    """An accepted note, retained across generated-content DOM replacements."""

    base: str
    views: object
    fragment: str = ''
    videos: PageVideos | None = None


class MarkdownOpening:
    """Prepare a note off the UI thread, publish its reader page and follow its links."""

    async def _open_markdown_or_link(self, path, *, epoch, remember, fragment, resolve_link, started):
        self._media_open_epoch = epoch
        self._media_open_path, self._media_open_pending = path, True
        if self.browser.host.open_timing is not None:
            self._open_timing = dict(epoch=epoch, started=started, link=resolve_link,
                cached_folders_at_start=len(self.browser.library._link_folders), stages_ms={})
            self.mark_open_timing('started', epoch)
        current = self.path
        cancelled = lambda: not self.accepts(epoch)
        try:
            if not await self._begin_markdown_open(path, epoch=epoch, resolve_link=resolve_link):
                return False
            if not resolve_link:
                path = self.browser.contained(path)
                if PurePosixPath(path).suffix.lower() not in MARKDOWN:
                    raise ValueError("Choose a Markdown note.")
            stage = self._open_stage_reporter(epoch, resolve_link=resolve_link)
            path, found_fragment, data = await asyncio.to_thread(self.browser.library.load_note, path,
                current=current, resolve_link=resolve_link, cancelled=cancelled, stage=stage)
            pages = await self.browser.breadcrumb_pages(path, cancelled)
            if self._media_open_epoch == epoch:
                self._media_open_path = path
            if cancelled():
                return False
            fragment = found_fragment or fragment
            if resolve_link:
                self.page_loading.opening(path)
                kind = document_kind(path)
                if kind != 'markdown':
                    self.page_loading.finish()
                    return await self._open_other_document(path, kind, epoch=epoch, remember=remember)
            stored = note_type(data)
            if stored is not None and stored.mobile_editor is not None:
                self.page_loading.finish()
                return await self.open_embedded(path, stored.mobile_editor().open, remember=remember, epoch=epoch)

            base = READER_BASE + uuid4().hex + '/'
            prepared = await asyncio.to_thread(self._prepare_markdown, path, base, data,
                                               cancelled=cancelled, stage=stage)
            if cancelled():
                return False
            self.mark_open_timing('prepared', epoch)
            release = self.browser.host.hold_document(self.browser.provider, prepared.path)
            try:
                self._adopt_markdown(prepared, pages, fragment=fragment, remember=remember, epoch=epoch)
            except BaseException:
                release()
                raise
            self.release_document()
            self.release_document = release
            self.mark_open_timing('published', epoch)
            return True
        except OperationCancelled:
            return False
        except (OSError, UnicodeError, ValueError) as error:
            if not cancelled():
                self.page_loading.finish()
                await self.document_error('Could not open document', error)
            return False
        finally:
            if self._media_open_epoch == epoch:
                self._media_open_pending = False
                await asyncio.to_thread(self.browser.library.release_media, self.path,
                    active=lambda: self.accepts(epoch))
            await self.release_media(path)
            if epoch == self.epoch:
                self.page_loading.finish()

    async def _begin_markdown_open(self, path, *, epoch, resolve_link):
        try:
            await asyncio.wait_for(self.browser.remember_position(), timeout=.25)
        except asyncio.TimeoutError:
            pass
        if not self.accepts(epoch):
            return False
        self.browser.sidebar.show_detail()
        self.browser.notice.text = ''
        self.page_loading.start(path, finding=resolve_link)
        self.speech.close()
        return True

    def _open_stage_reporter(self, epoch, *, resolve_link):
        def stage(message):
            def publish():
                if not self.accepts(epoch) or not self.page_loading.active:
                    return
                self.page_loading.status.text = message
                if resolve_link and message == 'Finding file…':
                    self.mark_open_timing('finding', epoch)
                elif resolve_link and message.startswith('Reading '):
                    self.mark_open_timing('found', epoch)
            self.browser.host.loop.call_soon_threadsafe(publish)
        return stage

    def _prepare_markdown(self, path, base, data, *, cancelled, stage):
        stage('Preparing Markdown preview…')
        text = data.decode("utf-8-sig")
        views = note_views.first()
        plan = views.plan(text) if views is not None else _PlainPlan(text)
        active = bool(plan.blocks)
        text = plan.render() if active else plan.source
        html, videos = self.note_preview(text, path, base, active=active, cancelled=cancelled)
        return _PreparedMarkdown(path, base, html, videos, plan, views)

    def _adopt_markdown(self, prepared, pages, *, fragment, remember, epoch):
        # Native admission can still reject the styled page. Keep the current
        # editor and history until admission succeeds.
        self.publish_html(prepared.base, prepared.html)
        self._clear_page_videos()
        if self._page is not None:
            self._page.views.close()
        self.browser.cancel_links()
        self.retire_editor()
        self.article.clear()
        self.article.add(self.web)
        self.path = prepared.path
        plan = prepared.plan if prepared.plan.blocks else None
        views = (prepared.views.page_views(self.web, self.browser.library, plan)
                 if prepared.views is not None and plan is not None else _NoPageViews())
        page = self._page = _ReaderPage(prepared.base, views, fragment)
        self._set_page_videos(page, prepared.videos)
        if self._open_timing is not None:
            self._open_timing['published_epoch'] = epoch
        self.page_search.loading()
        self.browser.edit.enabled = self.browser.library.writable
        self.speech.button.enabled = True
        self.browser.publish_document(prepared.path, pages, remember=remember)

    def follow_link(self, widget, url, **kwargs):
        page = self._page
        if not self._has_page(page) or self.web.parent is not self.article:
            return False
        base = page.base
        if url == base + '?drawer=files':
            self.browser.sidebar.show_sidebar()
            return False
        if url == base + '?drawer=links':
            async def show_links():
                if self._has_page(page):
                    await self.browser.show_links(toggle=False)
            self.browser.host.loop.create_task(show_links())
            return False
        parsed = urlsplit(url)
        if not parsed.scheme and not parsed.netloc:
            target = url
        elif url.split("?", 1)[0] == base:
            query = parse_qs(parsed.query)
            if 'inline-video-stopped' in query:
                if page.videos is not None:
                    page.videos.output_stopped(query['inline-video-stopped'][0])
                return False
            inline = 'inline-video' in query
            if inline or 'video' in query:
                key = query['inline-video' if inline else 'video'][0]
                if page.videos is not None:
                    page.videos.start(key, self.path, inline=inline)
                return False
            target = query.get("target", [""])[0]
        else:
            return False
        link = urlsplit(target)
        if not link.path and link.fragment:
            if page.views.loading:
                page.fragment = link.fragment
            self.scroll_fragment(link.fragment)
            return False
        if (
            link.scheme
            or link.netloc
            or link.query
            or not link.path
            or link.path.startswith(("/", "\\"))
        ):
            return False
        try:
            self.browser.contained(
                posixpath.normpath(
                    posixpath.join(posixpath.dirname(self.path), unquote(link.path))
                )
            )
        except ValueError:
            return False
        async def open_link():
            if self._has_page(page):
                await self.browser.open_note(target, resolve_link=True)
        self.browser.host.loop.create_task(open_link())
        return False

    def scroll_fragment(self, fragment):
        self.web.evaluate_javascript(_script_on_dom(self._load_marker,
            "(function(){const h=document.getElementById("
            + dumps(unquote(fragment))
            + ");if(h)h.scrollIntoView();})()"))

    def page_loaded(self, widget=None, url=None, **kwargs):
        page = self._page
        if not self._has_page(page) or self._loaded:
            return
        base = page.base
        if url is not None and url.replace('app-document:', 'https:', 1) != base:
            return
        from commonUtils.ui.native.text_size import native_backend
        if native_backend(self.web).startswith(('toga_iOS.', 'toga_android.')):
            # Native callbacks omit the URL. Match the ready DOM against the
            # current publication, including the Android disk-backed fallback.
            self.cancel_page_load()
            self._load_task = self.browser.host.loop.create_task(self.verify_page_load(base, self._load_marker))
            return
        self.finish_page_load(base)

    async def verify_page_load(self, base, marker):
        page = self._page
        try:
            result = await asyncio.wait_for(self.web.evaluate_javascript(
                "document.readyState === 'complete' && " + _DOM_MARKER
            ), timeout=2)
            if marker is not None and self._has_dom(page, marker) and result == 'logistics-note:' + marker:
                self.finish_page_load(base)
        except (OSError, RuntimeError, ValueError, TimeoutError):
            pass
        finally:
            if self._load_task is asyncio.current_task():
                self._load_task = None

    def finish_page_load(self, base):
        page = self._page
        if not self._has_page(page) or page.base != base or self._loaded:
            return
        self._loaded = True
        if (self._open_timing is not None and self._open_timing.get('published_epoch') == self.epoch
                and 'dom_ready' not in self._open_timing['stages_ms']):
            self.mark_open_timing('dom_ready', self.epoch)
        path, marker = self.path, self._load_marker
        page.views.start(self.browser.host.loop, lambda plan: self._render_data_view(page, plan, path, marker))
        from ...browser.mobile.document_swipes import document_swipes
        self.web.evaluate_javascript(_script_on_dom(marker, document_swipes(page.base)))
        self.page_search.loaded(reveal=not bool(page.fragment))
        if page.fragment and not page.views.loading:
            fragment, page.fragment = page.fragment, ''
            self.scroll_fragment(fragment)
        elif not page.fragment and path in self.positions:
            self.web.evaluate_javascript(_script_on_dom(marker, f'window.scrollTo(0,{self.positions[path]})'))

    def _clear_page_videos(self):
        page = self._page
        if page is not None and page.videos is not None:
            page.videos.close()
            page.videos = None

    def _set_page_videos(self, page, videos):
        if videos:
            marker = self._load_marker
            page.videos = PageVideos(self.browser, self.web, self.speech, videos,
                current=lambda path: self._has_dom(page, marker) and self.path == path,
                in_dom=partial(_script_on_dom, marker))
