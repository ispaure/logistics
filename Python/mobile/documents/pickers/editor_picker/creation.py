"""New-document and new-Notes-library steps: name, format, notebook template and location."""

import asyncio
from pathlib import Path

from commonUtils.runtime.operations import OperationCancelled
from services.mobile_prompts import message as prompt_message


class PickerCreationSteps:
    """Drive the New document naming and template steps and create Notes libraries."""

    def show_creation_name(self, widget=None, **kwargs):
        if self.cloud_busy:
            return
        returning = self.visible()
        self.show_naming_step()
        if not returning:
            self.show_view(self.creation_layout, route='text-destination', title='New document')
            self.app.loop.call_soon(self.creation_layout.on_resize, None)

    async def choose_creation_location(self, widget=None, **kwargs):
        if self.cloud_busy or self.name_panel is None or not self.visible():
            return
        if self.creation_layout.template_panel is not None:
            return
        if self.panel is self.location_panel and self.creation_layout.paired:
            from ....ui.keyboard import dismiss_picker_keyboard
            dismiss_picker_keyboard(self)
            return
        if self.panel is not self.name_panel:
            return
        # Native field notifications can arrive after Return or the toolbar tap.
        self.update_effective_name()
        if not self._creation_name_valid:
            return
        self.show_location_step()
        await self.load_picker_location()

    def creating_notebook(self):
        return (self.operation.creation is not None or self.operation.binary_owner is not None) and Path(self.operation.filename).suffix.lower() == '.rmdoc'

    def select_creation_format(self, extension):
        self.operation.filename = 'Untitled.' + extension

    def select_notebook_template(self, operation, template, paper_format):
        if self.operation is operation and self._work is None:
            operation.notebook_template, operation.notebook_format = template, paper_format
            from features.notebooks.templates import CATALOG, FORMATS
            self.notebook_template_button.text = f'First page template · {CATALOG[template]} · {FORMATS[paper_format]}'

    def show_notebook_template_panel(self, widget=None, **kwargs):
        if (not self.cloud_busy and self.visible() and self.creation_layout is not None
                and self._creation_extension() == 'rmdoc'):
            from ....ui.keyboard import dismiss_picker_keyboard
            dismiss_picker_keyboard(self)
            self.creation_layout.open_templates()

    async def create_notes_library(self):
        from features.notes_library.mobile.library_sessions import open_library_session
        from features.notes_library.core.discovery import create_library

        app = self.app
        if self.cloud_busy or not self.picker_primary.enabled or not app.feature_enabled('notes_library'):
            return
        provider = self._listed_provider
        parent, name = self.picker_folder.value, self.save_as_name.value
        work = self._begin_work()
        self.save_as_name.enabled = False
        try:
            root = await asyncio.to_thread(create_library, provider, parent, name,
                                           cancelled=work.cancel.is_set)
            if not self._accepts(work) or not app.feature_enabled('notes_library'):
                return
        except OperationCancelled:
            return
        except (OSError, ValueError) as error:
            if self._accepts(work):
                self.save_as_status.value = 'Library creation failed: ' + str(error)[:200]
            return
        finally:
            self._finish_work(work)

        self.clear()
        app.show_documents_hub()
        try:
            await open_library_session(app, provider, root, 'documents')
        except (OSError, ValueError) as error:
            await prompt_message(app.main_window,
                'Library created', 'The library could not be opened. ' + str(error)[:160], severity='error')
