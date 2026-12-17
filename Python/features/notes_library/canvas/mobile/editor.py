"""Embedded, credential-scoped JSON Canvas for mobile Notes Library."""

import asyncio
import json
import posixpath
from threading import Event
from uuid import uuid4

import toga
from toga.style import Pack
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.ui.native.inline_html import set_inline_html
from services.documents.mobile_views import retire_webview
from services.documents.storage import DocumentResource
from commonUtils.runtime.operations import drain_worker
from ...better_canvas.pens import PreferencePens
from ...config.app_settings import PEN_POINTS
from ..runtime import canvas_snapshot, editor_options, import_attachment, query, save_canvas, serialize, slow_request
from ..surface import board_file_actions, canvas_html, script
from ..json_canvas import CanvasSource
from ...core.documents import MAX_NOTE, document_limit
from ...core.preparation import PreparedDocument
from ...document.mobile.preparation import read_prepared


# Preference: the pen points and pans on boards, as a finger does, instead of drawing.


def pencil_only_drawing(web):
    """Whether "Only Draw with Apple Pencil" is on (Settings › Apple Pencil).

    UIKit reports it from iOS 14 on every iOS device: iPad and iPhone Duo pair
    a Pencil, and devices without one read false. Android has no such setting,
    so fingers may draw there once Draw is chosen.
    """
    from commonUtils.ui.native.text_size import native_backend
    if not native_backend(web).startswith("toga_iOS."):
        return False
    try:
        from ctypes import c_bool
        from rubicon.objc import ObjCClass, SEL, send_message
        interaction = ObjCClass("UIPencilInteraction")
        if not interaction.respondsToSelector_(SEL("prefersPencilOnlyDrawing")):
            return False
        return bool(send_message(interaction, "prefersPencilOnlyDrawing", restype=c_bool, argtypes=[]))
    except (ImportError, NameError, AttributeError, OSError):
        return False


