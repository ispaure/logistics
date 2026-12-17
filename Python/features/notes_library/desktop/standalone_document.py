"""Desktop window that edits one canvas, Better Canvas board or base on its own.

The window uses the same structured editors as the Notes Library document
pane. A private ``NotesLibrary`` rooted at the nearest library folder (or the
document's folder) resolves file cards, previews and base queries, so the
document behaves the same inside and outside a library window.
"""

from pathlib import PurePosixPath

from commonUtils.ui import pyside as qt
from ui_toolkit.qt.prompts import show_error

_open_windows = set()


class StandaloneDocumentWindow(qt.QMainWindow):
    idle = qt.Signal()

    def __init__(self, choice, library, prepared, parent=None):
        super().__init__(parent)
        self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.choice, self.library, self.prepared = choice, library, prepared
        self.locked = False
        self.closing = False
        self.setWindowTitle(PurePosixPath(prepared.path).name)
        self.editor = self._create_editor(prepared.kind)
        self.setCentralWidget(self.editor)
        if hasattr(self.editor, 'idle'):
            self.editor.idle.connect(self.idle)
        writable = library.writable
        if prepared.kind == "canvas":
            self.editor.load(prepared.resource, prepared.snapshot, writable=writable, source=prepared.rendered)
        else:
            self.editor.load(prepared.resource, prepared.snapshot, writable=writable)
        self.resize(1100, 760)
        self.install_menus()

    def install_menus(self):
        """File/Edit/Insert/View menus: Save, Close, then the editor's own commands."""
        from ui_toolkit.qt.menus.commands import Command, CommandMenus
        keys = qt.QKeySequence.StandardKey
        editor = self.editor

        def layers():
            window = [
                Command("save", "Save", editor.save, "File", keys.Save,
                        lambda: self.library.writable and not getattr(editor, "busy", False), group="save"),
                Command("close-window", "Close", self.close, "File", keys.Close, group="close"),
            ]
            own = getattr(editor, "commands", None)
            return [window, own() if callable(own) else []]

        self.command_menus = CommandMenus(self, layers, document=lambda: editor)
        changed = getattr(editor, "commands_changed", None)
        if changed is not None:
            changed.connect(self.command_menus.rebuild)

    def _create_editor(self, kind):
        from ..core.extensions import document_type
        added = document_type(kind) if kind != "canvas" else None
        if kind == "canvas":
            from ..canvas.desktop.editor import LibraryCanvasEditor as Editor
        elif added is not None and added.suffix and added.desktop_editor is not None:
            Editor = added.desktop_editor()
        else:
            raise ValueError("This document type does not open in a standalone window.")
        return Editor(self)

    # Owner interface used by the structured editors.
    def check_provider(self):
        return not self.closing

    def open_note(self, path, fragment="", **kwargs):
        from desktop.documents.catalog import open_resource
        open_resource(self.library.provider, path, self)

    def preflight_close(self):
        from commonUtils.ui.document_host import CloseOutcome
        if self.closing or self.editor.can_leave():
            return CloseOutcome.ACCEPTED
        return CloseOutcome.PENDING if self.editor.busy else CloseOutcome.VETOED

    def request_close(self):
        from commonUtils.ui.document_host import CloseOutcome, close_document
        if self.closing and getattr(self.editor, 'settling', False):
            return CloseOutcome.PENDING
        if close_document(self):
            return CloseOutcome.ACCEPTED
        return CloseOutcome.PENDING if self.closing else CloseOutcome.VETOED

    def closeEvent(self, event):
        from commonUtils.ui.document_host import close_is_approved
        if not close_is_approved(self) and not self.closing and not self.editor.can_leave():
            event.ignore()
            return
        self.closing = True
        self.editor.clear()
        if getattr(self.editor, "settling", False):
            # Background reads (previews, a save) still hold the editor: hide
            # now and finish closing when they stop, never mid-thread.
            self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose, False)
            self.hide()
            event.ignore()
            qt.QTimer.singleShot(100, self, self.finish_close)
            return
        self.release()
        super().closeEvent(event)

    def finish_close(self):
        if getattr(self.editor, "settling", False):
            qt.QTimer.singleShot(100, self, self.finish_close)
            return
        self.release()
        self.deleteLater()

    def release(self):
        self.library.close()
        self.choice.close()
        _open_windows.discard(self)


def open_standalone_document(choice, parent=None):
    """Open ``choice`` in its own editor window; returns the window or None."""
    from commonUtils.ui.resources.picker import ResourceTaskDialog
    from ..core.library import NotesLibrary
    from ..core.discovery import standalone_root
    from ..core.preparation import prepare_document

    dialog = ResourceTaskDialog(parent, "Opening document")
    opened = []

    def work(report, cancelled):
        library = NotesLibrary(choice.provider, standalone_root(choice.provider, choice.path))
        try:
            return library, prepare_document(library, choice.path, cancelled=cancelled)
        except BaseException:
            library.close()
            raise

    def completed(value, error):
        try:
            if error:
                choice.close()
                show_error(parent, "Open", error)
            elif dialog.operation.cancelled.is_set():
                library, prepared = value
                prepared.close()
                library.close()
                choice.close()
            else:
                library, prepared = value
                window = StandaloneDocumentWindow(choice, library, prepared)
                _open_windows.add(window)
                window.show()
                opened.append(window)
        finally:
            dialog.accept()
            dialog.deleteLater()

    dialog.operation.completed.connect(completed)
    dialog.operation.start(work, message="Preparing document…")
    dialog.exec()
    return opened[0] if opened else None


# New / Open launchers for the app-wide document chooser.
_FORMATS = {
    "canvas": ("Canvas", ".canvas"),
    "bettercanvas": ("Better Canvas", ".bettercanvas"),
}


def _format(kind):
    """Title and suffix of a launcher format, including those sub-features add."""
    if kind in _FORMATS:
        return _FORMATS[kind]
    from ..core.extensions import document_type
    added = document_type(kind)
    if added is None or not added.suffix:
        raise ValueError("This document type is not available.")
    return added.label, added.suffix


def open_format(kind, parent=None):
    from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
    choice = choose_editor_resource(parent, "open", extensions=(_format(kind)[1],))
    return open_standalone_document(choice, parent) if choice is not None else None


def new_format(kind, parent=None):
    """Ask where to save a new document, create it there, then open it."""
    from services.documents.storage import DocumentResource
    from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
    from ..core.documents import MAX_NOTE, new_document_data
    title, suffix = _format(kind)
    choice = choose_editor_resource(parent, "save", name="Untitled" + suffix, extensions=(suffix,))
    if choice is None:
        return None
    if not choice.path.lower().endswith(suffix):
        choice.path += suffix
    try:
        DocumentResource.publish(choice.provider, choice.path, new_document_data(kind), max_bytes=MAX_NOTE)
    except (OSError, ValueError) as error:
        choice.close()
        show_error(parent, "New " + title, str(error))
        return None
    return open_standalone_document(choice, parent)
