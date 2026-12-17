"""Memory-only mobile PDF scrolling with one raster worker per surface."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from base64 import b64encode
from json import dumps, loads
import logging
from math import isfinite

from commonUtils.ui.native.inline_html import set_inline_html
from commonUtils.ui.native.text_size import native_backend
from services.documents.raster.validation import image_dimensions

from .scroll_script import SHELL


ACTIVE_INTERVAL = .05
IDLE_INTERVAL = .25


def page_ratios(document, *, cancelled=lambda: False):
    from commonUtils.runtime.operations import check_cancelled
    ratios = []
    with document.open() as backend:
        for index in range(document.count):
            check_cancelled(cancelled)
            width, height = backend.page_size(index)
            ratio = width / height if height > 0 else 0
            ratios.append(max(.02, min(50, ratio)) if isfinite(ratio) and ratio > 0 else 1)
    return ratios


def render_page(document, index, *, links=False):
    # Opening a native backend captures its own input before rasterization.
    # A retired document can finish this render but cannot publish the result.
    data = document.data
    png = document.page(index)
    image_dimensions(png)
    if links:
        from services.documents.pdf.links import safe_page_links
        annotations = safe_page_links(data, index)
    else:
        annotations = []
    return png, annotations


class PDFScroll:
    def __init__(self, view, document, ratios, *, loop, active, on_position,
                 on_action=None, on_image=None, zoom_controls=False, paper='system'):
        self.view, self.document, self.loop = view, document, loop
        self.active, self.on_position = active, on_position
        self.on_action, self.on_image = on_action, on_image
        # Show the page's own zoom pill (bottom centre); readers with their own
        # zoom controls leave it off.
        self.zoom_controls, self.zoom_shown = zoom_controls, False
        self.native = native_backend(view).startswith(('toga_iOS.', 'toga_android.'))
        self.revision = 0
        self.pending = None
        self.pages = {}
        self.task = None
        self.wake = asyncio.Event()
        self.closed = self.suspended = False
        self.index = 0
        self.location = None
        self.last_position = None
        self.magnifier = None
        self.applied_magnifier = None
        # Paper appearance (System, Light or Dark) is one choice for every PDF.
        from services.documents.paper_appearance import CHOICES, watch
        self.paper = self.applied_paper = paper if paper in CHOICES else 'system'
        watch(self)
        view.on_navigation_starting = lambda widget, url, **kwargs: False
        set_inline_html(view, 'https://pdf-view.invalid/', SHELL.replace('PAGE_RATIOS', dumps(ratios), 1)
                        .replace('PAPER_APPEARANCE', dumps(self.paper), 1))

    def jump(self, index, page, location=None):
        if self.closed:
            return
        self.suspended = False
        self.revision += 1
        self.index, self.location = index, location
        if page is not None:
            self.pages = {index: page}
        self.pending = index, location
        self.wake.set()
        if self.on_image is not None and page is not None:
            self.on_image(page[0])
        if self.native and (self.task is None or self.task.done()):
            self.task = self.loop.create_task(self.run())

    def set_zoom(self, scale):
        if not self.closed and not self.suspended:
            self.revision += 1
            self.location = {**(self.location or {}), 'zoom': max(1, min(6, scale))}
            self.pending = self.index, self.location
            self.wake.set()

    def set_magnifier(self, enabled, percent):
        setting = enabled, percent
        if setting != self.magnifier:
            self.magnifier = setting
            self.wake.set()

    def paper_changed(self, kind, value):
        if kind == 'pdf' and not self.closed and value != self.paper:
            self.paper = value
            self.wake.set()

    async def js(self, expression):
        # iOS returns an NSString proxy on some backend versions.
        result = await asyncio.wait_for(self.view.evaluate_javascript(expression), 2)
        return loads(str(result)) if result is not None else None

    async def run(self):
        delay = ACTIVE_INTERVAL
        try:
            while not self.closed:
                self.wake.clear()
                if not self.suspended and self.active():
                    working = self.pending is not None
                    try:
                        working = await self.update()
                    except (OSError, ValueError, RuntimeError, TimeoutError):
                        if not self.closed and not self.suspended:
                            logging.getLogger(__name__).debug('PDF viewport update failed', exc_info=True)
                    delay = ACTIVE_INTERVAL if working else min(IDLE_INTERVAL, delay * 2)
                else:
                    delay = IDLE_INTERVAL
                # Stable native views still sample for scroll, resize and input.
                # Commands from the host can interrupt the idle wait.
                try:
                    async with asyncio.timeout(delay):
                        await self.wake.wait()
                except TimeoutError:
                    pass
        except asyncio.CancelledError:
            pass

    async def update(self):
        revision = self.revision
        seeking = self.pending is not None
        if seeking:
            index, location = self.pending
            location = location or {}
            center = location.get('center', [])
            x = center[0] if isinstance(center, list) and center else .5
            zoom, offset = location.get('zoom', 1), location.get('offset', 0)
            def bounded(value, minimum, maximum, default):
                return value if type(value) in (int, float) and minimum <= value <= maximum else default
            args = [index, bounded(offset, 0, 1, 0), bounded(x, 0, 1, .5), bounded(zoom, 1, 6, 1), revision]
            ready = await self.js('JSON.stringify(window.pdf ? window.pdf.seek(...' + dumps(args) + ') : null)')
            if not ready or not self.current(revision):
                return True
            self.pending = None
        if self.zoom_controls and not self.zoom_shown:
            self.zoom_shown = bool(await self.js('JSON.stringify(window.pdf ? window.pdf.zoomControls(true) : null)'))
        state = await self.js('JSON.stringify(window.pdf ? window.pdf.state(true) : null)')
        if state is None or not self.current(revision) or state['revision'] != revision:
            return seeking
        if self.magnifier != self.applied_magnifier:
            setting = self.magnifier
            await self.js('JSON.stringify(window.pdf?.magnifier(...' + dumps(setting) + ') || null)')
            if not self.current(revision):
                return False
            self.applied_magnifier = setting
        if self.paper != self.applied_paper:
            paper = self.paper
            await self.js('JSON.stringify(window.pdf?.paper(' + dumps(paper) + ') || null)')
            if not self.current(revision):
                return False
            self.applied_paper = paper
        index = state['page']
        changed = self.index != index
        location = {'zoom': round(state['zoom'], 3), 'offset': round(state['offset'], 5),
                    'center': [round(state['x'], 5)]}
        moved = changed or self.location != location
        self.index, self.location = index, location
        actions = state.get('actions', ())
        if self.on_action is not None:
            for action in actions:
                self.on_action(action)
                if not self.current(revision):
                    return False
        position = revision, index, location
        if position != self.last_position:
            accepted = self.on_position(index, location) is not False
            if not self.current(revision):
                return False
            # The provider can defer an observation while a page move is busy.
            if accepted:
                self.last_position = position
        wanted, missing = state['wanted'], state['missing']
        self.pages = {i: page for i, page in self.pages.items() if i in wanted}
        if changed and self.on_image is not None:
            self.on_image(self.pages.get(index, (None,))[0])
        if missing and self.current(revision):
            target = missing[0]
            if target not in self.pages:
                try:
                    page = await asyncio.to_thread(render_page, self.document, target, links=self.on_action is not None)
                except (OSError, ValueError, RuntimeError):
                    page = b'', []
                if not self.current(revision):
                    return False
                self.pages[target] = page
                if target == self.index and self.on_image is not None:
                    self.on_image(page[0])
                    if not self.current(revision):
                        return False
            png, links = self.pages[target]
            source = 'data:image/png;base64,' + b64encode(png).decode('ascii') if png else ''
            await self.js('JSON.stringify(window.pdf ? window.pdf.put(...' +
                          dumps([target, source, links, revision]) + ') : null)')
        return seeking or moved or bool(actions) or bool(missing)

    def current(self, revision):
        return not self.closed and not self.suspended and self.active() and revision == self.revision

    def suspend(self):
        self.suspended = True
        self.revision += 1
        self.pages.clear()
        if self.native:
            self.view.evaluate_javascript(f'window.pdf && window.pdf.clear({self.revision})')
        if self.on_image is not None:
            self.on_image(None)

    def dispose(self):
        if self.closed:
            return
        self.closed = True
        self.pages.clear()
        self.pending = self.location = self.last_position = None
        if self.task is not None:
            self.task.cancel()
        self.document = self.on_position = self.on_action = self.on_image = None
        self.active = lambda: False
        from services.documents.mobile_views import retire_webview
        retire_webview(self.view)
