"""One text document per host tab or standalone editor window."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.status_line import StatusLine, style_status_bar
from commonUtils.ui.document_host import close_document
from services.documents.ui.prompts import show_error
from commonUtils.ui.tasks.operation_progress import OperationProgress
from commonUtils.ui.readers.reader_menus import RecentFiles
from commonUtils.filesystem.storage import cache_directory
from features.text_editor.ui.file_operations import FileOperations
from features.text_editor.ui.editing import EditingCommands
from features.text_editor.ui.syntax_settings import SyntaxSettings
from commonUtils.formats.code_language import language_label
from features.text_editor.ui.commands import CommandControls
from services.documents.ui.commands import CommandMenus, adopt_action, adopt_menu

# Menu order; Search sits before View as it always has.
TEXT_EDITOR_MENUS = ("File", "Edit", "Search", "View", "Compare", "Tools")


class EditorWindow(CommandControls, SyntaxSettings, EditingCommands, FileOperations, qt.QMainWindow):
    document_editor_name = 'Text Editor'
    document_editor_id = 'text'
    idle = qt.Signal()
    saved = qt.Signal(object)
    closed = qt.Signal()

    def __init__(self, *, history_path=None, preferences_path=None, service=None, create_blank=True):
        super().__init__()
        from services.documents.ui.editors import install_editor_dialogs
        install_editor_dialogs()
        self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Text Editor — Logistics")
        self.resize(1100, 780)
        self.setMinimumSize(640, 420)
        self._initialize_preferences(preferences_path)
        self.document_stack = qt.QStackedWidget(self)
        self.document_stack.currentChanged.connect(self._active_changed)
        self._opening_path = None
        from features.text_editor.ui.service import EditorService
        self.service = service or EditorService(qt.QApplication.instance(),
            history_path=history_path, preferences_path=preferences_path)
        self.service.register(self)
        self._queue = []
        self._close_pending = False
        self._done = None
        self._failed = None
        self.recent = RecentFiles(
            path=history_path
            or cache_directory(create=False) / "TextEditor" / "recent.json"
        )
        central = qt.QWidget()
        layout = qt.QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.external_bar = qt.QWidget()
        row = qt.QHBoxLayout(self.external_bar)
        row.setContentsMargins(4, 2, 4, 2)
        self.external_notice = qt.QLabel()
        self.external_notice.setWordWrap(True)
        reload = qt.QPushButton("Reload")
        reload.clicked.connect(self.reload_document)
        keep = qt.QPushButton("Keep Buffer")
        keep.clicked.connect(self._keep_buffer)
        compare = qt.QPushButton("Compare")
        compare.clicked.connect(self.compare_disk)
        merge = qt.QPushButton("Merge…")
        merge.clicked.connect(self.merge_disk)
        for widget in (self.external_notice, compare, merge, reload, keep):
            row.addWidget(widget)
        layout.addWidget(self.external_bar)
        self.external_bar.hide()
        layout.addWidget(self.document_stack, 1)
        self.task = OperationProgress(self)
        self.task.completed.connect(self._finished)
        layout.addWidget(self.task)
        self.setCentralWidget(central)
        self.watcher = qt.QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self._external_change)
        self.actions = {}
        self._build_menus()
        self._build_status()
        self._build_editing(layout)
        self._build_syntax_controls()
        self._build_command_controls()
        self._install_menus()
        # Save sits at the right end of the top row, as in the other editors
        # that open files in their own window.
        from commonUtils.ui.readers.reader_chrome import reader_button
        top = qt.QHBoxLayout()
        top.setContentsMargins(4, 2, 4, 0)
        top.addStretch(1)
        self.save_button = reader_button(central, "Save", action=self.actions["save"], icon="save")
        top.addWidget(self.save_button)
        layout.insertLayout(0, top)
        if create_blank:
            from features.text_editor.ui.document import Document
            self._add_document(Document())

    @property
    def current(self):
        return self.document_stack.currentWidget()

    @property
    def documents(self):
        return [self.document_stack.widget(index) for index in range(self.document_stack.count())]

    def document_entries(self):
        """The host owns tab navigation; this editor has one document."""
        return [(self.current.title if self.current else self.windowTitle(), None)]

    def show_error(self, error):
        show_error(self, "Text Editor", error)

    def action(self, menu, key, label, callback, shortcut=None, *, checkable=False):
        """Add the keyed action ``key`` to ``menu``: a menu name such as "Edit",
        or "View/Code Folding" for a submenu. Shortcuts stay configurable on the action.
        """
        action = qt.QAction(label, self)
        action.setCheckable(checkable)
        if shortcut is not None:
            action.setShortcut(qt.QKeySequence(shortcut))
        action.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.addAction(action)
        action.triggered.connect(lambda checked=False: callback())
        self.actions[key] = action
        top, _, submenu = menu.partition("/")
        self._add_menu_command(adopt_action(action, id=key, menu=top, submenu=submenu))
        return action

    def _add_menu_command(self, command):
        self._menu_commands.append(command)
        if getattr(self, "command_menus", None) is not None:
            self.command_menus.rebuild()

    def _install_menus(self):
        """Build the menu bar once every mixin has added its commands."""
        self.command_menus = CommandMenus(self, lambda: [self._menu_commands], menus=TEXT_EDITOR_MENUS,
                                          mnemonics=True)

    def _build_menus(self):
        self._menu_commands = []
        file = "File"
        for key, label, callback, shortcut in [
            ("new", "New", self.new_document, qt.QKeySequence.StandardKey.New),
            ("open", "Open…", self.open_dialog, qt.QKeySequence.StandardKey.Open),
            ("force", "Force Open as Text…", lambda: self.open_dialog(True), None),
            ("save", "Save", self.save_document, qt.QKeySequence.StandardKey.Save),
            (
                "save_as",
                "Save As…",
                lambda: self.save_document(save_as=True),
                qt.QKeySequence.StandardKey.SaveAs,
            ),
            ("save_all", "Save All", self.save_all, "Ctrl+Alt+S"),
            ("reload", "Reload from Disk", self.reload_document, None),
            (
                "close",
                "Close Document",
                lambda: close_document(self),
                qt.QKeySequence.StandardKey.Close,
            ),
            ("close_all", "Close All", self.close_all, None),
        ]:
            self.action(file, key, label, callback, shortcut)
        self.action(file, "restore_session", "Restore Editor Session…", lambda: self.service.session.restore_selected(self))
        self.action(file, "suspend_session", "Keep Session and Close Editors", self.service.suspend)
        self.recent_menu = qt.QMenu("Open Recent", self)
        self.recent_menu.aboutToShow.connect(self._recent_menu)
        self._add_menu_command(adopt_menu(self.recent_menu, id="open_recent", menu=file))
        edit = "Edit"
        self._edit_menu = edit
        for method, shortcut in [
            ("undo", qt.QKeySequence.StandardKey.Undo),
            ("redo", qt.QKeySequence.StandardKey.Redo),
            ("cut", qt.QKeySequence.StandardKey.Cut),
            ("copy", qt.QKeySequence.StandardKey.Copy),
            ("paste", qt.QKeySequence.StandardKey.Paste),
            ("selectAll", qt.QKeySequence.StandardKey.SelectAll),
        ]:
            self.action(
                edit,
                method,
                {"selectAll": "Select All"}.get(method, method.title()),
                lambda method=method: self.edit(method),
                shortcut,
            )
        self._view_menu = "View"

    def edit(self, method):
        from services.documents.ui.clipboard import clipboard_blocked
        from services.clipboard_policy import CLIPBOARD_COMMANDS
        if method in CLIPBOARD_COMMANDS and clipboard_blocked():
            return
        if self.current:
            editor = self.current.editor
            if editor.isReadOnly() and method in ("undo", "redo", "cut", "paste"):
                return
            getattr(editor, method)()

    def _recent_menu(self):
        self.recent_menu.clear()
        for path in self.recent.paths()[:12]:
            action = self.recent_menu.addAction(path.name.replace("&", "&&"))
            action.setToolTip(str(path))
            action.triggered.connect(
                lambda checked=False, path=path: self.open_path(path)
            )
        if not self.recent_menu.actions():
            self.recent_menu.addAction("No recent files").setEnabled(False)

    def _build_status(self):
        self.position = StatusLine()
        self.statusBar().addWidget(self.position, 1)
        style_status_bar(self.statusBar())

    def _document_changed(self, document):
        if document is self.current:
            self._active_changed()

    def _active_changed(self, *args):
        if not hasattr(self, "position"):
            return
        document = self.current
        if hasattr(self, "search"):
            self.search.set_editor(document.editor if document else None)
        if document:
            if document.editor.hasFocus():
                self.service.window = self
            cursor = document.editor.textCursor()
            self.position.setText(
                f"Ln {cursor.blockNumber() + 1}, Col {cursor.positionInBlock() + 1} · {document.editor.blockCount()} lines · {document.encoding.upper()}"
            )
            if hasattr(self, "encoding_button"):
                self._editing_status(document)
            if hasattr(self, "language_button"):
                self.language_button.setText(
                    ('Automatic · ' if document.language_selection.automatic else '')
                    + language_label(document.language)
                )
            if "indent_guides" in self.actions:
                self.actions["indent_guides"].setChecked(document.editor.indent_guides)
            if "comment" in self.actions:
                self.actions["comment"].setEnabled(
                    document.editor.comment_prefix is not None
                )
            self.setWindowTitle(f"{document.title} — Text Editor — Logistics")
            if not hasattr(self, '_file_icon_path') or self._file_icon_path != document.path:
                self._file_icon_path = document.path
                provider = qt.QFileIconProvider()
                self.setWindowIcon(provider.icon(qt.QFileInfo(str(document.path))) if document.path else
                                   provider.icon(qt.QFileIconProvider.IconType.File))
            if document.external_changed and not document.external_acknowledged:
                self.external_bar.show()
            else:
                self.external_bar.hide()
        else:
            self.position.clear()
        self._update_actions()

    def _update_actions(self):
        if not hasattr(self, "actions"):
            return
        for key in ("save", "save_as", "save_all", "reload", "close", "close_all"):
            if key in self.actions:
                self.actions[key].setEnabled(
                    self.current is not None and not self.task.busy
                )

    def _keep_buffer(self):
        if self.current:
            self.current.external_acknowledged = True
        self.external_bar.hide()

    def request_close(self):
        from commonUtils.ui.document_host import CloseOutcome, close_document
        accepted = close_document(self)
        if accepted:
            return CloseOutcome.ACCEPTED
        return CloseOutcome.PENDING if self._close_pending else CloseOutcome.VETOED

    def closeEvent(self, event):
        from commonUtils.ui.resources.picker import resource_tasks_pending
        if resource_tasks_pending(self):
            event.ignore()
            return
        if self.task.busy or self._queue or not self.search.prepare_close():
            self._close_pending = True
            event.ignore()
            return
        if self.prepare_close():
            self.options["geometry_str"] = (
                self.saveGeometry().toHex().data().decode("ascii")
            )
            self._preference_timer.stop()
            self._save_preferences()
            event.accept()
            self.closed.emit()
        else:
            self._close_pending = self.task.busy
            event.ignore()
