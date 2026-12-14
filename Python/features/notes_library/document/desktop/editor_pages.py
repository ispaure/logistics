"""The pages a desktop document pane shows: files, text, structured pages, canvases and the Neural view."""

from ...core.documents import NEURAL_VIEW_ENTRY
from .breadcrumbs import NotesStatusLine


class EditorPages:
    """Show the editor or page for the entry in front of the document pane."""

    def show_neural_view(self, *, remember=True, index=None):
        """Show the Neural view as this tab's current history entry."""
        current = self.history[self.index] if self.index >= 0 else None
        if current == NEURAL_VIEW_ENTRY and self.neural_view_page is not None:
            self.neural_view_page.web.setFocus()
            return
        if not self.can_leave_document():
            self.defer_after_save(lambda: self.show_neural_view(remember=remember, index=index))
            return
        from ...neural_view.desktop.page import NeuralViewPage
        self.viewer.speech.stop()
        self.remember_position()
        self.clear_document()
        self.library.release_media(None)
        self.document_resource_path = self.document_provider = None
        if remember:
            del self.history[self.index + 1:]
            self.history.append(NEURAL_VIEW_ENTRY)
            self.index = len(self.history) - 1
        elif index is not None:
            self.index = index
        # The Neural view centers on the file it was opened from, when there is one.
        page = self.neural_view_page = NeuralViewPage(self, current if current != NEURAL_VIEW_ENTRY else None)
        self.document_stack.addWidget(page)
        self.document_stack.setCurrentWidget(page)
        self.back.setEnabled(self.index > 0)
        self.forward.setEnabled(self.index < len(self.history) - 1)
        self.up.setEnabled(False)
        self.refresh_breadcrumb_path()
        page.web.setFocus()
        self.idle.emit()
        return self

    def leave_neural_view(self, *args):
        page = self.neural_view_page
        if page is not None and self.document_stack.currentWidget() is not page:
            self.neural_view_page = None
            self.document_stack.removeWidget(page)
            page.dispose()

    def open_video_file(self, path):
        if self.closing or self.locked or not self.check_provider():
            return
        try:
            from ui_toolkit.qt.documents.opening.editors import open_document_resource
            window = open_document_resource(self.provider, self.library.contained(path), self)
            for view in (self.viewer.browser, self.viewer.formatted_editor):
                for card in view.inline_videos.cards.values():
                    card.pause()
            return window
        except (OSError, ValueError, PermissionError) as error:
            self.viewer.status.setText(str(error))

    def open_other_file(self, path):
        return self.open_note(path)

    def show_file(self, preview, content):
        self.clear_document()
        self.viewer.status.clear()
        if getattr(self, 'file_preview', None) is None:
            from ...files.desktop.preview import LibraryFilePreview
            self.file_preview = LibraryFilePreview(self)
            self.document_stack.addWidget(self.file_preview)
        self.file_preview.load(preview, content)
        self.document_resource_path = self.provider.root / preview.path
        self.document_provider = self.provider
        self.document_stack.setCurrentWidget(self.file_preview)

    def show_text(self, resource, snapshot):
        self.clear_structured()
        self.viewer.status.clear()
        if getattr(self, 'file_preview', None) is not None:
            self.file_preview.clear()
        self.viewer.clear_data_views()
        if self.canvas is not None:
            self.canvas.dispose()
        self.viewer.editor.document().setModified(False)
        self.viewer.formatted_editor.document().setModified(False)
        self.storage.path = None
        self.document_resource_path = self.provider.root / resource.path
        self.document_provider = self.provider
        if self.text_document is None:
            from ...editors.desktop.text import LibraryTextEditor
            self.text_document = LibraryTextEditor(self, status=NotesStatusLine())
            # The pane's row above shows Save (line 2); the page keeps Find in its own row.
            self.text_document.save_button.hide()
            self.text_document.saved.connect(self.text_saved)
            self.text_document.idle.connect(lambda: self.close_soon() if self.closing or self.locked else None)
            self.operation_footer.layout().addWidget(self.text_document.operation, 1)
            self.operation_footer.layout().addWidget(self.text_document.status, 1)
            self.document_stack.addWidget(self.text_document)
        self.text_document.load(resource, snapshot, writable=self.library.writable)
        self.document_stack.setCurrentWidget(self.text_document)
        self.refresh_save()

    def clear_structured(self):
        for editor in self.structured_editors.values():
            editor.clear()

    def show_structured(self, result):
        self.clear_document()
        kind = result.kind
        editor = self.structured_editors.get(kind)
        if editor is None:
            if kind == 'canvas':
                from ...canvas.desktop.editor import LibraryCanvasEditor as Editor
            elif kind == 'kanban':
                from ...obsidian_compat.plugins.kanban.desktop.editor import KanbanBoardEditor as Editor
            else:
                from ...obsidian_compat.bases.desktop.editor import BaseTableEditor as Editor
            editor = self.structured_editors[kind] = Editor(self)
            self.document_stack.addWidget(editor)
            if hasattr(editor, 'commands_changed'):
                editor.commands_changed.connect(self.commands_changed)
            editor.saved.connect(self.text_saved)
            editor.idle.connect(lambda: self.close_soon() if self.closing or self.locked else None)
        if kind == 'canvas':
            editor.load(result.resource, result.snapshot, writable=self.library.writable, source=result.rendered)
        else:
            editor.load(result.resource, result.snapshot, writable=self.library.writable)
        self.document_resource_path = self.provider.root / result.path
        self.document_provider = self.provider
        self.document_stack.setCurrentWidget(editor)
        self.refresh_save()
        self.refresh_breadcrumb_path()
        # A note or file chosen inside a board in Files: select its card.
        pending, self.pending_member = getattr(self, 'pending_member', None), None
        if kind == 'canvas' and pending and pending[0] == result.path:
            editor.show_member(pending[1])

    def show_board_member(self, board, member, *, load=True):
        """Show the card for ``member`` of ``board``, opening the board here
        first unless it is showing (or, with ``load`` off, already on its way)."""
        editor = self.structured_editors.get('canvas')
        if (editor is not None and self.document_stack.currentWidget() is editor
                and editor.resource is not None and editor.resource.path == board):
            editor.show_member(member)
            return self
        self.pending_member = (board, member)
        if load:
            self.open_note(board)
        return self

    def show_canvas(self, document, path):
        self.clear_structured()
        self.viewer.status.clear()
        if getattr(self, 'file_preview', None) is not None:
            self.file_preview.clear()
        self.viewer.clear_data_views()
        if self.text_document is not None:
            self.text_document.clear()
        self.storage.path = None
        self.document_resource_path = self.provider.root / path
        self.document_provider = self.provider
        self.viewer.editor.document().setModified(False)
        self.viewer.formatted_editor.document().setModified(False)
        self.viewer.document_state.new()
        self.viewer.document_title.setText('')
        if self.canvas is None:
            from features.notebooks.desktop.workspace import NotebookWorkspace
            owner = self
            class LibraryCanvas(NotebookWorkspace):
                def open(self, book, key):
                    super().open(book, key)
                    owner.operation_footer.layout().addWidget(self.operation, 1)

                def clear(self):
                    operation = getattr(self, 'operation', None)
                    if operation is not None:
                        self.layout.addWidget(operation)
                    super().clear()
                    self.operation = None

                def saved(self, document, error):
                    super().saved(document, error)
                    if error:
                        owner.pending_close = False
                    if owner.pending_close:
                        owner.close()
                    else:
                        owner.resume_after_save(error)
            self.canvas = LibraryCanvas(self, library=False)
            self.document_stack.addWidget(self.canvas)
        else:
            self.canvas.dispose()
        self.canvas.open_resource(document)
        self.document_stack.setCurrentWidget(self.canvas)
        self.refresh_save()
