"""An embedded Bases table using the Notes document lifecycle and palette."""

from uuid import uuid4

from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress
from PySide6 import QtQuick, QtQuickWidgets
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView

from ..bases import BaseSession
from ..base_surface import execute, request, script, surface_html

_WEBENGINE_TYPE_BINDINGS = (QtQuick, QtQuickWidgets)


class BasePage(QWebEnginePage):
    message = qt.Signal(str)

    def javaScriptConsoleMessage(self, level, message, line, source):
        if message.startswith(self.bridge):
            self.message.emit(message[len(self.bridge) :])

    def acceptNavigationRequest(self, url, kind, main):
        return url.scheme() in ("about", "data")


class LibraryBaseEditor(qt.QWidget):
    saved = qt.Signal(str)
    idle = qt.Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.owner = parent
        self.session = self.running = self.page = self.web = None
        self.pending_read = self.dirty = False
        self.action = ""
        self.layout_box = qt.QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self.progress = OperationProgress(self)
        self.progress.completed.connect(self.completed)
        self.layout_box.addWidget(self.progress)
        self.progress.hide()

    @property
    def busy(self):
        return self.progress.busy or self.pending_read

    def load(self, resource, snapshot, *, writable):
        self.clear()
        self.session = BaseSession(self.owner.library, resource, snapshot, visible=lambda path, **kw: True)
        self.web = QWebEngineView(self)
        profile = QWebEngineProfile(qt.QApplication.instance())
        self.page = page = BasePage(profile, self.web)
        page.destroyed.connect(profile.deleteLater)
        self.web.setPage(page)
        for flag in (
            "LocalContentCanAccessRemoteUrls",
            "LocalContentCanAccessFileUrls",
            "JavascriptCanOpenWindows",
        ):
            page.settings().setAttribute(getattr(QWebEngineSettings.WebAttribute, flag), False)
        token = uuid4().hex
        page.bridge = "https://logistics.invalid/bases/" + token + "/"
        page.message.connect(lambda event: self.message(page, event))
        page.loadFinished.connect(lambda ok: self.loaded(page, ok))
        self.layout_box.insertWidget(0, self.web, 1)
        page.setHtml(surface_html(token))

    def loaded(self, page, ok):
        if self.page is page and ok and not self.busy:
            self.start("load", {})

    def message(self, page, event):
        if self.page is not page or self.session is None:
            return
        if event in ("draft", "clean"):
            self.dirty = event == "draft"
        elif event == "command" and not self.busy:
            self.pending_read = True

            def receive(raw):
                if self.page is not page:
                    return
                self.pending_read = False
                try:
                    action, args = request(raw)
                    self.start(action, args)
                except (TypeError, ValueError) as error:
                    page.runJavaScript(script("failed", str(error)))

            page.runJavaScript("Base.payload()", 0, receive)

    def start(self, action, args):
        session = self.session
        if session is None or self.busy:
            return
        self.action, self.running = action, session
        self.progress.start(
            lambda report, cancelled: execute(session, action, args, cancelled),
            message="Loading base…" if action in ("load", "refresh") else "Updating view…",
            show_progress=False,
        )

    def completed(self, result, error):
        running, self.running = self.running, None
        self.progress.hide()
        if running is not self.session:
            if running is not None:
                running.resource.close()
            if self.session is not None:
                self.start("load", {})
            self.idle.emit()
            return
        if self.page is None:
            self.idle.emit()
            return
        action = self.action
        if error or result is None:
            self.page.runJavaScript(script("failed", error or "Operation cancelled."))
        else:
            method, data = result
            if method == "open":
                self.page.runJavaScript("Base.released()")
                self.owner.open_note(data)
            else:
                self.page.runJavaScript(script(method, data))
                if method == "draw":
                    self.dirty = False
        if action not in ("load", "refresh", "view", "page", "inspect", "open"):
            self.saved.emit(error or "")
        self.idle.emit()

    def save(self):
        if self.busy or self.page is None:
            return False
        if self.dirty:
            self.page.runJavaScript("Base.save()")
        else:
            self.saved.emit("")
        return True

    def can_leave(self):
        if self.busy:
            return False
        if not self.dirty:
            return True
        options = qt.QMessageBox.StandardButton
        choice = qt.QMessageBox.question(
            self,
            "Base changes",
            "Save this edit before leaving?",
            options.Save | options.Discard | options.Cancel,
            options.Cancel,
        )
        if choice == options.Save:
            self.save()
        return choice == options.Discard

    def clear(self):
        self.progress.request_cancel()
        if self.session is not None and self.session is not self.running:
            self.session.resource.close()
        self.session, self.page = None, None
        self.dirty = self.pending_read = False
        if self.web is not None:
            self.web.hide()
            self.web.stop()
            self.web.setHtml("")
            self.layout_box.removeWidget(self.web)
            self.web.deleteLater()
            self.web = None
