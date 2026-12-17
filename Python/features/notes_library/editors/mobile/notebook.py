"""Notebooks embedded in a Notes Library document pane, saved through the library's resource."""

from features.notebooks.documents.mobile.workspace import notebook_title
from features.notebooks.mobile.panel import NotebookPanel


async def notes_editor(app, library, path):
    """Embed the regular notebook canvas in a library, with no extra reader route."""
    import asyncio
    if not app.require_feature('notebooks'):
        raise ValueError('Enable Notebooks to edit Remarkable Documents.')
    from features.notebooks.documents.notebook import Notebook, MAX_ARCHIVE
    from features.notebooks.documents.storage import NotebookDocument
    from services.documents.storage import DocumentPolicy, DocumentResource

    class LibraryPanel(NotebookPanel):
        async def canvas_loaded(self, widget=None, **kwargs):
            await super().canvas_loaded(widget, **kwargs)
            if widget is self.web and getattr(library.embedded, 'panel', None) is self:
                library.refresh_chrome()

        def state(self):
            state = super().state()
            state.update(native_close=True, native_actions=True, notes_library=True,
                         has_source=True, can_delete=library.library.supports('delete') and not member)
            return state

        async def perform(self, action, **options):
            op = action.get('op')
            if op in ('library', 'show-in-folder', 'delete-file'):
                canvas = options.get('canvas') or self.bridge
                web, epoch, path = self.web, library.epoch, library.path
                def current():
                    return (canvas is self.bridge and canvas.active and self.web is web
                            and not self.closed and library.valid() and library.epoch == epoch
                            and library.path == path and getattr(library.embedded, 'panel', None) is self)
                if (self.closed or self.web is None or not library.valid()
                        or not current()):
                    return
                from features.notebooks.ink.protocol import update_script
                from features.notebooks.ink.bridge import RetiredCanvas
                from features.notebooks.mobile.canvas.script_waits import NotebookResponseTimeout
                # Release the canvas queue before library navigation/save guards.
                try:
                    await self._respond(web, update_script(self.state()), canvas)
                except RetiredCanvas:
                    return
                except NotebookResponseTimeout:
                    self._response_unavailable()
                    return
                if not current():
                    return
                if op == 'library':
                    library.close()
                elif op == 'show-in-folder':
                    await library.browse_parent()
                elif library.library.supports('delete'):
                    await library.delete_entry(path)
                return
            return await super().perform(action, **options)

        async def prepare_save_as(self):
            from features.notebooks.remarkable.export import save_rmdoc
            return notebook_title(self), await asyncio.to_thread(save_rmdoc, self.editor.notebook)

        async def save_as(self, prepared):
            # A copy must not retarget the library tab or silently abandon its draft.
            from io import BytesIO
            from commonUtils.ui.native.documents import export_stream
            if await self.confirm_export():
                name, data = prepared
                await export_stream(app, name, lambda: BytesIO(data))

    class Embedded:
        kind = 'notebook'
        owns_document_swipes = True

        def __init__(self, panel):
            self.panel, self.view = panel, panel.view
        @property
        def dirty(self):
            return self.panel.document.dirty or self.panel.native_input_pending
        @property
        def busy(self):
            return self.panel.busy

        @property
        def edited_at(self):
            return getattr(self.panel.document, 'edited_at', None)

        @property
        def writable(self):
            return self.panel.document.writable

        @property
        def autosave_on_leave(self):
            return self.panel.document.can_autosave

        async def flush(self):
            await self.panel.flush_input()

        async def save(self, widget=None, **kwargs):
            from commonUtils.ui.native.text_size import native_backend
            if self.panel.web is not None and native_backend(self.panel.web).startswith(('toga_iOS.', 'toga_android.')):
                return await self.panel.save_from_view()
            await self.flush()
            await self.panel.perform({'op': 'save'})
            return not self.dirty
        async def notebook_action(self, name):
            if not self.panel.closed and self.panel.web is not None:
                import json
                await self.panel.web.evaluate_javascript('window.notebookNativeAction?.(' + json.dumps(name) + ')')

        def document_actions(self):
            from services.editor_controls import Control
            return [Control(name, label, group=group, run=lambda name=name: self.notebook_action(name))
                    for name, label, group in (
                        ('pages', 'Pages Overview', ''),
                        ('layers', 'Page template and layers', ''),
                        ('view', 'View and input', ''),
                        ('hide-tools', 'Hide tools', ''),
                        ('save-as', 'Save a copy…', 'saving'),
                        ('export', 'Export .rmdoc', 'saving'),
                    )]

        def dispose(self):
            self.panel.dispose()

    provider = library.provider
    # A notebook stored in a board (``Board.bettercanvas/assets/…``) saves into
    # its own member of the board package.
    from features.notes_library.better_canvas.members import AttachmentResource, split_member_path
    board, member = split_member_path(path)
    if member:
        resource = AttachmentResource(provider, board, member, writable=library.library.writable)
        persistent = DocumentPolicy.for_provider(provider).persistent
    else:
        resource = DocumentResource(provider, path, max_bytes=MAX_ARCHIVE)
        persistent = resource.policy.persistent
    panel = LibraryPanel(app, library=False)
    # The library's title row and breadcrumb name the notebook: no title in the page.
    panel.view._notebook_title_layout = 'native'
    epoch = library.epoch
    try:
        book = await asyncio.to_thread(lambda: Notebook.read(resource.read(
            cancelled=lambda: not library.valid() or library.epoch != epoch, track_local_content=True)))
        if not library.valid() or library.epoch != epoch:
            raise ValueError('Notes Library closed.')
        def changed(doc):
            from time import monotonic
            doc.edited_at = monotonic()
            if library.session is not None:
                library.session.dirty = doc.dirty
            from features.notes_library.document.mobile.autosave import refresh_save
            refresh_save(library)
        document = NotebookDocument(book, resource=resource, changed=changed)
        if not persistent:
            panel.privacy_gate = getattr(provider, 'privacy_gate', None)
            app.notebook_host.protection_changed()
        panel.open_resource(document, mount=False)
        if (not await panel.prewarm_pdf() or not library.valid() or library.epoch != epoch
                or library.provider is not provider):
            raise ValueError('Notes Library closed.')
        panel.mount_canvas()
        return Embedded(panel)
    except BaseException:
        panel.dispose()
        resource.close()
        raise
