"""App-hosted provider documents: private drafts, format views and session controls."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import toga
from services.documents import status_text


from ....files.manager.files_ui import FilesUI
from .paging import ProviderPaging, _provider_page_direction
from .metadata import ProviderMetadataEditing
from .text_controls import ProviderTextControls
from .format_commands import ProviderFormatCommands
from .markdown_state import _MarkdownState
from .labels import private_label


class ProviderUI(ProviderPaging, ProviderMetadataEditing, ProviderTextControls, ProviderFormatCommands,
                 FilesUI):
    """Host commands of the provider (private) document reader.

    Paging, metadata editing, text controls and format commands live in the sibling
    modules named in the bases; this class keeps opening, closing and reader state.
    """

    from services.workflow_host import OwnedAttribute

    crypt_reader = OwnedAttribute('provider_document', 'reader')
    _crypt_cancel = OwnedAttribute('provider_document', 'cancel')
    crypt_metadata_fields = OwnedAttribute('provider_document', 'metadata_fields')
    crypt_metadata_initial = OwnedAttribute('provider_document', 'metadata_initial')
    crypt_metadata_values = OwnedAttribute('provider_document', 'metadata_values')

    def provider_document(self):
        from ..document import ProviderDocumentSession
        if '_provider_document' not in self.__dict__:
            self._provider_document = ProviderDocumentSession(self)
        return self._provider_document

    crypt_preview = _MarkdownState('preview')
    crypt_formatted = _MarkdownState('formatted')
    crypt_preview_search = _MarkdownState('search')
    markdown_speech = _MarkdownState('speech')
    crypt_markdown_mode = _MarkdownState('mode')
    _private_preview_token = _MarkdownState('token')
    _private_preview_pending = _MarkdownState('pending')
    _text_menu_state = _MarkdownState('menu_state')
    crypt_actions_menu = _MarkdownState('actions_menu')


    def private_dirty(self):
        return bool(self.crypt_reader and ((self.crypt_reader.editable and self.crypt_text.value != self.crypt_reader.text)
                    or any(field.value != self.crypt_metadata_initial[key] for key, field in self.crypt_metadata_fields.items())))

    def resume_crypt(self, widget=None, **kwargs):
        if self.crypt_reader is not None:
            self.show_view(self.crypt_view)

    def clear_private_reader(self, *, discard=False):
        if getattr(self, '_crypt_cancel', None) is not None:
            return False
        if self.private_dirty() and not discard:
            self.crypt_title.text = private_label(status_text.SAVE_OR_DISCARD)
            self.resume_crypt()
            return False
        self.provider_document().dispose()
        return True

    def clear_private_catalog(self, *, preserve_destination_picker=False):
        self.app.routes.folders.invalidate_private()
        self.app.routes.retire_private_search_folders()
        factory = getattr(self.app, 'folder_controller', None)
        if factory is not None:
            factory().invalidate_folder_discovery()
        vault = getattr(self, 'notes_library_browser', None)
        if vault is not None and vault.provider.private:
            vault.dispose()
        self.hub_crypt_locations = []
        self.hub_crypt_roots = {}
        if hasattr(self, 'remote_item_view'):
            self.remote_item_password.value = ''
            for child in list(self.remote_item_view.children):
                self.remote_item_view.remove(child)
            self.remote_item_view.add(toga.Label('Connection closed. Browse the remote again.'))
        if hasattr(self, 'readers'):
            self.readers.catalog.clear_private_libraries()
        for drawer in getattr(self.adaptive, 'browsers', {}).values():
            drawer.generation += 1
            drawer.listing.invalidate()
            drawer.scoped_provider = None
            if drawer.provider is not None and drawer.provider.private:
                drawer.provider = None
                drawer.browser.stop()
                drawer.status.text = 'Private folders locked. Choose an available location.'
            if drawer.destination == 'documents':
                drawer.refresh_menu()
        picker = self.editor_picker()
        if not (preserve_destination_picker and picker.preserve_for_destination_unlock()):
            picker.clear()
        ordinary = self.ordinary_file_roots() if hasattr(self, 'files_view') else {}
        previous_roots = getattr(self, 'file_roots', {})
        for label, provider in list(ordinary.items()):
            previous = previous_roots.get(label)
            if (previous is provider or (previous is not None and provider is not None
                    and not previous.private and previous.root == provider.root)):
                ordinary[label] = previous
        keep_local = (hasattr(self, 'files_view') and self.file_storage.value in ordinary
                      and not getattr(self.file_provider, 'private', False))
        listing = getattr(self, '_folder_listing', None)
        if listing is not None and not keep_local:
            listing.invalidate()
        for name in ('file_browser', 'remote_browser'):
            browser = getattr(self, name, None)
            if browser is not None and not (name == 'file_browser' and keep_local):
                browser.stop()
        if hasattr(self, 'files_view'):
            storage, destination = self.file_storage.value, self.file_destination.value
            self.file_changing_location = True
            try:
                self.file_roots = ordinary
                self.file_storage.items = self.file_destination.items = list(ordinary)
                default = self.local_browser_root()
                self.file_storage.value = storage if storage in ordinary else default
                self.file_destination.value = destination if destination in ordinary else default
            finally:
                self.file_changing_location = False
            if not keep_local:
                self.file_rows = {}
                self.file_provider = None
                self.file_selection.items = []
                self.file_name.value = self.file_target.value = self.file_location.value = ''
                self.file_status.value = ''
        self.crypt_labels = {}
        if hasattr(self, 'crypt_selector'):
            self.crypt_selector.items = []


    async def save_crypt(self, widget=None, **kwargs):
        document = self.provider_document()
        current = document.capture()
        if not current() or not document.can_start():
            return
        from services.documents.access import can_write
        if not can_write(provider=self._crypt_reader_store, reader=self.crypt_reader):
            return
        if self.cloud_busy or self.crypt_reader is None or not self.crypt_reader.editable:
            return
        operation = document.begin_operation(current)
        current = operation.current
        try:
            self.crypt_save.enabled = False
            self.crypt_text.readonly = True
            workflow = getattr(self, '_provider_markdown', None)
            if workflow is not None:
                await workflow.flush()
            if not current():
                return
            reader = await document.save_reader(operation, self._crypt_reader_store.save,
                                                self.crypt_text.value, sample_progress=True)
            if workflow is not None and document.reader is reader:
                workflow.attachments.saved(reader.text)
            operation.raise_cancelled()
            if current():
                self.crypt_title.text = private_label(Path(self.crypt_reader.name).name + ' · ' + status_text.SAVED_LOCALLY)
        except Exception as error:
            if current():
                self.crypt_title.text = private_label('Save failed; edits retained: ' + str(error)[:200])
        finally:
            try:
                if current():
                    self.crypt_text.readonly = False
                    self.crypt_save.enabled = True
            finally:
                try:
                    document.finish_operation(operation)
                finally:
                    if current():
                        self.refresh_private_text_controls()

    def discard_crypt(self, widget=None, **kwargs):
        if not self.cloud_busy and self.clear_private_reader(discard=True):
            self.show_cloud()

    def _show_crypt_content(self, kind, content, *, view=None, owner=None):
        """Prepare, validate and mount content before updating session chrome."""
        from ..presentation import prepare_comic_spread, prepare_epub_page
        controller = owner or self
        view = self if view is None else view
        from ....reading.publication import ReadingPublication
        publication = ReadingPublication.provider(controller, view)
        old_epub = getattr(view, 'provider_epub_view', None)
        prepared_spread = publish_spread = None
        if view.crypt_reader.book is None and kind == 'spread':
            indices, _ = content
            prepared_spread, publish_spread = prepare_comic_spread(controller, view, content)
        index = view.crypt_reader.labels.index(view.crypt_page.value)
        direction = _provider_page_direction(view, kind, index)
        with publication.preparing(direction) as current:
            if not current:
                return
            if view.crypt_reader.book is not None:
                surface = prepare_epub_page(self, controller, view, content)
            elif kind == 'spread':
                from features.reading.comics.reader.mobile.presentation import place_page
                place_page(prepared_spread, controller.format_services.page_region(view.crypt_content))
                surface = prepared_spread
            elif kind == 'pdf':
                surface = view.crypt_image
            elif kind == 'image':
                view.crypt_image._external_comic_page = view.crypt_reader.kind in {'.cbz', '.zip'}
                from services.documents.raster.mobile.decoding import decode_page, viewer_target
                from services.documents.raster.validation import image_dimensions
                from toga.platform import get_factory
                standalone = getattr(view.crypt_reader, 'image_document', False)
                size = image_dimensions(content, bounded=not standalone)
                backend = get_factory().Image.__module__
                target = viewer_target(size, backend) if standalone else size
                view.crypt_image.image = decode_page(content, size, target, backend)
                surface = view.crypt_image
            else:
                view.crypt_text.value = content
                surface = view.crypt_text
            if not publication.mount(surface, direction=direction, publish=publish_spread,
                                     keep=(view.crypt_image, view.crypt_text),
                                     retired=(old_epub,) if old_epub is not None else ()):
                return False
        if kind == 'pdf':
            canvas = view.crypt_image
            navigation = view.crypt_reader.pdf_navigation
            progress = getattr(view, '_provider_progress', None)
            previous = getattr(view, '_provider_displayed_index', None)
            location = {'zoom': canvas.zoom_scale}
            if progress is not None:
                saved = progress.last_location or progress.restored
                if (previous is None or getattr(view, 'page_suspended', False)) and saved.get('page') == index:
                    location = saved.get('viewport')
            navigation.index = index
            navigation.visits.visit(index)
            canvas.clear_return()
            canvas.scroll.jump(index, content, location)
            if canvas.return_box not in view.crypt_content.children:
                view.crypt_content.add(canvas.return_box)
        if kind == 'spread':
            view.provider_spread = prepared_spread
            view.crypt_reader.comic_navigation.commit(indices)
            view.crypt_title.text = private_label('Page ' + view.crypt_reader.comic_navigation.progress_label)
        if surface is not view.crypt_text:
            view.crypt_text.value = ''
        if surface is not view.crypt_image:
            view.crypt_image.image = None
        if old_epub is not None and surface is not getattr(view, 'provider_epub_view', None):
            del view.provider_epub_view
        comic = view.crypt_reader.kind in {'.cbz', '.zip'}
        for child in view.crypt_content.children:
            if hasattr(child, 'magnifier_enabled'):
                child.magnifier_enabled = (comic or view.crypt_reader.kind == '.pdf') and getattr(view, 'crypt_immersive', False)
        view._provider_displayed_half = view.crypt_reader.comic_navigation.half if kind == 'spread' else 0
        previous_index = getattr(view, '_provider_displayed_index', None)
        view._provider_displayed_index = view.crypt_reader.labels.index(view.crypt_page.value)
        was_suspended = getattr(view, 'page_suspended', False)
        view.page_suspended = False
        progress = getattr(view, '_provider_progress', None)
        if progress is not None:
            if kind == 'pdf':
                progress.capture_pdf(index, view.crypt_image.reading_viewport(),
                                     initial=was_suspended or previous_index is None)
            else:
                progress.capture(initial=was_suspended)
        if (kind == 'pdf' and hasattr(view, 'pdf_page_bar')
                and previous_index != view._provider_displayed_index):
            view.pdf_page_bar.show(view._provider_displayed_index)
        publication.chrome()
        return True


    def close_crypt(self, widget=None, **kwargs):
        if not self.cloud_busy and self.clear_private_reader():
            self.show_cloud()


