"""Shared reading layout and page commands; adapters own storage and privacy."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN, ROW
from ..ui.control_icons import icon_button, apply_icon
from commonUtils.ui.native.appearance import accessible_name
from commonUtils.ui.readers.layout import READER_LAYOUT

PAGE_BUTTON_ICON_SIZE = 18


# One comic menu contract; storage adapters only supply supported callbacks.
COMIC_COMMANDS = (
    ('pages', 'Comic pages'), ('appearance', 'Appearance…'),
    ('reading_mode', 'Reading mode'), ('fit', 'Fit comic page'),
    ('metadata', 'Edit metadata…'), ('info', 'Info'),
    ('close', 'Close comic'),
)


def comic_actions(**callbacks):
    return [(label, callbacks[key]) for key, label in COMIC_COMMANDS if callbacks.get(key) is not None]


def provider_comic_path(copies, reader):
    """Describe the opened location without loading configs or retaining names."""
    from pathlib import Path
    key = reader.key
    if getattr(copies, 'remote_storage', False):
        return f'{copies.remote}:{key}'
    provider = getattr(copies, 'provider', None)
    if provider is not None and getattr(provider, 'private', False):
        return f"{getattr(provider, 'remote', '')} - Encrypted Copy/{key}"
    path = getattr(getattr(reader, 'source', None), 'path', None)
    if path is not None and Path(path).is_absolute():
        return str(path)
    if hasattr(copies, '_data'):
        return str(copies._data(key))
    return str(Path(copies.root) / key)


def comic_pages(selector, back):
    return toga.ScrollContainer(horizontal=False, content=toga.Box(children=[
        toga.Label('Comic pages', style=Pack(font_size=20, margin_bottom=8)), selector,
        toga.Button('Return to reading', on_press=back, style=Pack(height=BUTTON_HEIGHT))],
        style=Pack(direction=COLUMN, margin=12)), style=Pack(flex=1))


def file_navigation_button(name, label, *, on_press=None):
    """A full-size file target; previous and next share one glass capsule."""
    from ..ui.appearance.surfaces import surface
    button = icon_button(name, label, on_press=on_press, enabled=False)
    button._toolbar_group = 'file-navigation'
    return surface(button, radius=0, background='transparent', foreground='text',
                   outlined=False, eink_outlined=False)


class ComicHeader:
    """File navigation above the page; page navigation remains in the footer."""
    def __init__(self, more, *, previous=None, following=None):
        self.busy = False
        self.supported = previous is not None, following is not None
        def handler(callback):
            async def switch(widget=None, **kwargs):
                if callback is None or self.busy:
                    return
                self.busy = True
                self.sync(*self.available)
                try:
                    import inspect
                    result = callback()
                    if inspect.isawaitable(result):
                        await result
                finally:
                    self.busy = False
                    self.sync(*self.available)
            return switch
        self.previous = file_navigation_button('previous_comic', 'Previous comic file', on_press=handler(previous))
        self.following = file_navigation_button('next_comic', 'Next comic file', on_press=handler(following))
        self.sync(False, False)
        self.widget = toga.Box(children=[toga.Box(style=Pack(flex=1)),
            self.previous, self.following, more], style=Pack(direction=ROW))

    def sync(self, previous, following):
        self.available = previous and self.supported[0], following and self.supported[1]
        self.previous.enabled = self.available[0] and not self.busy
        self.following.enabled = self.available[1] and not self.busy


class ReadingFrame:
    def __init__(self, content, controls, *, margin=16, restore=None, top_controls=1, text_overlap=0):
        self.content, self.controls, self.margin = content, list(controls), margin
        self.top_controls = top_controls
        self.restore = restore
        self.text_overlap = text_overlap
        if text_overlap:
            content.style.margin_bottom = -text_overlap
        self.widget = toga.Box(children=[*self.controls[:top_controls], content, *self.controls[top_controls:]],
                               style=Pack(direction=COLUMN, margin=margin, flex=1))
        self.widget._reading_frame = True
        self.widget._reading_frame_owner = self
        self.immersive = False

    def set_immersive(self, immersive, *, comic, image=False):
        self.immersive = immersive
        if self.text_overlap:
            self.content.style.margin_bottom = 0 if immersive else -self.text_overlap
        for container, control in getattr(self, 'side_controls', ()):
            if immersive and control in container.children:
                container.remove(control)
            elif not immersive and control not in container.children:
                container.add(control)
        full_page = comic or image
        def magnifier(widget):
            if hasattr(widget, 'magnifier_enabled'):
                widget.magnifier_enabled = bool(immersive and full_page)
            for child in widget.children:
                magnifier(child)
        magnifier(self.content)
        # The bars stay until the host next syncs its chrome (a comic enters
        # reading mode on its first page without one). A title placed above the
        # page, beside the iPhone Duo's side rail, stays with them; the sync that
        # hides the bars removes it (document_location._mount_content_title).
        title = getattr(self.widget, '_document_title_header', None)
        keep = (title if immersive and title in self.controls
                and not getattr(getattr(self.widget, 'app', None), '_reader_chrome_hidden', False) else None)
        for control in self.controls:
            if control is not keep and control in self.widget.children:
                self.widget.remove(control)
        if not immersive:
            for index, control in enumerate(self.controls[:self.top_controls]):
                self.widget.insert(index, control)
            for control in self.controls[self.top_controls:]:
                self.widget.add(control)
        if self.restore is not None:
            if self.restore in self.widget.children:
                self.widget.remove(self.restore)
            if immersive and not full_page:
                self.widget.add(self.restore)
        self.widget.style.margin = 0 if immersive and full_page else self.margin
        self.widget._comic_fullscreen = immersive and full_page
        self.widget._reader_fullscreen = immersive
        if not immersive:
            for control in self.controls:
                footer = getattr(control, '_reader_page_footer', None)
                if footer is not None:
                    footer.request_edge_refresh()


def page_buttons(previous, next_page):
    return (icon_button('back', 'Previous page', on_press=previous),
            icon_button('forward', 'Next page', on_press=next_page))


class DeferredFooterEdges:
    """One owned next-turn refresh; never retain a footer through a timer."""
    def __init__(self, owner):
        import weakref
        self.owner = weakref.ref(owner, self._owner_gone)
        self.pending = None
        self.latest = None
        self.closed = self.delivering = False
        self.requests = self.deliveries = 0

    def _owner_gone(self, reference):
        self.close()

    def request(self, available):
        if self.closed:
            return
        self.requests = min(1_000_000, self.requests + 1)
        self.latest = available
        owner = self.owner()
        if owner is None or not owner.edge_refresh_visible():
            handle, self.pending = self.pending, None
            if handle is not None:
                handle.cancel()
            return
        if self.pending is not None or self.delivering:
            return
        owner.edge_timer_diagnostic('before-schedule', self)
        self.pending = owner._layout_app.loop.call_soon(self.deliver)

    def deliver(self):
        self.pending = None
        owner = self.owner()
        if self.closed or owner is None or not owner.edge_refresh_visible():
            return
        available = self.latest
        owner.edge_timer_diagnostic('before-deliver', self)
        self.delivering = True
        self.deliveries = min(1_000_000, self.deliveries + 1)
        try:
            owner.refresh_edges(available)
        finally:
            self.delivering = False
        if not self.closed and self.latest != available:
            self.request(self.latest)

    def close(self):
        if self.closed:
            return
        self.closed = True
        handle, self.pending = self.pending, None
        if handle is not None:
            handle.cancel()
        self.owner = lambda: None


class PageFooter:
    """Shared page/chapter scrubbing; publish movement only on release."""
    def __init__(self, previous, following, move, *, compact=False, status=None, unit='page', vertical=False, app=None, destination='documents'):
        self.previous, self.following, self.move = previous, following, move
        self.compact = compact
        self.vertical = vertical
        self.status = status
        self.unit = unit
        self._layout_app, self._layout_destination = app, destination
        self._edge_refresh = DeferredFooterEdges(self)
        self._edge_subscription = None
        self.count, self.rtl = 0, False
        self.book_seek = None
        self.book_fraction = 0
        self.epub_pagination = None
        self.epub_book = None
        self._epub_caption = None
        self.screen_pages_unavailable = False
        if vertical:
            from .reader_progress import VerticalPageSlider
            self.slider = VerticalPageSlider(on_release=self.release, style=Pack(flex=1, width=44))
        else:
            from .reader_progress import PageSlider
            self.slider = PageSlider(min=0, max=1, value=0, on_release=self.release,
                                      style=Pack(flex=1, height=READER_LAYOUT.touch_extent))
        accessible_name(self.slider, 'Chapter position' if unit == 'chapter' else 'Page position')
        self.spacer = toga.Label('', style=Pack(width=92 if vertical else 1, flex=0 if vertical else 1,
            text_align='center', font_size=10))
        self.badge = toga.Box(children=[self.spacer], style=Pack(direction=COLUMN if vertical else ROW,
            **(dict(width=104, height=28, align_items='center', justify_content='center', margin_left=6, margin_right=2)
               if vertical else dict(margin_top=-10))))
        # Reclaim the blank lower portion of the transport's 48-point hit row.
        # The caption remains below the thumb and cannot intercept its touches.
        if not vertical and type(self.badge._impl).__module__.startswith('toga_iOS.'):
            self.badge.style.margin_top = -4
            self.badge._impl.native.userInteractionEnabled = False
        from ..ui.appearance.surfaces import surface
        surface(self.spacer, background='transparent', foreground='text' if vertical else 'muted',
                eink_outlined=False)
        if vertical:
            surface(self.badge, radius=14, background='alternate', eink_outlined=False)
        self.row = toga.Box(style=Pack(direction=ROW, align_items='center')) if not vertical else None
        self.widget = toga.Box(style=Pack(direction=COLUMN, width=56 if vertical else toga.style.pack.NONE,
            **(dict(align_items='center') if vertical else {}),
            margin_left=READER_LAYOUT.progress_margin, margin_right=READER_LAYOUT.progress_margin))
        self.widget._reader_page_footer = self
        if not vertical:
            self.widget.add(self.row, self.badge)
            from .reader_edges import style_progress_caption
            style_progress_caption(self.spacer)
        if app is not None:
            from ..ui.layout_participants import participants
            self._edge_subscription = participants(app).register(('reader-progress', id(self)), self,
                lambda owner, frame: owner.request_edge_refresh(
                    frame.content_width(destination, margin=0)), order=30)
        from .reader_progress import style_slider
        style_slider(self.slider)
        self.sync(comic=False, count=0, index=0)

    def edge_refresh_visible(self):
        app = self._layout_app
        if app is None or not getattr(app, 'active_host', True) or self.widget.parent is None:
            return False
        from commonUtils.ui.native.text_size import native_backend
        backend = native_backend(self.widget)
        if backend.startswith('toga_iOS.'):
            native = self.widget._impl.native
            from commonUtils.ui.native.keyboard import native_value
            if native_value(native.window) is None:
                return False
            while native is not None:
                if bool(native_value(native.isHidden)) or float(native_value(native.alpha)) <= 0:
                    return False
                native = native_value(native.superview)
        elif backend.startswith('toga_android.'):
            return bool(self.widget._impl.native.isShown())
        return True

    def request_edge_refresh(self, available=None):
        if self._layout_app is not None:
            if available is None:
                available = self._layout_app.adaptive.content_width(self._layout_destination, margin=0)
            self._edge_refresh.request(available)

    def edge_timer_diagnostic(self, stage, deferred):
        app = self._layout_app
        if app is None or getattr(app, '_native_suite_timings', None) is None:
            return  # This collector exists only in the owning native QA app.
        try:
            import json
            import threading
            import time
            from pathlib import Path
            from commonUtils.persistence import atomic_write_json
            now = time.monotonic()
            state = app.__dict__.setdefault('_reader_edge_timer_qa', dict(recent=[], emitted=0, last=0))
            if now - state['last'] < .25:
                return
            state['last'] = now
            loop = app.loop
            pointer = getattr(getattr(loop, '_cfrunloop', None), 'value', None)
            row = dict(stage=stage,at=now,loop_type=type(loop).__name__[:64],
                loop_running=loop.is_running(),loop_closed=loop.is_closed(),
                main_thread=threading.current_thread() is threading.main_thread(),
                cf_loop=pointer if type(pointer) is int else None,
                native_timer_count=len(getattr(loop, '_timers', ())),
                footer_requests=deferred.requests,footer_deliveries=deferred.deliveries,
                pending=deferred.pending is not None,retired=deferred.closed)
            state['recent'] = (state['recent'] + [row])[-24:]
            atomic_write_json(Path(app.paths.cache)/'logistics-native-ui-reader-edge-timers.json',
                              dict(schema=1,diagnostic_only=True,recent=state['recent']))
            if state['emitted'] < 128:
                print('LOGISTICS_READER_EDGE_TIMER='+json.dumps(row),flush=True)  # log-privacy: QA app only; timer counters, no content
                state['emitted'] += 1
        except Exception:
            pass  # Observing the scheduler must never replace a layout result.

    def dispose(self):
        if self.epub_pagination is not None:
            self.epub_pagination.cancel()
        self._edge_refresh.close()
        self.edge_timer_diagnostic('retired', self._edge_refresh)
        if self._edge_subscription is not None:
            self._edge_subscription.dispose()
            self._edge_subscription = None
        self._layout_app = None

    def refresh_edges(self, available=None):
        from .reader_edges import refresh_progress_edges
        refresh_progress_edges(self)
        if not self.vertical:
            from .reader_edges import progress_width
            width = progress_width(self.widget, available)
            if self.badge.style.width != width:
                self.badge.style.width = width
            if self.spacer.style.width != width:
                self.spacer.style.width = width
            self.refresh_epub_caption()

    def text_overlap(self):
        """Allow text above the visible controls while keeping the full hit row."""
        offset = getattr(self.slider, '_reader_track_offset', 0)
        if not offset or self.vertical:
            return 0
        artwork = max(PAGE_BUTTON_ICON_SIZE, READER_LAYOUT.thumb_extent)
        return max(0, READER_LAYOUT.touch_extent // 2 + offset - artwork // 2 - READER_LAYOUT.spacing)

    def sync(self, *, comic, count, index, right_to_left=False):
        self.count, self.index, self.rtl = count, index, comic and right_to_left
        if getattr(self.slider, '_reading_reverse_fill', False) != self.rtl:
            self.slider._reading_reverse_fill = self.rtl
            from .reader_progress import style_slider
            style_slider(self.slider)
        from ..ui.appearance.surfaces import surface
        for button, icon, label in ((self.previous, 'forward' if self.rtl else 'back', 'Previous page'),
                                    (self.following, 'back' if self.rtl else 'forward', 'Next page')):
            apply_icon(button, icon, label, size=PAGE_BUTTON_ICON_SIZE)
            surface(button, radius=24, background='transparent', foreground='text')
            if not self.vertical and type(button._impl).__module__.startswith('toga_iOS.'):
                from rubicon.objc import UIEdgeInsets
                from .reader_progress import IOS_TRACK_OFFSET
                button._impl.native.imageEdgeInsets = UIEdgeInsets(IOS_TRACK_OFFSET, 0, -IOS_TRACK_OFFSET, 0)
        if self.vertical:
            apply_icon(self.previous, 'up', 'Previous page', size=18)
            apply_icon(self.following, 'down', 'Next page', size=18)
        children = [self.following if self.rtl else self.previous,
                    self.slider, *([self.badge] if self.vertical else []),
                    self.previous if self.rtl else self.following]
        if self.compact:
            children = ([] if hasattr(self.previous, '_native_reader_item') else
                        [self.previous, self.following])
        target = self.widget if self.vertical else self.row
        if list(target.children) != children:
            for child in list(target.children):
                target.remove(child)
            target.add(*children)
        self.slider.max = max(1, count - 1)
        self.slider.value = count - 1 - index if self.rtl else index
        self.slider.enabled = count > 1
        progress = f'{index + 1}/{count}' if count else '—'
        if comic and self.status is not None and self.status.text.startswith('Page '):
            progress = self.status.text[5:].split(' · Right-to-left')[0]
        if self.unit == 'chapter' and count:
            self.chapter_progress(index, count)
        else:
            self.set_progress_text(progress, f'{self.unit.title()} {progress}')
        if self._layout_app is not None:
            self.request_edge_refresh(
                self._layout_app.adaptive.content_width(self._layout_destination, margin=0))

    def set_progress_text(self, text, label):
        self.spacer.text = text.replace('/', '\n/') if self.vertical else text
        if self.vertical:
            self.badge.style.width = 48
            self.spacer.style.width = 36
        accessible_name(self.spacer, label)

    def set_book(self, book, seek):
        if id(book) != self.epub_book:
            if self.epub_pagination is not None:
                self.epub_pagination.cancel()
            self.epub_pagination = None
            self.epub_book = id(book)
            self.screen_pages_unavailable = False
        self.book_seek = seek
        accessible_name(self.slider, 'Whole book position')

    def bind_epub(self, view, book, index, render, loop, *, length, worker=False):
        self.screen_pages_unavailable = False
        from features.reading.epub.reader.mobile.pagination import MobilePagination
        if self.epub_pagination is None or self.epub_pagination.book is not book:
            if self.epub_pagination is not None:
                self.epub_pagination.cancel()
            self.epub_book = id(book)
            self.epub_pagination = MobilePagination(book, self.show_epub_pages)
        self.epub_pagination.bind(view, index, render, loop, length=length, worker=worker)

    def show_epub_pages(self, position):
        self.book_fraction = position['fraction'] or 0
        self.slider.max = 1
        self.slider.value = self.book_fraction
        self.slider.enabled = position['fraction'] is not None
        self._epub_caption = position['mobile'], position['text']
        self.refresh_epub_caption()

    def refresh_epub_caption(self):
        if self._epub_caption is None:
            return
        mobile, full = self._epub_caption
        width = self.spacer.style.width
        from .reader_edges import progress_caption_fits
        text = full if progress_caption_fits(self.spacer, full, width) else mobile
        if self.spacer.text != text or getattr(self.spacer, 'accessible_name', None) != full:
            self.set_progress_text(text, full)

    def checkpoint_epub_progress(self, value):
        from features.reading.epub.locations import TEXT_PROGRESS_METHOD

        if self.epub_pagination is not None:
            percent = self.epub_pagination.percentage(value['page'], value['offset'])
            if percent is not None:
                value.update(percent=percent, percent_method=TEXT_PROGRESS_METHOD)

    def chapter_progress(self, index, count, offset=None, length=None):
        if self.epub_pagination is not None:
            if offset is None:
                self.epub_pagination.publish()
            else:
                self.epub_pagination.text_position(offset)
        else:
            pending = 'Page count unavailable' if self.screen_pages_unavailable else 'Counting pages…'
            self.show_epub_pages(dict(fraction=None,
                text=f'{pending} · Chapter {index + 1} of {count}',
                mobile=f'{pending}\nChapter {index + 1} of {count}'))

    async def release(self, widget, **kwargs):
        if not self.slider.enabled:
            return
        try:
            if self.book_seek is not None:
                if self.epub_pagination is not None and self.epub_pagination.pages.complete:
                    chapter, page = self.epub_pagination.pages.locate(widget.value)
                    await self.book_seek(chapter, 0)
                    await self.epub_pagination.seek_page(chapter, page)
            else:
                index = round(widget.value)
                await self.move(self.count - 1 - index if self.rtl else index)
        finally:
            self.slider.value = (self.book_fraction if self.book_seek is not None else
                                 self.count - 1 - self.index if self.rtl else self.index)


def schedule_swipe(owner, direction, *, right_to_left, busy, move, position=None, count=None):
    """Queue one live-session gesture, using spread steps or absolute pages."""
    if busy or not owner.active_host or owner.session.id not in owner.workspace.sessions:
        return
    target = -direction if right_to_left else direction
    if position is not None:
        target += position
        if not 0 <= target < count:
            return
    task = getattr(owner, '_comic_swipe_task', None)
    if task is None or task.done():
        owner._comic_swipe_task = owner.loop.create_task(move(target))
