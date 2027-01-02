"""Mount, refresh and retire the notebook panel's canvas WebView with its native pen and Pencil attachments."""

import asyncio
import logging
from pathlib import Path

from commonUtils.ui.native.inline_html import set_inline_html
from commonUtils.ui.native.keyboard import native_value
from commonUtils.ui.native.text_size import native_backend
from toga.style import Pack

from ...ink.bridge import Bridge
from ...ink.mobile.brush_presets import PREFERENCE as BRUSH_PRESETS
from ...ink.mobile.surface import mobile_editor_html
from .presentation_sync import CanvasPresentationUpdate
from .script_waits import bounded_input_result, input_true


_STARTUP_WAIT = 8
_CANVAS_DOM_READY = "document.readyState === 'complete' && typeof window.notebookIdle === 'function'"


def cancel_startup_check(panel):
    task = getattr(panel, '_canvas_startup', None)
    panel._canvas_startup = None
    if task is not None and task is not asyncio.current_task(loop=task.get_loop()):
        task.cancel()


class CanvasLifecycleMixin:
    """Panel behaviour that owns the canvas WebView from mounting to retirement."""

    def mount_canvas(self, *, retry_startup=True):
        self.retire_canvas()
        self.bridge = Bridge()
        self._position_sequence = -1
        from services.documents.mobile_views import document_webview
        resource = self.document.resource if self.document else None
        self.web = document_webview(resource, on_navigation_starting=self.navigate,
                                    on_webview_load=self.canvas_loaded, style=Pack(flex=1))
        web = self.web
        ios = native_backend(web).startswith('toga_iOS.')
        web._on_content_terminated = lambda: self.canvas_terminated(web)
        if ios:
            # The host reserves system/header clearance. A second WK inset
            # moves the canvas and breaks window-to-DOM pen coordinates.
            self.web._impl.native.scrollView.contentInsetAdjustmentBehavior = 2  # never
            self.view._notebook_canvas = self.web
            from .ios_messages import attach
            self._ios_canvas_messages = attach(web, self.navigate)
        self._viewport_insets_sent = None
        self._fold_subscription = self.app.presentation.register_layout(('notebook-fold', id(self)), self,
            lambda owner, frame: owner.refresh_fold())
        self._fold_signature = ()
        self._canvas_ready = False
        if native_backend(self.web).startswith('toga_android.'):
            from java import jclass
            self.boox_refresh = jclass('io.github.ispaure.logistics.notebooks.BooxRefresh').attach(self.web._impl.native)
            self.pen_input = jclass('io.github.ispaure.logistics.notebooks.NotebookInput').attach(
                self.web._impl.native, self.boox_refresh)
        from ...ink.mobile.pencil.hover import attach
        self.pencil_hover = attach(self.web)
        # Apple Pencil double-tap and squeeze follow Settings › Apple Pencil.
        from features.notebooks.ink.mobile.pencil.actions import attach as attach_pencil_actions
        self.pencil_actions = attach_pencil_actions(self.web, "window.notebookPencilAction")
        location = getattr(self.view, '_document_location_row', None)
        restore_location = location is not None and location.parent is self.view
        header = getattr(self.view, '_document_title_header', None)
        for child in list(self.view.children):
            if child is not header:
                self.view.remove(child)
        self.view.add(self.web)
        if restore_location:
            self.view.insert(0, location)
        self.refresh_native_canvas_layout()
        if ios:
            from ...ink.mobile.pencil.native_pen import attach as attach_native_pen
            self.pen_input = attach_native_pen(self.web, window=self.app.main_window._impl.native,
                window_owner=self.app.main_window)
            if self.pen_input is not None:
                self.pen_input.start_reporting(self.app.loop, Path(self.app.private_root) / 'notebook-input-diagnostics.json')
            if self.pen_input is None:
                # The compiled producer never installs a Python contact observer.
                # Ordinary DOM fallback retains its existing paired diagnostics.
                from ...ink.mobile.pencil.hover import attach_diagnostics
                self.pencil_input_trace = attach_diagnostics(self.web, self.app.loop,
                    Path(self.app.private_root) / 'notebook-input-diagnostics.json')
        self._brush_presets_sent = self.app.preferences.values.get(BRUSH_PRESETS, '[]')
        self._paper_preview_sent = self.paper_preview
        state = self.state()
        self._title_layout_sent = state['notebook_title_layout']
        self._paper_appearance_sent = state['paper_appearance']
        set_inline_html(self.web, 'https://logistics.invalid/notebooks/', mobile_editor_html(
            state, self.bridge.url, stylesheet=self.app.presentation.css_variables(),
            paper_preview=self._paper_preview_sent))
        if ios and retry_startup and not self._canvas_ready:
            self._canvas_startup = self.app.loop.create_task(self.check_canvas_startup(web))

    async def check_canvas_startup(self, web):
        """Recover a visible iOS canvas that never finished its first load."""
        def waiting():
            return (self.web is web and not self.closed and not self._canvas_ready
                    and self.app.active_host and web.parent is self.view
                    and not getattr(web, 'private_closed', False)
                    and native_value(web._impl.native.window) is not None)

        try:
            await asyncio.sleep(_STARTUP_WAIT)
            if not waiting():
                return
            try:
                ready = input_true(await bounded_input_result(web.evaluate_javascript(_CANVAS_DOM_READY), 2))
            except (TimeoutError, ValueError, RuntimeError):
                ready = False
            if not waiting():
                return
            if ready:
                await self.canvas_loaded(web)
            elif not self.busy and not self.native_input_pending and self.bridge.sequence == 0:
                logging.getLogger(__name__).warning('Notebook canvas startup stalled; replacing its WebView.')
                self.mount_canvas(retry_startup=False)
        finally:
            if getattr(self, '_canvas_startup', None) is asyncio.current_task():
                self._canvas_startup = None

    def canvas_terminated(self, web):
        """Rebuild the canvas from the open notebook after iOS ended its page."""
        if self.closed or self.editor is None or self.web is not web:
            return

        async def remount():
            # Strokes are checkpointed by the editor; wait out any save first.
            while self.busy and not self.closed and self.web is web:
                await asyncio.sleep(.1)
            if (not self.closed and self.editor is not None and self.web is web
                    and web.parent is self.view and self.app.active_host):
                self.mount_canvas()

        self.app.loop.create_task(remount())

    async def canvas_loaded(self, widget=None, **kwargs):
        if widget is not self.web:
            return
        if (native_backend(widget).startswith('toga_iOS.')
                and str(native_value(widget._impl.native.URL)) == 'about:blank'):
            return
        cancel_startup_check(self)
        self._canvas_ready = True
        self._fold_signature = ()
        if getattr(self, 'native_drawing_tools', None) is not None:
            self.app.adaptive.render()
        self.refresh_fold()
        self.prefetch_pdf_neighbors(self.bridge)

    def prefetch_pdf_neighbors(self, canvas):
        editor = self.editor
        if (not canvas.active or not self.app.active_host or editor is None or
                editor.notebook.content.get('fileType') != 'pdf'):
            return
        previous = getattr(self, '_pdf_prefetch', None)
        if previous is not None and not previous.done():
            return
        start = editor.index

        async def prefetch():
            try:
                for index in (start + 1, start - 1, start + 2):
                    if not canvas.active or not self.app.active_host or self.editor is not editor or editor.index != start:
                        break
                    key = editor.background_key(index)
                    if key is None or editor.cached_background(key) is not None:
                        continue
                    try:
                        image = await asyncio.to_thread(editor.render_background, key)
                    except Exception:
                        # An optional warmup failure must not interrupt editing.
                        continue
                    if (not canvas.active or not self.app.active_host or self.editor is not editor or
                            editor.index != start or key != editor.background_key(index)):
                        break
                    editor.cache_background(key, image, keep=editor.background_key(start))
            finally:
                self._pdf_prefetch = None
                if self.web is not None and self.editor is not None and (
                        self.editor is not editor or editor.index != start or self.bridge is not canvas):
                    self.prefetch_pdf_neighbors(self.bridge)

        self._pdf_prefetch = self.app.loop.create_task(prefetch())

    def refresh_native_canvas_layout(self):
        # Canvas mounting can follow the native container's last layout pass.
        if getattr(self.view, '_notebook_canvas', None) is not None:
            try:
                self.app.presentation.refresh_notebook_layout(self.view)
            except Exception:
                # Host edge and rail placement only adjusts the canvas. A failure
                # there must not stop the page from loading: mounting used to end
                # before the editor HTML was set, leaving a blank page.
                logging.getLogger(__name__).exception('Notebook canvas layout refresh failed')

    def refresh_fold(self):
        if self.web is None or not getattr(self, '_canvas_ready', False):
            return
        if getattr(self, '_fold_pending', None) is not None:
            self._fold_refresh_requested = True
            return
        self._fold_refresh_requested = False
        update = CanvasPresentationUpdate(self)
        self._fold_pending = self.app.loop.create_task(update.run())

    def retire_canvas(self):
        cancel_startup_check(self)
        tools = getattr(self, 'native_drawing_tools', None)
        if tools is not None:
            tools.close()
        reset_layout = getattr(getattr(self.app, 'presentation', None), 'reset_reader_layout', None)
        if reset_layout is not None:
            reset_layout(self.view)
        self._portrait_band_query = None
        self._portrait_css_enabled = False
        self._canvas_ready = False
        subscription = getattr(self, '_fold_subscription', None)
        if subscription is not None:
            subscription.dispose()
            self._fold_subscription = None
        pending = getattr(self, '_fold_pending', None)
        if pending is not None:
            pending.cancel()
            self._fold_pending = None
        bridge = getattr(self, 'bridge', None)
        if bridge is not None:
            bridge.retire()
        messages = getattr(self, '_ios_canvas_messages', None)
        if messages is not None:
            messages()
            self._ios_canvas_messages = None
        self.busy = False
        if self.pencil_input_trace is not None:
            self.pencil_input_trace.close()
            self.pencil_input_trace = None
        if self.pencil_hover is not None:
            self.pencil_hover.close()
            self.pencil_hover = None
        if self.pencil_actions is not None:
            self.pencil_actions.close()
            self.pencil_actions = None
        if self.pen_input is not None:
            self.pen_input.close()
            self.pen_input = None
        if self.boox_refresh is not None:
            self.boox_refresh.close()
            self.boox_refresh = None
        web = getattr(self, 'web', None)
        if web is not None:
            if getattr(self.view, '_notebook_canvas', None) is web:
                self.app.presentation.clear_notebook_rail(web)
                self.view._notebook_canvas = None
                self.view._notebook_viewport_insets = (0, 0, 0)
            web.on_navigation_starting = None
            if web.parent is not None:
                web.parent.remove(web)
            from services.documents.mobile_views import retire_webview
            retire_webview(web)
        self.web = None