class LibraryCanvas:
    kind = "canvas"
    owns_document_swipes = True
    canvas_viewport = None
    canvas_clip_left = 0
    canvas_paint_left = 0

    def __init__(self, browser, result):
        self.browser, self.resource, self.path = browser, result.resource, result.path
        self.snapshot, self.source = result.snapshot, result.rendered
        self.closed = self.busy = self.ready = self.dirty = self.quiet = False
        self.worker = self.focus_member = None
        # The latest rail and Home insets; the page applies them once it has loaded.
        self.edges = None
        self.rail_opaque = False
        self.token = uuid4().hex
        self.base = "https://canvas.invalid/" + self.token + "/"
        self.serial = asyncio.Lock()
        # Slow Bases cards answer in their own lane, so pictures never wait.
        self.slow_serial = asyncio.Lock()
        self.slow_keys = set()
        self.web = browser.access.webview(
            max_bytes=MAX_NOTE,
            style=Pack(flex=1),
            on_webview_load=self.loaded,
            on_navigation_starting=self.navigate,
        )
        # Canvas dialogs and in-place edits already provide their own Close and Done.
        self.web._hide_form_accessory = True
        self.view = toga.Box(style=Pack(flex=1))
        if type(self.view._impl).__module__.startswith('toga_iOS.'):
            body = toga.Box(children=[self.web], style=Pack(flex=1))
            self.canvas_viewport = toga.ScrollContainer(content=body, horizontal=True, vertical=False,
                                                       style=Pack(flex=1))
            native = self.canvas_viewport._impl.native
            native.scrollEnabled = False
            native.delaysContentTouches = False
            native.canCancelContentTouches = False
            native.showsHorizontalScrollIndicator = False
            native.contentInsetAdjustmentBehavior = 2  # Never use automatic safe-area insets.
        self.view.add(self.canvas_viewport or self.web)
        # iOS draws the board beneath a side rail and the Home indicator.
        self.view._edge_canvas_embedded = True
        self.view._edge_insets = self.edge_insets
        register = getattr(browser.host.presentation, 'register_layout', None)
        self.layout_subscription = register(self.token, self, LibraryCanvas._layout_changed) if register else None
        try:
            # E-ink screens show the board's loading ring standing still.
            from services.appearance_palette import eink_enabled
            still = ".spinner{animation:none!important}" if eink_enabled() else ""
            set_inline_html(self.web, self.base, canvas_html(browser.host.presentation.css_variables() + still))
        except BaseException:
            self.dispose()
            raise
        # Notebook and PDF cards draw their pages with the app-wide paper choices.
        from services.documents.paper_appearance import watch
        watch(self)

    def paper_appearances(self):
        from services.documents.paper_appearance import mobile_appearances
        return mobile_appearances(self.browser.host.preferences())

    def paper_changed(self, kind, value):
        async def send():
            try:
                await self.call("setPaper", self.paper_appearances())
            except ValueError:
                pass  # A board that is closing redraws with the saved choices when it reopens.

        if not self.closed and self.ready:
            self.browser.host.loop.create_task(send())

    def edge_insets(self, insets):
        """Keep the board's bars clear of the rail it now extends beneath.

        The board draws under the iPhone Duo's side rail only for looks, so its
        tool row centres in the width beside the rail. Layout usually reports the
        insets before the board's page has loaded; a script sent then would reach
        the placeholder page, so the page receives them when the board starts."""
        self.rail_opaque = insets[6]
        self._set_control_insets((insets[0], insets[1], insets[3], self.rail_opaque))

    def _layout_changed(self, frame=None):
        measure = getattr(self.browser.host.presentation, 'document_control_insets', None)
        if self.closed:
            return
        self.layout_canvas_viewport()
        region = self.canvas_viewport or self.web
        if measure is not None and (insets := measure(region)) is not None:
            self._set_control_insets((*insets, self.rail_opaque))

    def layout_canvas_viewport(self):
        viewport = self.canvas_viewport
        if viewport is None:
            return
        native = viewport._impl.native
        width = float(native.bounds.size.width)
        if width <= 0 or native.window is None:
            return
        # The viewport follows the article. Its document counter-scrolls by the
        # same amount, so only the clipping edge moves over the board.
        from rubicon.objc import NSMakePoint
        split = self.browser.sidebar
        left = max(0, float(native.frame.origin.x - split.view._impl.native.frame.origin.x)) if split.expanded else 0
        if viewport.content.style.width != width + left:
            viewport.content.style.width = width + left
        viewport.content.refresh()
        if abs(native.contentOffset.x - left) > .01:
            native.setContentOffset(NSMakePoint(left, 0), animated=False)
        native.layoutIfNeeded()
        if self.canvas_clip_left != left:
            self.canvas_clip_left = left
            self.canvas_paint_left = min(self.canvas_paint_left, left)
            self._set_control_insets(self.edges)

    def finish_canvas_split(self):
        if self.closed:
            return
        self.canvas_paint_left = self.canvas_clip_left
        self._set_control_insets(self.edges)

    def attached(self):
        """Refresh after the newly mounted WebView has a native window and frame."""
        self.browser.host.loop.call_soon(self._layout_changed)

    def _set_control_insets(self, insets):
        if insets is None:
            return
        if self.canvas_clip_left or self.canvas_paint_left:
            insets = (*insets[:4], self.canvas_clip_left, self.canvas_paint_left)
        else:
            insets = insets[:4]
        if self.edges == insets:
            return
        self.edges = insets
        if not self.closed and self.ready:
            self.browser.host.loop.create_task(self.apply_control_insets())

    async def apply_control_insets(self):
        try:
            await self.call('setControlInsets', *self.edges)
        except ValueError:
            pass  # A retired WebView has no remaining toolbar to lay out.

    @classmethod
    async def open(cls, browser, path):
        epoch = browser.epoch

        def cancelled():
            return not browser.valid() or browser.epoch != epoch

        def read():
            result = PreparedDocument(path, cls.kind)
            try:
                result.resource = DocumentResource(
                    browser.provider, path, max_bytes=document_limit(path)
                )
                data = result.resource.read(cancelled=cancelled)
                result.snapshot = canvas_snapshot(data, browser.provider.root / path)
                result.rendered = CanvasSource(result.snapshot.text)
                return result
            except BaseException:
                result.close()
                raise

        result = await read_prepared(read)
        try:
            if cancelled():
                raise ValueError("Notes Library closed.")
            return cls(browser, result)
        except BaseException:
            result.close()
            raise

    def active(self):
        return not self.closed and self.browser.valid()

    def document_actions(self):
        from services.editor_controls import Control
        def run(name, value=None):
            async def command(widget=None, **kwargs):
                if self.active() and self.ready:
                    await self.call("command", name, value)
            return command
        board = getattr(self.snapshot, "container", False)
        writable = self.browser.library.writable
        actions = [Control('fit', 'Fit Canvas', run=run('fit')),
                   Control('jump', 'Jump to Card…', run=run('jump'))]
        if writable and board:
            actions[:0] = [Control('draw', 'Draw', run=run('draw')), *board_file_actions(run)]
            # A pen draws by default; this device can use it like a finger instead.
            pointing = self.pen_points()
            actions.append(Control('pen-pointer', 'Use pen to draw' if pointing else 'Use pen to point and pan',
                                   run=self.toggle_pen_points))
        return actions

    def pen_points(self):
        """Whether this device uses the pen as a pointer on boards, rather than to draw."""
        preferences = self.browser.host.preferences()
        return preferences is not None and preferences.values.get(PEN_POINTS) == 'true'

    async def toggle_pen_points(self, widget=None, **kwargs):
        preferences = self.browser.host.preferences()
        if preferences is None or not self.active():
            return
        pointing = not self.pen_points()
        preferences.save(**{PEN_POINTS: 'true' if pointing else 'false'})
        if self.ready:
            await self.call("command", "penPoints", pointing)
        self.browser.refresh_reader_actions()

    def loaded(self, widget=None, url=None, **kwargs):
        if self.active() and not self.ready and url != "about:blank":
            self.browser.host.loop.create_task(self.start_board())

    def pens(self):
        """Saved board pens, kept in the app preferences when the host has them."""
        preferences = self.browser.host.preferences()
        return PreferencePens(preferences) if preferences is not None else None

    async def start_board(self):
        # WebKit can finish the placeholder page while the actual inline
        # document is loading. Keep the subsequent completion in the queue.
        async with self.serial:
            if not self.active() or self.ready:
                return
            try:
                options = editor_options(self.snapshot, self.browser.library, self.path)
                # A Better Canvas board brings its own pens; others use this device's.
                if "pens" not in options:
                    pens = self.pens()
                    options["pens"] = pens.load() if pens else []
                options["paper"] = self.paper_appearances()
                # E-ink screens show loading cards with a still placeholder.
                from services.appearance_palette import eink_enabled
                options["still"] = eink_enabled()
                # Fingers never draw when iPadOS asks for Apple Pencil-only drawing.
                options["pencilOnly"] = pencil_only_drawing(self.web)
                options["penPoints"] = self.pen_points()
                # iPhone Duo's stylus reports no usable pressure, as in notebooks.
                duo = getattr(self.browser.host.presentation, "is_iphone_duo", None)
                options["constantPenPressure"] = bool(duo and duo())
                # Save is the system bar's checkmark here (NotesLibraryBrowser.refresh_save),
                # as for every library document, so the page draws none of its own.
                options["showSave"] = False
                self._layout_changed()
                self.finish_canvas_split()
                if self.edges is not None:
                    options['controlInsets'] = self.edges
                ok = await self.call("start", self.source.projection(),
                                     self.browser.library.writable, self.token, True, options)
            except (OSError, ValueError, RuntimeError):
                ok = False
            if self.active():
                self.ready = bool(ok)
                if self.ready:
                    self.attach_pencil()
                    self.attached()
                if not self.ready:
                    self.browser.notice.text = "Canvas could not load."
                elif self.browser.notice.text == "Canvas could not load.":
                    self.browser.notice.text = ""
                member, self.focus_member = self.focus_member, None
                if self.ready and member:
                    try:
                        await self.call("focusMember", member)
                    except ValueError as error:
                        self.browser.notice.text = str(error)

    def show_member(self, member):
        """Select the card showing a note or file stored in this board (chosen in Files)."""
        if not self.ready:
            self.focus_member = member
            return

        async def focus():
            try:
                await self.call("focusMember", member)
            except ValueError as error:
                if self.active():
                    self.browser.notice.text = str(error)
        self.browser.host.loop.create_task(focus())

    async def edit_embedded(self, name):
        """Open a notebook stored in this board in place of the board.

        It saves into its own member of the board package; Back returns here.
        """
        if not getattr(self.snapshot, "container", False) or not name.lower().endswith(".rmdoc"):
            return
        if name not in self.snapshot.archive.members:
            self.browser.notice.text = "Save the board first, then edit this notebook."
            return
        await self.browser.open_note(self.path + "/" + name)

    async def call(self, name, *args):
        if self.active():
            try:
                return await asyncio.wait_for(
                    self.web.evaluate_javascript(script(name, *args)), 6
                )
            except (TimeoutError, RuntimeError) as error:
                raise ValueError("Canvas input is unavailable.") from error

    def navigate(self, widget, url, **kwargs):
        if self.active() and url == self.base + "action":
            self.browser.host.loop.create_task(self.drain())
        return False

    @property
    def autosave_on_leave(self):
        # Page turns alone save without asking, wherever the board is stored.
        return self.dirty and self.quiet

    def mark(self, dirty, quiet=False):
        self.dirty, self.quiet = dirty, bool(dirty and quiet)
        if self.active() and self.browser.embedded is self:
            if self.browser.session is not None:
                self.browser.session.dirty = dirty
            from ...document.mobile.autosave import mark_edited, refresh_save
            if dirty:
                mark_edited(self)
            else:
                self.browser.notice.text = ""
                refresh_save(self.browser)

    async def drain(self):
        async with self.serial:
            if not self.active():
                return
            try:
                requests = json.loads(await self.call("drain") or "[]")
                for request in requests:
                    if not self.active() or self.browser.embedded is not self:
                        return
                    op = request["op"]
                    if op == "state":
                        self.mark(bool(request["dirty"]), request.get("quiet"))
                    elif op == "save":
                        await self.save()
                    elif op == "editEmbedded":
                        await self.edit_embedded(str(request.get("name", "")))
                    elif op == "pickAttachment":
                        await self.pick_attachment(request)
                    elif op == "pickVaultFile":
                        await self.pick_vault_file(request)
                    elif op == "pencilOnly":
                        # The page asks again on returning from the background,
                        # where Settings may have changed the Apple Pencil choice.
                        await self.call("setPencilOnly", pencil_only_drawing(self.web))
                    elif slow_request(request):
                        # The page asks again after 15 seconds; one query is enough.
                        if request.get("key") not in self.slow_keys:
                            self.slow_keys.add(request.get("key"))
                            asyncio.ensure_future(self.answer_slow(request))
                    elif not await self.answer(request):
                        return
            except (OSError, ValueError, OperationCancelled) as error:
                if self.active():
                    self.browser.notice.text = str(error)

    async def pick_attachment(self, request):
        target = request.get("target")
        if target not in (None, "background", "file"):
            return
        serial = request.get("serial")
        action, args = "pickedAttachment", (serial, "", False, "")
        try:
            picker = self.browser.host.pick_attachment
            if picker is None:
                raise ValueError("The device file picker is unavailable.")
            images_only = target == "background"
            selected = await picker(title="Choose a background image" if images_only else "Choose a file",
                                    images_only=images_only)
            if selected is not None and self.active() and self.browser.embedded is self:
                action, args = await asyncio.to_thread(
                    import_attachment, self.browser.library, self.path, self.snapshot, request,
                    lambda: not self.active(), selected=selected)
            elif target is None:
                return
        except (OSError, RuntimeError, ValueError) as error:
            if target is None:
                action, args = "tell", (str(error),)
            else:
                args = (serial, "", False, str(error))
        await self.apply_answer(action, args)

    async def pick_vault_file(self, request):
        from pathlib import PurePosixPath
        from services.documents.raster.pipeline import IMAGE_EXTENSIONS
        from ...file_commands.mobile.destination import choose_library_file
        from ...files.drops import root_relative_path

        def current():
            return self.active() and self.browser.embedded is self

        library = self.browser.library
        images_only = bool(request.get("imagesOnly"))
        start = root_relative_path(library.root, posixpath.dirname(self.path))
        initial = request.get("initial")
        if isinstance(initial, str) and initial:
            try:
                parent = posixpath.dirname(initial)
                entry = await asyncio.to_thread(library.entry, library.contained(posixpath.join(library.root, parent)))
                if entry['directory']:
                    start = parent
            except (OSError, ValueError):
                pass
        try:
            path = await choose_library_file(self.browser, title="Library images" if images_only else "Library files",
                primary="Use image" if images_only else "Use file", start=start, current=current,
                eligible=lambda path: not images_only or PurePosixPath(path).suffix.lower() in IMAGE_EXTENSIONS)
        except (OSError, RuntimeError, ValueError) as error:
            path = None
            if current():
                await self.browser.host.show_error("Could not open file picker", str(error))
        if current():
            await self.call("vaultFilePicked", request.get("serial"), root_relative_path(library.root, path) if path else "")

    async def answer(self, request):
        """Run one request and apply its result; False once the board is gone."""
        action, args = await asyncio.to_thread(
            query,
            self.browser.library,
            self.path,
            request,
            visible=self.browser.host.folder_visible,
            cancelled=lambda: not self.active(),
            snapshot=self.snapshot,
        )
        return await self.apply_answer(action, args)

    async def apply_answer(self, action, args):
        if not self.active() or self.browser.embedded is not self:
            return False
        if action == "open":
            await self.browser.open_note(args[0], fragment=args[1])
        elif action == "url":
            self.browser.host.open_external(args[0])
        elif action == "pens":
            pens = self.pens()
            if pens:
                pens.save(args[0])
        else:
            await self.call(action, *args)
            if action in ("promoted", "boardCreated"):
                self.browser.refresh_library_indexes(
                    posixpath.join(self.browser.library.root, args[1]))
            elif action == "pickedAttachment" and args[1] and not args[2]:
                self.browser.refresh_library_indexes(posixpath.join(self.browser.library.root, args[1]))
            elif action == "linked":
                self.browser.refresh_library_indexes(posixpath.join(self.browser.library.root, args[0]))
        return True

    async def answer_slow(self, request):
        try:
            async with self.slow_serial:
                if self.active() and self.browser.embedded is self:
                    await self.answer(request)
        except (OSError, ValueError, OperationCancelled) as error:
            if self.active():
                self.browser.notice.text = str(error)
        finally:
            self.slow_keys.discard(request.get("key"))

    async def flush(self):
        if self.active() and self.ready:
            state = await self.call("state")
            if self.active():
                if not state:
                    raise ValueError("Canvas input is unavailable.")
                state = json.loads(state)
                self.mark(bool(state["dirty"]), state.get("quiet"))

    async def save(self, widget=None, **kwargs):
        if (
            self.busy
            or not self.active()
            or not self.ready
            or not self.browser.library.writable
        ):
            return False
        self.busy = True
        cancel = Event()
        try:
            raw = await self.call("snapshot")
            if not self.active():
                return False
            source, snapshot, resource = self.source, self.snapshot, self.resource

            def write():
                data, version = serialize(source, snapshot, raw)
                data = save_canvas(resource, snapshot, data,
                                   cancelled=lambda: cancel.is_set() or not self.active())
                return canvas_snapshot(data, snapshot.path, previous=snapshot), version

            worker = self.worker = asyncio.create_task(asyncio.to_thread(write))
            try:
                updated, version = await asyncio.shield(worker)
            except asyncio.CancelledError:
                cancel.set()
                await drain_worker(worker)
                if self.active() and not worker.cancelled() and not worker.exception():
                    self.snapshot, version = worker.result()
                    await self.call("didSave", version)
                    self.browser.refresh_library_indexes(self.path)
                    await self.flush()
                raise
            if not self.active():
                return False
            self.snapshot = updated
            await self.call("didSave", version)
            self.browser.refresh_library_indexes(self.path)
            await self.flush()
            return not self.dirty
        except (ValueError, OSError, OperationCancelled) as error:
            if self.active():
                self.browser.notice.text = str(error)
            return False
        finally:
            self.worker = None
            self.busy = False
            if self.closed:
                self.resource.close()

    def attach_pencil(self):
        """Pencil double-tap, squeeze and hover (for palm rejection) on iOS."""
        if getattr(self, "pencil", None) is not None:
            return
        from features.notebooks.ink.mobile.pencil.actions import attach
        owners = []
        for make in (lambda web: attach(web, "window.board?.pencilAction"), self.pencil_hover):
            try:
                owners.append(make(self.web))
            except Exception:  # noqa: BLE001 - optional Pencil extras never stop a board
                import logging
                logging.getLogger(__name__).debug("Board Pencil input unavailable", exc_info=True)
        self.pencil = tuple(owners)

    @staticmethod
    def pencil_hover(web):
        # The notebook's Pencil-only UIKit hover recognizer (iPad).
        from features.notebooks.ink.mobile.pencil.hover import attach
        return attach(web)

    def detach_pencil(self):
        for owner in getattr(self, "pencil", None) or ():
            if owner is not None:
                owner.close()
        self.pencil = None

    def dispose(self):
        if self.layout_subscription is not None:
            self.layout_subscription.dispose()
            self.layout_subscription = None
        if self.closed:
            return
        self.closed = True
        self.detach_pencil()
        self.dirty = self.ready = self.quiet = False
        retire_webview(self.web)
        self.view.clear()
        self.source = self.snapshot = None
        if self.worker is None:
            self.resource.close()
