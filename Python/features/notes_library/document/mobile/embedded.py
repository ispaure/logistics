"""Opening canvases, source editors, notebooks, file previews and the Markdown editor in the mobile article pane."""

import asyncio
from commonUtils.runtime.operations import OperationCancelled
from ...better_canvas.members import split_board_path
from ...core.documents import document_kind


class EmbeddedEditors:
    """Prepare and adopt the editor or preview that replaces the reader page."""

    async def open_canvas(self, path, *, remember=True, epoch=None):
        if self.browser.host.document_editor is None:
            return False
        return await self.open_embedded(path, self.browser.host.document_editor, remember=remember, epoch=epoch)

    async def open_embedded(self, path, opener, *, remember=True, epoch=None):
        """Prepare and adopt a source editor, notebook canvas, or file preview."""
        epoch = self.cancel_open() if epoch is None else epoch
        if not self.accepts(epoch):
            return False
        release = None
        try:
            path = self.browser.contained(path)
            release = self.browser.host.hold_document(self.browser.provider, split_board_path(path)[0])
            self.page_loading.start(path)
            pages = await self.browser.breadcrumb_pages(path, lambda: not self.accepts(epoch))
            if not self.accepts(epoch):
                return False
            editor = await opener(self.browser, path)
            if not self.accepts(epoch):
                editor.dispose()
                return False
            self._adopt_embedded(path, editor, pages, remember=remember)
            self.release_document()
            self.release_document, release = release, None
        except (OSError, ValueError, OperationCancelled) as error:
            if self.accepts(epoch):
                self.page_loading.finish()
                if not isinstance(error, OperationCancelled):
                    await self.document_error('Could not open document', error)
            return False
        finally:
            if release:
                release()
            if epoch == self.epoch:
                self.page_loading.finish()
        await asyncio.to_thread(self.browser.library.release_media, path,
                                active=lambda: self.accepts(epoch))
        return True

    def _adopt_embedded(self, path, editor, pages, *, remember):
        self.browser.cancel_links()
        if self._page is not None:
            self._page.views.close()
        self.retire_editor()
        self.embedded = editor
        self.editing = True
        # Library documents save themselves after each pause in editing.
        from .autosave import autosave_while_shown, refresh_save
        refresh_save(self.browser)
        self.browser.host.loop.create_task(autosave_while_shown(self, editor))
        # Retain the reusable reader, but retire its old DOM and media when a
        # source editor, drawing or file preview replaces the Markdown page.
        self._clear_page_videos()
        self.blank_reader()
        self.path = path
        self.speech.close()
        self.article.clear()
        self.article.add(editor.view)
        self.browser.edit.enabled = False
        self.browser.publish_document(path, pages, remember=remember)
        if (attached := getattr(editor, 'attached', None)) is not None:
            attached()

    async def open_editor(self, widget=None, **kwargs):
        if not self.browser.valid() or document_kind(self.path or '') != 'markdown' or not self.browser.library.writable:
            return False
        if self.editing:
            return await self.browser.open_note(self.path, remember=False)
        path = self.path
        epoch = self.cancel_open()
        self.browser.sidebar.show_detail()
        opening = self.page_loading
        opening.start(path)
        opening.status.text = 'Preparing for editing…'
        try:
            await self.browser.remember_position()
            if not self.accepts(epoch):
                return False
            editor = await self._prepare_markdown_editor(path, epoch)
            if editor is None:
                return False
            self._adopt_markdown_editor(editor)
            return True
        finally:
            if epoch == self.epoch:
                opening.finish()

    async def _prepare_markdown_editor(self, path, epoch):
        from ...editors.mobile.markdown import LibraryMarkdown
        try:
            editor = await LibraryMarkdown.open(self.browser, path)
        except OperationCancelled:
            return None
        except (OSError, ValueError, UnicodeError) as error:
            if self.accepts(epoch):
                await self.document_error('Could not edit document', error)
            return None
        if not self.accepts(epoch):
            editor.dispose()
            return None
        if editor.open_warning is not None:
            try:
                await self.document_error('Formatted editing unavailable', editor.open_warning)
            except BaseException:
                editor.dispose()
                raise
            if not self.accepts(epoch):
                editor.dispose()
                return None
        return editor

    def _adopt_markdown_editor(self, editor):
        if self._page is not None:
            self._page.views.close()
        self._clear_page_videos()
        self.speech.close()
        self.cancel_page_load()
        self.page_search.loading()
        self.embedded, self.editing = editor, True
        self.article.clear()
        self.article.add(editor.view)
        self.browser.refresh_reader_actions()
        self.browser.refresh_chrome()
        self.browser.file_drag.document_drop.attach()
        self.browser.host.render()

    async def open_text(self, path, *, remember=True, epoch=None):
        from ...editors.mobile.text import LibraryText
        return await self.open_embedded(path, LibraryText.open, remember=remember, epoch=epoch)
