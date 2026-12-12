"""A Files command and a provider-protected graph WebView in the article pane.

The graph is an entry in the library's note history (GRAPH_ENTRY): Back and
Forward move between it and the files opened from it. The library header shows
"Library Graph" with Nodes and Settings; the page keeps only its filter field.
"""

import asyncio
import json

import toga
from toga.style import Pack
from toga.style.pack import COLUMN
from commonUtils.ui.native.inline_html import set_inline_html
from services.documents.mobile_views import retire_webview
from ..graph import GraphFeed, graph_html
from ..notes import GRAPH_ENTRY


class MobileGraph:
    def __init__(self, owner):
        self.owner, self.task, self.feed = owner, None, None
        self.article, self.retained = None, []
        self.web = owner.access.webview(
            max_bytes=1024 * 1024,
            style=Pack(flex=1),
            on_navigation_starting=self.navigation,
        )
        self.view = toga.Box(children=[self.web], style=Pack(direction=COLUMN, flex=1))
        self.view._graph_canvas = True
        # Shown inside the library's article pane; iOS extends it to the
        # display edges beside the rail and below the Home indicator.
        self.view._graph_embedded = True
        self.view.page_swipes_at_edges = True
        icon_button = owner.host.presentation.icon_button
        self.panel = ""
        self.nodes_button = icon_button("contents", "Nodes", on_press=lambda widget=None, **kw: self.show_panel("nodeList"))
        self.settings_button = icon_button("preferences", "Graph settings",
                                           on_press=lambda widget=None, **kw: self.show_panel("settings"))
        self.panel_buttons = {"nodeList": self.nodes_button, "settings": self.settings_button}

    def navigation(self, widget, url, **kwargs):
        return url in (
            "about:blank",
            "https://notes-graph.invalid/",
            "app-document://notes-graph.invalid/",
        )

    def show_panel(self, name):
        if self.feed is not None:
            self.owner.host.loop.create_task(
                self.web.evaluate_javascript("window.notesGraph?.showPanel(" + json.dumps(name) + ")")
            )

    def panel_shown(self, name):
        self.panel = name
        for key, button in self.panel_buttons.items():
            selected = key == name
            self.owner.host.presentation.surface(
                button, radius=8, background="notes_selection" if selected else "transparent",
                foreground="accent" if selected else "text", outlined=False, eink_selected=selected)

    def start(self, *, remember=True):
        """Take the current document's place as the next history entry."""
        owner = self.owner
        if not owner.valid() or owner.file_command_busy:
            return
        owner.clear_file_action()
        if remember:
            del owner.history[owner.history_index + 1:]
            owner.history.append(GRAPH_ENTRY)
            owner.history_index = len(owner.history) - 1
        self.article = article = owner.article
        self.retained = list(article.children)
        article.clear()
        article.add(self.view)
        owner.graph = self
        owner.sidebar.show_detail()
        cache_root, app = owner.host.graph_cache()
        self.feed = GraphFeed(owner.library, owner.host.folder_visible, cache_root=cache_root, app=app)
        html = graph_html(
            self.feed.token,
            owner.path,
            reduced=owner.host.drawer_host.eink(),
            mobile=True,
            host_chrome="filter",
        )
        owner.access.validate_preview(html, 1024 * 1024)
        set_inline_html(self.web, "https://notes-graph.invalid/", html)
        self.task = owner.host.loop.create_task(self.pump())
        self.panel_shown("")
        owner.graph_shown()

    def current(self):
        return (
            self.feed is not None
            and not self.feed.cancelled()
            and self.owner.graph is self
            and self.view.parent is self.article
            and self.owner.host.view_current(self.owner.view)
        )

    def back(self):
        """Close the graph and show the document it replaced."""
        self.close()
        self.owner.graph_button.focus()

    @property
    def showing(self):
        return self.feed is not None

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
                        self.back()
                        return
                    if kind == "layout":
                        self.feed.remember_layout(action.get("path"))
                        continue
                    if kind == "panel":
                        self.panel_shown(action.get("path") or "")
                        continue
                    if kind == "open" and self.feed.openable(action.get("path")):
                        # The file follows the graph in the note history.
                        path = action["path"]
                        self.close(navigating=True)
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
                self.close()
                await self.owner.host.show_error("Library graph", str(error))
        finally:
            if self.feed is not None:
                self.close()

    def close(self, *, restore=True, navigating=False):
        owner = self.owner
        if owner.graph is self:
            owner.graph = None
            history = owner.history
            if (not navigating and restore and 0 <= owner.history_index < len(history)
                    and history[owner.history_index] == GRAPH_ENTRY):
                # Closed in place: the restored page is current again and the
                # graph stays available through Forward.
                owner.history_index -= 1
        if self.feed:
            self.feed.close()
            self.feed = None
        if (
            self.task
            and self.task is not asyncio.current_task(loop=self.owner.host.loop)
            and not self.task.done()
        ):
            self.task.cancel()
        article, retained = self.article, self.retained
        self.article, self.retained = None, []
        # Restore only while the graph still owns the pane: a document that
        # replaced it in the meantime keeps its place.
        if article is not None and self.view.parent is article:
            article.remove(self.view)
            if restore:
                for child in retained:
                    article.add(child)
        retire_webview(self.web)
        self.view.clear()
        owner.graph_closed()


def install_graph_button(owner):
    """Create the graph command; Files places it beside the folder toggle."""
    owner.graph = None

    def open_graph(widget=None, *, remember=True, **kwargs):
        if not owner.valid() or owner.graph:
            return owner.graph is not None
        pane = None
        try:
            pane = MobileGraph(owner)
            pane.start(remember=remember)
            return owner.graph is pane
        except (OSError, RuntimeError, ValueError) as error:
            if pane is not None:
                pane.close()
            owner.host.loop.create_task(
                owner.host.show_error("Library graph", str(error))
            )
            return False

    owner.open_graph = open_graph

    owner.graph_button = owner.host.presentation.icon_button(
        "notes_graph", "Open library graph", on_press=open_graph
    )
