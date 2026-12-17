"""Mobile PDF surface, explicit navigation history and compact controls."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio

import toga
from services.mobile_sizes import COMPACT_BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN
from commonUtils.ui.native.image_canvas import ImageCanvas

from .continuous import PDFScroll, page_ratios, render_page


class PDFCanvas(ImageCanvas):
    """Image-only artwork for the reader chrome and external display."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, page_axis='vertical', description='PDF page', **kwargs)


class PDFReaderCanvas(toga.Box):
    _external_document_page = True

    def __init__(self, owner, reader, *, on_artwork_change, private_label):
        from services.documents.mobile_views import document_webview
        from services.documents.storage import DocumentPolicy
        from types import SimpleNamespace
        from commonUtils.ui.native.private_webview import private_webview_supported
        self.owner, self.reader = owner, reader
        self.on_artwork_change = on_artwork_change
        self.private_label = private_label
        self.artwork = PDFCanvas()
        self.canvases = [self.artwork]
        self.on_page = owner.swipe_crypt_page
        self.on_toggle = owner.toggle_private_reading_mode
        self.return_page = self.return_timer = None
        self.return_box = toga.Box(style=Pack(direction=COLUMN))
        resource = SimpleNamespace(policy=DocumentPolicy(False, False)) if private_webview_supported() else None
        web = document_webview(resource, style=Pack(flex=1))
        from services.documents.paper_appearance import mobile_appearance
        app = getattr(owner, 'app', owner)
        self.scroll = PDFScroll(web, reader.pdf, reader.pdf_navigation.ratios, loop=owner.loop,
                                active=self.active, on_position=self.scrolled,
                                on_action=self.action, on_image=self.update_image, zoom_controls=True,
                                paper=mobile_appearance(getattr(app, 'preferences', None), 'pdf'))
        super().__init__(children=[web], style=Pack(direction=COLUMN, flex=1))

    @property
    def image(self):
        return self.artwork.image

    @image.setter
    def image(self, value):
        if value is None:
            self.scroll.suspend()
        else:
            self.artwork.image = value

    @property
    def magnifier_enabled(self):
        return bool(self.scroll.magnifier and self.scroll.magnifier[0])

    @magnifier_enabled.setter
    def magnifier_enabled(self, value):
        self.scroll.set_magnifier(bool(value), self.artwork.magnifier_zoom)

    @property
    def zoom_scale(self):
        return (self.scroll.location or {}).get('zoom', 1)

    def set_zoom(self, value):
        self.scroll.set_zoom(value)

    def fit_page(self, widget=None, **kwargs):
        self.set_zoom(1)

    def reading_viewport(self):
        return self.scroll.location

    def active(self):
        owner = self.owner
        return (owner is not None and owner.crypt_reader is self.reader
                and owner.manager.active is owner and owner.app.visible_reader() == owner.session.id
                and owner.manager.available(owner.session.id)
                and not owner.app.screen_privacy.inactive
                and not owner.app.screen_privacy.resume_locked)

    def update_image(self, png):
        if png:
            from services.documents.raster.mobile.decoding import decode_page
            from services.documents.raster.validation import image_dimensions
            from toga.platform import get_factory
            size = image_dimensions(png)
            self.artwork.image = decode_page(png, size, size, get_factory().Image.__module__)
        else:
            self.artwork.image = None
        if self.active():
            self.on_artwork_change()

    def scrolled(self, index, location):
        if self.owner.cloud_busy:
            return False
        navigation = self.reader.pdf_navigation
        if index != navigation.index:
            self.clear_return()
            navigation.index = index
            sync_pdf_selection(self.owner, index, private_label=self.private_label)
        progress = getattr(self.owner, '_provider_progress', None)
        if progress is not None:
            progress.capture_pdf(index, location)

    def page(self, direction):
        if self.on_page is not None:
            self.on_page(direction)

    def toggle_controls(self):
        if self.on_toggle is not None:
            self.on_toggle()

    def action(self, event):
        if 'target' in event:
            self.owner.loop.create_task(self.jump_link(event['target'], event['from']))
        elif 'magnification' in event:
            if self.artwork.request_magnifier_zoom(event['magnification']):
                self.scroll.set_magnifier(self.magnifier_enabled, self.artwork.magnifier_zoom)
        elif event.get('tap') and self.zoom_scale <= 1.05:
            self.toggle_controls()

    def clear_return(self):
        if self.return_timer is not None:
            self.return_timer.cancel()
            self.return_timer = None
        self.return_page = None
        self.return_box.clear()

    async def jump_link(self, index, previous):
        if not await self.link_ready():
            return
        owner = self.owner
        await owner.move_private_page(index)
        if self.active() and self.reader.pdf_navigation.index == index and index != previous:
            self.return_page = previous, index
            self.return_box.add(toga.Button('Undo page jump', on_press=self.undo_link, style=Pack(height=COMPACT_BUTTON_HEIGHT)))
            self.return_timer = owner.loop.call_later(3, self.clear_return)

    async def link_ready(self):
        owner = self.owner
        if not self.active() or owner.cloud_busy:
            return False
        revision = self.scroll.revision
        progress = getattr(owner, '_provider_progress', None)
        if progress is not None and progress.worker is not None:
            await asyncio.wait({progress.task})
        return (self.active() and not owner.cloud_busy and revision == self.scroll.revision
                and owner.provider_document().can_start())

    async def undo_link(self, widget=None, **kwargs):
        target = self.return_page
        if target is not None and await self.link_ready() and self.return_page == target:
            self.clear_return()
            await self.owner.move_private_page(target[0])

    def dispose(self):
        self.clear_return()
        self.scroll.dispose()
        self.artwork.dispose()
        self.on_page = self.on_toggle = self.owner = self.reader = None
        self.on_artwork_change = None


