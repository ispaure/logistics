"""A Files command and a provider-protected Neural view WebView in the article pane.

The Neural view is an entry in the library's note history (NEURAL_VIEW_ENTRY): Back and
Forward move between it and the files opened from it. The library header shows
"Neural view"; the page keeps its filter, Nodes and Settings on one row.
"""

import asyncio
import json

import toga
from toga.style import Pack
from toga.style.pack import COLUMN
from commonUtils.ui.native.inline_html import set_inline_html
from services.documents.mobile_views import retire_webview
from ..feed import NeuralViewFeed, neural_view_html
from ...core.documents import NEURAL_VIEW_ENTRY


class MobileNeuralView:
    def __init__(self, owner):
        self.owner, self.task, self.feed = owner, None, None
        self.article, self.retained = None, []
        self.web = owner.access.webview(
            max_bytes=1024 * 1024,
            style=Pack(flex=1),
            on_navigation_starting=self.navigation,
        )
        self.view = toga.Box(children=[self.web], style=Pack(direction=COLUMN, flex=1))
        self.view._neural_view_canvas = True
        # Shown inside the library's article pane; iOS extends it to the
        # display edges beside the rail and below the Home indicator.
        self.view._neural_view_embedded = True
        self.view.page_swipes_at_edges = True

    def navigation(self, widget, url, **kwargs):
        return url in (
            "about:blank",
            "https://neural-view.invalid/",
            "app-document://neural-view.invalid/",
        )

    def start(self, *, remember=True):
        """Take the current document's place as the next history entry."""
        owner = self.owner
        if not owner.valid() or owner.file_command_busy:
            return
        owner.clear_file_action()
        if remember:
            del owner.history[owner.history_index + 1:]
            owner.history.append(NEURAL_VIEW_ENTRY)
            owner.history_index = len(owner.history) - 1
        self.article = article = owner.article
        self.retained = list(article.children)
        article.clear()
        article.add(self.view)
        owner.neural_view = self
        owner.sidebar.show_detail()
        cache_root, app = owner.host.neural_view_cache()
        self.feed = NeuralViewFeed(owner.library, owner.host.folder_visible, cache_root=cache_root, app=app)
        html = neural_view_html(
            self.feed.token,
            owner.path,
            reduced=owner.host.drawer_host.eink(),
            mobile=True,
            host_chrome="embedded",
        )
        owner.access.validate_preview(html, 1024 * 1024)
        set_inline_html(self.web, "https://neural-view.invalid/", html)
        self.task = owner.host.loop.create_task(self.pump())
        owner.neural_view_shown()

    def current(self):
        return (
            self.feed is not None
            and not self.feed.cancelled()
            and self.owner.neural_view is self
            and self.view.parent is self.article
            and self.owner.host.view_current(self.owner.view)
        )

    def back(self):
        """Close the Neural view and show the document it replaced."""
        self.close()
        self.owner.neural_view_button.focus()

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
                        await self.web.evaluate_javascript("window.neuralView?.token")
                        == token
                    )
                    if not self.current():
                        return
                    if not ready:
                        await asyncio.sleep(0.04)
                        continue
                message = self.feed.pop()
                script = self.feed.script(message) + ";\n" if message else ""
                insets = getattr(self.view, "_edge_canvas_insets", None)
                if insets is not None and insets != viewport:
                    script += "window.neuralView?.viewport(" + json.dumps(insets) + ");\n"
                    viewport = insets
                script += "window.neuralView?.poll(" + json.dumps(self.feed.token) + ")"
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
                    if kind == "open" and self.feed.openable(action.get("path")):
                        # The file follows the Neural view in the note history.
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
                await self.owner.host.show_error("Neural view", str(error))
        finally:
            if self.feed is not None:
                self.close()

    def close(self, *, restore=True, navigating=False):
        owner = self.owner
        if owner.neural_view is self:
            owner.neural_view = None
            history = owner.history
            if (not navigating and restore and 0 <= owner.history_index < len(history)
                    and history[owner.history_index] == NEURAL_VIEW_ENTRY):
                # Closed in place: the restored page is current again and the
                # Neural view stays available through Forward.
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
        # Restore only while the Neural view still owns the pane: a document that
        # replaced it in the meantime keeps its place.
        if article is not None and self.view.parent is article:
            article.remove(self.view)
            if restore:
                for child in retained:
                    article.add(child)
        retire_webview(self.web)
        self.view.clear()
        owner.neural_view_closed()


def install_neural_view_button(owner):
    """Create the Neural view command; Files places it beside the folder toggle."""
    owner.neural_view = None

    def open_neural_view(widget=None, *, remember=True, **kwargs):
        if not owner.valid() or owner.neural_view:
            return owner.neural_view is not None
        pane = None
        try:
            pane = MobileNeuralView(owner)
            pane.start(remember=remember)
            return owner.neural_view is pane
        except (OSError, RuntimeError, ValueError) as error:
            if pane is not None:
                pane.close()
            owner.host.loop.create_task(
                owner.host.show_error("Neural view", str(error))
            )
            return False

    owner.open_neural_view = open_neural_view

    owner.neural_view_button = owner.host.presentation.icon_button(
        "neural_view", "Open Neural view", on_press=open_neural_view
    )
