"""Desktop graph pane hosted inside the active Notes Library workspace."""

import json
from time import monotonic

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.icons import set_painted_icon
from .library_icons import ActionArtwork
from ..graph import GraphFeed, graph_html


def install_graph_button(owner):
    owner.graph_sidebar = sidebar = qt.QWidget()
    layout = qt.QVBoxLayout(sidebar)
    layout.setContentsMargins(0, 0, 0, 0)
    tabs = owner.split.replaceWidget(0, sidebar)
    layout.addWidget(tabs, 1)
    tabs.show()
    button = qt.QToolButton()
    set_painted_icon(button, ActionArtwork, "notes_graph")
    button.setAccessibleName("Open library graph")
    button.setToolTip("Open library graph")
    button.setFocusPolicy(qt.Qt.FocusPolicy.StrongFocus)
    button.clicked.connect(lambda: open_graph(owner))
    layout.addWidget(button, 0, qt.Qt.AlignmentFlag.AlignLeft)
    owner.graph_button = button
    owner.graph = None


def open_graph(owner):
    if owner.graph or not owner.library or owner.closing or owner.locked:
        return
    pane = GraphPane(owner)
    owner.graph = pane
    owner.document_tabs.addWidget(pane)
    owner.document_tabs.setCurrentWidget(pane)
    pane.web.setFocus()


class GraphPane(qt.QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        # Import the Chromium UI only when a graph opens.
        from PySide6 import QtQuickWidgets  # noqa: F401
        from PySide6.QtWebEngineCore import (
            QWebEnginePage,
            QWebEngineProfile,
            QWebEngineSettings,
        )
        from PySide6.QtWebEngineWidgets import QWebEngineView

        class Page(QWebEnginePage):
            def acceptNavigationRequest(self, url, kind, main):
                return url.scheme() in ("data", "about")

        self.owner = owner
        self.previous = owner.document_tabs.currentWidget()
        self.web = QWebEngineView(self)
        self.web.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.NoContextMenu)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.web)
        profile = QWebEngineProfile(qt.QApplication.instance())
        self.page = Page(profile, self.web)
        self.page.destroyed.connect(profile.deleteLater)
        for option in (
            "LocalContentCanAccessRemoteUrls",
            "LocalContentCanAccessFileUrls",
            "LocalStorageEnabled",
            "JavascriptCanOpenWindows",
        ):
            self.page.settings().setAttribute(
                getattr(QWebEngineSettings.WebAttribute, option), False
            )
        self.web.setPage(self.page)
        self.feed = GraphFeed(owner.library)
        self.ready = self.busy = False
        self.timer = qt.QTimer(self)
        self.timer.timeout.connect(self.pump)
        self.timer.start(16)
        self.last_poll = 0
        self.page.loadFinished.connect(self.loaded)
        active = owner.history[owner.index] if owner.index >= 0 else None
        dark = owner.palette().color(qt.QPalette.ColorRole.Window).lightness() < 128
        self.page.setHtml(graph_html(self.feed.token, active, dark=dark))

    def loaded(self, ok):
        if self.feed is not None and ok:
            self.ready = True
            self.pump()

    def pump(self):
        if not self.ready or self.busy or self.feed is None:
            return
        message = self.feed.pop()
        if message is None and monotonic() - self.last_poll < 0.080:
            return
        if self.feed.cancelled():
            self.owner.retire()
            return
        self.last_poll = monotonic()
        script = self.feed.script(message) + ";\n" if message else ""
        self.busy = True
        self.page.runJavaScript(
            script + "window.notesGraph?.poll(" + json.dumps(self.feed.token) + ")",
            self.actions,
        )

    def actions(self, raw):
        self.busy = False
        if self.feed is None or not isinstance(raw, str):
            return
        for action in json.loads(raw):
            if not self.owner.check_provider():
                return
            kind = action.get("kind")
            if kind == "back":
                self.close_graph()
                return
            if kind == "open" and self.feed.openable(action.get("path")):
                path = action["path"]
                self.close_graph()
                self.owner.open_note(path)
                return
            if kind in ("refresh", "contents", "contexts", "reload", "timeline"):
                self.feed.request(kind)

    def close_graph(self, *, focus=True):
        if self.feed is None:
            return
        self.timer.stop()
        self.feed.close()
        self.feed = None
        self.owner.graph = None
        self.hide()
        self.page.runJavaScript("window.notesGraph?.close()")
        tabs = self.owner.document_tabs
        tabs.removeWidget(self)
        if tabs.indexOf(self.previous) >= 0:
            tabs.setCurrentWidget(self.previous)
        self.deleteLater()
        if focus:
            self.owner.graph_button.setFocus()
