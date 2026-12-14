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
from services.documents import status_text
from commonUtils.runtime.operations import drain_worker
from ...better_canvas.pens import PreferencePens
from ...config.app_settings import PEN_POINTS
from ..runtime import canvas_snapshot, editor_options, query, save_canvas, serialize, slow_request
from ..surface import canvas_html, script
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

    def __init__(self, browser, result):
        self.browser, self.resource, self.path = browser, result.resource, result.path
        self.snapshot, self.source = result.snapshot, result.rendered
        self.closed = self.busy = self.ready = self.dirty = self.quiet = False
        self.worker = self.focus_member = None
        # The latest rail and Home insets; the page applies them once it has loaded.
        self.edges = None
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
        self.view = toga.Box(children=[self.web], style=Pack(flex=1))
        # iOS draws the board beneath a side rail and the Home indicator.
        self.view._edge_canvas_embedded = True
        self.view._edge_insets = self.edge_insets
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
        self.edges = (insets[0], insets[1], insets[3])
        if not self.closed and self.ready:
            self.browser.host.loop.create_task(self.web.evaluate_javascript(self.edge_script()))

    def edge_script(self):
        left, right, bottom = self.edges or (0, 0, 0)
        return ("(r=>{r.setProperty('--edge-left','%dpx');r.setProperty('--edge-right','%dpx');"
                "r.setProperty('--edge-bottom','%dpx')})(document.documentElement.style)" % (left, right, bottom))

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

    def canvas_commands(self):
        """Note actions entries: the same board commands as the desktop menus."""
        def run(name, value=None):
            async def command(widget=None, **kwargs):
                if self.active() and self.ready:
                    await self.call("command", name, value)
            return command
        board = getattr(self.snapshot, "container", False)
        writable = self.browser.library.writable
        actions = [("Fit canvas", run("fit")), ("Jump to card…", run("jump"))]
        if writable:
            actions[:0] = [("Add card…", run("add"))]
            if board:
                actions[1:1] = [("Draw", run("draw")), ("Import files into board…", run("import")),
                                ("Move selected to library…", run("promote"))]
                # A pen draws by default; this device can use it like a finger instead.
                pointing = self.pen_points()
                actions.append(("Use pen to draw" if pointing else "Use pen to point and pan",
                                self.toggle_pen_points))
        return actions

    def pen_points(self):
        """Whether this device uses the pen as a pointer on boards, rather than to draw."""
        preferences = self.browser.host.preferences()
        return bool(preferences is not None and preferences.values.get(PEN_POINTS) is True)

    async def toggle_pen_points(self, widget=None, **kwargs):
        preferences = self.browser.host.preferences()
        if preferences is None or not self.active():
            return
        pointing = not self.pen_points()
        preferences.save(**{PEN_POINTS: pointing})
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
                if self.edges is not None:
                    # The tool row first fits and centres beside the rail.
                    await self.web.evaluate_javascript(self.edge_script())
                ok = await self.call("start", self.source.projection(),
                                     self.browser.library.writable, self.token, True, options)
            except (OSError, ValueError, RuntimeError):
                ok = False
            if self.active():
                self.ready = bool(ok)
                if self.ready:
                    self.attach_pencil()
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
        if dirty:
            from ...document.mobile.autosave import mark_edited
            mark_edited(self)
        self.dirty, self.quiet = dirty, bool(dirty and quiet)
        if self.active() and self.browser.embedded is self:
            self.browser.notice.text = status_text.UNSAVED if dirty and not self.quiet else ""
            if self.browser.session is not None:
                self.browser.session.dirty = dirty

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
