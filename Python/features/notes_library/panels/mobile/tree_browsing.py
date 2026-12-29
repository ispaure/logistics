"""Listing, expanding and rendering the mobile Files tree, and framing the open note in it."""

import asyncio
import posixpath
from pathlib import PurePosixPath
from textwrap import fill
from time import monotonic
import toga
from toga.style import Pack
from toga.style.pack import COLUMN
from features.notes_library.files import operations as file_operations
from ...better_canvas.members import split_board_path
from commonUtils.runtime.operations import OperationCancelled
from .tree_projection import (
    batched_tree_updates, center_tree_path, run_tree_updates, update_tree_rows,
)


class TreeBrowsing:
    """Load folders and boards into the Files tree and publish its rows."""

    async def open_board_member(self, board, member, *, remember=True):
        """A note or file stored in a board opens the board, its card selected.

        Notebooks stored in a board open as themselves (``Board.bettercanvas/assets/…``).
        """
        embedded = self.document.embedded
        if self.path != board or not hasattr(embedded, 'show_member'):
            if not await self._open_note(board, remember=remember):
                return False
            embedded = self.document.embedded
        if self.path == board and hasattr(embedded, 'show_member'):
            embedded.show_member(member)
        return True

    async def toggle_board(self, path):
        """Show or hide the notes and files stored in a board, like a folder."""
        if not self.valid():
            return
        self.selected_path = path
        if path in self.boards:
            del self.boards[path]
        else:
            from ...better_canvas.package import board_contents
            try:
                rows = await asyncio.to_thread(board_contents, self.library, path,
                                               cancelled=lambda: not self.valid())
            except OperationCancelled:
                return
            except (OSError, ValueError) as error:
                if self.valid():
                    self.notice.text = fill('Could not open board: ' + str(error)[:120], width=28)
                return
            if not self.valid():
                return
            self.boards[path] = [dict(path=path + '/' + member, name=label, directory=False, member=member)
                                 for member, label in rows]
        self.render_tree()
        self.refresh_reader_actions()

    async def load_folder(self, path, *, rows=None):
        if not self.valid() or path in self.loading:
            return False
        self.loading.add(path)
        self.notice.text = "Loading notes…"
        try:
            path = self.contained(path)
            if not self._index_work_suspended:
                file_operations.focus(self.library, path)
            if rows is None:
                rows = await asyncio.to_thread(self.library.folders, path, cancelled=lambda: not self.valid())
            if not self.valid():
                return False
            visible = self.folders[path] = sorted(
                (
                    row
                    for row in rows
                    if not row["name"].startswith(".")
                    and self.host.folder_visible(
                        row["path"], directory=row["directory"]
                    )
                ),
                key=lambda row: (not row["directory"], row["name"].casefold()),
            )
            self.notice.text = ""
            self.render_tree()
            if any(row['directory'] for row in visible):
                pages = await asyncio.to_thread(self.library.folder_pages, visible,
                                                cancelled=lambda: not self.valid())
                if not self.valid() or self.folders.get(path) is not visible:
                    return False
                changed = any(self.folder_pages.get(folder) != page for folder, page in pages.items())
                self.folder_pages.update(pages)
                if changed:
                    self.render_tree(preserve_viewport=True)
            return True
        except OperationCancelled:
            return False
        except (OSError, ValueError) as error:
            if self.valid():
                self.notice.text = fill(
                    "Could not browse notes: " + str(error)[:120], width=28
                )
            return False
        finally:
            self.loading.discard(path)

    async def toggle_folder(self, path):
        if not self.valid():
            return
        self.selected_path = path
        published = False
        if path in self.expanded:
            self.expanded.remove(path)
        else:
            self.expanded.add(path)
            if path not in self.folders:
                # A successful load already publishes the expanded snapshot.
                # The synchronous recycler must not receive it a second time.
                published = await self.load_folder(path)
        if not published:
            self.render_tree()
        self.refresh_reader_actions()

    async def reveal_folder(self, path):
        if not await self.validate_search_entry(path):
            return
        self.search.value = ""
        self.select_panel_tab('Files')
        folder = self.root
        for part in PurePosixPath(path).relative_to(self.root or ".").parts:
            self.expanded.add(folder)
            if folder not in self.folders and not await self.load_folder(folder):
                return
            folder = posixpath.join(folder, part)
        self.expanded.add(path)
        if path not in self.folders:
            await self.load_folder(path)
        if not self.valid() or self.panel_tab != 'Files':
            return
        self.selected_path = path
        if not self.sidebar.expanded and self.sidebar.side != 'files':
            self.sidebar.show_sidebar()
        self.cancel_note_frame()
        self.render_tree(reveal=path)
        self.refresh_reader_actions()

    def frame_open_note(self):
        """Showing Files frames the open note: parents expanded, row centered, not selected."""
        path = self.path
        if path is None or not self.valid() or getattr(self, 'panel_tab', 'Files') != 'Files':
            return
        self.cancel_note_frame()
        self._frame_task = self.host.loop.create_task(self._frame_note(path))

    def cancel_note_frame(self):
        task = getattr(self, '_frame_task', None)
        if task is not None and not task.done():
            task.cancel()

    async def _frame_note(self, path):
        # Notes opened from Recent may have no loaded or expanded ancestors.
        # A notebook stored in a board frames the board (or its row under it).
        board = split_board_path(path)[0]
        row = path if path in (entry['path'] for entry in self.boards.get(board, ())) else board
        folder = self.root
        for part in PurePosixPath(board).relative_to(self.root or ".").parts[:-1]:
            self.expanded.add(folder)
            if folder not in self.folders and not await self.load_folder(folder):
                return
            folder = posixpath.join(folder, part)
        self.expanded.add(folder)
        if folder not in self.folders and not await self.load_folder(folder):
            return
        if not self.valid() or self.path != path or self.panel_tab != 'Files':
            return
        if self.selected_path == path:
            self.selected_path = None
            self.update_tree_selection()
            self.refresh_reader_actions()
        self.render_tree(reveal=row, center=True)
        # A drawer that just slid in may not have its final height yet.
        await asyncio.sleep(.3)
        if self.valid() and self.path == path and self.panel_tab == 'Files' and self.tree_task_idle():
            center_tree_path(self, row)

    def tree_task_idle(self):
        task = getattr(self, 'tree_task', None)
        return task is None or task.done()

    def new_panel_rows(self):
        rows = self.host.tree_rows(self)
        return rows if rows is not None else toga.Box(style=Pack(direction=COLUMN))

    @staticmethod
    def panel_rows_view(rows):
        if getattr(rows, 'recycled', False):
            return rows.widget
        return toga.ScrollContainer(content=rows, horizontal=False, style=Pack(flex=1))

    def render_tree(self, *, reveal=None, preserve_viewport=False, center=False):
        if not self.valid():
            return
        self.sync_folder_toggle()
        self.cancel_tree_render()
        if getattr(self, 'panel_tab', 'Files') not in ('Files', 'Search'):
            return
        from commonUtils.ui.native.text_size import native_backend
        row_updates = self.tree_updates(reveal=reveal, preserve_viewport=preserve_viewport, center=center)
        updates = batched_tree_updates(row_updates, self.host.batch_rows)
        if getattr(self.rows, 'recycled', False) or native_backend(self.rows).startswith('toga_dummy.'):
            for _ in updates:
                pass
            return
        self.tree_task = self.host.loop.create_task(
            run_tree_updates(updates, valid=self.valid, clock=monotonic)
        )

    def cancel_tree_render(self):
        task = getattr(self, 'tree_task', None)
        if task is not None and not task.done():
            task.cancel()

    def tree_updates(self, *, reveal=None, preserve_viewport=False, center=False):
        if self.valid():
            yield from update_tree_rows(self, reveal=reveal, preserve_viewport=preserve_viewport, center=center)
