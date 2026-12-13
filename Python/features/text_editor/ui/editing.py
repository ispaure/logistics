"""Editor commands and status controls; native text navigation remains Qt-owned."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.appearance.typography import setting_size
from commonUtils.ui import pyside as qt
from commonUtils.persistence.text import ENCODINGS
from commonUtils.ui.code_editor.search import SearchPanel


class EditingCommands:
    def _build_editing(self, layout):
        self._build_editor_search(layout)
        self._build_editor_line_commands()
        self._build_editor_structure_commands()
        self._build_editor_preferences()
        self.escape = qt.QShortcut(qt.QKeySequence("Escape"), self)
        for key in ('font', 'zoom_in', 'zoom_out', 'wrap', 'numbers', 'whitespace', 'auto_indent', 'auto_pairs'):
            self.actions[key].setVisible(False)
            self.actions[key].setShortcut(qt.QKeySequence())
        self.escape.setContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.escape.activated.connect(self.escape_editor)
        self.encoding_button = self._status_button("Encoding", self.choose_encoding)
        self.endings_button = self._status_button("Line endings", self.choose_endings)
        self.indent_button = self._status_button("Indentation", self.choose_indentation)
        self._active_changed()

    def _build_editor_search(self, layout):
        """Build the retained search panel and its navigation commands."""
        self.search = SearchPanel(self)
        layout.insertWidget(layout.count() - 1, self.search)
        self.search.idle.connect(self.idle)
        self.search.idle.connect(self._search_idle)
        menu = qt.QMenu("&Search", self)
        self.menuBar().insertMenu(self._view_menu.menuAction(), menu)
        for key, label, callback, shortcut in [
            (
                "find",
                "Find…",
                lambda: self.search.open(),
                qt.QKeySequence.StandardKey.Find,
            ),
            ("replace", "Replace…", lambda: self.search.open(True), "Ctrl+H"),
            ("find_next", "Find Next", self.search.find, "F3"),
            (
                "find_previous",
                "Find Previous",
                lambda: self.search.find(-1),
                "Shift+F3",
            ),
            ("goto", "Go to Line / Column…", self.go_to, "Ctrl+G"),
        ]:
            self.action(menu, key, label, callback, shortcut)

    def _build_editor_line_commands(self):
        """Build line, selection and multi-cursor editing commands."""
        for key, label, callback, shortcut in [
            (
                "duplicate",
                "Duplicate Line / Selection",
                lambda: self.edit("duplicate"),
                "Ctrl+D",
            ),
            (
                "delete_line",
                "Delete Line",
                lambda: self.edit("delete_line"),
                "Ctrl+Shift+K",
            ),
            (
                "move_up",
                "Move Lines Up",
                lambda: self.current.editor.move_lines(-1) if self.current else None,
                "Alt+Up",
            ),
            (
                "move_down",
                "Move Lines Down",
                lambda: self.current.editor.move_lines(1) if self.current else None,
                "Alt+Down",
            ),
            (
                "comment",
                "Toggle Line Comment",
                lambda: self.edit("toggle_comment"),
                "Ctrl+/",
            ),
            (
                "indent",
                "Indent",
                lambda: self.current.editor.indent() if self.current else None,
                None,
            ),
            (
                "unindent",
                "Unindent",
                lambda: self.current.editor.indent(True) if self.current else None,
                None,
            ),
        ]:
            self.action(self._edit_menu, key, label, callback, shortcut)
        self.action(self._edit_menu, "next_occurrence", "Add Next Occurrence", lambda: self.edit("add_next_occurrence"), "Ctrl+Alt+D")
        self.action(self._edit_menu, "rectangle", "Rectangular Selection from Selection", lambda: self.edit("rectangular_selection"))
        self.action(self._edit_menu, "clear_cursors", "Clear Extra Cursors", lambda: self.edit("clear_extra_cursors"))

    def _build_editor_structure_commands(self):
        """Build folding/split/compare, structured-data and text-transform command groups."""
        folding = self._view_menu.addMenu("Code Folding")
        for key, label, method in [("fold_current", "Toggle Current Fold", "fold_current"),
                                   ("fold_all", "Fold All", "fold_all"),
                                   ("unfold_all", "Unfold All", "unfold_all")]:
            self.action(folding, key, label, lambda method=method: self.edit(method))
        self.action(self._view_menu, "indent_guides", "Indentation Guides", self.toggle_guides, checkable=True)
        self.actions["indent_guides"].setChecked(True)
        views = self._view_menu.addMenu("Document Views")
        for key, label, orientation in [
            ("split_vertical", "Split Side by Side", qt.Qt.Orientation.Horizontal),
            ("split_horizontal", "Split Above / Below", qt.Qt.Orientation.Vertical),
            ("single_view", "Single View", None),
        ]:
            self.action(views, key, label, lambda orientation=orientation: self.split_document(orientation))
        compare = self.menuBar().addMenu("&Compare")
        self.action(compare, "compare_disk", "Compare with Disk", self.compare_disk)
        self.action(compare, "compare_file", "Compare with Another File…", self.compare_file)
        self.action(compare, "merge_disk", "Merge Disk Changes…", self.merge_disk)
        tools = self.menuBar().addMenu("&Tools")
        for language in ("json", "xml"):
            for operation in ("format", "validate"):
                self.action(tools, operation + "_" + language,
                            operation.title() + " " + language.upper(),
                            lambda language=language, operation=operation:
                            self.structured_text(language, operation))
        transforms = self._edit_menu.addMenu("Text Transformations")
        for key, label in [
            ("sort", "Sort Lines Ascending"), ("sort_reverse", "Sort Lines Descending"),
            ("unique", "Remove Duplicate Lines"), ("trim", "Trim Trailing Whitespace"),
            ("upper", "UPPERCASE"), ("lower", "lowercase"), ("title", "Title Case"),
            ("tabs_to_spaces", "Tabs to Spaces"), ("spaces_to_tabs", "Leading Spaces to Tabs"),
            ("number", "Number Lines…"),
        ]:
            self.action(transforms, "transform_" + key, label,
                        lambda key=key: self.transform_text(key))

    def _build_editor_preferences(self):
        """Build existing view/preference actions before shortcut and status reconciliation."""
        for key, label in [
            ("wrap", "Word Wrap"),
            ("numbers", "Line Numbers"),
            ("whitespace", "Show Whitespace"),
            ("auto_indent", "Automatic Indentation"),
            ("auto_pairs", "Auto-close Brackets / Quotes"),
        ]:
            self.action(
                self._view_menu,
                key,
                label,
                lambda key=key: self.toggle_option(key),
                checkable=True,
            )
        self.action(self._view_menu, "font", "Choose Font…", self.choose_font)
        from desktop.settings.window import open_settings
        self.action(self._view_menu, 'logistics_settings', 'Logistics Settings…',
                    lambda: open_settings(self, 'feature:text_editor'))
        self.action(
            self._view_menu,
            "zoom_in",
            "Increase Font Size",
            lambda: self.zoom(1),
            qt.QKeySequence.StandardKey.ZoomIn,
        )
        self.action(
            self._view_menu,
            "zoom_out",
            "Decrease Font Size",
            lambda: self.zoom(-1),
            qt.QKeySequence.StandardKey.ZoomOut,
        )
        self.action(
            self._view_menu,
            "zoom_reset",
            "Reset Font Size",
            lambda: self.zoom(0),
            "Ctrl+0",
        )

    def _status_button(self, name, callback):
        button = qt.QToolButton()
        button.setAutoRaise(True)
        button.setAccessibleName(name)
        button.clicked.connect(callback)
        self.statusBar().addPermanentWidget(button)
        return button

    def _search_idle(self):
        if self._close_pending and not self.task.busy:
            self._close_pending = False
            self.close()

    def go_to(self):
        if not self.current:
            return
        value, ok = qt.QInputDialog.getText(
            self, "Go to Line / Column", "Line[:column], starting at 1:"
        )
        if not ok:
            return
        try:
            parts = value.split(":")
            line = int(parts[0])
            column = int(parts[1]) if len(parts) == 2 else 1
            if (
                len(parts) > 2
                or line < 1
                or line > self.current.editor.blockCount()
                or column < 1
            ):
                raise ValueError()
            block = self.current.editor.document().findBlockByNumber(line - 1)
            offset = len(block.text()[: column - 1].encode("utf-16-le")) // 2
            cursor = qt.QTextCursor(block)
            cursor.setPosition(block.position() + offset)
            self.current.editor.setTextCursor(cursor)
            self.current.editor.setFocus()
        except ValueError:
            self.show_error(
                "Enter an existing line and a positive column, such as 12:4."
            )

    def toggle_option(self, key):
        if not self.current:
            return
        editor = self.current.editor
        enabled = self.actions[key].isChecked()
        if key == "wrap":
            editor.setLineWrapMode(
                qt.QPlainTextEdit.LineWrapMode.WidgetWidth
                if enabled
                else qt.QPlainTextEdit.LineWrapMode.NoWrap
            )
        elif key == "numbers":
            editor.line_numbers = enabled
            editor.update_gutter()
        elif key == "whitespace":
            option = editor.document().defaultTextOption()
            flags = option.flags()
            flag = (
                qt.QTextOption.Flag.ShowTabsAndSpaces
                | qt.QTextOption.Flag.ShowLineAndParagraphSeparators
            )
            option.setFlags(flags | flag if enabled else flags & ~flag)
            editor.document().setDefaultTextOption(option)
        else:
            setattr(editor, key, enabled)
        self._preferences_changed()

    def choose_font(self):
        from desktop.settings.window import open_settings
        open_settings(self, 'commonutils')

    def zoom(self, direction):
        if self.current:
            from features.text_editor.preferences import DEFAULTS
            self.current.editor.set_font_size(
                DEFAULTS["font_size_int"] if direction == 0
                else setting_size(self.current.editor.font()) + direction
            )

    def choose_encoding(self):
        if not self.current or self.task.busy:
            return
        value, ok = qt.QInputDialog.getItem(
            self,
            "Output Encoding",
            "Convert on the next save (unrepresentable characters cause an error):",
            ENCODINGS,
            0,
            False,
        )
        if ok:
            self.current.encoding = value
            self.current.bom_override = b"" if value == "utf-8" else None
            self.current.editor.document().setModified(True)
            self.current.changed.emit()
            self._active_changed()

    def choose_endings(self):
        if not self.current or self.task.busy:
            return
        names = ["LF", "CRLF", "CR"]
        value, ok = qt.QInputDialog.getItem(
            self,
            "Line Endings",
            "Convert every line ending on the next save:",
            names,
            0,
            False,
        )
        if ok:
            self.current.newline_override = dict(zip(names, ["\n", "\r\n", "\r"]))[
                value
            ]
            self.current.editor.document().setModified(True)
            self.current.changed.emit()
            self._active_changed()

    def choose_indentation(self):
        if not self.preferences.custom:
            from desktop.settings.window import open_settings
            open_settings(self, 'feature:text_editor')
            return
        if not self.current:
            return
        width, ok = qt.QInputDialog.getInt(
            self,
            "Indentation Width",
            "Columns per tab / indentation:",
            self.current.editor.indent_width,
            1,
            16,
        )
        if not ok:
            return
        mode, ok = qt.QInputDialog.getItem(
            self,
            "Indentation Mode",
            "Insert:",
            ("Spaces", "Tabs"),
            int(self.current.editor.use_tabs),
            False,
        )
        if ok:
            self.current.editor.indent_width = width
            self.current.editor.use_tabs = mode == "Tabs"
            self.current.editor.update_tab_width()
            self._preferences_changed()
            self._active_changed()

    def _editing_status(self, document):
        editor = document.editor
        cursor = editor.textCursor()
        selection = len(cursor.selectedText())
        preceding = cursor.block().text().encode('utf-16-le')[:cursor.positionInBlock() * 2]
        column = len(preceding.decode('utf-16-le', errors='ignore')) + 1
        self.position.setText(
            f"Ln {cursor.blockNumber() + 1}, Col {column} · {editor.blockCount():,} lines"
            + (f" · {selection:,} selected" if selection else "")
            + (" · Simple mode" if document.simple else "")
        )
        self.encoding_button.setText(
            document.encoding.upper() + (" BOM" if document.snapshot.bom else "")
        )
        endings = document.newline_override or document.snapshot.newline
        self.endings_button.setText(
            {
                "\n": "LF",
                "\r\n": "CRLF",
                "\r": "CR",
                "\u2028": "Unicode LS",
                "\u2029": "Unicode PS",
            }[endings]
            + (
                " mixed"
                if document.snapshot.mixed_endings and document.newline_override is None
                else ""
            )
        )
        self.indent_button.setText(
            ("Tabs" if editor.use_tabs else "Spaces") + f": {editor.indent_width}"
        )
        for key, value in [
            ("wrap", editor.lineWrapMode() != qt.QPlainTextEdit.LineWrapMode.NoWrap),
            ("numbers", editor.line_numbers),
            (
                "whitespace",
                bool(
                    editor.document().defaultTextOption().flags()
                    & qt.QTextOption.Flag.ShowTabsAndSpaces
                ),
            ),
            ("auto_indent", editor.auto_indent),
            ("auto_pairs", editor.auto_pairs),
        ]:
            with qt.QSignalBlocker(self.actions[key]):
                self.actions[key].setChecked(value)

    def _preferences_changed(self):
        pass

    def transform_text(self, command):
        if not self.current:
            return
        start = 1
        if command == "number":
            start, accepted = qt.QInputDialog.getInt(self, "Number Lines", "Starting number:", 1)
            if not accepted:
                return
        self.current.editor.transform(command, start=start)

    def structured_text(self, language, operation):
        from commonUtils.ui.code_editor.formatting import format_text, validate_text
        if not self.current:
            return
        editor = self.current.editor
        if editor.isReadOnly() and operation == "format":
            return
        cursor = editor.textCursor()
        if not cursor.hasSelection():
            cursor.select(qt.QTextCursor.SelectionType.Document)
        text = cursor.selectedText().replace("\u2029", "\n")
        try:
            if operation == "validate":
                validate_text(text, language)
                self.statusBar().showMessage(language.upper() + " is valid", 5000)
            else:
                result = format_text(text, language, editor.indent_width)
                if text != result:
                    cursor.beginEditBlock()
                    cursor.insertText(result)
                    cursor.endEditBlock()
                    editor.setTextCursor(cursor)
        except Exception as error:
            self.show_error(error)

    def merge_disk(self):
        from services.documents.storage import read_local_document as read_text_file
        from commonUtils.persistence.merge import merge_text
        from commonUtils.ui.code_editor.merge import MergeDialog
        document = self.current
        if not document or not document.path or self.task.busy:
            self.show_error('Open a saved document to merge disk changes.'); return
        original = document.editor.toPlainText()
        snapshot = document.snapshot
        base = snapshot.text
        def work():
            disk = read_text_file(snapshot.path, encoding=snapshot.encoding)
            return disk, merge_text(base, original, disk.text)
        def done(payload):
            disk, model = payload
            def apply(text):
                if self.task.busy or document.snapshot is not snapshot or document.editor.isReadOnly() or document.editor.toPlainText() != original:
                    raise ValueError('The buffer changed or is busy. Reopen the merge.')
                if read_text_file(document.path, encoding=disk.encoding).original != disk.original:
                    raise ValueError('The file changed on disk. Reopen the merge.')
                cursor = qt.QTextCursor(document.editor.document())
                cursor.beginEditBlock(); cursor.select(qt.QTextCursor.SelectionType.Document)
                cursor.insertText(text); cursor.endEditBlock()
                document.snapshot = disk
                document.external_changed = False
                document.external_acknowledged = False
                self._active_changed()
            dialog = MergeDialog(model, self, apply=apply, left_name='Editor buffer', right_name='File on disk', path=document.path)
            from services.editors.ui.fonts import bind_code_views
            bind_code_views(dialog, self.preferences.font_path)
            dialog.show()
        self._run(work, done, message='Preparing merge…')

    def compare_disk(self):
        if self.current and self.current.path:
            self.compare_path(self.current.path)
        else:
            self.show_error("Save the document first, or compare with another file.")

    def compare_file(self):
        path, _ = qt.QFileDialog.getOpenFileName(self, "Compare with another file", "", "All files (*)")
        if path:
            self.compare_path(path)

    def compare_path(self, path):
        from services.documents.storage import read_local_document as read_text_file
        from commonUtils.ui.code_editor.diff import compare_text, DiffDialog, apply_change
        if not self.current or self.task.busy:
            return
        document = self.current
        right = document.editor.toPlainText()
        review_revision = [document.editor.document().revision()]
        encoding = document.snapshot.encoding if document.path and str(document.path) == str(path) else None
        def work():
            left = read_text_file(path, encoding=encoding).text
            return compare_text(left, right, str(path), document.title)
        def apply(model, index):
            editor = document.editor
            if self.task.busy or editor.isReadOnly():
                raise ValueError("The buffer is busy or read-only.")
            start, end, replacement = apply_change(model, index, editor.toPlainText())
            if editor.document().revision() != review_revision[0]:
                raise ValueError("The buffer history changed. Reopen the diff before applying changes.")
            current = editor.toPlainText()
            cursor = qt.QTextCursor(editor.document())
            cursor.setPosition(len(current[:start].encode("utf-16-le")) // 2)
            cursor.setPosition(len(current[:end].encode("utf-16-le")) // 2,
                               qt.QTextCursor.MoveMode.KeepAnchor)
            cursor.beginEditBlock()
            cursor.insertText(replacement)
            cursor.endEditBlock()
            editor.setTextCursor(cursor)
            review_revision[0] = editor.document().revision()
            return editor.toPlainText()
        def done(model):
            def history(action, expected):
                editor = document.editor
                if self.task.busy or editor.isReadOnly():
                    raise ValueError("The buffer is busy or read-only.")
                if editor.toPlainText() != expected.right:
                    raise ValueError("The buffer changed after comparison. Reopen the diff before applying changes.")
                if editor.document().revision() != review_revision[0]:
                    raise ValueError("The buffer history changed. Reopen the diff before undoing or redoing changes.")
                action()
                review_revision[0] = editor.document().revision()
                return editor.toPlainText()
            dialog = DiffDialog(model, self, left_name=str(path), right_name=document.title, apply=apply, path=document.path,
                                undo=lambda expected: history(document.editor.undo, expected),
                                redo=lambda expected: history(document.editor.redo, expected))
            from services.editors.ui.fonts import bind_code_views
            bind_code_views(dialog, self.preferences.font_path)
            dialog.show()
        self._run(work, done, message="Comparing files…")

    def split_document(self, orientation):
        if not self.current:
            return
        document = self.current
        had_secondary = document.views.secondary is not None
        document.views.set_split(orientation)
        if not had_secondary and document.views.secondary is not None:
            editor = document.views.secondary
            from services.editors.ui.fonts import code_font
            code_font(self.preferences.font_path).bind(editor)
            editor.cursorPositionChanged.connect(document.changed)
            editor.focused.connect(document.changed)
            editor.verticalScrollBar().valueChanged.connect(self.service.session.changed)
            editor.horizontalScrollBar().valueChanged.connect(self.service.session.changed)
            editor.zoom_changed.connect(self._preferences_changed)
        self.service.session.changed()
        self._active_changed()

    def escape_editor(self):
        if self.current and self.current.editor.extra_cursors:
            self.current.editor.clear_extra_cursors()
        else:
            self.search.close_panel()

    def toggle_guides(self):
        if self.current:
            for editor in (self.current.views.primary, self.current.views.secondary):
                if editor is not None:
                    editor.indent_guides = self.actions["indent_guides"].isChecked()
                    editor.viewport().update()
