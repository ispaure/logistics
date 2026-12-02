"""A drawer action and a provider-protected graph WebView on mobile."""

import asyncio
import json

import toga
from toga.style import Pack
from toga.style.pack import COLUMN
from commonUtils.ui.native.inline_html import set_inline_html
from commonUtils.ui.native.text_size import native_backend
from services.documents.mobile_views import retire_webview
from ..graph import GraphFeed, graph_html


class MobileGraph:
    def __init__(self, owner):
        self.owner, self.task, self.feed = owner, None, None
        self.web = owner.access.webview(
            max_bytes=1024 * 1024,
            style=Pack(flex=1),
            on_navigation_starting=self.navigation,
        )
        self.view = toga.Box(children=[self.web], style=Pack(direction=COLUMN, flex=1))
        self.view._graph_canvas = True

    def navigation(self, widget, url, **kwargs):
        return url in (
            "about:blank",
            "https://notes-graph.invalid/",
            "app-document://notes-graph.invalid/",
        )

    def start(self):
        owner = self.owner
        if not owner.show_file_action(
            self.view, route="notes-graph:" + owner.session.id, title="Library graph"
        ):
            self.close()
            return
        owner.graph = self
        self.feed = GraphFeed(owner.library, owner.host.folder_visible)
        html = graph_html(
            self.feed.token,
            owner.path,
            reduced=owner.host.drawer_host.eink(),
            native_navigation=native_backend(self.web).startswith("toga_iOS."),
        )
        owner.access.validate_preview(html, 1024 * 1024)
        set_inline_html(self.web, "https://notes-graph.invalid/", html)
        self.task = owner.host.loop.create_task(self.pump())

    def current(self):
        return (
            self.feed is not None
            and not self.feed.cancelled()
            and self.owner.file_action_current(self.view)
            and self.owner.host.view_current(self.view)
        )

    async def pump(self):
        try:
            ready = False
            viewport = None
            while self.current():
                if not ready:
                    token = self.feed.token
                    ready = (
                        await self.web.evaluate_javascript("window.notesGraph?.token")
                        == token
                    )
                    if not self.current():
                        return
                    if not ready:
                        await asyncio.sleep(0.04)
                        continue
                message = self.feed.pop()
                script = self.feed.script(message) + ";\n" if message else ""
                insets = getattr(self.view, "_graph_viewport_insets", None)
                if insets is not None and insets != viewport:
                    script += "window.notesGraph?.viewport(" + json.dumps(insets) + ");\n"
                    viewport = insets
                script += "window.notesGraph?.poll(" + json.dumps(self.feed.token) + ")"
                raw = await self.web.evaluate_javascript(script)
                if not self.current():
                    break
                for action in json.loads(raw or "[]"):
                    kind = action.get("kind")
                    if kind == "back":
                        self.owner.return_from_file_action(view=self.view)
                        self.owner.graph_button.focus()
                        return
                    if kind == "open" and self.feed.openable(action.get("path")):
                        path = action["path"]
                        self.owner.return_from_file_action(view=self.view)
                        await self.owner.open_note(path)
                        return
                    if kind in (
                        "refresh",
                        "contents",
                        "contexts",
                        "reload",
                        "timeline",
                    ):
                        self.feed.request(kind)
                await asyncio.sleep(0.008 if message else 0.08)
        except (OSError, RuntimeError, ValueError) as error:
            if self.current():
                self.owner.return_from_file_action(view=self.view)
                await self.owner.host.show_error("Library graph", str(error))
        finally:
            if self.feed is not None:
                self.close()

    def close(self):
        if self.owner.graph is self:
            self.owner.graph = None
        if self.feed:
            self.feed.close()
            self.feed = None
        if (
            self.task
            and self.task is not asyncio.current_task(loop=self.owner.host.loop)
            and not self.task.done()
        ):
            self.task.cancel()
        retire_webview(self.web)
        self.view.clear()


def install_graph_button(owner):
    owner.graph = None

    def open_graph(widget=None, **kwargs):
        if not owner.valid() or owner.graph:
            return
        pane = None
        try:
            pane = MobileGraph(owner)
            pane.start()
        except (OSError, RuntimeError, ValueError) as error:
            if pane is not None:
                pane.close()
                if owner.file_action_current(pane.view):
                    owner.return_from_file_action(view=pane.view)
            owner.host.loop.create_task(
                owner.host.show_error("Library graph", str(error))
            )

    owner.graph_button = owner.host.presentation.icon_button(
        "notes_graph", "Open library graph", on_press=open_graph
    )
    footer = toga.Box(
        children=[owner.graph_button], style=Pack(margin_left=6, margin_bottom=4)
    )
    owner.tree.add(footer)
