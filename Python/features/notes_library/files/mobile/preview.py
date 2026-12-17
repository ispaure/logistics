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
from features.notes_library.files.previews import FilePreview
from ...core.preparation import PreparedDocument
from ...document.mobile.preparation import read_prepared
from services.documents.raster.validation import VIEWER_READ_LIMIT

PREVIEW_HTML_LIMIT = 48 * 1024 * 1024


class LibraryFilePreview:
    kind = 'file'
    dirty = False

    def document_actions(self):
        from services.editor_controls import Control
        choose_paper = self.library.host.choose_pdf_paper
        if self.preview.document is not None and choose_paper is not None:
            return [Control('appearance', 'Appearance…', run=choose_paper)]
        return []

    def __init__(self, library, preview, html):
        self.library, self.preview, self.index = library, preview, 0
        self.path, self.closed, self.busy = preview.path, False, False
        # Standalone images have no viewing size limit; other previews keep 48 MiB.
        self.max_html = VIEWER_READ_LIMIT if preview.image else PREVIEW_HTML_LIMIT
        # Still images use the image viewer's own canvas (pinch to zoom, as when
        # opened by themselves); animated GIFs and other files stay a web page.
        self.image = None
        if preview.document is None and preview.image and preview.mime != 'image/gif':
            self.image = self._image_canvas(preview.image)
        self.web = (library.access.webview(style=Pack(flex=1), max_bytes=self.max_html)
                    if self.image is None else None)
        self.pdf = None
        # "‹ [page] of N ›", placed after the breadcrumbs by the library header
        # (browser/mobile/header_layout.py); the number box brings up the number keyboard.
        presentation = getattr(library.host, 'presentation', None)
        if presentation is not None:
            # The same flat icon buttons as Back and Forward on the row above.
            self.previous = presentation.icon_button('back', 'Previous page', on_press=lambda widget: self.turn(-1))
            self.following = presentation.icon_button('forward', 'Next page', on_press=lambda widget: self.turn(1))
            for button in (self.previous, self.following):
                presentation.surface(button, radius=8, background='transparent', foreground='text', outlined=False)
        else:
            self.previous = toga.Button('Previous page', on_press=lambda widget: self.turn(-1))
            self.following = toga.Button('Next page', on_press=lambda widget: self.turn(1))
        # The PDF reader another feature lends through the shared document layer
        # (its page bar and continuous scroll). Without it, ``html`` is the first
        # page as an image and no page bar shows.
        from services.documents.embedded_readers import find
        reader = find('pdf', 'mobile') if preview.document is not None and isinstance(html, tuple) else None
        # The same page bar as the standalone PDF reader, with its own arrows here.
        self.page_bar = (reader.PDFPageBar(preview.count, self.go, loop=library.host.loop,
                                           previous=self.previous, following=self.following)
                         if reader is not None else None)
        self.pager = self.page_bar.widget if self.page_bar is not None and preview.count > 1 else None
        self.view = toga.Box(style=Pack(direction=COLUMN, flex=1))
        self.view.add(self.image or self.web)
        try:
            if self.image is not None:
                pass
            elif reader is None:
                self.publish(html)
            else:
                ratios, first = html
                # Zoom floats at the bottom centre of the page, as in the mobile notebook editor.
                from services.documents.paper_appearance import mobile_appearance
                self.pdf = reader.PDFScroll(self.web, preview.document, ratios, loop=library.host.loop,
                                     active=self.active, on_position=self.position, zoom_controls=True,
                                     paper=mobile_appearance(library.host.preferences(), 'pdf'))
                self.pdf.jump(0, first)
                self.position(0, None)
        except BaseException:
            self.dispose()
            raise

    @staticmethod
    def _image_canvas(data):
        from commonUtils.ui.native.image_canvas import ImageCanvas
        from services.documents.raster.mobile.decoding import decode_page, viewer_target
        from services.documents.raster.validation import image_dimensions
        from toga.platform import get_factory
        canvas = ImageCanvas(style=Pack(flex=1))
        size = image_dimensions(data, bounded=False)
        backend = get_factory().Image.__module__
        canvas.image = decode_page(data, size, viewer_target(size, backend), backend)
        return canvas

    @classmethod
    async def open(cls, library, path):
        epoch = library.epoch
        cancelled = lambda: not library.valid() or library.epoch != epoch
        def read():
            result = PreparedDocument(path, None)
            try:
                result.preview = FilePreview.open(library.provider, path, cancelled=cancelled, bounded_images=False)
                from services.documents.embedded_readers import find
                reader = find('pdf', 'mobile') if result.preview.document is not None else None
                if reader is None:
                    result.rendered = result.preview.page()
                else:
                    document = result.preview.document
                    result.rendered = reader.page_ratios(document, cancelled=cancelled), reader.render_page(document, 0)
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
        self.index = index
        if self.page_bar is not None:
            self.page_bar.show(index)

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
        if self.page_bar is not None:
            self.page_bar.dispose()
        if self.pager is not None and self.pager.parent is not None:
            self.pager.parent.remove(self.pager)
        if self.pdf is not None:
            self.pdf.dispose()
        elif self.web is not None:
            retire_webview(self.web)
        if self.image is not None:
            self.image.image = None
        self.view.clear()
        self.preview.close()
