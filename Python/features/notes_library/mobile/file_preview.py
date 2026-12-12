"""Read-only files stay in the library article pane and its document lifetime."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from toga.style import Pack
from toga.style.pack import CENTER, COLUMN, ROW
from services.documents.mobile_views import retire_webview
from commonUtils.ui.native.inline_html import set_inline_html
from services.documents.file_preview import FilePreview
from ..preparation import PreparedDocument
from .preparation import read_prepared
from features.images.validation import VIEWER_READ_LIMIT

PREVIEW_HTML_LIMIT = 48 * 1024 * 1024


class LibraryFilePreview:
    kind = 'file'
    dirty = False

    def __init__(self, library, preview, html):
        self.library, self.preview, self.index = library, preview, 0
        self.path, self.closed, self.busy = preview.path, False, False
        # Standalone images have no viewing size limit; other previews keep 48 MiB.
        self.max_html = VIEWER_READ_LIMIT if preview.image else PREVIEW_HTML_LIMIT
        self.web = library.access.webview(style=Pack(flex=1), max_bytes=self.max_html)
        self.pdf = None
        # "‹ [page] of N ›", placed after the breadcrumbs by the library header
        # (library_chrome); the number box brings up the number keyboard.
        self.previous = toga.Button('Previous page', on_press=lambda widget: self.turn(-1))
        self.following = toga.Button('Next page', on_press=lambda widget: self.turn(1))
        presentation = getattr(library.host, 'presentation', None)
        if presentation is not None:
            presentation.apply_icon(self.previous, 'back', 'Previous page')
            presentation.apply_icon(self.following, 'forward', 'Next page')
        self.number = toga.NumberInput(min=1, max=max(1, preview.count), step=1, value=1,
                                       on_change=self.typed, style=Pack(width=64))
        self.label = toga.Label(f'of {preview.count}', style=Pack(margin_left=4, margin_right=2))
        self.pager = (toga.Box(children=[self.previous, self.number, self.label, self.following],
                               style=Pack(direction=ROW, align_items=CENTER))
                      if preview.count > 1 else None)
        self.typing = None
        self.view = toga.Box(style=Pack(direction=COLUMN, flex=1))
        self.view.add(self.web)
        try:
            if preview.document is None:
                self.publish(html)
            else:
                from features.pdf.mobile.continuous import PDFScroll
                ratios, first = html
                # Zoom floats at the bottom centre of the page, as in the mobile notebook editor.
                self.pdf = PDFScroll(self.web, preview.document, ratios, loop=library.host.loop,
                                     active=self.active, on_position=self.position, zoom_controls=True)
                self.pdf.jump(0, first)
                self.position(0, None)
        except BaseException:
            self.dispose()
            raise

    @classmethod
    async def open(cls, library, path):
        epoch = library.epoch
        cancelled = lambda: not library.valid() or library.epoch != epoch
        def read():
            result = PreparedDocument(path, None)
            try:
                result.preview = FilePreview.open(library.provider, path, cancelled=cancelled, bounded_images=False)
                if result.preview.document is None:
                    result.rendered = result.preview.page()
                else:
                    from features.pdf.mobile.continuous import page_ratios, render_page
                    document = result.preview.document
                    result.rendered = page_ratios(document, cancelled=cancelled), render_page(document, 0)
                return result
            except BaseException:
                result.close()
                raise
        result = await read_prepared(read)
        try:
            if cancelled():
                raise ValueError('Notes Library closed.')
            return cls(library, result.preview, result.rendered)
        except BaseException:
            result.close()
            raise

    def active(self):
        return (not self.closed and self.library.valid() and self.library.embedded is self
                and self.view.parent is not None)

    def publish(self, html):
        self.library.access.validate_preview(html, self.max_html)
        set_inline_html(self.web, 'https://library-file.invalid/', html)

    def position(self, index, location):
        if index != self.index or self.number.value is None or int(self.number.value) != index + 1:
            self.index = index
            if self.typing is None:
                self.showing = index + 1
                self.number.value = index + 1
        # Also on the first page shown, when the index has not changed.
        self.previous.enabled = index > 0
        self.following.enabled = index + 1 < self.preview.count

    def typed(self, widget):
        # Go to a typed page once typing pauses, so "12" does not stop at 1.
        if getattr(self, 'showing', None) == widget.value:
            return
        if self.typing is not None:
            self.typing.cancel()
        self.typing = self.library.host.loop.call_later(0.8, self.go_typed)

    def go_typed(self):
        self.typing = None
        value = self.number.value
        if value is None or not 1 <= int(value) <= self.preview.count:
            self.showing = self.index + 1
            self.number.value = self.index + 1
        elif int(value) - 1 != self.index:
            self.go(int(value) - 1)

    def go(self, index):
        if self.pdf is not None and self.active() and 0 <= index < self.preview.count:
            self.pdf.jump(index, None, {'zoom': (self.pdf.location or {}).get('zoom', 1)})
            self.position(index, None)

    async def turn(self, direction):
        self.go(self.index + direction)

    async def flush(self):
        return

    def dispose(self):
        if self.closed:
            return
        self.closed = True
        if self.typing is not None:
            self.typing.cancel()
            self.typing = None
        if self.pager is not None and self.pager.parent is not None:
            self.pager.parent.remove(self.pager)
        if self.pdf is not None:
            self.pdf.dispose()
        else:
            retire_webview(self.web)
        self.view.clear()
        self.preview.close()
