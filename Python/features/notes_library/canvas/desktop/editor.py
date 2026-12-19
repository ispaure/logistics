"""Desktop Notes Library adapter for the shared infinite canvas."""

from dataclasses import replace
from services.documents.keymap import qt_keys
import json
from uuid import uuid4

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.status_line import StatusLine
from commonUtils.ui.tasks.operation_progress import OperationProgress
from ui_toolkit.qt.prompts import ask_to_save, DISCARD, SAVE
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

from ...better_canvas.pens import FilePens
from ...config.app_settings import board_pens_path


def desktop_pens():
    """Saved board pens, kept beside the desktop preferences."""
    from services.personal_preferences import preferences_path

    return FilePens(board_pens_path(preferences_path()))
from ..runtime import canvas_snapshot, editor_options, query, save_canvas, serialize, slow_request
from ..surface import board_file_actions, canvas_html, script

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


class BoardStatus(StatusLine):
    """The status row's message: the newest of the host's messages and the board's
    own notice (such as unsaved changes); a cleared notice shows the message again."""

    message = notice = ""

    def setText(self, text):
        self.message = str(text)
        super().setText(text)

    def set_notice(self, text):
        self.notice = str(text)
        super().setText(self.notice or self.message)


class LibraryCanvasEditor(qt.QWidget):
    saved = qt.Signal(str)
    idle = qt.Signal()
    # The command list changed (a board offers more Insert items than a canvas).
    commands_changed = qt.Signal()
    # Attachments of a board were saved elsewhere (possibly on a worker thread).
    attachments_saved = qt.Signal(str, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.owner = parent
        self.resource = self.source = self.snapshot = self.web = None
        self.token = ""
        self.ready = self.dirty_hint = False
        self.page_state = {}
        self.embedded_windows = []
        self.attachments_saved.connect(self.attachments_changed, qt.Qt.ConnectionType.QueuedConnection)
        from ...better_canvas.members import watch
        def heard(key, changes):
            from shiboken6 import isValid
            if isValid(self):
                self.attachments_saved.emit(key, changes)
        self.stop_watching = watch(heard)
        self.destroyed.connect(lambda *_: self.stop_watching())
        self.requests = []
        self.operation = OperationProgress(self)
        self.operation.completed.connect(self.saved_result)
        # Two lanes: card pictures and actions, and slow Bases cards, so a
        # query over the whole library never holds up a page turn.
        self.lookup = OperationProgress(self)
        self.lookup.completed.connect(lambda result, error: self.queried(result, error, slow=False))
        self.slow_lookup = OperationProgress(self)
        self.slow_lookup.completed.connect(lambda result, error: self.queried(result, error, slow=True))
        self.slow_requests = []
        self.lane_requests = {False: None, True: None}
        self.retiring = []
        self.layout_box = qt.QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self.layout_box.setSpacing(0)
        self.footer = self.status_row()
        from ui_toolkit.qt.documents.file_drops import enable_file_drops
        from ...document.desktop.drops import CanvasDrops
        enable_file_drops()
        self.drops = CanvasDrops(self)
        # Notebook and PDF cards draw their pages with the app-wide paper choices.
        from services.documents.paper_appearance import watch as watch_paper
        watch_paper(self)

    def status_row(self):
        """The board's status, then Jump, zoom and Fit (Save stays in the toolbar);
        see ``document/desktop/status_row.py``."""
        from commonUtils.ui.appearance.status_line import compact_operation_footer
        from ...document.desktop.status_row import PageStatusRow
        self.status = BoardStatus()
        row = PageStatusRow(self, self.owner, message=self.status, shown=lambda: self.web is not None)
        row.add_widget(compact_operation_footer(self.operation, row), 1)
        run = lambda name: (lambda: self.command(name))
        self.view_controls = {
            key: row.button(label, tip, run(command), enabled=False)
            for key, label, tip, command in (
                ("jump", "Jump to Card", "Jump to a card", "jump"),
                ("less", "\u2212", "Zoom out", "zoomOut"),
                ("zoom", "100%", "Reset zoom", "actualSize"),
                ("more", "+", "Zoom in", "zoomIn"),
                ("fit", "Fit Canvas", "Fit canvas", "fit"),
            )
        }
        zoom = self.view_controls["zoom"]
        zoom.setMinimumWidth(zoom.fontMetrics().horizontalAdvance("1200%") + 16)
        return row

    def place_footer(self):
        self.footer.place()

    def enable_view(self, enabled):
        for button in self.view_controls.values():
            button.setEnabled(enabled)

    def paper_changed(self, kind, value):
        if self.web is not None and getattr(self, "ready", False):
            from ui_toolkit.qt.documents.paper_appearance import desktop_appearances
            self.call("setPaper", desktop_appearances())

    def load(self, resource, snapshot, *, writable, source):
        self.clear()
        self.resource, self.snapshot, self.source = resource, snapshot, source
        self.writable = writable
        token = self.token = uuid4().hex
        self.web = QWebEngineView(self)
        page = BoardPage(self.web, token)
        from ui_toolkit.qt.web_pages import match_theme
        match_theme(page, self.web)
        self.web.setPage(page)
        from ui_toolkit.qt.documents.native_pinch import web_native_pinch
        self.web.native_pinch = web_native_pinch(self.web, 'boardNativeZoom')
        # Right-click shows the same selection commands as the menus.
        self.web.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
        self.web.customContextMenuRequested.connect(self.context_menu)
        self.layout_box.insertWidget(0, self.web, 1)
        self.status.setText("Opening canvas…")
        self.view_controls["zoom"].setText("100%")
        self.place_footer()

        def loaded(ok):
            if not ok or self.token != token:
                return

            def started(value):
                if self.token == token:
                    self.ready = bool(value)
                    self.enable_view(self.ready)
                    self.commands_changed.emit()
                    member, self.focus_member = getattr(self, "focus_member", None), None
                    if value and member:
                        self.call("focusMember", member)
                    self.status.setText(
                        ("" if writable else "Read-only storage")
                        if value
                        else "Canvas could not load."
                    )

            options = editor_options(snapshot, self.owner.library, resource.path)
            # Library windows can select a linked file in Files; a board window on its own cannot.
            options["reveals"] = hasattr(self.owner, "show_in_files")
            # A Better Canvas board brings its own pens; others use this device's.
            if "pens" not in options:
                options["pens"] = desktop_pens().load()
            from ui_toolkit.qt.documents.paper_appearance import desktop_appearances
            options["paper"] = desktop_appearances()
            options["hostView"] = True
            # A board window on its own draws Save at the end of its row. In a library
            # the pane's row above (line 2) shows Save where the library does not save it.
            from ...document.desktop.autosave import shows_save
            options["showSave"] = (not hasattr(self.owner, "document_stack")
                                   and shows_save(self.owner, writable=writable))
            page.runJavaScript(
                script("start", source.projection(), writable, token, False, options), 0, started
            )

        page.loadFinished.connect(loaded)
        page.wake.connect(
            lambda: self.drain(token), qt.Qt.ConnectionType.QueuedConnection
        )
        self.web.setHtml(canvas_html())

    def file_drop_surface(self, widget):
        """Files dropped on the board become file cards (see document/desktop/drops.py)."""
        return self.drops

    @property
    def busy(self):
        return self.operation.busy

    @property
    def board(self):
        """Better Canvas boards (packages) offer notes, uploads, drawing and more card types."""
        return getattr(self.snapshot, "container", False)

    def command(self, name, value=None):
        self.call("command", name, value)

    def commands(self):
        """The canvas's menu and shortcut commands (see ui_toolkit.qt.menus.commands)."""
        from ui_toolkit.qt.menus.commands import Command, commands_from
        ready = lambda: self.ready and not self.busy
        editable = lambda: ready() and self.writable
        state = lambda key: bool(self.page_state.get(key))
        selected = lambda: editable() and state("selected")
        run = lambda name, value=None: (lambda: self.command(name, value))
        commands = [
            Command("undo", "Undo", run("undo"), "Edit", qt_keys('features.notes_library.canvas', 'undo'), lambda: editable() and state("undo"), group="history",
                    scope="document"),
            Command("redo", "Redo", run("redo"), "Edit", qt_keys('features.notes_library.canvas', 'redo'), lambda: editable() and state("redo"),
                    group="history", scope="document"),
            Command("select-all", "Select All", run("selectAll"), "Edit", qt_keys('features.notes_library.canvas', 'select-all'), ready, group="select", scope="document"),
            Command("edit-card", "Edit Card…", run("edit"), "Edit", qt_keys('features.notes_library.canvas', 'edit-card'), selected, group="select", context=True,
                    scope="document"),
            Command("delete", "Delete", run("delete"), "Edit", qt_keys('features.notes_library.canvas', 'delete'), selected, group="select",
                    context=True, scope="document"),
            Command("text", "Text Card", run("add", "text"), "Insert", None, editable, group="cards"),
            Command("file", "Library File…", run("add", "file"), "Insert", None, editable, group="cards"),
            Command("link", "Web Link…", run("add", "link"), "Insert", None, editable, group="cards"),
            Command("group", "Group", run("add", "group"), "Insert", None, editable, group="cards"),
            Command("fit", "Fit Canvas", run("fit"), "View", qt_keys('features.notes_library.canvas', 'fit'), ready, group="zoom", scope="document"),
            Command("fit-selection", "Fit Selection", run("fitSelection"), "View", qt_keys('features.notes_library.canvas', 'fit-selection'),
                    lambda: ready() and state("selected"), group="zoom", context=True, scope="document"),
            Command("zoom-in", "Zoom In", run("zoomIn"), "View", qt_keys('features.notes_library.canvas', 'zoom-in'), ready, group="zoom"),
            Command("zoom-out", "Zoom Out", run("zoomOut"), "View", qt_keys('features.notes_library.canvas', 'zoom-out'), ready, group="zoom"),
            Command("actual-size", "Actual Size", run("actualSize"), "View", qt_keys('features.notes_library.canvas', 'actual-size'), ready, group="zoom"),
            Command("jump", "Jump to Card…", run("jump"), "View", qt_keys('features.notes_library.canvas', 'jump'), ready, group="find"),
        ]
        if self.board:
            import_files, promote = commands_from(board_file_actions(run))
            commands += [
                replace(import_files, enabled=editable, shortcut=qt_keys('features.notes_library.canvas', 'import')),
                replace(promote, enabled=lambda: editable() and state("embedded"), context=True),
                Command("note", "Note", run("add", "note"), "Insert", None, editable, group="board"),
                Command("upload", "Files from Computer…", run("add", "upload"), "Insert", None, editable,
                        group="board"),
                Command("board", "Board", run("add", "board"), "Insert", None, editable, group="board"),
                Command("heading", "Heading", run("add", "heading"), "Insert", None, editable, group="rich"),
                Command("todo", "To-do List", run("add", "todo"), "Insert", None, editable, group="rich"),
                Command("table", "Table", run("add", "table"), "Insert", None, editable, group="rich"),
                Command("swatch", "Color Swatch", run("add", "swatch"), "Insert", None, editable, group="rich"),
                Command("column", "Column", run("add", "column"), "Insert", None, editable, group="rich"),
                Command("draw", "Draw", run("draw"), "Insert", qt_keys('features.notes_library.canvas', 'draw'), editable, lambda: state("drawing"),
                        group="ink", scope="document"),
            ]
        return commands

    def context_menu(self, point):
        """Right-click: the card's own actions on a card, the board's commands elsewhere.

        The page picks the card under the pointer and lists what applies to it
        (the same list as the toolbar above a selected card).
        """
        if not self.ready or not self.web:
            return
        token, zoom = self.token, self.web.zoomFactor() or 1
        where = self.web.mapToGlobal(point)

        def listed(raw):
            if not self.active(token) or not self.web:
                return
            from ui_toolkit.qt.menus.commands import fill_context_menu
            menu = qt.QMenu(self)
            try:
                items = json.loads(raw or "[]")
            except ValueError:
                items = []
            for item in items:
                menu.addAction(str(item.get("label", "")),
                               lambda chosen=str(item.get("id", "")): self.call("runAction", chosen))
            if not items:
                fill_context_menu(menu, self.commands())
            if not menu.isEmpty():
                menu.exec(where)

        self.web.page().runJavaScript(
            f"board.contextAt({point.x() / zoom:.1f}, {point.y() / zoom:.1f})", 0, listed)

    @property
    def settling(self):
        return self.lookup.busy or self.slow_lookup.busy or self.operation.busy

    def cancel_reads(self):
        """Drop queued card requests and cancel those running; closing need not wait."""
        self.requests.clear()
        self.slow_requests.clear()
        self.lookup.request_cancel()
        self.slow_lookup.request_cancel()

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
            state = json.loads(self.read_js("state"))
            if not state["dirty"]:
                return True
        except ValueError as error:
            self.status.setText(str(error))
            return False
        from ..runtime import saves_on_leave
        # Page turns alone save without asking, wherever the board is stored.
        if state.get("quiet") or saves_on_leave(self.resource, self.writable):
            # Leaving continues once the save finishes (``resume_after_save``).
            self.save()
            return False
        answer = ask_to_save(self, "Unsaved canvas changes", "Save changes before leaving?")
        if answer == SAVE:
            self.save()
        return answer == DISCARD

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
            data = save_canvas(resource, snapshot, data, cancelled=cancelled)
            return token, canvas_snapshot(data, snapshot.path, previous=snapshot), version

        if self.busy:
            # read_js runs a nested event loop, so a save requested meanwhile
            # (shortcut, page turn, bridge) may already be writing this edit.
            return True
        self.web.setEnabled(False)
        self.operation.start(write, message="Saving canvas…")
        return True

    def edit_embedded(self, name):
        """Open a notebook stored in this board in the notebook editor.

        The notebook saves into its own member of the package (see
        ``better_canvas/members.py``), so the board's unsaved edits stay unsaved.
        """
        from ...better_canvas.members import AttachmentResource
        from ...better_canvas.embedded_notebooks import open_embedded_notebook
        snapshot = self.snapshot
        if not getattr(snapshot, "container", False) or not name.lower().endswith(".rmdoc"):
            return
        for window, resource in self.embedded_windows:
            if resource.name == name and not resource.closed:
                window.raise_()
                window.activateWindow()
                return
        if name not in snapshot.archive.members:
            self.status.setText("Save the board first, then edit this notebook.")
            return
        # In a tabbed library the notebook opens in a new tab, its breadcrumb
        # showing the board it is stored in.
        workspace = getattr(self.owner, "workspace", None)
        if getattr(workspace, "document_tabs", None) is not None:
            workspace.open_note(self.resource.path + "/" + name, new_tab=True)
            return
        resource = AttachmentResource(self.owner.library.provider, self.resource.path, name, writable=self.writable)
        try:
            from features.notebooks.documents.notebook import DESKTOP_MAX_ARCHIVE
            from features.notebooks.desktop.workspace import open_workspace
            document = open_embedded_notebook(resource, max_bytes=DESKTOP_MAX_ARCHIVE)
            window = open_workspace(self.window(), document=document)
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return
        window.setWindowTitle(resource.title)
        entry = (window, resource)
        self.embedded_windows.append(entry)
        window.destroyed.connect(lambda *_: self.embedded_windows.remove(entry)
                                 if entry in self.embedded_windows else None)

    def attachments_changed(self, key, changes):
        """An attachment of this board was saved elsewhere: show it, and treat it as on disk."""
        from ...better_canvas.members import board_key
        snapshot = self.snapshot
        if not getattr(snapshot, "container", False) or self.resource is None:
            return
        if key != board_key(self.owner.library.provider, self.resource.path):
            return
        for name, data in changes.items():
            if data is None:
                continue
            # The new bytes are now the file's: a later board save keeps them.
            snapshot.pool[name] = data
            snapshot.archive.members[name] = data
            if name.startswith("notes/"):
                self.call("refreshNote", name, data.decode("utf-8-sig", errors="replace"))
            else:
                self.call("refreshEmbedded", name)

    def saved_result(self, value, error):
        self.operation.hide()
        for resource in self.retiring:
            resource.close()
        self.retiring.clear()
        if self.web:
            self.web.setEnabled(True)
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
                    self.page_state = request
                elif request["op"] == "notice":
                    self.status.set_notice(request.get("text", ""))
                elif request["op"] == "view":
                    self.view_controls["zoom"].setText(f"{int(request['zoom'])}%")
                elif request["op"] == "save":
                    self.save()
                elif request["op"] == "editEmbedded":
                    self.edit_embedded(str(request.get("name", "")))
                elif slow_request(request):
                    # The page asks again after 15 seconds; one query is enough.
                    running = self.lane_requests[True] if self.slow_lookup.busy else None
                    if all(request.get("key") != other.get("key") for other in [*self.slow_requests, running or {}]):
                        self.slow_requests.append(request)
                else:
                    self.requests.append(request)
            self.next_query()
            self.next_query(slow=True)

        self.web.page().runJavaScript(script("drain"), 0, drained)

    def next_query(self, slow=False):
        lookup, requests = (self.slow_lookup, self.slow_requests) if slow else (self.lookup, self.requests)
        if lookup.busy or not requests or not self.active(self.token):
            return
        request = requests.pop(0)
        self.lane_requests[slow] = request
        library, path, token = self.owner.library, self.resource.path, self.token
        snapshot = self.snapshot
        self.query_token = token

        def work(report, cancelled):
            return token, query(
                library,
                path,
                request,
                visible=lambda *a, **kw: True,
                cancelled=cancelled,
                snapshot=snapshot,
            )

        lookup.start(work, show_progress=False)

    def queried(self, result, error, *, slow=False):
        if self.resource and self.owner.check_provider():
            if error and self.active(self.query_token):
                self.status.setText(error)
                # A card picture that failed still answers, so the page does
                # not keep waiting for it (and stop asking for others).
                request = self.lane_requests.get(slow) or {}
                if request.get("op") in ("preview", "embeddedPreview") and "key" in request:
                    self.call("receivePreview", request["key"], {"text": str(error)})
            elif result and self.active(result[0]):
                action, args = result[1]
                if action == "open":
                    self.open_card(args[0], args[1])
                elif action == "url":
                    qt.QDesktopServices.openUrl(qt.QUrl(args[0]))
                elif action == "reveal":
                    if hasattr(self.owner, "show_in_files"):
                        self.owner.show_in_files(args[0])
                elif action == "pens":
                    try:
                        desktop_pens().save(args[0])
                    except (OSError, ValueError) as failure:
                        self.status.setText(str(failure))
                else:
                    self.call(action, *args)
                    if action in ("promoted", "boardCreated"):
                        self.library_changed(args[1])
                    elif action == "linked":
                        self.library_changed(args[0])
                    elif action == "pickedAttachment" and args[1] and not args[2]:
                        self.library_changed(args[1])
            self.next_query(slow=slow)
        self.idle.emit()

    def open_card(self, path, fragment):
        """A file opened from a card gets its own tab, so the board stays open
        (with any unsaved changes) in this one."""
        workspace = getattr(self.owner, "workspace", None)
        if workspace is not None and hasattr(workspace, "open_note"):
            workspace.open_note(path, fragment=fragment, new_tab=True)
        else:
            self.owner.open_note(path, fragment=fragment)

    def library_changed(self, relative):
        """Show a file that an embedded card was moved to in the Files tree."""
        from posixpath import join
        library = self.owner.library
        mutate = getattr(self.owner, "mutate", None)
        if library is not None and mutate is not None:
            target = join(library.root, relative)
            mutate(lambda cancelled: target, leave=False)

    def show_member(self, member):
        """Select the card showing a file stored in this board (chosen in Files)."""
        if self.ready:
            self.call("focusMember", member)
        else:
            self.focus_member = member

    def clear(self):
        # Notebook windows opened from this board keep working: they save into
        # their own member of the package whether or not the board is open.
        self.embedded_windows = []
        self.token = ""
        self.ready = self.dirty_hint = False
        self.cancel_reads()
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
        self.status.set_notice("")
        self.status.clear()
        self.enable_view(False)
        self.place_footer()