class PDFTools:
    """The page bar, always shown, and contents and search in a panel on request.

    The host turns ``button`` into the top bar's Find icon (and lists "Pages and
    search" in the ⋯ menu); the text label is only for hosts that leave it plain.
    """
    def __init__(self, controls, *, page_bar=None):
        from toga.style import Pack
        from toga.style.pack import CENTER, COLUMN, ROW
        self.panel = toga.Box(children=controls, style=Pack(direction=COLUMN, margin_top=8))
        self.button = toga.Button('Pages & search', on_press=self.toggle, style=Pack(height=COMPACT_BUTTON_HEIGHT))
        row = [self.button]
        if page_bar is not None:
            row += [toga.Box(style=Pack(flex=1)), page_bar]
        self.row = toga.Box(children=row, style=Pack(direction=ROW, align_items=CENTER))
        self.widget = toga.Box(children=[self.row], style=Pack(direction=COLUMN))

    def toggle(self, widget=None, **kwargs):
        if self.panel in self.widget.children:
            self.close()
        else:
            self.widget.add(self.panel)
            self._label('Hide pages & search')
        self.refresh_control()

    def close(self):
        if self.panel in self.widget.children:
            self.widget.remove(self.panel)
        self._label('Pages & search')
        self.refresh_control()

    def _label(self, text):
        # An icon button keeps its symbol; the host renames it in refresh_control.
        if getattr(self.button, 'control_icon', None) is None:
            self.button.text = text

    def refresh_control(self):
        callback = getattr(self, 'on_state_change', None)
        if callback is not None:
            callback()


class PDFNavigation:
    """Track explicit destinations separately from viewport observations."""
    def __init__(self, document, *, cancelled=lambda: False):
        from services.documents.page_visits import PageVisits
        self.document = document
        self.ratios = page_ratios(document, cancelled=cancelled)
        self.index = 0
        self.visits = PageVisits()

    def load(self, index):
        return render_page(self.document, index, links=True)

    def next(self):
        return self.index + 1 if self.index + 1 < self.document.count else None

    def previous(self):
        return self.index - 1 if self.index else None


def sync_pdf_progress(view):
    navigation = view.crypt_reader.pdf_navigation
    index, count = navigation.index, navigation.document.count
    footer = view.page_footer
    footer.index = index
    if not getattr(footer.slider, 'tracking', False):
        footer.slider.value = index
    footer.set_progress_text(f'{index + 1}/{count}', f'Page {index + 1} of {count}')
    view.previous_page.enabled = index > 0
    view.next_page.enabled = navigation.next() is not None


def sync_pdf_selection(view, index, *, private_label):
    view._provider_displayed_index = index
    view.crypt_page.value = view.crypt_reader.labels[index]
    view.crypt_title.text = private_label(f'Page {index + 1} / {len(view.crypt_reader.labels)}')
    if hasattr(view, 'pdf_page_bar'):
        view.pdf_page_bar.show(index)
    sync_pdf_progress(view)
    view.refresh_private_bookmarks()
