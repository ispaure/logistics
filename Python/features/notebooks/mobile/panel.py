"""Installed Android/iOS notebook library and offline canvas workflow."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from pathlib import Path
from services.documents.storage import read_local_bytes
import toga
from commonUtils.runtime.streams import read_up_to
from commonUtils.ui.native.text_size import native_backend
from toga.style import Pack
from toga.style.pack import COLUMN, ROW

from ..documents.notebook import Notebook, MAX_ARCHIVE
from ..documents.recovery import Repository
from ..ink.commands import Editor
from ..ink.bridge import RetiredCanvas
from ..ink.progress import open_notebook_progress, restore_notebook_progress
from ..ink.protocol import document_state, update_script
from ..ink.mobile.brush_presets import PREFERENCE as BRUSH_PRESETS, TOOLBAR_PRESET_LIMIT, read_presets
from .canvas.command_dispatch import CanvasCommandsMixin
from .canvas.lifecycle import CanvasLifecycleMixin
from .canvas.script_waits import bounded_input_result, input_true


class NotebookPanel(CanvasLifecycleMixin, CanvasCommandsMixin):
    def __init__(self, app, *, library=True):
        self.app = app
        self._repository = None
        self.document = None
        self.privacy_gate = None
        self.editor = None
        self.progress = None
        self._position_sequence = -1
        self.web = None
        self.boox_refresh = None
        self.pen_input = None
        self.pencil_hover = None
        self.pencil_actions = None
        self.pencil_input_trace = None
        self.key = None
        self.busy = False
        self.closed = False
        self.view = toga.Box(style=Pack(direction=COLUMN, flex=1))
        self.view._canvas_document_title = True
        self.view._notebook_dom_toolbar_contract = app.presentation.notebook_toolbar_clearance
        from features.notebooks.documents.mobile.workspace import install_notebook_controls
        if native_backend(self.view).startswith('toga_iOS.'):
            install_notebook_controls(self)
        self._release_protection = app.protection.register(self, self.privacy_gates)
        if library:
            self.library()
        else:
            self.status = toga.Label('')
            self.view.add(self.status)

    def privacy_gates(self):
        return (self.privacy_gate,)

    @property
    def repository(self):
        if self.document is not None and self.document.recovery is not None:
            self._repository = self.document.recovery
        if self._repository is None:
            self._repository = Repository(Path(self.app.private_root) / 'notebooks')
        return self._repository

    def library(self):
        self.retire_canvas()
        self.retire_progress()
        for child in list(self.view.children):
            self.view.remove(child)
        box = toga.Box(style=Pack(direction=COLUMN, margin=16))
        box.add(toga.Label('Notebooks', style=Pack(font_size=24, font_weight='bold')))
        box.add(toga.Label('Editable reMarkable ink · originals stay untouched', style=Pack(margin_bottom=12)))
        self.status = toga.Label('', style=Pack(margin_bottom=8))
        box.add(self.status)
        box.add(toga.Box(children=[toga.Button('New notebook', on_press=self.new),
            toga.Button('Open .rmdoc…', on_press=self.import_document)], style=Pack(direction=ROW)))
        for key, name in self.repository.list():
            async def reopen(widget, key=key, **kwargs):
                await self.load(lambda: self.repository.open(key), key)
            box.add(toga.Button(name, on_press=reopen, style=Pack(margin_top=8, height=48)))
        self.view.add(toga.ScrollContainer(content=box, horizontal=False, style=Pack(flex=1)))

    async def new(self, widget=None, **kwargs):
        if self.busy or self.closed or not self.app.active_host:
            return False
        from ..creation.mobile.setup import choose_new_notebook
        generation = getattr(self.app, 'navigation_generation', None)
        self.busy = True
        try:
            book = await choose_new_notebook(self)
        finally:
            self.busy = False
        if generation != getattr(self.app, 'navigation_generation', None):
            return False
        if book is None or self.closed or not self.app.active_host:
            return False
        return await self.load(lambda: book)

    async def load(self, read, key=None, *, mount=True):
        if self.busy or self.closed or not self.app.active_host:
            return False
        self.busy = True
        generation = self.app.navigation_generation
        try:
            book = await asyncio.to_thread(read)
            if self.closed or not self.app.active_host or self.app.navigation_generation != generation:
                return False
            if key is None:
                key = await asyncio.to_thread(self.repository.create, book)
            if self.closed or not self.app.active_host or self.app.navigation_generation != generation:
                return False
            resource = self.document.resource if self.document and key == self.document.key else None
            progress = await asyncio.to_thread(self.load_progress, book, key, resource)
            if self.closed or not self.app.active_host or self.app.navigation_generation != generation:
                if progress[0] is not None:
                    progress[0].retire()
                return False
            self.retire_progress()
            if self.document is not None:
                if key == self.document.key:
                    self.document.book = book
                else:
                    self.document.close()
                    self.document = None
            if self.web is not None:
                self.retire_canvas()
                self.busy = True
            self.open(book, key, mount=False, progress=progress)
            if not await self.prewarm_pdf() or self.app.navigation_generation != generation:
                return False
            if mount:
                self.mount_canvas()
            return True
        except Exception as error:
            if not self.closed and self.app.active_host:
                self.library()
                self.status.text = str(error)
            return False
        finally:
            self.busy = False

    async def import_document(self, widget=None, **kwargs):
        from commonUtils.ui.native.documents import pick_document
        if self.busy or self.closed or not self.app.active_host:
            return
        self.busy = True
        try:
            picked = await pick_document(self.app, title='Open reMarkable notebook')
            if picked is None:
                return
            adapter, reference = picked
            def read():
                with adapter.open(reference) as (name, stream):
                    if not name.lower().endswith('.rmdoc'):
                        raise ValueError('Choose an .rmdoc file.')
                    return Notebook.read(read_up_to(stream, MAX_ARCHIVE + 1))
        except Exception as error:
            if not self.closed:
                self.status.text = str(error)
            return
        finally:
            self.busy = False
        await self.load(read)

    async def open_path(self, path):
        def read():
            return Notebook.read(read_local_bytes(path, max_bytes=MAX_ARCHIVE))
        return await self.load(read)

    async def prewarm_pdf(self):
        """Classify/decrypt only core PDF bytes on a worker before native mounting.

        The same editor retains the locked/unlocked result. Never render a PDF,
        touch a widget or persist a password/decrypted document on this worker.
        """
        editor = self.editor
        document = getattr(self, 'document', None)
        resource = getattr(document, 'resource', None)
        if editor is None or self.closed or not self.app.active_host:
            return False
        if editor.notebook.content.get('fileType') == 'pdf':
            await asyncio.to_thread(editor.prepare_pdf)
            if (self.closed or not self.app.active_host or self.editor is not editor
                    or getattr(self, 'document', None) is not document
                    or getattr(document, 'resource', None) is not resource):
                return False
            if resource is not None:
                # Revalidate retained credentials after the long CPU operation.
                # check() inspects provider metadata; it never rereads PDF bytes.
                await asyncio.to_thread(resource.check)
        return (not self.closed and self.app.active_host and self.editor is editor
                and getattr(self, 'document', None) is document
                and getattr(document, 'resource', None) is resource)

    def open_resource(self, document, *, mount=True, progress=None):
        self.document = document
        self.open(document.book, document.key, mount=mount, progress=progress)

    @property
    def paper_preview(self):
        return self.app.preferences.values.get('notebook_paper_preview', 'false') == 'true'

    @property
    def paper_appearance_preferences(self):
        preferences = self.app.preferences
        return getattr(preferences, 'feature_preferences', preferences)

    @property
    def paper_appearance(self):
        return self.paper_appearance_preferences.values.get('notebook_paper_appearance', 'system')

    def state(self):
        state = document_state(self.editor, self.document)
        if self.editor.capture_clipboard is not None and not self.cutout_restricted():
            state['cutout_clipboard'] = self.editor.capture_clipboard.state(self.editor.notebook)
        state['brush_preset_limit'] = TOOLBAR_PRESET_LIMIT
        state['brush_presets'] = read_presets(self.app.preferences.values.get(BRUSH_PRESETS, '[]'))
        if self.document is not None and self.document.resource is not None:
            from features.notebooks.documents.mobile.workspace import notebook_title
            state['display_name'] = notebook_title(self)
        band = getattr(self.view, '_reader_top_band_state', None)
        state['native_top_band'] = bool(band is not None and band.get('notebook_candidate') is not None)
        state['native_close'] = hasattr(self.view, '_native_reader_buttons')
        state['native_actions'] = hasattr(self, 'native_actions')
        state['canvas_header'] = True
        state['notebook_title_layout'] = getattr(self.view, '_notebook_title_layout', 'auto')
        state['paper_appearance'] = self.paper_appearance
        from features.notebooks.documents.mobile.workspace import notebook_storage_identity
        state['storage_status'], state['storage_icons'] = notebook_storage_identity(self)
        state['notebook_viewport_insets'] = getattr(self.view, '_notebook_viewport_insets', (0, 0, 0))
        state['native_pen'] = self.pen_input is not None and bool(getattr(self.pen_input, 'enabled', True))
        if self.pen_input is not None and isinstance(getattr(self.pen_input, 'view_id', None), str):
            state['native_pen_nonce'] = self.pen_input.view_id
        state['frame_batched_ink'] = self.has_native_canvas
        state['software_ink_preview'] = self.has_native_canvas and native_backend(self.web).startswith('toga_android.')
        from ..ink.mobile.viewport import is_boox, tablet_viewport
        state['pressure_stylus_only'] = is_boox(self.view)
        state['tablet'] = tablet_viewport(self.web)
        state['iphone_duo'] = self.app.presentation.is_iphone_duo()
        if self.web is not None and native_backend(self.web).startswith('toga_android.'):
            from ..ink.mobile.android_photos import photo_sources
            state['photo_sources'] = photo_sources(self.app)
        else:
            from ..ink.mobile.ios_photos import photo_sources
            state['photo_sources'] = photo_sources(self.web)
        return state

    def cutout_restricted(self):
        return getattr(getattr(self.app, 'clipboard', None), 'restricted', lambda: False)()

    @property
    def native_transport(self):
        return getattr(self.pen_input, 'owns_native_transport', False) is True

    @property
    def native_input_pending(self):
        return self.native_transport and bool(self.pen_input.pending)

    @property
    def has_native_canvas(self):
        return self.web is not None and native_backend(self.web).startswith(('toga_iOS.', 'toga_android.'))

    async def flush_input(self, *, timeout=4):
        """Lifecycle barrier only; never called from a busy JS command."""
        web, canvas = self.web, self.bridge
        if not self.has_native_canvas:
            return
        deadline = asyncio.get_running_loop().time() + timeout
        for _ in range(200):
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError('Finishing pen input. Try again after the current stroke is saved.')
            if self.closed or self.web is not web or self.bridge is not canvas or not canvas.active:
                raise ValueError('The notebook canvas is no longer active.')
            if not self.native_input_pending:
                try:
                    idle = await bounded_input_result(web.evaluate_javascript('window.notebookIdle?.() === true'), remaining)
                except TimeoutError:
                    raise
                except Exception as error:
                    raise ValueError('Notebook input is unavailable; your draft remains open.') from error
                if input_true(idle) and not self.native_input_pending and not self.busy:
                    return
            await asyncio.sleep(min(.02, remaining))
        raise TimeoutError('Finishing pen input. Try again after the current stroke is saved.')

    async def save_from_view(self, *, timeout=4):
        """Host Save enters the JS queue; it never manufactures an action ACK."""
        await self.flush_input(timeout=timeout)
        web, canvas = self.web, self.bridge
        if web is None or self.closed or not canvas.active:
            raise ValueError('The notebook canvas is unavailable; your draft remains open.')
        sequence = canvas.sequence + 1
        admitted = await bounded_input_result(web.evaluate_javascript("""(()=>{
            if(typeof window.notebookIdle!=='function' || !window.notebookIdle() ||
               typeof window.notebookNativeAction!=='function')return false;
            window.notebookNativeAction('save');
            return queue[0]?.op==='save';
        })()"""), timeout)
        if not input_true(admitted):
            raise ValueError('Finish the current stroke and try Save again. Your draft remains open.')
        if self.closed or self.web is not web or self.bridge is not canvas or not canvas.active:
            raise ValueError('The notebook canvas changed during Save; your draft remains open.')
        # This waits on native/JS idle only. The separately dispatched Save
        # worker is never cancelled if admission/completion remains unconfirmed.
        await self.flush_input(timeout=timeout)
        if self.closed or self.web is not web or self.bridge is not canvas or not canvas.active:
            raise ValueError('The notebook canvas changed during Save; your draft remains open.')
        return (canvas.saved_sequence == sequence and self.document is not None and not self.document.dirty
                and not self.native_input_pending and not self.busy)

    def load_progress(self, book, key, resource=None):
        draft_path = self.repository.root / key / 'base.rmdoc' if resource is None else None
        return open_notebook_progress(book, self.app.private_root, resource=resource,
                                      draft_path=draft_path, app=self.app)

    def retire_progress(self):
        if self.progress is not None:
            self.progress.flush()
            self.progress.retire()
            self.progress = None

    def open(self, book, key, *, mount=True, progress=None):
        self.retire_progress()
        if self.document is not None and self.document.book is not book:
            if self.document.recovery is not None:
                self._repository = self.document.recovery
            self.document.close()
            self.document = None
        if progress is None:
            resource = self.document.resource if self.document else None
            progress = self.load_progress(book, key, resource)
        self.progress, saved = progress
        self.key = key
        if self.document is not None:
            checkpoint = self.document.checkpoint
            checkpoint_stroke = self.document.checkpoint_stroke
        else:
            repository = self.repository
            def checkpoint(book):
                repository.save(key, book)
            def checkpoint_stroke(book, index):
                repository.append_stroke(key, book, index)
        from ..ink.native_images import capture_clipboard
        self.editor = Editor(book, checkpoint, checkpoint_stroke=checkpoint_stroke,
                             capture_clipboard=capture_clipboard(self.app))
        restore_notebook_progress(self.editor, saved)
        if mount:
            self.mount_canvas()

    async def delete_document(self):
        from features.notebooks.documents.mobile.workspace import delete_notebook
        return await delete_notebook(self)

    async def confirm_export(self):
        from services.documents.mobile_storage import confirm_export
        return await confirm_export(self.app, self.document.resource if self.document else None)

    async def prepare_save_as(self):
        return None

    async def save_as(self, prepared):
        await self.app.editor_picker().show_notebook_destination(self)

    async def copy_page_to(self, key):
        from features.notebooks.documents.mobile.workspace import panels
        from ..ink.protocol import page_appended_script
        from ..documents.source_binding import copy_page_to_draft
        source = self.editor
        target = next((panel for panel in panels(self.app).values()
                       if panel is not self and panel.key == key and panel.editor is not None and not panel.closed), None)
        if target is None:
            return await asyncio.to_thread(copy_page_to_draft, self.repository, key, source.notebook, source.index)
        if target.busy or target.editor.checkpoint_unconfirmed:
            raise ValueError('The receiving notebook has an edit or save in progress. Try again after it finishes.')
        target.busy = True
        try:
            editor, document = target.editor, target.document
            await asyncio.to_thread(editor.copy_page_from, source.notebook, source.index)
            if target.web is not None and not target.closed and target.editor is editor:
                try:
                    await target._respond(target.web, page_appended_script(editor, document),
                                          target.bridge, release_busy=False)
                except RetiredCanvas:
                    pass
                except Exception:
                    target._response_unavailable()
            return document is not None and (document.resource is not None or document.source_unavailable)
        finally:
            target.busy = False

    def transfer_panel(self):
        for child in list(self.view.children):
            self.view.remove(child)
        box = toga.Box(style=Pack(direction=COLUMN, margin=16))
        box.add(toga.Label('Copy page to notebook', style=Pack(font_size=22)))
        box.add(toga.Label('The source page stays in this notebook.'))
        status = toga.Label('')
        box.add(status)
        for key, name in self.repository.list():
            if key == self.key:
                continue
            async def transfer(widget, key=key, name=name, **kwargs):
                if self.busy:
                    return
                self.busy = True
                try:
                    file_backed = await self.copy_page_to(key)
                    status.text = (f'Page copied to the draft of {name}. Open it and save to write the copy to a file.'
                                   if file_backed else f'Page copied to {name}.')
                except Exception as error:
                    status.text = str(error)
                finally:
                    self.busy = False
            box.add(toga.Button(name, on_press=transfer, style=Pack(height=48, margin_top=8)))
        async def back(widget, **kwargs):
            if self.busy or self.closed:
                return
            self.view.remove(self.view.children[0])
            self.view.add(self.web)
            location = getattr(self.view, '_document_location_row', None)
            if location is not None:
                self.view.insert(0, location)
            await self.web.evaluate_javascript(update_script(self.state()))
        box.add(toga.Button('Back to notebook', on_press=back, style=Pack(height=48, margin_top=16)))
        self.view.add(toga.ScrollContainer(content=box, horizontal=False, style=Pack(flex=1)))

    def dispose(self):
        self.closed = True
        decision = getattr(self, 'template_decision', None)
        if decision is not None and not decision.done():
            decision.set_result(None)
        native_actions = getattr(self, 'native_actions', None)
        if native_actions is not None:
            native_actions.dispose()
        self.retire_canvas()
        self.retire_progress()
        if self.document is not None:
            self.document.close()
            self.document = None
        self.editor = None
        self._release_protection()
        release = getattr(self, 'release_document_source', None)
        if release is not None:
            release()
            self.release_document_source = None
