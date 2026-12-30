"""The desktop Notes Library documents that take dropped files.

The rules (what a drop becomes) are in ``features.notes_library.files.drops``; the
Qt flow that finds the document under the pointer and runs each drop is in
``ui_toolkit.qt.documents.file_drops``. A surface here only answers three
questions for its kind of document:

* ``document()``: which library document is open and can take a drop now;
* ``locate(widget, position)``: where the drop landed (a text cursor, a page
  point), switching the Markdown reading view to editing first; ``position``
  is None for a paste, which goes to the text cursor;
* ``place(where, content)``: put the prepared result there.

Editors offer their surface through ``file_drop_surface(widget)``:
``DocumentPresentation`` for Markdown notes and notebooks, the canvas editor
for ``.canvas`` / ``.bettercanvas`` boards (also in its own window).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from dataclasses import dataclass
from typing import Callable

from commonUtils.ui import pyside as qt
from ui_toolkit.qt.documents.file_drops import library_token, web_point
from ...files.drops import prepare_drop, usable_files


@dataclass(frozen=True)
class DropAnchor:
    """Where one drop landed, and on which library document."""
    library: object
    document: str
    where: object
    still_here: Callable[[], bool]


class LibraryDropSurface:
    target = None  # a drops.drop_target kind
    takes_outside_files = True

    def __init__(self, owner, widget):
        self.owner, self.widget = owner, widget

    # -- what each kind of document answers --------------------------------

    def document(self):
        raise NotImplementedError

    def locate(self, widget, position):
        """``(where, still_here)`` for a drop, or None to ignore it."""
        raise NotImplementedError

    def place(self, where, content):
        raise NotImplementedError

    # -- the shared flow (see ui_toolkit.qt.documents.file_drops) -------------

    def accepts(self, dropped):
        if self.document() is None:
            return False
        if dropped.local:
            return self.takes_outside_files
        return dropped.library == library_token(self.owner)

    def usable(self, dropped):
        return usable_files(self.target, dropped.items)

    def anchor(self, widget, position):
        document = self.document()
        located = self.locate(widget, position) if document is not None else None
        if located is None:
            return None
        where, still_here = located
        return DropAnchor(self.owner.library, document, where, still_here)

    def prepare(self, anchor, dropped, paths, cancelled, *, resume=None):
        return prepare_drop(anchor.library, self.target, anchor.document, paths,
                            local=dropped.local, cancelled=cancelled, resume=resume)

    def deliver(self, anchor, prepared):
        if anchor.still_here():
            self.place(anchor.where, prepared.content)
        self.refresh_copies(prepared)

    def refresh_copies(self, prepared):
        if prepared.copied and not getattr(self.owner, 'closing', False):
            # Show the copy in Files, as a card moved to the library is shown.
            window = getattr(self.owner, 'workspace', None) or self.owner
            mutate = getattr(window, 'mutate', None)
            if mutate is not None:
                last = prepared.copied[-1]
                mutate(lambda cancelled: last, leave=False, reveal=False)


def recover_attachments(parent, prepared):
    box = qt.QMessageBox(parent)
    box.setWindowTitle('Attachment import interrupted')
    box.setTextFormat(qt.Qt.TextFormat.PlainText)
    box.setText(prepared.interruption.message)
    retry = box.addButton(qt.QMessageBox.StandardButton.Retry)
    insert = box.addButton('Insert available links', qt.QMessageBox.ButtonRole.ActionRole) if prepared.content else None
    box.setDefaultButton(box.addButton(qt.QMessageBox.StandardButton.Cancel))
    box.exec()
    clicked = box.clickedButton()
    box.deleteLater()
    if clicked is retry:
        return 'retry'
    return 'insert' if insert is not None and clicked is insert else 'cancel'


class MarkdownDrops(LibraryDropSurface):
    """A wiki link where the file was dropped in an open note."""
    target = 'markdown'

    def __init__(self, owner):
        super().__init__(owner, owner.viewer)

    def areas(self):
        """Where files can arrive: dropped on the reading view, Source or Formatted
        (their viewports), or pasted into an editor."""
        viewer = self.owner.viewer
        return (viewer.browser.viewport(), viewer.editor.viewport(), viewer.formatted_editor.viewport(),
                viewer.editor, viewer.formatted_editor)

    def document(self):
        owner = self.owner
        if (owner.library is None or owner.locked or owner.closing or owner.index < 0
                or owner.document_stack.currentWidget() is not owner.viewer or owner.storage.path is None
                or not owner.viewer.allow_edit or not owner.library.writable):
            return None
        path = owner.history[owner.index]
        return path if path.lower().endswith(('.md', '.markdown')) else None

    def locate(self, widget, position):
        viewer = self.owner.viewer
        if position is None:  # pasted: at the text cursor of the editor in use
            if not viewer.edit_button.isChecked():
                return None
            editor = viewer.active_editor()
            return (editor, editor.textCursor()), self.still_editing(editor)
        point = position.toPoint()
        if widget is viewer.browser.viewport():
            viewer.set_editing(True)
            if not viewer.edit_button.isChecked():
                return None
        editor = viewer.active_editor()
        if widget is not editor.viewport():
            point = editor.viewport().mapFromGlobal(widget.mapToGlobal(point))
        return (editor, editor.cursorForPosition(point)), self.still_editing(editor)

    def recover(self, anchor, prepared):
        if anchor.still_here():
            choice = recover_attachments(self.widget, prepared)
            if anchor.still_here() and choice in ('retry', 'insert'):
                return choice
        self.refresh_copies(prepared)
        return 'cancel'

    def still_editing(self, editor):
        viewer, document, index = self.owner.viewer, self.document(), self.owner.index
        return lambda: (viewer.isVisible() and self.document() == document and self.owner.index == index
                        and viewer.edit_button.isChecked() and viewer.active_editor() is editor)

    def place(self, where, text):
        from ui_toolkit.qt.documents.markdown.drops import place_markdown
        place_markdown(*where, text)


class CanvasDrops(LibraryDropSurface):
    """A file card where the file was dropped on a board."""

    def __init__(self, editor):
        super().__init__(editor.owner, editor)

    @property
    def target(self):
        return 'board' if self.widget.board else 'canvas'

    @property
    def takes_outside_files(self):
        # A Better Canvas board stores outside files in itself: its page embeds them.
        return not self.widget.board

    def document(self):
        editor = self.widget
        if (editor.web and editor.ready and editor.writable and editor.resource
                and getattr(self.owner, 'library', None) is not None):
            return editor.resource.path
        return None

    def locate(self, widget, position):
        editor, token = self.widget, self.widget.token
        if position is None:  # the board page handles its own pastes
            return None
        return web_point(editor.web, widget, position), lambda: editor.token == token and self.document()

    def place(self, point, files):
        self.widget.call('dropFiles', files, *point)


class NotebookDrops(LibraryDropSurface):
    """Pictures dropped on a notebook page become notebook pictures."""
    target = 'notebook'

    def __init__(self, owner, workspace):
        super().__init__(owner, workspace)

    def document(self):
        owner, workspace = self.owner, self.widget
        document = getattr(workspace, 'document', None)
        if (owner.library is None or owner.locked or owner.index < 0 or getattr(workspace, 'web', None) is None
                or document is None or not document.writable):
            return None
        return owner.history[owner.index]

    def locate(self, widget, position):
        web = self.widget.web
        if position is None:  # the notebook page handles its own pastes
            return None
        return web_point(web, widget, position), lambda: self.document() is not None and self.widget.web is web

    def place(self, point, sources):
        x, y = point
        for offset, source in enumerate(sources):
            arguments = ','.join(json.dumps(value) for value in (source, x + offset * 30, y + offset * 30))
            self.widget.web.page().runJavaScript(f'window.notebookDropImage && window.notebookDropImage({arguments})')
