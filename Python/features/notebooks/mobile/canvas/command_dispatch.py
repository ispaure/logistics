"""Admit, run and acknowledge notebook canvas actions sent from the WebView's JavaScript queue."""

import asyncio
import json
from io import BytesIO

import toga
from commonUtils.ui.native.text_size import native_backend
from services.mobile_prompts import confirm as prompt_confirm, message as prompt_message

from ...ink.bridge import Bridge, RetiredCanvas
from ...ink.mobile.brush_presets import PREFERENCE as BRUSH_PRESETS, change_preset, read_presets
from ...ink.progress import PAGE_DISPLAY_WAIT, notebook_progress_state, page_display_expression, page_location
from ...ink.protocol import MODEL_COMMANDS, brush_color_script, stroke_script, ink_patch_script, update_script, validate_action
from .script_waits import NotebookResponseTimeout, bounded_input_result, input_true


class CanvasCommand:
    """Owners captured at admission, plus the response state for one JS action."""

    def __init__(self, panel, action: dict, canvas: Bridge):
        self.panel = panel
        self.action = action
        self.canvas = canvas
        self.web = panel.web
        self.editor = panel.editor
        self.progress = panel.progress
        self.position_sequence = canvas.sequence
        self.previous_page = page_location(self.editor)
        self.previous_ink = (list(self.editor.notebook.page(self.editor.index).strokes)
                             if action.get('op') == 'erase' and 'points' in action else None)
        self.error = ''
        self.ack_dispatched = False

    async def respond(self, script, *, acknowledges=False, release_busy=True):
        # Record dispatch before awaiting JavaScript: a stalled completion may
        # already have advanced the queue and admitted its next Python worker.
        if acknowledges:
            self.ack_dispatched = True
        return await self.panel._respond(self.web, script, self.canvas, release_busy=release_busy)


