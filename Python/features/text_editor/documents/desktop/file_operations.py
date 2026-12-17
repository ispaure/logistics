"""Asynchronous file lifecycle; all dialogs and buffer updates run on the GUI thread."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.ui import pyside as qt
from ui_toolkit.qt.prompts import ask_to_save, confirm_replace, CANCEL, SAVE
from commonUtils.persistence.text import (
    decode_bytes,
    FileConflictError,
    MAX_BYTES,
)
from features.text_editor.documents.desktop.document import Document
from services.documents.storage import read_local_bytes, write_local_document as write_text_file, read_local_document as read_text_file


class FileOperations:
    def _run(self, work, done, failed=None, *, message="Working…"):
        if self.task.busy:
            self._queue.append(lambda: self._run(work, done, failed, message=message))
            return
        self._done = done
        self._failed = failed
        self.task.start(lambda report, cancelled: work(), message=message)
        self._update_actions()

    def _finished(self, result, error):
        done, failed = self._done, self._failed
        self.task.hide()
        if error:
            if failed:
                failed(error)
            else:
                self.show_error(error)
        else:
            done(result)
        self._update_actions()
        if self._queue and not self.task.busy:
            action = self._queue.pop(0)
            action()
        elif self._close_pending and not self.task.busy:
            self._close_pending = False
            self.close()
        self.idle.emit()

    def new_document(self):
        if self.current is not None or self.task.busy:
            return self.service.open()
        return self._add_document(Document())

    def _add_document(self, document):
        document.markers.run = self._run
        index = self.document_stack.addWidget(document)
        self.document_stack.setCurrentIndex(index)
        document.changed.connect(lambda: self._document_changed(document))
        document.changed.connect(self.service.session.changed)
        document.editor.textChanged.connect(self.service.session.changed)
        document.editor.verticalScrollBar().valueChanged.connect(self.service.session.changed)
        document.editor.horizontalScrollBar().valueChanged.connect(self.service.session.changed)
        self.service.session.changed()
        self._configure_document(document)
        document.editor.textChanged.connect(lambda: self._refresh_document_language(document))
        self._document_changed(document)
        document.editor.setFocus()
        document.bind_position()
        return document

    def open_dialog(self, force=False):
        from ui_toolkit.qt.documents.opening.editors import choose_editor_resource, open_text_choice
        choice = choose_editor_resource(self, 'open')
        if choice is None:
            return
        return open_text_choice(choice, self, lambda path: self.open_path(path, force=force))

    def open_path(self, path, *, force=False, encoding=None):
        path = Path(path).resolve()
        if self.task.busy and self._opening_path == path:
            return None
        current = self.current
        blank = (current is not None and current.path is None and not current.modified
                 and not current.editor.toPlainText())
        if ((current is not None and current.path != path and not blank)
                or self.task.busy and self._opening_path != path):
            return self.service.open(path, force=force, encoding=encoding)
        self._opening_path = path
        for doc in self.documents:
            if doc.path == path:
                self._opening_path = None
                self.document_stack.setCurrentWidget(doc)
                self.show()
                self.raise_()
                return doc

        if blank:
            self.document_stack.removeWidget(current)
            current.deleteLater()
            self._watch_paths()
        self.setWindowTitle(f'{path.name} — Text Editor — Logistics')

        def loaded(snapshot):
            self._opening_path = None
            # Requests can be queued; canonical paths are checked again on arrival.
            if any(doc.path == path for doc in self.documents):
                self.document_stack.setCurrentWidget(
                    next(doc for doc in self.documents if doc.path == path)
                )
                return
            document = Document(snapshot)
            if document.simple:
                qt.QMessageBox.information(
                    self,
                    "Large text file",
                    "This file opens in simple mode: syntax and occurrence highlighting are disabled. Files over 16 MiB are refused.",
                )
            self._add_document(document)
            self._remember_path(path)
            self._watch_paths()

        def failed(error):
            self._opening_path = None
            if "binary file" in error and not force:
                answer = qt.QMessageBox.warning(
                    self,
                    "Likely binary file",
                    error,
                    qt.QMessageBox.StandardButton.Open
                    | qt.QMessageBox.StandardButton.Cancel,
                    qt.QMessageBox.StandardButton.Cancel,
                )
                if answer == qt.QMessageBox.StandardButton.Open:
                    self.open_path(path, force=True, encoding=encoding)
            elif ("decode" in error or "codec" in error) and encoding is None:
                from commonUtils.persistence.text import ENCODINGS

                choice, accepted = qt.QInputDialog.getItem(
                    self,
                    "Choose file encoding",
                    "Decoding failed. Select the original encoding (no replacement characters will be inserted):",
                    ENCODINGS,
                    0,
                    False,
                )
                if accepted:
                    self.open_path(path, force=force, encoding=choice)
            else:
                self.show_error(error)

        self._run(
            lambda: read_text_file(path, encoding=encoding, force=force),
            loaded,
            failed,
            message=f"Opening {path.name}…",
        )
        self.show()
        self.raise_()
        return None

    def save_document(self, document=None, *, save_as=False, after=None):
        document = document or self.current
        if document is None or self.task.busy:
            return False
        path = document.path
        expected = document.snapshot.original if path else None
        overwrite = False
        destination_stamp = None
        if save_as or path is None:
            from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
            choice = choose_editor_resource(self, 'save', name=path.name if path else 'Untitled.txt')
            if choice is None:
                return False
            from ui_toolkit.qt.documents.opening.editors import text_save_choice
            path, submitted = text_save_choice(choice, self, document, after=after)
            if path is None:
                return submitted
            if any(
                other is not document and other.path == path for other in self.documents
            ):
                self.show_error("That file is already open in another tab.")
                return False
            expected = document.snapshot.original if path == document.path else None
            if path.exists() and expected is None:
                destination_stamp = self._confirm_save_overwrite(path)
                if destination_stamp is None:
                    return False
                overwrite = True
        return self._save_local_document(
            document, path, expected=expected, overwrite=overwrite,
            destination_stamp=destination_stamp, after=after,
        )

    def _confirm_save_overwrite(self, path: Path) -> tuple[int, int, int, int] | None:
        if not confirm_replace(self, path, title="Replace existing file?"):
            return None
        # Save As also protects changes occurring after confirmation.
        try:
            info = path.stat()
        except OSError as error:
            self.show_error(str(error))
            return None
        if info.st_size > MAX_BYTES:
            self.show_error(
                "The destination exceeds the 16 MiB limit. Choose another file."
            )
            return None
        destination_stamp = (
            info.st_mtime_ns,
            info.st_ctime_ns,
            info.st_size,
            info.st_ino,
        )
        return destination_stamp

    def _save_local_document(self, document, path, *, expected, overwrite, destination_stamp, after):
        snapshot = document.snapshot
        text = document.editor.toPlainText()
        encoding = document.encoding
        newline = document.newline_override
        bom = document.bom_override

        def write():
            target_expected = expected
            if destination_stamp is not None:
                info = path.stat()
                if (
                    info.st_mtime_ns,
                    info.st_ctime_ns,
                    info.st_size,
                    info.st_ino,
                ) != destination_stamp:
                    raise FileConflictError(
                        "The destination changed after confirmation."
                    )
                target_expected = read_local_bytes(path, max_bytes=MAX_BYTES + 1)
                if len(target_expected) > MAX_BYTES:
                    raise FileConflictError(
                        "The destination changed after confirmation."
                    )
            content = snapshot.encode(text, encoding=encoding, newline=newline, bom=bom)
            write_text_file(
                path, content, expected=target_expected, allow_overwrite=overwrite
            )
            return content

        previous_readonly = document.editor.isReadOnly()
        document.editor.setReadOnly(True)

        def done(content):
            document.editor.setReadOnly(previous_readonly)
            document.snapshot = decode_bytes(
                content, path=path, encoding=encoding, force=True
            )
            self._refresh_document_language(document)
            document.encoding = document.snapshot.encoding
            document.newline_override = None
            document.bom_override = None
            document.external_changed = False
            document.external_acknowledged = False
            document.editor.document().setModified(False)
            document.changed.emit()
            document.bind_position(restore=False)
            self._remember_path(path)
            self._watch_paths()
            self.statusBar().showMessage("Saved.", 3000)
            self.saved.emit(path)
            if after:
                after()

        def failed(error):
            document.editor.setReadOnly(previous_readonly)
            self.show_error(error)

        self._run(write, done, failed, message=f"Saving {path.name}…")
        return True

    def save_all(self):
        self.service.save_all()

    def reload_document(self):
        document = self.current
        if document is None or document.path is None or self.task.busy:
            return
        if (
            document.modified
            and qt.QMessageBox.question(
                self,
                "Reload from disk?",
                "Discard the current buffer and reload? This cannot be undone.",
                qt.QMessageBox.StandardButton.Discard
                | qt.QMessageBox.StandardButton.Cancel,
                qt.QMessageBox.StandardButton.Cancel,
            )
            != qt.QMessageBox.StandardButton.Discard
        ):
            return
        self._run(
            lambda: read_text_file(document.path, encoding=document.encoding),
            lambda snapshot: (
                document.replace(snapshot),
                self._configure_document(document),
                self._watch_paths(),
            ),
            message="Reloading from disk…",
        )

    def close_revision(self):
        return tuple((document, document.editor.document().revision()) for document in self.documents)

    def preflight_close(self):
        from commonUtils.ui.document_host import CloseOutcome, current_document_host
        from commonUtils.ui.resources.lifecycle import operations_for
        if operations_for(self).busy or self.task.busy or self._queue:
            return CloseOutcome.PENDING
        host = current_document_host(self)
        if getattr(self, '_suspend_requested', False) or host is not None and host.closing:
            ready = self.service.session.ensure_current(self)
            if ready is not None:
                return CloseOutcome.ACCEPTED if ready else CloseOutcome.PENDING
        for document in reversed(self.documents):
            if document.modified:
                answer = ask_to_save(self, "Unsaved text changes", f"Save changes to {document.title}?")
                if answer == CANCEL:
                    return CloseOutcome.VETOED
                if answer == SAVE:
                    return CloseOutcome.PENDING if self.save_document(document) else CloseOutcome.VETOED
        return CloseOutcome.ACCEPTED

    def close_tab(self, index, *, after=None):
        from commonUtils.ui.document_host import close_is_approved
        if self.task.busy or self._queue:
            return False
        document = self.document_stack.widget(index)
        if document is None:
            return True
        if document.modified and not close_is_approved(self):
            self.document_stack.setCurrentIndex(index)
            answer = ask_to_save(
                self, "Unsaved text changes", f"Save changes to {document.title}?"
            )
            if answer == CANCEL:
                return False
            if answer == SAVE:
                self.save_document(
                    document,
                    after=lambda: self.close_tab(
                        self.document_stack.indexOf(document), after=after
                    ),
                )
                return False
        document.position.retire()
        self.document_stack.removeWidget(document)
        document.deleteLater()
        self._watch_paths()
        if after:
            after()
        return True

    def close_all(self):
        self.service.close_all()

    def prepare_close(self):
        from commonUtils.ui.resources.picker import resource_tasks_pending
        if resource_tasks_pending(self):
            return False
        if self.task.busy or self._queue:
            return False
        if hasattr(self, "search") and not self.search.prepare_close():
            return False
        from commonUtils.ui.document_host import current_document_host
        host = current_document_host()
        if getattr(self, "_suspending", False):
            return True
        if getattr(self, "_suspend_requested", False) or host is not None and host.closing:
            ready = self.service.session.ensure_current(self)
            if ready is False:
                return False
            if ready is True:
                self.service.session.retain_window(self)
                self._suspending = True
                return True
        for index in range(self.document_stack.count() - 1, -1, -1):
            if not self.close_tab(index):
                return False
        return True

    def _watch_paths(self):
        watched = self.watcher.files()
        if watched:
            self.watcher.removePaths(watched)
        paths = [
            str(doc.path) for doc in self.documents if doc.path and doc.path.exists()
        ]
        if paths:
            self.watcher.addPaths(paths)

    def _remember_path(self, path):
        try:
            self.recent.add(path)
        except OSError:
            self.statusBar().showMessage(
                "The file is open; recent-file history could not be updated.", 5000
            )

    def _external_change(self, path):
        for document in self.documents:
            if document.path and str(document.path) == path:
                document.external_changed = True
                document.external_acknowledged = False
                self.external_notice.setText(
                    "File changed or was deleted on disk. Reload to discard this buffer, or Keep Buffer and use Save As. Saving rejects conflicting disk contents."
                )
                self._document_changed(document)
                if document is self.current:
                    self.external_bar.show()
        self._watch_paths()
