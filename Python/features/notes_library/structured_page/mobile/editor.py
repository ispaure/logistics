"""A document edited in a local web page inside the guarded Notes document pane.

Subclasses set ``kind``, ``content_url``, ``namespace``, ``max_bytes`` and the
``unavailable`` message, and supply ``create_session``, ``surface`` and ``run``.
"""

import asyncio
from uuid import uuid4

from toga.style import Pack
from commonUtils.persistence.text import decode_bytes
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.ui.native.inline_html import set_inline_html
from commonUtils.ui.native.text_size import native_backend
from services.documents.mobile_views import retire_webview
from services.documents.storage import DocumentResource
from commonUtils.runtime.operations import drain_worker
from ...core.preparation import PreparedDocument
from ...document.mobile.preparation import read_prepared
from ..bridge import request, script


class StructuredPageView:
    """A local web surface over one structured document; subclasses swap the session and page."""

    owns_document_swipes = True
    extends_side_rail = False

    def call(self, method, payload=None):
        return script(method, payload, namespace=self.namespace)

    @classmethod
    async def open(cls, browser, path):
        epoch = browser.epoch

        def cancelled():
            return not browser.valid() or browser.epoch != epoch

        def prepare():
            result = PreparedDocument(path, cls.kind)
            try:
                resource = result.resource = DocumentResource(browser.provider, path, max_bytes=cls.max_bytes)
                snapshot = decode_bytes(resource.read(cancelled=cancelled), path=browser.provider.root / path)
                session = cls.create_session(browser, resource, snapshot)
                result.rendered = session, session.model(cancelled)
                return result
            except BaseException:
                result.close()
                raise

        result = await read_prepared(prepare)
        try:
            if cancelled():
                raise ValueError("Notes Library closed.")
            return cls(browser, *result.rendered)
        except BaseException:
            result.close()
            raise

    def __init__(self, browser, session, model):
        self.library, self.session = browser, session
        self.resource, self.model = session.resource, model
        self.closed = self.busy = self.dirty = self.ready = False
        self.worker = None
        token = uuid4().hex
        self.bridge = self.content_url + token + "/"
        self.view = browser.access.webview(
            max_bytes=self.max_bytes, on_navigation_starting=self.navigate, style=Pack(flex=1)
        )
        self.side_insets = (0, 0)
        if self.extends_side_rail and native_backend(self.view).startswith('toga_iOS.'):
            self.view._side_rail_insets = self.set_side_insets
        set_inline_html(self.view, self.content_url, self.surface(token))
        self.startup = browser.host.loop.create_task(self.load(token))

    def valid(self):
        return not self.closed and self.library.valid()

    async def load(self, token):
        # A native load callback can refer to the initial blank document.
        try:
            async with asyncio.timeout(15):
                while self.valid():
                    if await self.view.evaluate_javascript("window." + self.namespace + "?.token") == token:
                        if self.valid():
                            drawn = await self.view.evaluate_javascript(self.call("draw", self.model))
                            if not drawn:
                                raise ValueError(self.unavailable)
                            self.ready = self.valid()
                            if self.ready and any(self.side_insets):
                                await self.apply_side_insets()
                        return
                    await asyncio.sleep(.05)
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            if self.valid():
                self.library.notice.text = str(error) or self.unavailable

    def set_side_insets(self, left, right):
        if self.side_insets != (left, right):
            self.side_insets = (left, right)
            if self.ready and self.valid():
                self.library.host.loop.create_task(self.apply_side_insets())

    async def apply_side_insets(self):
        if self.valid():
            try:
                await self.view.evaluate_javascript(self.call('setSideInsets', self.side_insets))
            except (RuntimeError, ValueError):
                if self.valid():
                    raise

    def changed(self, dirty):
        self.dirty = dirty
        from ...document.mobile.autosave import mark_edited
        mark_edited(self)
        if self.library.session is not None:
            self.library.session.dirty = dirty

    def navigate(self, widget, url, **kwargs):
        app_url = "app-document://" + self.content_url.removeprefix("https://")
        if self.valid() and url in ("about:blank", self.content_url, app_url):
            return True
        if self.valid() and url.startswith(self.bridge):
            event = url[len(self.bridge) :]
            if event == "command" and not self.busy:
                self.library.host.loop.create_task(self.perform())
            elif event in ("draft", "clean"):
                self.changed(event == "draft")
        return False

    async def flush(self):
        if self.valid() and self.ready:
            self.changed(bool(await self.view.evaluate_javascript(self.namespace + ".dirty()")))

    async def save(self, widget=None, **kwargs):
        if not self.valid() or self.busy:
            return False
        if not self.dirty:
            return True
        return await self.perform(draft=True)

    async def perform(self, draft=False):
        if not self.valid() or self.busy:
            return False
        self.busy = True
        open_path = None
        task = None
        try:
            source = self.namespace + (".draft()" if draft else ".payload()")
            raw = await self.view.evaluate_javascript(source)
            action, args = request(raw)
            if not self.valid():
                return False
            cancel = asyncio.Event()
            task = self.worker = asyncio.create_task(
                asyncio.to_thread(
                    self.run, self.session, action, args, lambda: cancel.is_set() or not self.valid()
                )
            )
            try:
                method, data = await asyncio.shield(task)
            except asyncio.CancelledError:
                cancel.set()
                await drain_worker(task)
                raise
            if not self.valid():
                return False
            if method in ("open", "link", "external"):
                await self.view.evaluate_javascript(self.namespace + ".released()")
                if method == "external":
                    if self.library.host.open_external:
                        self.library.host.open_external(data)
                else:
                    open_path = data, method == "link"
            else:
                await self.view.evaluate_javascript(self.call(method, data))
                if method == "draw":
                    self.model = data
                    self.changed(False)
        except (ValueError, OSError, TypeError, OperationCancelled) as error:
            if self.valid():
                self.library.notice.text = str(error)
                await self.view.evaluate_javascript(self.call("failed", str(error)))
            return False
        finally:
            self.busy, self.worker = False, None
            if self.closed and self.resource is not None:
                self.resource.close()
                self.resource = None
        if open_path is not None and self.valid():
            path, link = open_path
            return await (self.library.open_note(path, resolve_link=True) if link else self.library.open_note(path))
        return True

    def dispose(self):
        if self.closed:
            return
        self.closed = True
        self.startup.cancel()
        if getattr(self.view, '_side_rail_insets', None) is not None:
            self.view._side_rail_insets = None
            self.library.host.presentation.clear_notebook_rail(self.view)
        self.view.on_navigation_starting = lambda widget, url, **kwargs: False
        self.view.on_webview_load = None
        retire_webview(self.view)
        if self.worker is None and self.resource is not None:
            self.resource.close()
            self.resource = None
        self.model = self.session = None