class CanvasCommandsMixin:
    """Panel behaviour that turns one admitted canvas action into work and one acknowledgement."""

    def navigate(self, widget, url, **kwargs):
        if self.busy or self.closed or not self.app.active_host or widget is not self.web:
            return False
        action = self.bridge.command(url)
        if action is not None:
            self.busy = True
            self.app.loop.create_task(self.perform(action, canvas=self.bridge))
        return False

    async def _respond(self, web, script, canvas, *, timeout=4, release_busy=True):
        """A response-only wait follows completed worker work, never an active write."""
        if canvas is not self.bridge or not canvas.active or self.closed or self.web is not web:
            raise RetiredCanvas()
        if release_busy:
            self.busy = False
        try:
            result = await bounded_input_result(web.evaluate_javascript(script), timeout)
        except TimeoutError as error:
            raise NotebookResponseTimeout(str(error)) from error
        if canvas is not self.bridge or not canvas.active or self.closed or self.web is not web:
            raise RetiredCanvas()
        return result

    def _native_notice(self, message):
        status = getattr(self, 'status', None)
        if status is not None:
            status.text = message
            status._reader_warning_message = message
            self.view._native_reader_status = status
            render = getattr(getattr(self.app, 'adaptive', None), 'render', None)
            if render is not None:
                render()

    def _response_unavailable(self):
        # Do not retry an ACK: JS may have executed while its completion stalled.
        self._native_notice('Could not update the notebook display. Your draft is retained; Close can save or discard it.')

    async def perform(self, action, *, canvas=None):
        canvas = canvas or self.bridge
        if canvas is not self.bridge or not canvas.active:
            return
        self.busy = True
        command = CanvasCommand(self, action, canvas)
        try:
            if await self._perform_brush_preset(command):
                return
            op = validate_action(action)
            if command.editor.notebook.large_pdf_view and op in ('save-as', 'export'):
                await command.respond(update_script(self.state(), 'Use Save for streamed PDF notebooks.'),
                                      acknowledges=True)
                return
            if await self._perform_view_command(command, op):
                return
            if await self._fence_command_input(command, op):
                return
            if await self._perform_document_action(command, op):
                return
            if op in MODEL_COMMANDS and await self._perform_editor_update(command, op):
                return
        except asyncio.CancelledError:
            if (canvas is self.bridge and canvas.active and not self.closed
                    and self.app.active_host and self.web is command.web and not command.ack_dispatched):
                try:
                    self.busy = False
                    command.ack_dispatched = True
                    message = ('Deletion interrupted. Retry Delete or use Save As.'
                               if action.get('op') == 'delete-file' else 'Action interrupted. Your notebook remains open.')
                    await asyncio.shield(bounded_input_result(
                        command.web.evaluate_javascript(update_script(self.state(), message)), 4))
                except (Exception, asyncio.CancelledError):
                    pass
            raise
        except RetiredCanvas:
            return
        except NotebookResponseTimeout:
            if canvas is not self.bridge or not canvas.active or self.closed or self.web is not command.web:
                return
            self._response_unavailable()
            if command.ack_dispatched:
                return
            # Page-preview callbacks do not acknowledge the action queue. Send
            # its one ordinary final ACK below; never duplicate an earlier ACK.
        except Exception as failure:
            command.error = str(failure)
        finally:
            # After its ACK, this action no longer owns a later queued worker.
            if canvas is self.bridge and not command.ack_dispatched:
                self.busy = False
        await self._publish_command(command)

    async def _perform_brush_preset(self, command: CanvasCommand):
        """Preset commands have their own validator and ACK payload."""
        if command.action.get('op') not in ('add-brush-preset', 'remove-brush-preset', 'update-brush-preset'):
            return False
        try:
            presets = change_preset(self.app.preferences, command.action)
            message = ''
        except (OSError, ValueError) as failure:
            presets = read_presets(self.app.preferences.values.get(BRUSH_PRESETS, '[]'))
            message = str(failure)
        raw = self.app.preferences.values.get(BRUSH_PRESETS, '[]')
        await command.respond('window.notebookBrushPresetUpdate(' + json.dumps(presets) + ', '
                              + json.dumps(message) + ')', acknowledges=True)
        self._brush_presets_sent = raw
        return True

    async def _perform_view_command(self, command: CanvasCommand, op):
        """Return true only when the view command has sent its final ACK."""
        if op in ('copy-cutout', 'clear-cutout'):
            clipboard = command.editor.capture_clipboard
            if op == 'copy-cutout':
                if self.cutout_restricted():
                    raise ValueError('Clipboard access is restricted.')
                from ...ink.native_images import decode_picture
                data = await command.canvas.wait(asyncio.to_thread(decode_picture, command.action['src']))
                clipboard.copy(data, command.action, command.editor.notebook.id)
            else:
                clipboard.clear()
            await command.respond(update_script(self.state()), acknowledges=True)
            return True
        action, editor, progress = command.action, command.editor, command.progress
        if op == 'paper-preview':
            try:
                if self.paper_preview != action['muted']:
                    self.app.preferences.save(notebook_paper_preview='true' if action['muted'] else 'false')
            except (OSError, ValueError) as failure:
                command.error = str(failure)
            preview = self.paper_preview
            await command.respond('window.notebookPaperPreviewUpdate(' + json.dumps(preview) + ', '
                                  + json.dumps(command.error) + ')', acknowledges=True)
            self._paper_preview_sent = preview
            return True
        if op == 'paper-appearance':
            previous = self.paper_appearance
            try:
                if previous != action['appearance']:
                    self.paper_appearance_preferences.save(notebook_paper_appearance=action['appearance'])
            except (OSError, ValueError) as failure:
                command.error = str(failure)
            appearance = self.paper_appearance
            if appearance != previous:
                from features.notebooks.documents.mobile.workspace import refresh_notebook_previews
                refresh_notebook_previews(self.app)
                # Boards with notebook cards redraw them on the new paper.
                from services.documents.paper_appearance import notify
                notify('notebook', appearance)
            await command.respond('window.notebookPaperAppearanceUpdate(' + json.dumps(appearance) + ', '
                                  + json.dumps(command.error) + ')', acknowledges=True)
            self._paper_appearance_sent = appearance
            return True
        if op in ('brush-color', 'brush-intensity', 'eraser-kind', 'snap-to-text', 'working-brush'):
            if op == 'brush-color':
                editor.brush_colors[action['tool']] = action['color']
            elif op == 'brush-intensity':
                editor.brush_intensities[action['tool']] = action['intensity']
            elif op == 'eraser-kind':
                editor.eraser_kind = action['kind']
            elif op == 'snap-to-text':
                editor.snap_to_text = action['enabled']
            else:
                editor.working_brush = action['brush']
            self._position_sequence = command.position_sequence
            status = None
            if progress is not None:
                observation = progress.observe(notebook_progress_state(editor))
                status = ('fenced' if observation is None else
                          await command.canvas.wait(asyncio.to_thread(progress.flush, observation)))
            setting = {'brush-color': 'brush color', 'brush-intensity': 'brush intensity',
                       'eraser-kind': 'eraser type', 'snap-to-text': 'snap-to-text setting',
                       'working-brush': 'working brush'}[op]
            await command.respond(brush_color_script(status, setting), acknowledges=True)
            return True
        if op == 'page-previews':
            previews = await command.canvas.wait(asyncio.to_thread(editor.page_previews, action['start']))
            await command.respond('window.notebookPagePreviews(' + json.dumps(previews, separators=(',', ':')) + ')')
        return False

    async def _fence_command_input(self, command: CanvasCommand, op):
        """Save/export can retry after queued ink; their ACK must preserve it."""
        if op not in {'save', 'save-as', 'export'} or not self.native_transport:
            return False
        pending = self.native_input_pending
        if not pending:
            try:
                pending = await command.canvas.wait(bounded_input_result(command.web.evaluate_javascript(
                    'queue.slice(1).some(action => action.op === "stroke" || action.op === "erase")'), 1))
            except RetiredCanvas:
                raise
            except Exception:
                pending = True
        if input_true(pending) or self.native_input_pending:
            # A non-error ack preserves queued strokes; notebookUpdate's
            # error path clears the queue and must not be used here.
            script = update_script(self.state(), '') + ";document.getElementById('status').textContent='Finishing pen input; try again.'"
            await command.respond(script, acknowledges=True)
            return True
        return False

    async def _perform_document_action(self, command: CanvasCommand, op):
        """Return true for actions that leave or already released the queue."""
        canvas, editor = command.canvas, command.editor
        if op == 'library':
            # Release the JS queue before native guards. Cancel/Keep editing
            # must leave a usable canvas, and queued ink precedes this action.
            self.busy = False
            await command.respond(update_script(self.state(), ''), acknowledges=True)
            if hasattr(self, 'session'):
                # The first ACK may already have dispatched a new worker.
                # Use the reader's guarded close and its recorded origin.
                self.app.request_reader_close(self.session.id)
            else:
                self.library()
            return True
        if op == 'document-location':
            from features.notebooks.documents.mobile.workspace import notebook_location
            window = self.view.window
            location = notebook_location(self)
            if window is not None and location:
                await canvas.wait(prompt_message(window, 'Document location', location))
        elif op == 'show-in-folder':
            self.busy = True
            from features.notebooks.documents.mobile.workspace import show_notebook_in_folder
            await canvas.wait(show_notebook_in_folder(self))
        elif op == 'delete-file':
            self.busy = True
            await canvas.wait(self.delete_document())
        elif op == 'save':
            if self.document is not None and self.document.resource is not None:
                await canvas.wait(asyncio.to_thread(self.document.save))
                canvas.saved_sequence = command.position_sequence
            else:
                await command.respond(update_script(self.state(), ''), acknowledges=True)
                picker = self.app.editor_picker()
                await canvas.wait(picker.show_notebook_destination(self))
                if getattr(self.document, 'source_unavailable', False):
                    picker.save_as_status.value = 'The original file is unavailable or changed. Choose a new location to save your retained draft.'
                return True
        elif op == 'save-as':
            prepared = await canvas.wait(self.prepare_save_as())
            await command.respond(update_script(self.state(), ''), acknowledges=True)
            await canvas.wait(self.save_as(prepared))
            return True
        elif op == 'transfer':
            if not await canvas.wait(self.confirm_export()):
                await command.respond(update_script(self.state(), 'Cancelled.'), acknowledges=True)
                return True
            self.transfer_panel()
            return True
        elif op == 'insert-photo':
            await self._insert_photo(command)
        elif op == 'export':
            if not await canvas.wait(self.confirm_export()):
                await command.respond(update_script(self.state(), 'Cancelled.'), acknowledges=True)
                return True
            from commonUtils.ui.native.documents import export_stream
            from ...remarkable.export import export_rmdoc
            data = await canvas.wait(asyncio.to_thread(export_rmdoc, editor.notebook))
            name = editor.notebook.name.replace('/', '-').replace('\\', '-') + '.rmdoc'
            saved = await canvas.wait(export_stream(self.app, name, lambda: BytesIO(data)))
            if not saved:
                command.error = 'Export cancelled. Your notebook remains open.'
        return False

    async def _insert_photo(self, command):
        from commonUtils.formats.image_headers import image_header
        from ...ink.native_images import image_source

        action, editor = command.action, command.editor
        page = editor.notebook.pages[editor.index]
        ink = editor.notebook.page(editor.index)
        if (page.id != action['page_id'] or (self.document is not None and not self.document.writable)
                or ink.warning or not any(layer == action['layer'] and visible for layer, _, visible in ink.layers)):
            raise ValueError('Choose an editable page and a visible layer before inserting a photo.')
        if editor.notebook.content.get('fileType') == 'pdf' and editor.pdf_data() is None:
            raise ValueError('Unlock the PDF before inserting a photo.')
        if getattr(command.web, '_impl', None) is not None and native_backend(command.web).startswith('toga_android.'):
            from ...ink.mobile.android_photos import choose_photo
            pending = choose_photo(self.app, action['source'])
        else:
            from ...ink.mobile.ios_photos import choose_photo
            pending = choose_photo(command.web, action['source'])
        data = await command.canvas.wait(pending)
        if (data is None or self.closed or not self.app.active_host or self.web is not command.web
                or self.editor is not editor or command.canvas is not self.bridge
                or editor.notebook.pages[editor.index] is not page):
            return
        header = image_header(data, max_bytes=1280 * 1024)
        if header.format != 'png':
            raise ValueError('The photo picker did not return a notebook PNG.')
        left, top, width, height = action['bounds']
        ratio = min(width * .72 / header.width, height * .65 / header.height)
        w, h = header.width * ratio, header.height * ratio
        x, y = left + (width - w) / 2, top + (height - h) / 2
        corners = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
        photo = dict(op='paste-image', src=image_source(data), corners=corners, layer=action['layer'])
        await command.canvas.wait(asyncio.to_thread(editor.apply, photo))

    async def _perform_editor_update(self, command: CanvasCommand, op):
        if op == 'paste-cutout' and self.cutout_restricted():
            raise ValueError('Clipboard access is restricted.')
        if op == 'delete-page':
            if not await command.canvas.wait(prompt_confirm(self.app.main_window,
                    'Delete this page?', 'This removes the current page. Undo is available.')):
                self.busy = False
                await command.respond(update_script(self.state(), ''), acknowledges=True)
                return True
        await command.canvas.wait(asyncio.to_thread(command.editor.apply, command.action))
        if hasattr(self, 'session') and op == 'rename':
            from features.notebooks.documents.mobile.workspace import notebook_title
            self.session.title = notebook_title(self)
            self.app.refresh_document_list()
            self.app.adaptive.render()
        return False

    async def _await_pdf_display(self, command, location, confirmation):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + PAGE_DISPLAY_WAIT
        while (remaining := deadline - loop.time()) > 0 and page_location(command.editor) == location:
            await asyncio.sleep(min(.05, remaining))
            try:
                displayed = await self._respond(command.web, confirmation, command.canvas,
                                                timeout=max(.05, deadline - loop.time()), release_busy=False)
            except NotebookResponseTimeout:
                return False
            if input_true(displayed):
                return True
        return False

    async def _publish_command(self, command: CanvasCommand):
        """Publish only to the admitted canvas and retain distinct failure paths."""
        canvas, web, editor = command.canvas, command.web, command.editor
        action, error, progress = command.action, command.error, command.progress
        if canvas is not self.bridge or not canvas.active:
            return
        if hasattr(self, 'session') and self.document is not None:
            self.session.dirty = self.document.dirty
            refresh = getattr(self, 'refresh_save', None)
            if refresh is not None:
                refresh()
        if not self.closed and self.app.active_host and web in self.view.children:
            try:
                updated = None
                if action['op'] == 'stroke' and not error:
                    script = stroke_script(editor, self.document)
                elif command.previous_ink is not None and not error:
                    script = ink_patch_script(editor, self.document, command.previous_ink)
                elif error and action['op'] in {'save', 'save-as', 'export'}:
                    # These operations do not mutate ink. An error ACK would
                    # clear strokes queued while their I/O was active.
                    label = 'Could not export: ' if action['op'] == 'export' else 'Save failed: '
                    message = label + error
                    self._native_notice(message)
                    status_script = 'document.getElementById("status").textContent=' + json.dumps(message)
                    if command.ack_dispatched:
                        # Save As already released its queue before the picker.
                        # Report the failure without consuming the next stroke
                        # or changing the busy state of its active worker.
                        await command.respond(status_script, release_busy=False)
                        return
                    script = update_script(self.state(), '') + ';' + status_script
                else:
                    updated = self.state()
                    script = update_script(updated, error)
                location = page_location(editor)
                page_changed = not error and location != command.previous_page
                changed = progress is not None and page_changed
                if changed:
                    confirmation = page_display_expression(location)
                    script += ';' + confirmation
                displayed = await command.respond(script, acknowledges=True)
                if changed and not input_true(displayed) and updated and updated.get('background'):
                    displayed = await self._await_pdf_display(command, location, confirmation)
                if page_changed or (not error and action['op'] == 'unlock-pdf'):
                    self.prefetch_pdf_neighbors(canvas)
                if (changed and progress is self.progress and input_true(displayed)
                        and command.position_sequence >= self._position_sequence):
                    self._position_sequence = command.position_sequence
                    observation = progress.observe(notebook_progress_state(editor, location))
                    if observation is not None:
                        status = await asyncio.to_thread(progress.flush, observation)
                        if status == 'write-failed' and not self.closed and progress is self.progress:
                            self._native_notice('Could not save the notebook page position.')
            except RetiredCanvas:
                return
            except NotebookResponseTimeout:
                if (canvas is self.bridge and canvas.active and not self.closed and self.web is web
                        and not (error and action['op'] in {'save', 'save-as', 'export'})):
                    self._response_unavailable()
            except Exception as failure:
                if action['op'] in {'save', 'save-as', 'export'}:
                    # A failed display response cannot justify dropping ink
                    # queued during I/O. Keep the native error/Close path live.
                    if not error and not self.closed and self.web is web:
                        self._response_unavailable()
                    return
                if not self.closed and self.web is web:
                    if self.document is not None and self.document.recovery is None:
                        self.retire_canvas()
                        for child in list(self.view.children):
                            self.view.remove(child)
                        self.status = toga.Label('Notebook draft retained. Reopen the canvas to resume: ' + str(failure))
                        self.view.add(self.status)
                        self.view.add(toga.Button('Resume notebook', on_press=lambda widget, **kw: self.open_resource(self.document)))
                    else:
                        self.library()
                        self.status.text = 'Notebook saved. Reopen it to resume: ' + str(failure)
