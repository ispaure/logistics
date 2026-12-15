"""Disposable Chromium execution with native Notes Library reading output."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json

from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress
from ..file_access import ViewFiles
from ..blocks import view_plan
from ..js_runtime import POLL, worker_policy, runtime_script, javascript, completed_results


def render_note(viewer, text):
    """What the Notes Library viewer shows for ``text``: Dataview blocks run in the background."""
    owner = viewer.storage.window
    key = (viewer.storage.path, text)
    if key != viewer.view_key:
        viewer.clear_data_views()
        viewer.view_key = key
        try:
            plan = view_plan(text)
            if plan.blocks:
                if viewer.data_views is None:
                    viewer.data_views = DesktopViews(viewer)
                    viewer.data_views.progress.completed.connect(lambda *_: owner.close() if owner.closing or owner.locked else None)
                viewer.view_output = plan.render()
                relative = viewer.storage.path.relative_to(owner.provider.root.resolve()).as_posix()
                viewer.data_views.start(plan, ViewFiles(owner.library, relative), key)
        except ValueError as error:
            viewer.view_output = 'Data view error: ' + str(error) + '\n\n' + text
    return viewer.view_output if viewer.view_output is not None else text


class DesktopViews(qt.QObject):
    def __init__(self, viewer):
        super().__init__(viewer)
        self.viewer = viewer
        self.page = None
        self.pending = None
        self.generation = 0
        self.polling = False
        self.progress = OperationProgress(viewer)
        viewer.storage.window.operation_footer.layout().addWidget(self.progress, 1)
        self.progress.hide()
        self.progress.completed.connect(self.read_completed)
        self.timer = qt.QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.poll)
        self.deadline = qt.QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(35000)
        self.deadline.timeout.connect(lambda: self.finish(
            ['Data view error: execution exceeded 35 seconds.'] * len(self.plan.blocks)))

    def stop(self):
        self.generation += 1
        self.pending = None
        self.progress.request_cancel()
        self.timer.stop()
        self.deadline.stop()
        self.polling = False
        if self.page is not None:
            self.page.setVisible(False)
            self.page.triggerAction(self.page.WebAction.Stop)
            self.page.deleteLater()
            self.page = None
        self.files = self.plan = None

    def start(self, plan, files, key):
        self.pending = (plan, files, key)
        if not self.progress.busy:
            self.launch()

    def launch(self):
        if self.pending is None:
            return
        # Load WebEngine lazily: ordinary Markdown does not need Chromium.
        from PySide6 import QtQuick, QtQuickWidgets
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        _bindings = (QtQuick, QtQuickWidgets)

        class Page(QWebEnginePage):
            def acceptNavigationRequest(self, url, kind, main):
                return url.scheme() in ('about', 'data')

        self.plan, self.files, self.key = self.pending
        self.pending = None
        # The profile must outlive its page, including deferred native teardown.
        # Parenting it to the page can retire Chromium resources too early.
        profile = QWebEngineProfile(qt.QApplication.instance())
        self.page = Page(profile, self)
        self.page.destroyed.connect(profile.deleteLater)
        generation = self.generation
        def loaded(ok):
            if generation != self.generation or self.page is None:
                return
            if not ok:
                self.finish(['Data view error: JavaScript runtime could not load.'] * len(self.plan.blocks))
                return
            self.page.runJavaScript(runtime_script(self.plan))
            self.timer.start()
        self.page.loadFinished.connect(loaded)
        self.deadline.start()
        self.page.setHtml(worker_policy('<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src \'none\';"><body></body>'))
        # Apply after setHtml initializes the underlying page. This viewless
        # page performs foreground work; hidden pages throttle worker messages.
        self.page.setVisible(True)

    def poll(self):
        if self.page is None or self.polling or self.progress.busy:
            return
        self.polling = True
        generation = self.generation
        def received(raw):
            if generation != self.generation or self.page is None:
                return
            self.polling = False
            if not raw:
                return
            try:
                state = json.loads(raw)
                if state['done']:
                    self.finish(completed_results(state, len(self.plan.blocks)))
                elif state['requests']:
                    messages, files = state['requests'], self.files
                    def read(report, cancelled):
                        return generation, [files.request(message, cancelled=cancelled) for message in messages]
                    self.progress.start(read, message='Reading data view files…')
            except (ValueError, TypeError, KeyError) as error:
                self.finish(['Data view error: ' + str(error)] * len(self.plan.blocks))
        self.page.runJavaScript(POLL, received)

    def read_completed(self, result, error):
        self.progress.hide()
        if result is not None and result[0] == self.generation and self.page is not None:
            for reply in result[1]:
                self.page.runJavaScript('window.logisticsDataView?.reply(' + javascript(reply) + ')')
        elif error and self.page is not None and not self.progress.cancelled.is_set():
            self.finish(['Data view error: ' + error] * len(self.plan.blocks))
        if self.pending is not None:
            self.launch()

    def finish(self, results):
        viewer, key = self.viewer, self.key
        rendered = self.plan.render(results)
        self.stop()
        if viewer.view_key == key:
            viewer.view_output = rendered
            viewer._render_source(viewer.markdown_text())
