"""App-facing entry points that forward to the retained editor picker."""

from services.workflow_host import OwnedAttribute


class EditorPickerDelegation:
    """Expose the editor picker's state and commands on the host for native probes and callbacks."""

    # Existing native probes and callbacks retain their app-facing entry points.
    editor_browser = OwnedAttribute('editor_picker', 'editor_browser')
    editor_linked_roots = OwnedAttribute('editor_picker', 'editor_linked_roots')
    editor_picker_location = OwnedAttribute('editor_picker', 'editor_picker_location')
    editor_picker_mode = OwnedAttribute('editor_picker', 'editor_picker_mode')
    editor_picker_rows = OwnedAttribute('editor_picker', 'editor_picker_rows')
    editor_storage_roots = OwnedAttribute('editor_picker', 'editor_storage_roots')
    picker_entries = OwnedAttribute('editor_picker', 'picker_entries')
    picker_folder = OwnedAttribute('editor_picker', 'picker_folder')
    save_as_data = OwnedAttribute('editor_picker', 'save_as_data')
    save_as_name = OwnedAttribute('editor_picker', 'save_as_name')
    save_as_privacy_gate = OwnedAttribute('editor_picker', 'save_as_privacy_gate')
    save_as_source_document = OwnedAttribute('editor_picker', 'save_as_source_document')
    save_as_status = OwnedAttribute('editor_picker', 'save_as_status')
    save_as_storage = OwnedAttribute('editor_picker', 'save_as_storage')
    save_as_view = OwnedAttribute('editor_picker', 'save_as_view')

    async def show_crypt_save_as(self, widget=None, *, owner=None, **kwargs):
        return await self.editor_picker().show_crypt_save_as(widget, owner=owner, **kwargs)

    async def show_document_save_as(self, widget=None, **kwargs):
        return await self.editor_picker().show_document_save_as(widget, **kwargs)

    async def show_editor_open(self, widget=None, **kwargs):
        return await self.editor_picker().show_editor_open(widget, **kwargs)

    async def show_text_destination(self, name, data, *, privacy_gate=None):
        return await self.editor_picker().show_text_destination(name, data, privacy_gate=privacy_gate)

    async def show_editor_browser(self, mode, name='', data=None):
        return await self.editor_picker().show_editor_browser(mode, name, data)

    def browser_editor_selected(self, row):
        return self.editor_picker().browser_editor_selected(row)

    async def browser_editor_folder(self, row):
        return await self.editor_picker().browser_editor_folder(row)

    async def browser_editor_location(self, location):
        return await self.editor_picker().browser_editor_location(location)

    def editor_provider(self, label):
        return self.editor_picker().editor_provider(label)

    async def refresh_editor_browser(self, widget=None, **kwargs):
        return await self.editor_picker().refresh_editor_browser(widget, **kwargs)

    async def parent_editor_folder(self, widget=None, **kwargs):
        return await self.editor_picker().parent_editor_folder(widget, **kwargs)

    async def select_editor_item(self, widget=None, **kwargs):
        return await self.editor_picker().select_editor_item(widget, **kwargs)

    async def confirm_editor_file(self, widget=None, **kwargs):
        return await self.editor_picker().confirm_editor_file(widget, **kwargs)

    def cancel_text_destination(self, widget=None, **kwargs):
        return self.editor_picker().cancel_text_destination(widget, **kwargs)

    async def save_text_destination(self, widget=None, **kwargs):
        return await self.editor_picker().save_text_destination(widget, **kwargs)
