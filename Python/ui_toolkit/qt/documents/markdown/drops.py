"""Files dropped or pasted into a Markdown file that is not in a Notes Library.

The flow is ``ui_toolkit.qt.documents.file_drops``'s; the rules are
``services.documents.authoring.attachment_links``. A dropped file is linked
where it is, by a relative path. A pasted picture, or a file no relative path
reaches (another drive), is first saved where the user chooses; the save
dialog starts in the note's folder. A copy saved somewhere the note still
cannot reach is refused with an explanation.

Windows hosting a Markdown viewer offer this surface from
``file_drop_surface(widget)`` with ``markdown_drop_surface``.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from commonUtils.ui import pyside as qt
from services.documents.authoring.attachment_links import (
    LinkPlan, carry_out, relative_target, unreachable_message)
from services.documents.dropped_files import PastedFile
from ui_toolkit.qt.documents.file_drops import refuse_drop


@dataclass(frozen=True)
class NoteAnchor:
    note: Path
    where: object
    still_here: Callable[[], bool]


def markdown_drop_surface(viewer, widget):
    """The surface of ``viewer`` (a commonUtils MarkdownViewer) when ``widget`` is one of its text areas."""
    surface = getattr(viewer, '_file_drops', None)
    if surface is None:
        surface = viewer._file_drops = MarkdownFileDrops(viewer)
    return surface if widget in surface.areas() else None


def local_note(viewer):
    """The open Markdown file on this device, or None (unsaved, or kept in other storage)."""
    storage = getattr(viewer, 'storage', None)
    resource = getattr(storage, 'resource', None)
    if resource is not None:
        from services.documents.authoring.media_attachments import writable_destination
        provider = resource.provider
        if not writable_destination(provider):
            return None
        return Path(provider.root) / resource.path
    path = viewer.current_path
    return Path(path) if path is not None and Path(path).is_absolute() and Path(path).is_file() else None


class MarkdownFileDrops:
    def __init__(self, viewer):
        self.viewer = self.widget = viewer

    def areas(self):
        viewer = self.viewer
        return (viewer.browser.viewport(), viewer.editor.viewport(), viewer.formatted_editor.viewport(),
                viewer.editor, viewer.formatted_editor)

    # -- the shared flow (see ui_toolkit.qt.documents.file_drops) -------------

    def accepts(self, dropped):
        return dropped.local and self.viewer.allow_edit

    def usable(self, dropped):
        paths, refused = [], []
        for item in dropped.items:
            if isinstance(item, PastedFile):
                paths.append(item)
            elif item[1]:
                refused.append(f'“{Path(item[0]).name}” is a folder. Drop files to link them.')
            else:
                paths.append(Path(item[0]))
        return paths, refused

    def anchor(self, widget, position):
        viewer = self.viewer
        note = local_note(viewer)
        if note is None:
            refuse_drop('Save this note on this device first, so its links can point to files next to it.'
                        if viewer.current_path is None or getattr(viewer, 'storage', None) is None else
                        'Files can be linked only from notes stored on this device.')
            return None
        if widget is viewer.browser.viewport():
            viewer.set_editing(True)
        if not viewer.edit_button.isChecked():
            return None
        editor = viewer.active_editor()
        if position is None:
            cursor = editor.textCursor()
        else:
            point = position.toPoint()
            if widget is not editor.viewport():
                point = editor.viewport().mapFromGlobal(widget.mapToGlobal(point))
            cursor = editor.cursorForPosition(point)

        def still_here():
            return (local_note(viewer) == note and viewer.edit_button.isChecked()
                    and viewer.active_editor() is editor)
        return NoteAnchor(note, (editor, cursor), still_here)

    def choose(self, anchor, dropped, items):
        """Plans for each file; asks where to save pasted pictures and unreachable files."""
        plans, refused = [], []
        for item in items:
            if isinstance(item, PastedFile):
                destination = self.ask_destination(anchor.note, item.name, 'Save Pasted Picture')
                source = item.data
            elif relative_target(anchor.note, item) is not None:
                plans.append(LinkPlan(item))
                continue
            else:
                destination = self.ask_destination(anchor.note, item.name, f'Save a Copy of “{item.name}”')
                source = item
            if destination is None:
                continue
            if relative_target(anchor.note, destination) is None:
                refused.append(unreachable_message(destination.name))
                continue
            plans.append(LinkPlan(destination, source))
        if refused:
            refuse_drop('\n\n'.join(refused))
        return plans

    def ask_destination(self, note, name, title):
        """Where to save ``name`` for ``note``; the dialog opens in the note's folder."""
        chosen, _filter = qt.QFileDialog.getSaveFileName(self.viewer.window(), title, str(note.parent / name))
        return Path(chosen) if chosen else None

    def prepare(self, anchor, dropped, plans, cancelled):
        return carry_out(anchor.note, plans, cancelled=cancelled)

    def deliver(self, anchor, text):
        if anchor.still_here() and text:
            place_markdown(*anchor.where, text)


def place_markdown(editor, cursor, text):
    """Insert Markdown ``text`` at ``cursor``: as typed in Source, and in
    Formatted as the editor itself reads it (a picture becomes the picture).

    Typed into Formatted, ``![photo](photo.png)`` would be kept as literal
    text and saved with its ``!`` escaped.
    """
    cursor.beginEditBlock()
    if isinstance(editor, qt.QPlainTextEdit):
        cursor.insertText(text)
    else:
        parsed = type(editor)()
        parsed.document().setBaseUrl(editor.document().baseUrl())
        parsed.setMarkdown(text)
        whole = qt.QTextCursor(parsed.document())
        whole.select(qt.QTextCursor.SelectionType.Document)
        cursor.insertFragment(whole.selection())
        parsed.deleteLater()
    cursor.endEditBlock()
    editor.setTextCursor(cursor)
    editor.setFocus()
