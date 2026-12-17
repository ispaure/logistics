"""Note history in the mobile library browser: opening, Back, Forward and leaving a document."""

import posixpath
from ...core.documents import NEURAL_VIEW_ENTRY
from ...better_canvas.members import split_board_path, split_member_path


class NoteHistory:
    """Open notes into the history and move Back, Forward and up from them."""

    async def open_note(self, path, *, remember=True, fragment='', resolve_link=False, search_return=None):
        if self._moving_entry:
            return False
        return await self._open_note(path, remember=remember, fragment=fragment,
                                     resolve_link=resolve_link, search_return=search_return)

    async def _open_note(self, path, *, remember, fragment='', resolve_link=False, search_return=None):
        if not self.valid():
            return False
        if path == NEURAL_VIEW_ENTRY:
            return self.open_neural_view(remember=remember)
        board, member = split_board_path(path)
        if member is not None and split_member_path(path)[1] is None:
            return await self.open_board_member(board, member, remember=remember)
        leaving_neural_view = self.neural_view is not None
        if leaving_neural_view:
            # Restore the replaced page first; a failed open keeps it showing.
            # The Neural view stays in history, so Back returns to it.
            self.neural_view.close(navigating=True)
        side = self.sidebar.side
        epoch = self.document.cancel_open()
        opened = await self.document.open_note(path, epoch=epoch, remember=remember, fragment=fragment, resolve_link=resolve_link)
        if not opened or not self.document.accepts(epoch):
            if (leaving_neural_view and 0 < self.history_index < len(self.history)
                    and self.history[self.history_index] == NEURAL_VIEW_ENTRY):
                # The restored page is current again; the Neural view is Forward.
                self.history_index -= 1
                self.neural_view_closed()
            return False
        if side is not None and self.path is not None:
            self._document_return_side = None if side == 'files' and self.sidebar.expanded else side
            self._search_return = search_return if self._document_return_side == 'files' else None
        self.host.remember_document(self)
        return True

    def back_action(self):
        """Close floating panels before retracing note links."""
        if self.sidebar.action_choice is not None:
            return self.sidebar.cancel_action
        if self.sidebar.sidebar_open:
            return self.sidebar.show_detail
        if self.document.page_loading.active:
            return self.document.cancel_open
        if self.page_search.visible:
            return self.page_search.hide
        finder = getattr(self.embedded, 'finder', None)
        if finder is not None and finder.box.parent is self.embedded.view:
            return finder.toggle
        if self._search_return is not None:
            return self.return_to_search
        if self._document_return_side is not None:
            return self.return_to_browsing
        if (self.path is not None or self.neural_view_showing) and self.history_index > 0:
            return self.previous_note
        if self.neural_view_showing:
            return self.neural_view.back
        return None

    def return_to_browsing(self):
        side, self._document_return_side = self._document_return_side, None
        self.sidebar.show(side)
        if side == 'files':
            self.frame_open_note()
        if side == 'links':
            self.link_rows.clear()
            self.backlink_rows.clear()
            self.links_refresh_task = self.host.loop.create_task(self.show_links(refresh=True))
        self.host.render()

    def clear_document(self):
        if getattr(self, 'neural_view', None) is not None:
            self.neural_view.close(restore=False)
        path = self.document.clear()
        self.article.clear()
        self.article.add(self.welcome)
        self.title.text = 'Choose a Markdown note'
        self.notice.text = ''
        self.up_button.enabled = self.edit.enabled = False
        return path

    async def previous_note(self, widget=None, **kwargs):
        await self.navigate_history(-1)

    async def next_note(self, widget=None, **kwargs):
        await self.navigate_history(1)

    async def navigate_history(self, offset):
        index = self.history_index + offset
        if 0 <= index < len(self.history) and await self.open_note(
            self.history[index], remember=False
        ):
            self.history_index = index
            self.back_button.enabled = index > 0
            self.forward_button.enabled = index < len(self.history) - 1
            self.refresh_reader_actions()
            self.host.render()

    async def browse_parent(self, widget=None, **kwargs):
        if self.path is not None:
            # A notebook stored in a board shows the board's folder.
            await self.reveal_folder(posixpath.dirname(split_board_path(self.path)[0]))
