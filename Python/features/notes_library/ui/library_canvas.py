"""Desktop Notes Library adapter for the shared infinite canvas."""

import json
from uuid import uuid4

from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress
from PySide6 import (
    QtQuick,
    QtQuickWidgets,
)  # Register Quick wrappers before WebEngine starts.
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from ..canvas_runtime import canvas_snapshot, query, serialize, validate_canvas
from ..canvas_surface import canvas_html, script

_WEBENGINE_TYPES = QtQuick, QtQuickWidgets


class BoardPage(QWebEnginePage):
    wake = qt.Signal()

    def __init__(self, parent, token):
        profile = QWebEngineProfile()
        super().__init__(profile, parent)
        profile.setParent(self)
        self.token = token
        self.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False
        )
        self.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False
        )
        self.settings().setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False
        )

    def acceptNavigationRequest(self, url, kind, main):
        return url.scheme() in ("data", "about")

    def javaScriptConsoleMessage(self, level, message, line, source):
        if message == "canvas:" + self.token:
            self.wake.emit()


class LibraryCanvasEditor(qt.QWidget):
    saved = qt.Signal(str)
    idle = qt.Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.owner = parent
        self.resource = self.source = self.snapshot = self.web = None
        self.token = ""
        self.ready = self.dirty_hint = False
        self.requests = []
        self.operation = OperationProgress(self)
        self.operation.completed.connect(self.saved_result)
        self.lookup = OperationProgress(self)
        self.lookup.completed.connect(self.queried)
        self.retiring = []
        self.status = qt.QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.save_button = qt.QPushButton("Save canvas")
        self.save_button.clicked.connect(self.save)
        footer = qt.QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.save_button)
        self.layout_box = qt.QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self.layout_box.addLayout(footer)
        self.layout_box.addWidget(self.operation)

    def load(self, resource, snapshot, *, writable, source):
        self.clear()
        self.resource, self.snapshot, self.source = resource, snapshot, source
        self.writable = writable
        token = self.token = uuid4().hex
        self.web = QWebEngineView(self)
        page = BoardPage(self.web, token)
        self.web.setPage(page)
        self.layout_box.insertWidget(0, self.web, 1)
        self.save_button.setVisible(writable)
        self.status.setText("Opening canvas…")

        def loaded(ok):
            if not ok or self.token != token:
                return

            def started(value):
                if self.token == token:
                    self.ready = bool(value)
                    self.status.setText(
                        ("" if writable else "Read-only storage")
                        if value
                        else "Canvas could not load."
                    )

            page.runJavaScript(
                script("start", source.projection(), writable, token, False), 0, started
            )

        page.loadFinished.connect(loaded)
        page.wake.connect(
            lambda: self.drain(token), qt.Qt.ConnectionType.QueuedConnection
        )
        self.web.setHtml(canvas_html())

    @property
    def busy(self):
        return self.operation.busy

    @property
    def settling(self):
        return self.lookup.busy or self.operation.busy

    def active(self, token):
        return bool(
            token and token == self.token and self.resource and not self.owner.locked
        )

    def call(self, method, *args):
        if self.web:
            self.web.page().runJavaScript(script(method, *args))

    def read_js(self, method):
        """Qt's existing close/navigation contract needs the current edit synchronously."""
        if not self.ready:
            return None
        token = self.token
        loop = qt.QEventLoop()
        result = []

        def returned(value):
            if self.active(token):
                result.append(value)
            loop.quit()

        self.web.page().runJavaScript(script(method), 0, returned)
        timer = qt.QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(3000)
        if not result:
            loop.exec(qt.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        timer.stop()
        if not result or not result[0]:
            raise ValueError(
                "Canvas input is unavailable. Your document is still open."
            )
        return result[0]

    @property
    def dirty(self):
        return self.dirty_hint

    def can_leave(self):
        if self.busy:
            return False
        if not self.resource or not self.ready or not self.writable:
            return True
        try:
            if not json.loads(self.read_js("state"))["dirty"]:
                return True
        except ValueError as error:
            self.status.setText(str(error))
            return False
        answer = qt.QMessageBox.question(
            self,
            "Unsaved canvas changes",
            "Save changes before leaving?",
            qt.QMessageBox.StandardButton.Save
            | qt.QMessageBox.StandardButton.Discard
            | qt.QMessageBox.StandardButton.Cancel,
            qt.QMessageBox.StandardButton.Cancel,
        )
        if answer == qt.QMessageBox.StandardButton.Save:
            self.save()
        return answer == qt.QMessageBox.StandardButton.Discard

    def save(self):
        if (
            self.busy
            or not self.ready
            or not self.writable
            or not self.owner.check_provider()
        ):
            return False
        try:
            raw = self.read_js("snapshot")
        except ValueError as error:
            self.status.setText(str(error))
            return False
        resource, source, snapshot, token = (
            self.resource,
            self.source,
            self.snapshot,
            self.token,
        )

        def write(report, cancelled):
            data, version = serialize(source, snapshot, raw)
            resource.save(data, validate=validate_canvas, cancelled=cancelled)
            return token, canvas_snapshot(data, snapshot.path), version

        self.web.setEnabled(False)
        self.save_button.setEnabled(False)
        self.operation.start(write, message="Saving canvas…")
        return True

    def saved_result(self, value, error):
        self.operation.hide()
        for resource in self.retiring:
            resource.close()
        self.retiring.clear()
        if self.web:
            self.web.setEnabled(True)
            self.save_button.setEnabled(True)
            if not error and value and self.active(value[0]):
                _, self.snapshot, version = value
                self.dirty_hint = False
                self.call("didSave", version)
            self.status.setText(error or "Saved.")
        self.saved.emit(error)
        self.idle.emit()

    def drain(self, token):
        if not self.active(token):
            return

        def drained(raw):
            if not self.active(token) or not raw:
                return
            for request in json.loads(raw):
                if request["op"] == "state":
                    self.dirty_hint = bool(request["dirty"])
                elif request["op"] == "save":
                    self.save()
                else:
                    self.requests.append(request)
            self.next_query()

        self.web.page().runJavaScript(script("drain"), 0, drained)

    def next_query(self):
        if self.lookup.busy or not self.requests or not self.active(self.token):
            return
        request = self.requests.pop(0)
        library, path, token = self.owner.library, self.resource.path, self.token
        self.query_token = token

        def work(report, cancelled):
            return token, query(
                library,
                path,
                request,
                visible=lambda *a, **kw: True,
                cancelled=cancelled,
            )

        self.lookup.start(work, show_progress=False)

    def queried(self, result, error):
        if self.resource and self.owner.check_provider():
            if error and self.active(self.query_token):
                self.status.setText(error)
            elif result and self.active(result[0]):
                action, args = result[1]
                if action == "open":
                    self.owner.open_note(args[0], fragment=args[1])
                elif action == "url":
                    qt.QDesktopServices.openUrl(qt.QUrl(args[0]))
                else:
                    self.call(action, *args)
            self.next_query()
        self.idle.emit()

    def clear(self):
        self.token = ""
        self.ready = self.dirty_hint = False
        self.requests.clear()
        self.lookup.request_cancel()
        self.operation.request_cancel()
        if self.resource:
            if self.busy:
                self.retiring.append(self.resource)
            else:
                self.resource.close()
        self.resource = self.source = self.snapshot = None
        if self.web:
            self.web.hide()
            self.web.stop()
            self.web.deleteLater()
            self.web = None
        self.status.clear()
        self.save_button.setEnabled(True)
