"""Construct provider controls after the opening workflow has prepared document content."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import logging
import toga
from services.skins.profile import Profile
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN
from .provider_ui.labels import private_label
from .provider_ui.markdown_state import _MarkdownState


def _sync_pdf_artwork(app):
    from ...system.external_display import sync as sync_external
    from ...platform.ios.content_background import sync as sync_background
    sync_external(app)
    sync_background(app)


class ProviderView:
    """Unpublished controls until route admission transfers them to the session.

    Reader sources stay with the opening workflow, not this control draft.
    Presentation builders add format-specific fields before adoption.
    """
    _adopted = False
    _discarded = False

    def adopt(self, owner):
        if self._discarded or self._adopted:
            raise RuntimeError('Provider view ownership was already transferred or discarded.')
        owner._provider_markdown = getattr(self, '_provider_markdown', None)
        for name, value in vars(self).items():
            if owner._provider_markdown is not None and isinstance(getattr(type(owner), name, None), _MarkdownState):
                continue
            setattr(owner, name, value)
        from .presentation import bind_provider_title
        bind_provider_title(owner)
        self._adopted = True

    def discard(self):
        """Retire only unpublished controls; never close an acquired/prepared reader."""
        if self._adopted or self._discarded:
            return
        self._discarded = True
        for name in ('_provider_markdown', 'provider_epub_view', 'pdf_search',
                     'pdf_contents', 'provider_spread', 'crypt_text', 'crypt_image',
                     'crypt_actions_menu'):
            control = getattr(self, name, None)
            if control is not None:
                try:
                    control.dispose()
                except Exception as error:
                    # Retire the remaining controls without masking the opening failure. These
                    # controls hold private documents: log the control and the error's kind only.
                    logging.getLogger(__name__).error('Could not retire unpublished %s: %s', name, type(error).__name__)  # log-privacy: name is one of the fixed control attributes above


class ProviderDocumentView:
    def __init__(self, owner):
        self.owner = owner

    def build(self, reader, copies, kind, content, *, progress=None):
        view = ProviderView()
        try:
            return self._build(view, reader, copies, kind, content, progress=progress)
        except BaseException:
            view.discard()
            raise

    def _build(self, view, reader, copies, kind, content, *, progress=None):
        owner = self.owner
        view.crypt_reader = reader
        view._crypt_reader_store = copies
        view.crypt_title = toga.Label(private_label(Path(reader.name).name), style=Pack(font_size=18))
        view.crypt_page = toga.Selection(items=reader.labels, style=Pack(height=BUTTON_HEIGHT))
        view.crypt_page.value = reader.labels[0]
        view.crypt_read_page = toga.Button('Read selected page', on_press=owner.read_crypt_page, style=Pack(height=BUTTON_HEIGHT))
        view.crypt_bookmarks = set()
        view.epub_session_bookmarks = set()
        if progress is not None:
            view._provider_progress = progress
            progress.restore(view)
        view.crypt_bookmark_button = toga.Button('Bookmark', on_press=owner.toggle_private_bookmark,
                                                enabled=not reader.editable, style=Pack(height=BUTTON_HEIGHT))
        view.crypt_bookmark_selector = toga.Selection(items=['Bookmarks…'],
            on_change=owner.select_private_bookmark, enabled=not reader.editable, style=Pack(height=BUTTON_HEIGHT))
        from commonUtils.ui.native.code_input import CodeInput
        from ...reading.font_scaling import bind, font_size
        view.crypt_text = CodeInput(loop=owner.loop, filename=reader.name, readonly=not reader.editable,
            highlighting=not Profile.mobile(owner.preferences.values).high_contrast,
            on_change=owner.private_source_changed,
            style=Pack(flex=1, font_size=font_size(owner, reader.kind)))
        bind(owner, view.crypt_text, reader.kind)
        if getattr(reader, 'read_only', False):
            view.crypt_text.readonly = True
        from services.documents.raster.mobile.presentation import media_canvas
        if reader.kind == '.pdf':
            from features.reading.pdf.reader.mobile.canvas import PDFReaderCanvas
            view.crypt_image = PDFReaderCanvas(
                owner, reader, on_artwork_change=lambda: _sync_pdf_artwork(owner.app),
                private_label=private_label,
            )
        else:
            view.crypt_image = media_canvas(on_page=owner.swipe_crypt_page,
                page_swipes_at_edges=reader.kind in {'.cbz', '.zip'} or getattr(reader, 'image_document', False),
                on_toggle=owner.toggle_private_reading_mode, style=Pack(flex=1))
        from ...reading.magnifier import bind
        bind(owner, view.crypt_image)
        view.crypt_content = toga.Box(style=Pack(direction=COLUMN, flex=1))
        owner._show_crypt_content(kind, content, view=view)
        view.crypt_save = toga.Button('Save', on_press=owner.save_crypt, enabled=reader.editable and not getattr(reader, 'read_only', False), style=Pack(height=BUTTON_HEIGHT))
        view.crypt_read_page.enabled = not reader.editable
        view.crypt_tools_view = None
        if reader.editable and not getattr(reader, 'read_only', False):
            actions = toga.Box(children=[
                toga.Button('Save As…', on_press=owner.show_crypt_save_as, style=Pack(height=BUTTON_HEIGHT)),
                toga.Button('Open…', on_press=owner.show_editor_open, style=Pack(height=BUTTON_HEIGHT)),
                toga.Label(private_label('Edits stay in memory until saved to the selected local file.')),
                toga.Button('Cancel request', on_press=owner.cancel_cloud, style=Pack(height=BUTTON_HEIGHT)),
                toga.Button('Discard changes and close', on_press=owner.discard_crypt, style=Pack(height=BUTTON_HEIGHT)),
                toga.Button('Close private reader', on_press=owner.close_crypt, style=Pack(height=BUTTON_HEIGHT)),
                toga.Button('Return to private document', on_press=owner.resume_crypt, style=Pack(height=BUTTON_HEIGHT))],
                style=Pack(direction=COLUMN, flex=1, margin=12))
            view.crypt_tools_view = toga.ScrollContainer(horizontal=False, content=actions, style=Pack(flex=1))
        owner.compact_private_view(view)
        return view
