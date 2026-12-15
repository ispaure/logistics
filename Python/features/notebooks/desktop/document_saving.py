"""Desktop notebook Save, Save As and Export: background operations and their completion on the canvas."""

import json
from pathlib import Path

from commonUtils.ui import pyside as qt
from ui_toolkit.qt.prompts import confirm
from services.documents.storage import export_local_document
from ..documents.notebook import Notebook
from ..documents.desktop.storage import bind_published_notebook
from ..ink.progress import notebook_progress_state
from ..ink.protocol import page_appended_script, update_script


class NotebookSavingMixin:
    """Workspace saves and exports run off the UI loop and report back to the admitted canvas."""

    def export_document(self):
        """Keep archive encoding and publication off the UI event loop."""
        if not self.confirm_export():
            self.web.page().runJavaScript(update_script(self.state(), 'Export cancelled.'))
            return
        path, _ = qt.QFileDialog.getSaveFileName(self, 'Export notebook copy',
            self.editor.notebook.name + '.rmdoc', 'reMarkable notebook (*.rmdoc)')
        if not path:
            self.web.page().runJavaScript(update_script(self.state(), 'Export cancelled. Your notebook remains open.'))
            return
        if not path.lower().endswith('.rmdoc'):
            path += '.rmdoc'
            if Path(path).exists() and not confirm(self, 'Replace notebook copy?',
                    'The export destination already exists. Replace it?'):
                self.web.page().runJavaScript(update_script(self.state(), 'Export cancelled.'))
                return
        book = self.editor.notebook
        self._pending_choice = None
        self._pending_canvas = self.bridge
        self._pending_operation = self.operation
        self.busy = True
        def work(report, cancelled):
            from commonUtils.runtime.operations import check_cancelled
            from ..remarkable.export import export_rmdoc
            check_cancelled(cancelled)
            data = export_rmdoc(book, cancelled=cancelled)
            export_local_document(path, data, max_bytes=book.max_bytes,
                                  validate=lambda data: Notebook.read(data, max_bytes=book.max_bytes),
                                  cancelled=cancelled)
        self.operation.start(work, message='Exporting notebook…')

    def confirm_export(self):
        if self.document is None or self.document.resource is None or self.document.resource.policy.persistent:
            return True
        return confirm(self, 'Export to unencrypted storage?',
            'This creates a decrypted copy outside private storage. Continue?')

    def save_document(self, *, save_as=False):
        if self.busy:
            return False
        from services.documents.storage import DocumentResource, DocumentPolicy
        from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
        from ..remarkable.export import save_rmdoc
        from ..documents.desktop.storage import release_source_binding
        document = self.document
        canvas = self.bridge
        book = self.editor.notebook
        if not save_as and document is not None and document.resource is not None:
            self._pending_choice = None
            work = lambda cancelled: document.save(cancelled=cancelled)
        else:
            current = document.resource.provider if document and document.resource else None
            choice = choose_editor_resource(self, 'save', current,
                name=self.editor.notebook.name + '.rmdoc', extensions=('.rmdoc',))
            if choice is None:
                self.web.page().runJavaScript(update_script(self.state(), 'Save As cancelled.'))
                return False
            if document and document.resource and document.resource.policy.confirm_plaintext(DocumentPolicy.for_provider(choice.provider)):
                if not self.confirm_export():
                    choice.close()
                    self.web.page().runJavaScript(update_script(self.state(), 'Save As cancelled.'))
                    return False
            self._pending_choice = choice
            recovery = self.repository if DocumentPolicy.for_provider(choice.provider).persistent else None
            def work(cancelled):
                data = save_rmdoc(book, cancelled=cancelled)
                revision = DocumentResource.publish(choice.provider, choice.path, data, max_bytes=book.max_bytes,
                    validate=lambda data: Notebook.read(data, max_bytes=book.max_bytes), cancelled=cancelled)
                resource = DocumentResource(choice.provider, choice.path, max_bytes=book.max_bytes)
                try:
                    saved = bind_published_notebook(book, resource, recovery,
                                                    expected_revision=revision, cancelled=cancelled)
                    if document is not None:
                        release_source_binding(document)
                    return saved
                except Exception:
                    resource.close()
                    raise
        if canvas is not self.bridge or not canvas.active:
            if self._pending_choice is not None:
                self._pending_choice.close()
                self._pending_choice = None
            return False
        self._pending_canvas = canvas
        self._pending_operation = self.operation
        self.busy = True
        self.operation.start(lambda report, cancelled: work(cancelled), message='Saving notebook…')
        return True

    def saved(self, document, error):
        choice, self._pending_choice = self._pending_choice, None
        if choice is not None:
            choice.close()
        canvas = self._pending_canvas
        self._pending_operation.hide()
        if canvas is not self.bridge or not canvas.active:
            if document is not None:
                document.close()
            self._deferred_action = None
            self.busy = False
            return
        if not error:
            self.editor.checkpoint_unconfirmed = False
        if document is not None and not error:
            previous = self.document
            self.retire_progress()
            self.document = document
            self.key = document.key
            self.editor.checkpoint = document.checkpoint
            self.progress, _ = self.load_progress(document.book, document.key)
            if self.progress is not None:
                self.progress.save(notebook_progress_state(self.editor))
            if previous is not None:
                previous.close()
        self.busy = False
        self.operation.hide()
        deferred, self._deferred_action = getattr(self, '_deferred_action', None), None
        if self.web is not None and deferred is not None:
            # The page is waiting on its own command, not on this save. Its
            # reply answers that command; then refresh the saved status without
            # taking the next queued command as answered.
            self.perform(deferred)
            if self.web is not None:
                self.web.page().runJavaScript(page_appended_script(self.editor, self.document))
                if error:
                    self.web.page().runJavaScript(
                        "document.getElementById('status').textContent=" + json.dumps(str(error)))
        elif self.web is not None:
            self.web.page().runJavaScript(update_script(self.state(), error or ''))
        if self.document_window is not None:
            if self.document is not None and self.document.resource is not None:
                from ui_toolkit.qt.documents.protection.private_views import protect_private_view
                protect_private_view(self.document_window, self.document.resource.provider)
            if not error and getattr(self.document_window, 'pending_close', False):
                self.document_window.close()
