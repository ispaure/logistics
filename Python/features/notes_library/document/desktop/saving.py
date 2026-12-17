"""Saving the desktop document in front, and Save, Discard or Cancel before leaving it."""

from commonUtils.ui import pyside as qt
from ui_toolkit.qt.prompts import ask_to_save, show_error, CANCEL, SAVE


class DocumentSaving:
    """Save the document in front and resolve unsaved changes before navigation."""

    @staticmethod
    def discard_note_result(result):
        if result is not None:
            result.close()

    def can_leave_document(self, *, defer_discard=False):
        self._close_discard = None
        preview = getattr(self, 'file_preview', None)
        if preview is not None and self.document_stack.currentWidget() is preview:
            return True
        if self.document_stack.currentWidget() in self.structured_editors.values():
            return self.document_stack.currentWidget().can_leave()
        if self.text_document is not None and self.document_stack.currentWidget() is self.text_document:
            return self.text_document.can_leave()
        if self.canvas is None or self.document_stack.currentWidget() is not self.canvas:
            from .autosave import autosaves, unsaved
            if autosaves(self) and unsaved(self):
                # Like every library document here: save, then carry on (resume_after_save).
                self.viewer.save_document()
                return False
            return self.viewer.can_close()
        if self.canvas.busy:
            return False
        if self.canvas.document is not None and self.canvas.document.dirty:
            from .autosave import autosaves
            if autosaves(self) and self.canvas.document.can_autosave:
                self.canvas.save_document()
                return False
            answer = ask_to_save(self, 'Unsaved document changes', 'Save changes before leaving?')
            if answer == CANCEL:
                return False
            if answer == SAVE:
                self.canvas.save_document()
                return False
            if defer_discard:
                self._close_discard = self.canvas.document
                return True
            return self._discard_document(self.canvas.document)
        return True

    def cancel_close_decision(self):
        self._close_discard = None

    def finish_close_decision(self):
        document = getattr(self, '_close_discard', None)
        self._close_discard = None
        return document is None or self._discard_document(document)

    def _discard_document(self, document):
        try:
            document.discard()
        except (OSError, ValueError, KeyError) as error:
            show_error(self, 'Notebook could not close',
                'Could not discard the changes. Your draft remains open. ' + str(error))
            return False
        return True

    def defer_after_save(self, callback):
        if self.document_saving:
            self._after_document_save = callback

    @property
    def document_saving(self):
        return (self.viewer.document_state.save_pending or bool(self.canvas and self.canvas.busy)
                or bool(self.text_document and self.text_document.busy)
                or any(editor.busy for editor in self.structured_editors.values()))

    def refresh_save(self):
        """Show Save for the document in front by the shared save rule
        (``autosave.shows_save``): hidden where the library saves it itself.
        Boards and text pages share it; files and the Neural view have none."""
        if getattr(self, 'save_button', None) is None:
            return
        from .autosave import autosaves, shows_save
        current = self.document_stack.currentWidget()
        if current is self.canvas and self.canvas is not None and self.canvas.document is not None:
            from services.documents.storage import shows_save as rule
            document = self.canvas.document
            shown = rule(writable=document.writable, autosaves=autosaves(self) and document.can_autosave)
        elif current in self.structured_editors.values():
            shown = shows_save(self, writable=bool(getattr(current, 'writable', False)))
        elif current is self.text_document and self.text_document is not None:
            shown = shows_save(self, writable=bool(getattr(current, 'writable', False)))
        elif current is self.viewer:
            # Markdown shows Save while it is being edited.
            shown = shows_save(self, writable=self.viewer.allow_edit and self.viewer.edit_button.isChecked())
        else:
            shown = False
        self.save_button.setVisible(shown)

    def save_current_document(self):
        current = self.document_stack.currentWidget()
        if current is getattr(self, 'file_preview', None):
            return False
        if current in self.structured_editors.values():
            return current.save()
        if current is self.text_document and self.text_document is not None:
            return self.text_document.save()
        if current is self.canvas and self.canvas is not None:
            return self.canvas.save_document()
        return self.viewer.save_document()

    def text_saved(self, error):
        if not error and not self.locked and self.library is not None:
            path = self.provider.relative(self.document_resource_path)
            self.library.connection_index.invalidate(path)
            self.document_saved.emit()
        if self.closing or self.locked or self.pending_close and not error:
            self.close_soon()
            return
        self.pending_close = False
        if not self.resume_after_save(error) and not error:
            if self.search is not None and self.search.text():
                self.filter()
            self.refresh_connections()

    def close_soon(self):
        """Close once the editor that just finished has returned from its signal.

        Closing a tab can delete its editors; doing that while one of them is
        still emitting ``saved`` or ``idle`` crashes Qt.
        """
        from shiboken6 import isValid
        qt.QTimer.singleShot(0, self, lambda: self.close() if isValid(self) else None)

    def resume_after_save(self, error):
        callback, self._after_document_save = self._after_document_save, None
        if callback is not None and not error and not self.closing and not self.locked and not self.pending_close:
            callback()
            return True
        return False

    def request_close(self):
        from commonUtils.ui.document_host import CloseOutcome, close_document
        if not self.prepare_close():
            return CloseOutcome.PENDING if self.closing or self.pending_close or self.document_saving else CloseOutcome.VETOED
        return CloseOutcome.ACCEPTED if close_document(self) else CloseOutcome.PENDING

    def complete_save(self, values, error):
        path, data, completed = values
        if not error:
            self.storage.data = data
            self.library.connection_index.invalidate(path)
        completed(error)
        if not error:
            self.document_saved.emit()
        self.progress.hide()
        self.idle.emit()
        if self.pending_close and not error:
            self._after_document_save = None
            self.close()
        else:
            self.pending_close = False
            if self.resume_after_save(error):
                return
            if not error:
                if self.search is not None and self.search.text():
                    self.filter()
                self.refresh_connections()
        return
