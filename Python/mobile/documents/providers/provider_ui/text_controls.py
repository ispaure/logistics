"""Text and Markdown controls of an editable provider document: preview, edit mode and tools."""


class ProviderTextControls:
    """Switch an editable provider document between source, preview and reading modes."""

    def compact_private_view(self, view):
        from ..presentation import compact_private_view
        return compact_private_view(self, view)

    def toggle_private_reading_mode(self, widget=None, **kwargs):
        if self.crypt_reader is None or (self.crypt_reader.kind not in {'.cbz', '.zip'}
                                        and self.crypt_reader.book is None and self.crypt_reader.kind != '.pdf'
                                        and not getattr(self.crypt_reader, 'image_document', False)):
            return
        self.crypt_immersive = not self.crypt_immersive
        panel = getattr(self, 'provider_epub_view', None)
        if panel is not None:
            panel.tools.close()
        pdf_tools = getattr(self, 'pdf_tools', None)
        if pdf_tools is not None:
            pdf_tools.close()
        comic = self.crypt_reader.kind in {'.cbz', '.zip'}
        self.reading_frame.set_immersive(self.crypt_immersive, comic=comic, image=self.crypt_reader.kind == '.pdf' or getattr(self.crypt_reader, 'image_document', False))
        self.refresh_transfer_status()
        self.resume_crypt()

    def clear_private_preview(self):
        workflow = getattr(self, '_provider_markdown', None)
        if workflow is not None:
            return workflow.clear()

    def refresh_private_text_controls(self, *, view=None):
        owner = view or self
        workflow = getattr(owner, '_provider_markdown', None)
        if workflow is not None:
            return workflow.refresh_controls(reader=getattr(owner, 'crypt_reader', None))
        reader = getattr(owner, 'crypt_reader', None)
        toolbar = getattr(owner, 'reader_toolbar', None)
        if reader is None or toolbar is None or not reader.editable:
            return
        # The shared save rule: the checkmark shows once there is an edit to save.
        from services.documents.storage import shows_save
        dirty = shows_save(writable=not getattr(reader, 'read_only', False),
                           dirty=owner.crypt_text.value != reader.text)
        owner.crypt_save.enabled = dirty and not self.cloud_busy
        native_toolbar = type(toolbar._impl).__module__.startswith('toga_iOS.')
        if dirty and not native_toolbar and owner.crypt_save not in toolbar.children:
            toolbar.insert(len(toolbar.children) - 1, owner.crypt_save)
        elif not dirty and owner.crypt_save in toolbar.children:
            toolbar.remove(owner.crypt_save)
        buttons = getattr(owner, '_native_reading_buttons', None)
        if buttons is not None:
            buttons[:] = ([owner.crypt_save] if dirty else []) + [owner.crypt_actions]
            app = getattr(self, 'app', self)
            if owner.crypt_view in app.routes.body().children:
                from ...navigation_bar_items import sync_reader_toolbar
                sync_reader_toolbar(app, owner.crypt_view)

    def private_source_changed(self, widget, **kwargs):
        if widget is not getattr(self, 'crypt_text', None):
            return
        workflow = getattr(self, '_provider_markdown', None)
        if workflow is not None:
            return workflow.source_changed(widget, **kwargs)
        self.refresh_private_text_controls()

    def schedule_private_preview(self, *, delay=0):
        workflow = getattr(self, '_provider_markdown', None)
        if workflow is not None:
            return workflow.schedule_preview(delay=delay)

    def toggle_private_preview(self, widget=None, *, initial=False, rendered=None, **kwargs):
        workflow = getattr(self, '_provider_markdown', None)
        if workflow is not None:
            progress = getattr(self, '_provider_progress', None)
            if progress is not None:
                progress.sample_surface()
            result = workflow.toggle_preview(widget, initial=initial, rendered=rendered, **kwargs)
            if progress is not None:
                progress.watch_surface(initial=initial)
            return result

    def private_edit_mode_changed(self, widget=None, **kwargs):
        workflow = getattr(self, '_provider_markdown', None)
        if workflow is not None:
            progress = getattr(self, '_provider_progress', None)
            if progress is not None:
                progress.sample_surface()
            result = workflow.edit_mode_changed(widget, **kwargs)
            if progress is not None:
                progress.watch_surface(initial=progress.last_location is None)
            return result

    def show_private_markdown_editor(self):
        workflow = getattr(self, '_provider_markdown', None)
        if workflow is not None:
            progress = getattr(self, '_provider_progress', None)
            if progress is not None:
                progress.sample_surface()
            result = workflow.show_editor()
            if progress is not None:
                progress.watch_surface(initial=progress.last_location is None)
            return result

    def show_private_tools(self, widget=None, **kwargs):
        if not self.cloud_busy and getattr(self, 'crypt_tools_view', None) is not None:
            title = 'Comic pages' if self.crypt_reader is not None and self.crypt_reader.kind in {'.cbz', '.zip'} else 'Private document actions'
            self.show_view(self.crypt_tools_view, route='private-tools', title=title)
