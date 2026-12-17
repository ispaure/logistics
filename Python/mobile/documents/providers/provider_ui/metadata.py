"""Editing and saving provider document metadata fields."""

from pathlib import Path

import toga
from toga.style import Pack
from toga.style.pack import COLUMN

from mobile.ui.metrics import BUTTON_HEIGHT

from .labels import private_label


class ProviderMetadataEditing:
    """Show the metadata form for the open provider document and save its changes."""

    def edit_crypt_metadata(self, widget=None, **kwargs):
        if getattr(self.crypt_reader, 'read_only', False):
            return
        if self.cloud_busy or self.crypt_reader is None or self.crypt_reader.editable:
            return
        if self.crypt_metadata_fields:
            self.show_view(self.crypt_metadata_view)
            return
        reader = self.crypt_reader
        if reader.kind == '.epub':
            from features.reading.library.metadata import values
            initial, self.crypt_metadata_values = values(reader.book)
        else:
            try:
                from features.reading.comics.metadata.mobile.form_values import values
                initial = values(reader.comic)
            except Exception as error:
                self.crypt_title.text = private_label('Cannot edit metadata: ' + str(error)[:200])
                return
            self._show_crypt_comic_metadata(reader, initial)
            return
        self.crypt_metadata_initial = initial
        self.crypt_metadata_fields = {key: toga.MultilineTextInput(value=value, style=Pack(height=80)) for key, value in initial.items()}
        self.crypt_metadata_status = toga.Label(private_label('Save updates only the encrypted local copy.'))
        children = [toga.Label(private_label('Edit metadata: ' + Path(reader.name).name)), self.crypt_metadata_status]
        for key, field in self.crypt_metadata_fields.items():
            children.extend([toga.Label(key), field])
        self.crypt_metadata_save = toga.Button('Save encrypted metadata', on_press=self.save_crypt_metadata, style=Pack(height=BUTTON_HEIGHT))
        children.extend([self.crypt_metadata_save,
            toga.Button('Cancel request', on_press=self.cancel_cloud, style=Pack(height=BUTTON_HEIGHT)),
            toga.Button('Back to reader', on_press=self.resume_crypt, style=Pack(height=BUTTON_HEIGHT)),
            toga.Button('Discard changes and close', on_press=self.discard_crypt, style=Pack(height=BUTTON_HEIGHT))])
        self.crypt_metadata_view = toga.ScrollContainer(horizontal=False, content=toga.Box(children=children, style=Pack(direction=COLUMN, margin=12)), style=Pack(flex=1))
        # Like the other metadata forms: Save and Back go to the iOS top bar. Cancel
        # request and Discard stay in the body as deliberate decision choices.
        from ....platform.ios.toolbar import prepare_form
        prepare_form(self.crypt_metadata_view, primary='Save encrypted metadata', back='Back to reader')
        self.show_view(self.crypt_metadata_view)

    def _show_crypt_comic_metadata(self, reader, initial):
        """The comic editor for an open provider document."""
        from features.reading.comics.metadata.mobile.editor import metadata_editor
        from features.reading.comics.metadata.mobile.form_values import values
        from ...document_title_bar import storage_identity
        reader_view = getattr(self, 'crypt_view', None)
        reader_title = getattr(reader_view, '_native_reader_title', None)
        storage, _, encrypted = storage_identity(self._crypt_reader_store, reader)
        view = metadata_editor([initial], app=self.app, key=('private-reader', id(self)),
                               save=self._save_crypt_comic_metadata, back=self.resume_crypt,
                               reload=lambda: [values(self.crypt_reader.comic)],
                               title=reader_title() if reader_title else Path(reader.name).name,
                               storage_status=getattr(reader_view, '_document_storage_status', storage),
                               storage_kinds=getattr(reader_view, '_document_storage_kinds', ()),
                               destination=('Changes will be saved to the encrypted local copy.' if encrypted
                                            else 'Changes will be saved to this comic file.'))
        editor = view.metadata_editor
        self.crypt_metadata_view, self.crypt_metadata_status = view, editor.status
        self.crypt_metadata_fields, self.crypt_metadata_initial = editor.fields, editor.baseline
        self.show_view(view, title=editor.title)

    async def _save_crypt_comic_metadata(self, changes):
        from ...document_title_bar import storage_identity
        document = self.provider_document()
        current = document.capture()
        if (not current() or not document.can_start() or getattr(self.crypt_reader, 'read_only', False)
                or self.cloud_busy or self.crypt_reader is None):
            raise ValueError('Wait for the current request to finish.')
        operation = document.begin_operation(current)
        current = operation.current
        try:
            result = await document.save_reader(operation, self._crypt_reader_store.save_metadata, changes)
            operation.raise_cancelled()
            if current():
                await self._show_saved_crypt_pages(document, operation, current, result)
            _, _, encrypted = storage_identity(self._crypt_reader_store, result)
            return 'Metadata saved encrypted locally.' if encrypted else 'Metadata saved to the comic file.'
        except Exception as error:
            raise ValueError(private_label(str(error)[:200])) from None
        finally:
            document.finish_operation(operation)

    async def _show_saved_crypt_pages(self, document, operation, current, result):
        index = min(result.labels.index(self.crypt_page.value)
                    if self.crypt_page.value in result.labels else 0, len(result.labels) - 1)
        self.crypt_page.items = result.labels
        self.crypt_page.value = result.labels[index]
        self._provider_comic_mode = self.private_comic_mode()
        self._provider_comic_sharing = self.format_services.comic_sharing()
        self._provider_comic_seam = self.private_comic_seam()
        kind, content = await document.read(operation, self.provider_page_content, result, index)
        if current():
            self._show_crypt_content(kind, content)
            self.refresh_private_bookmarks()
            self.watch_provider_layout()
            self.watch_provider_epub_width()

    async def save_crypt_metadata(self, widget=None, **kwargs):
        editor = getattr(getattr(self, 'crypt_metadata_view', None), 'metadata_editor', None)
        if editor is not None:
            await editor.save_changes()
            return
        document = self.provider_document()
        current = document.capture()
        if not current() or not document.can_start() or getattr(self.crypt_reader, 'read_only', False):
            return
        if self.cloud_busy or self.crypt_reader is None:
            return
        edited = {key: field.value for key, field in self.crypt_metadata_fields.items()}
        if self.crypt_reader.kind == '.epub':
            from features.reading.library.metadata import patch
            changes = patch(self.crypt_metadata_initial, edited, self.crypt_metadata_values)
        else:
            from features.reading.comics.metadata.mobile.form_values import patch
            changes = patch(self.crypt_metadata_initial, edited)
        if not changes:
            self.crypt_metadata_status.text = 'No changes to save.'
            return
        operation = document.begin_operation(current)
        current = operation.current
        try:
            self.crypt_metadata_save.enabled = False
            for field in self.crypt_metadata_fields.values():
                field.readonly = True
            result = await document.save_reader(operation, self._crypt_reader_store.save_metadata, changes)
            if not current():
                return
            if result.kind == '.epub':
                self.crypt_metadata_values = {key: result.book.values(key) for key in self.crypt_metadata_fields}
                saved = {key: '\n'.join(value) if key in {'creator', 'subject'} else next(iter(value), '')
                         for key, value in self.crypt_metadata_values.items()}
            else:
                saved = {key: result.comic.info.get_field(key) for key in self.crypt_metadata_fields}
            for key, field in self.crypt_metadata_fields.items():
                if field.value == edited[key]:
                    field.value = saved[key]
            self.crypt_metadata_initial = saved
            operation.raise_cancelled()
            if not current():
                return
            self.crypt_metadata_status.text = 'Metadata saved encrypted locally.'
            await self._show_saved_crypt_pages(document, operation, current, result)
        except Exception as error:
            if current():
                self.crypt_metadata_status.text = private_label('Save failed; edits retained: ' + str(error)[:200])
        finally:
            try:
                if current():
                    self.crypt_metadata_save.enabled = True
                    for field in self.crypt_metadata_fields.values():
                        field.readonly = False
            finally:
                document.finish_operation(operation)
