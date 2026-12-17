"""Desktop Neural view, shown as a page of a Notes Library document tab.

The Neural view is an ordinary entry in the tab's document history (NEURAL_VIEW_ENTRY), so
Back and Forward move between it and the files opened from it. The tab's
header shows the shared history controls with "Neural view" in place of the
breadcrumbs, and the Neural view's filter, Nodes and Settings on the right.
"""

import json
from time import monotonic

from shiboken6 import isValid
from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.icons import set_painted_icon
from ...browser.desktop.icons import ActionArtwork
from ..feed import NeuralViewFeed, neural_view_html
from ...core.documents import NEURAL_VIEW_ENTRY, NEURAL_VIEW_TITLE


def install_neural_view_button(owner):
    """Place the Neural view command to the right of the folder toggle."""
    button = qt.QToolButton()
    set_painted_icon(button, ActionArtwork, "neural_view")
    button.setAccessibleName("Open Neural view")
    button.setToolTip("Open Neural view")
    button.setFocusPolicy(qt.Qt.FocusPolicy.StrongFocus)
    button.setAutoRaise(True)
    button.clicked.connect(lambda: open_neural_view(owner))
    layout = owner.note_controls.layout()
    layout.insertWidget(layout.indexOf(owner.collapse_button) + 1, button)
    owner.neural_view_button = button


def open_neural_view(owner):
    if not owner.library or owner.closing or owner.locked:
        return
    owner.open_note(NEURAL_VIEW_ENTRY)


def current_neural_view(owner):
    """The Neural view page of the focused document tab, if it shows the Neural view."""
    tabs = getattr(owner, "document_tabs", None)
    child = tabs.current if tabs is not None else owner
    return getattr(child, "neural_view_page", None) if child is not None else None


class NeuralViewControls(qt.QWidget):
    """Right side of the document header while the Neural view is shown."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        layout = qt.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.query = qt.QLineEdit()
        self.query.setPlaceholderText("Filter Neural view")
        self.query.setAccessibleName("Filter Neural view")
        self.query.setClearButtonEnabled(True)
        self.query.setMinimumWidth(140)
        self.query.setMaximumWidth(320)
        self.query.textChanged.connect(lambda text: page.run("setQuery", text))
        layout.addWidget(self.query, 1)
        self.panels = {}
        for name, label, tip in (("nodeList", "Nodes", "Browse and search the visible nodes"),
                                 ("settings", "Settings", "Neural view filters, colors, display and forces")):
            button = qt.QPushButton(label)
            button.setFlat(True)
            button.setCheckable(True)
            button.setToolTip(tip)
            # The page decides which panel is open and reports back.
            button.clicked.connect(lambda checked=False, name=name: page.run("showPanel", name))
            layout.addWidget(button)
            self.panels[name] = button

    def panel_shown(self, name):
        for key, button in self.panels.items():
            button.setChecked(key == name)


class NeuralViewPage(qt.QWidget):
    def __init__(self, owner, active=None):
        super().__init__()
        # Import the Chromium UI only when a Neural view opens.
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
        self.web = QWebEngineView(self)
        self.web.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.NoContextMenu)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.web)
        profile = QWebEngineProfile(qt.QApplication.instance())
        self.page = Page(profile, self.web)
        self.page.destroyed.connect(profile.deleteLater)
        from ui_toolkit.qt.web_pages import match_theme
        match_theme(self.page, self.web)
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
        self.controls = NeuralViewControls(self)
        self.footer = self.status_row()
        self.feed = NeuralViewFeed(owner.library)
        self.ready = self.busy = False
        self.timer = qt.QTimer(self)
        self.timer.timeout.connect(self.pump)
        self.timer.start(16)
        self.last_poll = 0
        self.page.loadFinished.connect(self.loaded)
        dark = owner.palette().color(qt.QPalette.ColorRole.Window).lightness() < 128
        self.page.setHtml(neural_view_html(self.feed.token, active, dark=dark, host_chrome=True))

    def status_row(self):
        """The count or the newest notice, then the selected node with Open file, then
        zoom and Fit, in the library's bottom row (``document/desktop/status_row.py``)."""
        from commonUtils.ui.appearance.status_line import StatusLine
        from ...document.desktop.status_row import PageStatusRow
        self.notice, self.count = "Opening Neural view…", ""
        self.status = StatusLine(self.notice)
        row = PageStatusRow(self, self.owner, message=self.status,
                            shown=lambda: getattr(self, "feed", None) is not None)
        self.selection = row.add_control(qt.QLabel())
        self.selection.setMaximumWidth(280)
        self.open_button = row.button("Open file", "Open the selected file", lambda: self.run("openSelected", None))
        self.view_controls = {
            key: row.button(label, tip, lambda method=method: self.run(method, None))
            for key, label, tip, method in (
                ("minus", "\u2212", "Zoom out", "zoomOut"),
                ("plus", "+", "Zoom in", "zoomIn"),
                ("fit", "Fit", "Fit the whole view", "fit"),
            )
        }
        self.show_selection("", "", False)
        return row

    def show_status(self):
        self.status.setText(self.notice or self.count)

    def show_selection(self, name, title, openable):
        label = self.selection
        label.setText(label.fontMetrics().elidedText(name, qt.Qt.TextElideMode.ElideMiddle, label.maximumWidth()))
        label.setToolTip(title)
        label.setVisible(bool(name))
        self.open_button.setVisible(bool(openable))

    @property
    def title(self):
        return NEURAL_VIEW_TITLE

    def run(self, method, value):
        if self.feed is not None:
            self.page.runJavaScript(
                "window.neuralView?." + method + "(" + json.dumps(value) + ")"
            )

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
            script + "window.neuralView?.poll(" + json.dumps(self.feed.token) + ")",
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
            if kind == "layout":
                self.feed.remember_layout(action.get("path"))
            elif kind == "notice":
                self.notice = action.get("path") or ""
                self.show_status()
            elif kind == "count":
                self.count = action.get("path") or ""
                self.show_status()
            elif kind == "selection":
                self.show_selection(action.get("path") or "", action.get("title") or "",
                                    action.get("open"))
            elif kind == "panel":
                self.controls.panel_shown(action.get("path") or "")
            elif kind == "query":
                self.controls.query.setText(action.get("path") or "")
            elif kind == "open" and self.feed.openable(action.get("path")):
                # Opening a file adds it after the Neural view in this tab's history.
                self.owner.open_note(action["path"])
                return
            elif kind in ("refresh", "contents", "contexts", "reload", "timeline"):
                self.feed.request(kind)

    def hideEvent(self, event):
        # Pause polling while another destination or tab covers the Neural view.
        self.timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.feed is not None and not self.timer.isActive():
            self.timer.start(16)

    def dispose(self):
        """Stop the index and the page; the document stack drops this page."""
        if self.feed is None:
            return
        self.timer.stop()
        self.feed.close()
        self.feed = None
        self.footer.place()
        self.page.runJavaScript("window.neuralView?.close()")
        if isValid(self.controls):
            self.controls.hide()
            self.controls.setParent(None)
            self.controls.deleteLater()
        self.hide()
        self.deleteLater()
