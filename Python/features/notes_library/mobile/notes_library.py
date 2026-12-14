"""Feature-owned provider Notes Library browser with explicit host services."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.search.policy import SEARCH_DEBOUNCE_SECONDS

from collections import Counter
from contextlib import nullcontext
import asyncio
import posixpath
from pathlib import PurePosixPath
from threading import Event
from textwrap import fill
from time import monotonic
from dataclasses import dataclass
from typing import Callable
import toga
from services.mobile_sizes import BUTTON_HEIGHT, COMPACT_BUTTON_HEIGHT
from toga.style import Pack
from services.mobile_busy import busy_spinner
from toga.style.pack import COLUMN, ROW, CENTER
from features.notes_library.core.library import NotesLibrary
from features.notes_library.core.documents import MARKDOWN, document_kind
from features.notes_library import library_files
from ..core.documents import NEURAL_VIEW_ENTRY, NEURAL_VIEW_TITLE
from ..core.breadcrumbs import breadcrumb_folders
from ..better_canvas.members import is_board_path, split_board_path, split_member_path
from ..core.path_changes import MutationResult
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.search.names import search_terms
from commonUtils.search.providers import SearchResult
from commonUtils.ui.native.adaptive import allocated_width
from commonUtils.ui.native.appearance import accessible_name
from commonUtils.runtime.operations import drain_worker

from .drawers import DrawerHost, NotesDrawers
from .library_chrome import refresh_library_chrome


@dataclass(frozen=True)
class NotesHost:
    presentation: object
    storage: Callable
    loop: object
    workspace: object
    apple: bool
    client: Callable
    active: Callable
    privacy_gate: Callable
    privacy_gates: Callable
    content_width: Callable
    folder_visible: Callable
    show_documents: Callable
    close_session: Callable
    show_view: Callable
    show_error: Callable
    destination: Callable
    render: Callable
    speech: Callable
    commands: Callable
    list_button: Callable
    middle_filename: Callable
    entry_icon: Callable
    breadcrumb_separator: Callable
    highlight_entry: Callable
    preview: Callable
    drawer_host: DrawerHost
    tab_style: Callable
    folder_browser: Callable
    destination_panel: Callable
    view_current: Callable
    document_editor: Callable = None
    confirm: Callable = None
    choose_type: Callable = None
    add_attachment: Callable = None
    # Asks for the app-wide PDF paper appearance (Follow system, Light or Dark).
    choose_pdf_paper: Callable = None
    toolbar_insets: Callable = lambda toolbar: (8, 8)
    open_timing: Callable = None
    open_resource: Callable = None
    open_external: Callable = None
    relocate_references: Callable = lambda provider, source, destination: None
    remember_document: Callable = lambda owner: None
    batch_rows: Callable = nullcontext
    tree_rows: Callable = lambda owner: None
    audio_output: Callable = lambda: None
    style_font: Callable = lambda size: size
    playlists: Callable = None
    playlist_speech: Callable = None
    file_actions: Callable = lambda owner, row: ()
    # Splits file actions into menu sections (open, organise, share, archive, remove).
    file_sections: Callable = lambda actions: [list(actions)]
    hold_document: Callable = lambda provider, path, **options: lambda: None
    # The app preferences (values/save), for per-device choices such as saved board pens.
    preferences: Callable = lambda: None
    # (Location Data folder, app) for the Neural view cache; False saves nothing.
    neural_view_cache: Callable = lambda: (False, None)
    # Redraws the system bar buttons of a shown view after they change.
    sync_document_bar: Callable = lambda view: None
    # (host, provider, root, destination) -> the app-wired NotesLibraryBrowser for this host
    library_browser: Callable = None


from .library_file_forms import LibraryFileForms
from .library_panels import FILENAME_SIZE, PATH_SIZE, TAB_SIZE, LibraryPanels
from .library_opening import LibraryDocuments
from .library_tree import (
    batched_tree_updates, center_tree_path, run_tree_updates, underline_folder_link, update_tree_rows,
)


class NoticeLabel(toga.Label):
    """The library's status line: it takes no room while it has nothing to say,
    so the document's rows start right under the system bar."""

    @property
    def text(self):
        return toga.Label.text.fget(self)

    @text.setter
    def text(self, value):
        toga.Label.text.fset(self, value)
        # Pack still lays out display:none widgets, so an empty line is given no height.
        from toga.style.pack import NONE
        height = NONE if self.text else 0
        if self.style.height != height:
            self.style.height = height


class NotesLibraryBrowser(LibraryFileForms, LibraryPanels):
    def __init__(self, host, provider, root, destination, *, index_database=None, filename_listing=None):
        self.host, self.provider, self.destination = host, provider, destination
        self.release_provider = lambda: None
        self._move_worker = None
        self._moving_entry = False
        self.library = NotesLibrary(provider, root, index_database=index_database, filename_listing=filename_listing)
        self.root = self.library.root
        from features.notes_library.core.discovery import library_name
        self.library_title = library_name(provider, self.root)
        self.history, self.history_index = [], -1
        self.recent_notes = []
        self.session = None
        self.access = host.storage(provider)
        self.cancelled = Event()
        self.folders, self.expanded, self.loading = {}, {self.root}, set()
        # Expanded boards: board path -> the notes and files stored in it.
        self.boards = {}
        self.folder_pages = {}
        self.selected_path = None
        self._document_return_side = None
        self._search_return = None
        self.shown = 50
        self.rows = self.new_panel_rows()
        self.notice = NoticeLabel("", style=Pack(font_size=12))
        self.tree = toga.Box(
            children=[
                toga.Label("Files", style=Pack(font_size=20, font_weight='bold', margin_bottom=4)),
                toga.Label(self.access.label
                           + (' · Editable' if self.library.writable else ' · Read-only'),
                           style=Pack(font_size=12, margin_bottom=12)),
                self.panel_rows_view(self.rows),
            ],
            style=Pack(direction=COLUMN, flex=1, margin=12),
        )
        self.title = toga.Label(
            "Choose a Markdown note", style=Pack(font_size=18, flex=1)
        )
        self.document = LibraryDocuments(self)
        self.edit = self.host.presentation.icon_button(
            "edit", "Edit Markdown", on_press=self.document.open_editor, enabled=False
        )
        # Existing editor, host and probe entry points delegate to the document.
        self.open_embedded = self.document.open_embedded
        self.open_text = self.document.open_text
        self.document_error = self.document.document_error
        self.scroll_fragment = self.document.scroll_fragment
        self.follow_link = self.document.follow_link
        self.page_loaded = self.document.page_loaded
        self.render_data_views = self.document.render_data_views
        self.remember_position = self.document.remember_position
        self.link_rows = toga.Box(style=Pack(direction=COLUMN))
        self.backlink_rows = toga.Box(style=Pack(direction=COLUMN))
        self.links_tab = 'outgoing'
        self.links_scroll = toga.ScrollContainer(content=self.link_rows, horizontal=False, style=Pack(flex=1))
        self.link_tab_buttons = {}
        tabs = toga.Box(style=Pack(direction=ROW))
        for key, title in (('outgoing', 'Out'), ('incoming', 'Back')):
            def select(widget=None, key=key, **kwargs):
                self.select_links_tab(key)
            button = toga.Button(title, on_press=select,
                style=Pack(flex=1, height=BUTTON_HEIGHT, font_size=host.style_font(TAB_SIZE)))
            self.link_tab_buttons[key] = button
            tabs.add(button)
        self.select_links_tab('outgoing')
        self.links = toga.Box(children=[
            toga.Label('Links', style=Pack(font_size=20, font_weight='bold', text_align=CENTER)),
            tabs, self.links_scroll,
        ], style=Pack(direction=COLUMN, flex=1, margin=12))
        self.links._bottom_scrolls = (self.links_scroll,)
        self.links_generation = 0
        self.links_refresh_task = None
        self.sidebar = NotesDrawers(self.tree, self.article, self.links, host=host.drawer_host)
        self.sidebar.document_web = self.web
        # The Markdown WebView decides which swipes belong to its tables.
        # A native recognizer cannot distinguish a table pan from a pane swipe.
        self.sidebar.opening_swipes_enabled = lambda: (
            self.web.parent is not self.article
            and not getattr(self.embedded, 'owns_document_swipes', False)
            and getattr(self, 'neural_view', None) is None
        )
        self.sidebar.open_links = lambda: host.loop.create_task(self.show_links(toggle=False))
        self.sidebar.on_close = self.cancel_links
        self.sidebar.on_files_shown = self.frame_open_note
        self.links_button = self.host.presentation.icon_button(
            'notes_links', 'Backlinks and outgoing links', on_press=self.show_links
        )
        self.links_button._toolbar_priority = True
        self.links_button._toolbar_horizontal = True
        self.menu = host.presentation.icon_button(
            "notes_files", "Browse Notes Library", on_press=self.sidebar.toggle
        )
        self.menu._toolbar_horizontal = True
        self.back_button = self.host.presentation.icon_button(
            "back",
            "Previous note",
            on_press=self.previous_note,
            enabled=False,
        )
        self.forward_button = self.host.presentation.icon_button(
            "forward",
            "Next note",
            on_press=self.next_note,
            enabled=False,
        )
        self.up_button = self.host.presentation.icon_button(
            "up", "Browse parent folder", on_press=self.browse_parent, enabled=False
        )
        self.search_task = None
        self.search_paused = False
        self.search_generation = 0
        self.search_rows = []
        self._dismissed_cached_paths = set()
        self.search_status = ""
        self.search = toga.TextInput(
            placeholder="Search Notes Library",
            on_change=self.search_changed,
            style=Pack(height=BUTTON_HEIGHT),
        )
        self.search_mode = toga.Selection(items=["Names only", "Documents"], style=Pack(height=BUTTON_HEIGHT))
        self.search_mode.on_change = self.search_changed
        self.tree.insert(2, self.search)
        self.tree.insert(3, self.search_mode)
        self.toolbar = toga.Box(
            children=[
                self.menu,
                self.back_button,
                self.forward_button,
                self.up_button,
                toga.Box(style=Pack(flex=1)),
                self.edit,
                self.speech.button,
            ],
            style=Pack(direction=ROW),
        )
        if not self.library.writable:
            self.toolbar.remove(self.edit)
        self.view = toga.Box(
            children=[self.toolbar, self.notice, self.sidebar.view],
            style=Pack(direction=COLUMN, flex=1),
        )
        self.view._keyboard_actions_required = True
        self.reader_actions_button = self.host.presentation.icon_button(
            "more", "Note actions"
        )
        # The checkmark: its own pinned button in the system bar, shown by the
        # shared save rule (refresh_save) where the library does not save itself.
        self.save_button = self.host.presentation.icon_button(
            "save", "Save document", on_press=self.save_shown_document
        )
        self.toolbar.remove(self.up_button)
        self.toolbar.remove(self.speech.button)
        self.toolbar.add(self.reader_actions_button, self.links_button)
        self.close_button = self.host.presentation.icon_button(
            "close", "Close Notes Library", on_press=self.close
        )
        self.close_button._impl._android_surface_size = 32
        host.presentation.surface(self.close_button, radius=24,
                                  background='surface' if host.apple else 'transparent',
                                  foreground='text', outlined=False)
        self.toolbar.insert(0, self.close_button)
        self.view._reader_close_button = self.close_button
        for button in (self.back_button, self.forward_button):
            button._toolbar_group = 'page-history'
            button._toolbar_priority = True
        self.view._workspace_menu_button = self.menu
        self.view._native_reader_toolbar = self.toolbar
        # Every document type names its file here (editor-controls.md, line 1).
        self.view._native_reader_title = (
            lambda: (NEURAL_VIEW_TITLE if self.neural_view_showing else
                     PurePosixPath(self.path).name if self.path else self.library_title)
        )
        from services.documents.storage import display_path
        self.view._document_path = lambda: display_path(self.provider, self.path or self.root) if self.valid() else None
        self.view._native_reader_buttons = lambda: [
            self.back_button,
            self.forward_button,
            *(
                [self.edit if self.library.writable else self.speech.button]
                if self.path and document_kind(self.path) == 'markdown'
                else []
            ),
            self.reader_actions_button,
            self.links_button,
        ]
        self.secondary = toga.Box(style=Pack(direction=ROW, gap=4, margin_left=8, margin_right=8))
        for button in (self.back_button, self.forward_button, self.edit, self.reader_actions_button):
            if button.parent is not None:
                button.parent.remove(button)
            self.secondary.add(button)
        self.view.insert(1, self.secondary)
        self.breadcrumbs = toga.Box(style=Pack(direction=ROW, align_items=CENTER, justify_content=CENTER))
        from .breadcrumbs import BreadcrumbScroll
        self.breadcrumb_scroll = BreadcrumbScroll(content=self.breadcrumbs, horizontal=True,
            vertical=False, style=Pack(flex=1, height=COMPACT_BUTTON_HEIGHT))
        self.secondary.insert(2, self.breadcrumb_scroll)
        self.sidebar.breadcrumb_scroll = self.breadcrumb_scroll
        self.breadcrumb_font = host.style_font(PATH_SIZE)
        self.breadcrumb_metrics = toga.Label('', style=Pack(font_size=self.breadcrumb_font))
        self._breadcrumb_key = None
        self._breadcrumb_width = 320
        # Keep the library identity between its pane controls, including when
        # UIKit moves the remaining reader actions to a vertical edge.
        self.view._notes_title_controls = (self.close_button, self.menu, self.links_button)
        self.view._native_reader_title_size = FILENAME_SIZE
        if host.apple:
            self.view._document_title_controls = (self.menu, self.links_button)
            self.view._document_title_parent = self.article
        # When the article reaches the display edge, the Files pane beside it
        # keeps its last row and footer clear of the system bar (both platforms).
        self.view._reader_bottom_extension = self.sidebar.extend_files_bottom
        self.view._native_reader_buttons = self.native_note_buttons
        self.sidebar.on_change = self.refresh_chrome
        welcome_body = toga.Box(style=Pack(direction=COLUMN, flex=1, margin=24,
                                          align_items=CENTER, justify_content=CENTER))
        # The empty-library actions exceed a compact landscape viewport. Keep
        # both actions reachable when there is insufficient room to center them.
        self.welcome = toga.ScrollContainer(content=welcome_body, horizontal=False,
                                             style=Pack(flex=1))
        self.sidebar.opening_surface = self.welcome
        self.welcome_content = toga.Box(style=Pack(direction=COLUMN, width=280))
        welcome_body.add(self.welcome_content)
        self.open_card = toga.Button('Open Document', on_press=lambda widget: self.sidebar.show_sidebar(), style=Pack(height=BUTTON_HEIGHT, margin_top=20))
        self.new_card = toga.Button('New Document', on_press=self.new_note, style=Pack(height=BUTTON_HEIGHT, margin_top=8))
        host.presentation.surface(self.open_card, radius=12)
        host.presentation.surface(self.new_card, radius=12)
        self.welcome_content.add(
            toga.Label('Choose a document', style=Pack(font_size=20, font_weight='bold', text_align=CENTER, margin_bottom=8)),
            toga.Label('Browse your library or start\nsomething new.', style=Pack(font_size=15, text_align=CENTER)),
            self.open_card)
        if self.library.supports('create'):
            self.welcome_content.add(self.new_card)
        self.article.add(self.welcome)
        self.refresh_reader_actions()
        self.refresh_chrome()
        self.init_panels()
        from .library_drag import LibraryDrag
        self.file_drag = LibraryDrag(self)
        self.install_panel_actions()
        if self.library.supports('rename'):
            self.file_drag.bind(self.panel_tabs['Files'], self.root, source=False, target=True)
        self.reflow(host.content_width(destination))

    @property
    def path(self):
        return self.document.path

    @property
    def positions(self):
        return self.document.positions

    @property
    def web(self):
        return self.document.web

    @property
    def article(self):
        return self.document.article

    @property
    def speech(self):
        return self.document.speech

    @property
    def page_search(self):
        return self.document.page_search

    @property
    def page_loading(self):
        return self.document.page_loading

    @property
    def base(self):
        return self.document.base

    @property
    def embedded(self):
        return self.document.embedded

    @property
    def editing(self):
        return self.document.editing

    @property
    def epoch(self):
        return self.document.epoch

    @epoch.setter
    def epoch(self, value):
        self.document.epoch = value

    @property
    def data_views_loading(self):
        return self.document.data_views_loading

    async def prepare_leave(self, *, save=False, confirm=None):
        return await self.document.prepare_leave(save=save, confirm=confirm)

    async def open_editor(self, widget=None, **kwargs):
        return await self.document.open_editor(widget, **kwargs)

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
            from ..better_canvas.package import board_contents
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

    def publish_document(self, path, pages, *, remember):
        if remember and (self.history_index < 0 or self.history[self.history_index] != path):
            del self.history[self.history_index + 1:]
            self.history.append(path)
            self.history_index = len(self.history) - 1
        self.selected_path = path
        self.folder_pages.update(pages)
        self.update_tree_selection()
        self.title.text = fill(PurePosixPath(path).name, width=28)
        self.back_button.enabled = self.history_index > 0
        self.forward_button.enabled = self.history_index < len(self.history) - 1
        self.up_button.enabled = True
        self.notice.text = ''
        self.refresh_reader_actions()
        self.sidebar.show_detail()
        self.refresh_chrome()
        self.host.render()

    @property
    def neural_view_showing(self):
        neural_view = getattr(self, 'neural_view', None)
        return neural_view is not None and neural_view.showing

    def neural_view_shown(self):
        """The Neural view is the current history entry: show its header."""
        self.title.text = NEURAL_VIEW_TITLE
        self.sync_history_buttons()
        self.up_button.enabled = False
        self.notice.text = ''
        self.refresh_reader_actions()
        self.refresh_chrome()
        self.host.render()

    def neural_view_closed(self):
        if not self.valid():
            return
        self.title.text = (fill(PurePosixPath(self.path).name, width=28) if self.path
                           else 'Choose a Markdown note')
        self.sync_history_buttons()
        self.up_button.enabled = self.path is not None
        self.refresh_reader_actions()
        self.refresh_chrome()
        self.host.render()

    def sync_history_buttons(self):
        self.back_button.enabled = self.history_index > 0
        self.forward_button.enabled = self.history_index < len(self.history) - 1

    def refresh_chrome(self):
        if not hasattr(self, 'secondary'):
            return
        if hasattr(self, 'panel_tab'):
            self.resume_visible_index_work()
        refresh_library_chrome(self)

    def native_note_buttons(self):
        """Keep panel controls in the title bar and document actions below it.

        Every format shares the same title row. Embedded notebooks expose their
        commands through the Note actions menu and the canvas toolbar row, so
        extra title buttons never push the row out of the Duo top band.

        Where UIKit draws a vertical side bar (the iPhone Duo's rail), Edit/View and
        ⋯ Note actions move from the breadcrumb row to that rail, as a document's own
        buttons do; other layouts keep them beside the breadcrumbs.
        """
        save = [self.save_button] if getattr(self, '_save_shown', False) else []
        room = getattr(self.view, '_native_reader_room', None)
        rail = bool(self.host.apple and room is not None and room[1])
        if rail != getattr(self, '_rail', False):
            self._rail = rail
            # Move the buttons between the breadcrumb row and the rail after this bar update.
            import asyncio
            asyncio.get_event_loop().call_soon(self.refresh_chrome)
        if rail:
            return [*self.rail_note_buttons(), *save]
        return ([] if self.host.apple else [self.links_button]) + save

    def rail_note_buttons(self):
        """Edit/View (where it applies) and ⋯, for the Duo's side rail."""
        from .library_chrome import edit_applies
        neural_view = getattr(self, 'neural_view_showing', False)
        return [*([self.edit] if edit_applies(self) else []), *([] if neural_view else [self.reader_actions_button])]

    def save_shown(self):
        """Whether the document in front shows the Save checkmark, by the
        shared save rule: once edited, where the library does not save it itself."""
        embedded = self.embedded if self.valid() else None
        if embedded is None or getattr(embedded, 'kind', None) == 'file' or getattr(self, 'neural_view_showing', False):
            return False
        try:
            dirty = bool(embedded.dirty) and not getattr(embedded, 'quiet', False)
        except (AttributeError, RuntimeError):
            return False
        from .autosave import shows_save
        return shows_save(self, writable=bool(getattr(embedded, 'writable', self.library.writable)), dirty=dirty)

    def refresh_save(self):
        shown = self.save_shown()
        self.save_button.enabled = not getattr(self.embedded, 'busy', False) if shown else False
        if shown != getattr(self, '_save_shown', False):
            self._save_shown = shown
            self.host.sync_document_bar(self.view)

    async def save_shown_document(self, widget=None, **kwargs):
        embedded = self.embedded
        if embedded is None:
            return
        flush = getattr(embedded, 'flush', None)
        if flush is not None:
            await flush()
        if self.embedded is embedded:
            await embedded.save()
        self.refresh_save()

    async def breadcrumb_pages(self, path, cancelled):
        folders = breadcrumb_folders(self.root, path)
        return await asyncio.to_thread(self.library.folder_pages,
            [{'path': folder, 'directory': True} for folder in folders], cancelled=cancelled)

    def refresh_breadcrumbs(self):
        if self.neural_view_showing:
            # The Neural view has no folder trail; its title stands alone.
            key = (NEURAL_VIEW_ENTRY, self._breadcrumb_width)
            if key != self._breadcrumb_key:
                self._breadcrumb_key = key
                self.breadcrumb_scroll.cancel_pending_end()
                self.breadcrumbs.clear()
                label = toga.Label(NEURAL_VIEW_TITLE, style=Pack(font_size=self.breadcrumb_font, margin_left=6, margin_right=6))
                self.host.presentation.surface(label, radius=0, background='transparent', foreground='text')
                self.breadcrumbs.add(label)
            return
        if not self.path:
            self.breadcrumb_scroll.cancel_pending_end()
            self.breadcrumbs.clear()
            self._breadcrumb_key = None
            return
        folders = breadcrumb_folders(self.root, self.path)
        # A board holding the open notebook opens the board itself.
        entries = [(PurePosixPath(folder).name,
                    folder if is_board_path(folder) else self.folder_pages.get(folder), folder)
                   for folder in folders]
        key = (self.path, tuple(entries), self._breadcrumb_width)
        if key == self._breadcrumb_key:
            self.breadcrumb_scroll.retry_end(self.host.loop,
                valid=lambda: self._breadcrumb_key == key and self.valid())
            return
        self._breadcrumb_key = key
        self.breadcrumbs.clear()
        def measure(value):
            backend = type(self.breadcrumb_metrics._impl).__module__
            if backend.startswith('toga_iOS.'):
                from rubicon.objc import ObjCClass
                native = self.breadcrumb_metrics._impl.native
                return ObjCClass('NSString').stringWithString(value).sizeWithAttributes({'NSFont': native.font}).width
            if backend.startswith('toga_android.'):
                native = self.breadcrumb_metrics._impl.native
                density = native.getResources().getDisplayMetrics().density
                return native.getPaint().measureText(value) / density
            return len(value) * 8
        for name, page, folder in entries:
            if self.breadcrumbs.children:
                self.breadcrumbs.add(self.host.breadcrumb_separator())
            async def open_folder(widget, path=page, folder=folder, **kwargs):
                if path and path != self.path:
                    await self.open_note(path)
                else:
                    await self.reveal_folder(folder)
            button = self.host.list_button(toga.Button(name, on_press=open_folder,
                style=Pack(height=COMPACT_BUTTON_HEIGHT, width=max(44, measure(name) + 12),
                           font_size=self.breadcrumb_font)))
            button._impl._content_inset = 0
            self.host.presentation.surface(button, radius=0, background='transparent', foreground='muted', outlined=False)
            backend = type(button._impl).__module__
            if backend.startswith('toga_iOS.'):
                button._impl.native.titleLabel.font = self.breadcrumb_metrics._impl.native.font
                button._impl.native.accessibilityLabel = name
            elif backend.startswith('toga_android.'):
                native = button._impl.native
                # Match measure() and remove Android's default button insets;
                # the explicit width already includes the breadcrumb spacing.
                native.setTypeface(self.breadcrumb_metrics._impl.native.getTypeface())
                native.setTextSize(0, self.breadcrumb_metrics._impl.native.getTextSize())
                native.setPaddingRelative(0, native.getPaddingTop(), 0, native.getPaddingBottom())
                native.setContentDescription(name)
            button.breadcrumb_path = page
            button.breadcrumb_folder = folder
            if page:
                underline_folder_link(button)
            icon = self.host.entry_icon(True, landing_page=page is not None)
            icon.style.width = icon.style.height = 16
            self.breadcrumbs.add(toga.Box(children=[icon, button], style=Pack(direction=ROW, align_items=CENTER)))
        if entries:
            self.breadcrumbs.add(self.host.breadcrumb_separator())
        file_icon = self.host.entry_icon(False)
        file_icon.style.width = file_icon.style.height = 16
        name = PurePosixPath(self.path).name
        filename = toga.Label(name, style=Pack(font_size=self.breadcrumb_font,
            width=measure(name) + 4, margin_left=6, margin_right=6))
        self.host.presentation.surface(filename, radius=0, background='transparent', foreground='text')
        self.breadcrumbs.add(toga.Box(children=[file_icon, filename], style=Pack(direction=ROW, align_items=CENTER)))
        self.breadcrumb_scroll.reveal_end(self.host.loop,
            valid=lambda: self._breadcrumb_key == key and self.valid())

    def valid(self):
        return not self.cancelled.is_set() and self.access.valid()

    def contained(self, path):
        return self.library.contained(path)

    def reflow(self, width):
        available = max(0, allocated_width(self.view, width) - 24)
        self.sidebar.reflow(available)
        if self.sidebar.expanded and self._document_return_side == 'files':
            self._document_return_side = None
            self._search_return = None
        self._notes_available = available
        for state in self._row_panels.values():
            if not getattr(state['rows'], 'recycled', False):
                state['rows'].style.width = max(0, self.sidebar.policy.sidebar_width - 24)
        self.refresh_chrome()

    async def open_for_speech(self, path, current):
        if not current():
            return False
        if self.path != path or self.editing:
            if not await self.open_note(path):
                return False
        return await self.document.wait_readable(path, current)

    def show_read_aloud(self, widget=None, **kwargs):
        speech = self.playlist_panel.speech
        if speech is not None and speech.active:
            speech.play(speech.playlist_id, anchor=self.speech.button)
        else:
            self.speech.show(widget, **kwargs)

    def refresh_reader_actions(self):
        """Fill ⋯ Note actions in sections, the same order as a document's own ⋯:
        this document's commands, saving, the file, then the library and closing."""
        if hasattr(self, "reader_actions"):
            self.reader_actions.dispose()
        document, saving, file, library, closing = [], [], [], [], []
        if self.selected_path is not None and self.library.supports('rename'):
            file.extend([("Rename selected…", lambda: self.manage_entry(move=True)),
                         ("Move selected…", self.move_selected)])
        if self.selected_path is not None:
            parent = posixpath.dirname(self.selected_path)
            row = next((item for item in self.folders.get(parent, ())
                        if item['path'] == self.selected_path), None)
            if row is None and self.selected_path == self.path:
                row = dict(path=self.selected_path, directory=False)
            if row is not None:
                file.extend(self.host.file_actions(self, row))
        if self.embedded is not None:
            kind = getattr(self.embedded, 'kind', None)
            if self.library.writable and kind != 'file':
                saving.append(('Save', self.embedded.save))
            if kind == 'notebook':
                document.extend(self.embedded.notebook_commands())
                if self.embedded.writable:
                    saving.append(('✓ Save and Close', self.save_and_close_notebook))
                else:
                    closing.append(('Close document', self.close))
            if kind == 'markdown':
                document.extend([('Formatted editing', self.embedded.choose_mode),
                    ('Source editing', lambda: self.embedded.choose_mode(False)),
                    ('Find / replace…', self.embedded.show_find),
                    ('Properties…', self.embedded.show_properties),
                    ('Edit YAML…', self.embedded.edit_yaml)])
            elif kind == 'text':
                document.append(('Find / replace…', self.embedded.show_find))
            elif kind == 'canvas':
                document.extend(self.embedded.canvas_commands())
        if (self.path is not None and PurePosixPath(self.path).suffix.lower() == '.pdf'
                and self.host.choose_pdf_paper is not None):
            document.append(('Appearance…', self.host.choose_pdf_paper))
        if self.path is not None and PurePosixPath(self.path).suffix.lower() in MARKDOWN:
            from .library_tools import show_contents
            async def contents(widget=None, **kwargs):
                return await show_contents(self)
            document.append(('Contents…', contents))
            if self.host.add_attachment is not None:
                from services.documents.authoring.media_attachments import LABEL
                document.append((LABEL, lambda: self.host.add_attachment(self)))
        if self.path is not None and not self.editing and PurePosixPath(self.path).suffix.lower() in MARKDOWN:
            document.append(("Find in this page…", self.show_page_search))
            speech = self.playlist_panel.speech
            active = speech is not None and speech.active
            document.append(('Playlist read aloud…' if active else 'Read aloud…', self.show_read_aloud))
            async def add_to_playlist(widget=None, path=self.path, **kwargs):
                await self.playlist_panel.add_note(path)
            document.append(('Add to playlist…', add_to_playlist))
        if self.up_button.enabled:
            library.append(("Browse parent folder", self.browse_parent))
        from .settings_form import show_library_settings
        async def library_settings(widget=None, **kwargs):
            return await show_library_settings(self)
        library.append(('Library settings…', library_settings))
        groups = [document, saving, *self.host.file_sections(file), library, closing]
        self.reader_actions = self.host.commands(
            self.reader_actions_button, [], self.browse_parent, groups=groups
        )

    async def load_folder(self, path, *, rows=None):
        if not self.valid() or path in self.loading:
            return False
        self.loading.add(path)
        self.notice.text = "Loading notes…"
        try:
            path = self.contained(path)
            if not self._index_work_suspended:
                library_files.focus(self.library, path)
            def listing():
                entries = self.library.folders(path, cancelled=lambda: not self.valid()) if rows is None else rows
                pages = self.library.folder_pages(
                    [row for row in entries if not row['name'].startswith('.')
                     and self.host.folder_visible(row['path'], directory=row['directory'])],
                    cancelled=lambda: not self.valid())
                return entries, pages
            rows, pages = await asyncio.to_thread(listing)
            if not self.valid():
                return False
            self.folder_pages.update(pages)
            self.folders[path] = sorted(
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

    def search_changed(self, widget=None, *, preserve_viewport=False, **kwargs):
        if widget is not None and widget is not self.search:
            return
        self.sync_search_scope()
        if (getattr(self, 'panel_tab', 'Files') == 'Files' and widget is self.search
                and search_terms(self.search.value or '')):
            self.select_panel_tab('Search')
            return
        self.cancel_tree_render()
        self.search_generation += 1
        self._dismissed_cached_paths = set()
        self.search_query = None
        if self.search_task is not None:
            self.search_task.cancel()
            self.search_task = None
        if not self.valid():
            return
        terms = search_terms(self.search.value or '')
        if self._index_work_suspended:
            self.search_paused = bool(terms)
            return
        self.search_paused = False
        if terms:
            if getattr(self, 'panel_tab', 'Files') != 'Search':
                self.search_paused = True
                return
            # Keep the current native results untouched until typing settles.
            args = (self.search.value, self.search_generation, self.search_mode.value == 'Search within Documents')
            search = self.run_search(*args, preserve_viewport=True) if preserve_viewport else self.run_search(*args)
            self.search_task = self.host.loop.create_task(search)
        else:
            self.search_rows = []
            self.search_status = ''
            self.search_query = ''
            self.shown = 50
            self.render_tree()

    async def run_search(self, query, generation, include_text, *, preserve_viewport=False):
        def cancelled():
            return generation != self.search_generation or not self.valid()

        discovered = {row['path']: row for row in self.search_rows} if preserve_viewport else {}
        published = False

        def publish(result, finished=False):
            nonlocal discovered, published
            if cancelled():
                return
            if not finished and preserve_viewport:
                return
            dismissed = self._dismissed_cached_paths
            incoming = {row['path']: row for row in result.rows
                        if not result.cached or row['path'] not in dismissed}
            for path in dismissed - incoming.keys():
                discovered.pop(path, None)
            if finished and result.complete:
                discovered = {path: incoming[path] for path in discovered if path in incoming}
            discovered.update(incoming)
            rows = list(discovered.values())
            if not finished and published and rows == self.search_rows:
                return
            keep_position = preserve_viewport or published
            published = True
            self.search_rows = rows
            if finished:
                self.search_status = "" if result.complete else "Some items could not be searched."
                self.search_query = query
            elif result.cached:
                self.search_status = 'Cached results · Checking…'
            if keep_position:
                self.render_tree(preserve_viewport=True)
            else:
                self.render_tree()

        def project(result):
            rows = [dict(row, name=posixpath.basename(row['path'])) for row in result.rows]
            return SearchResult(rows, result.scanned, result.complete, result.errors, cached=result.cached)

        await asyncio.sleep(SEARCH_DEBOUNCE_SECONDS)
        if cancelled():
            return
        library_files.focus(self.library)
        if not preserve_viewport:
            self.shown = 50
        self.search_status = 'Searching…'
        # A scan with no early matches still needs visible feedback. Updating
        # one status row avoids rebuilding the retained native result list.
        if getattr(self.rows, 'recycled', False):
            self.rows.message(self.search_status)
        else:
            if not hasattr(self, '_rows_message'):
                self._rows_message = toga.Label(self.search_status)
            else:
                self._rows_message.text = self.search_status
            if self._rows_message.parent is not self.rows:
                self.rows.add(self._rows_message)
        # Reuse existing results while the worker finds the new query's matches.
        from time import monotonic
        last_publish = 0
        pending_progress = None
        progress_queued = False
        def deliver_progress():
            nonlocal pending_progress, progress_queued
            latest, pending_progress = pending_progress, None
            progress_queued = False
            if latest is not None:
                publish(latest)
        def progress(result):
            nonlocal last_publish, pending_progress, progress_queued
            now = monotonic()
            if not cancelled() and (result.cached or now - last_publish >= .3):
                last_publish = now
                pending_progress = project(result)
                if not progress_queued:
                    progress_queued = True
                    self.host.loop.call_soon_threadsafe(deliver_progress)
        try:
            def scan():
                return project(library_files.search(self.library, query, include_text=include_text,
                    visible=self.host.folder_visible, cancelled=cancelled, progress=progress,
                    collapse_folder_notes=True))
            result = await asyncio.to_thread(scan)
        except OperationCancelled:
            return
        except (OSError, ValueError) as error:
            if not cancelled():
                self.search_rows = []
                self.search_status = "Could not search notes: " + str(error)[:120]
                self.render_tree()
        else:
            pending_progress = None
            publish(result, finished=True)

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

    def back_action(self):
        """Close floating panels before retracing note links."""
        if self.sidebar.action_choice is not None:
            return self.sidebar.cancel_action
        if self.sidebar.sidebar_open:
            return self.sidebar.show_detail
        if self.document.page_loading.active:
            return self.document.cancel_open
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

    async def return_to_search(self):
        context = self._search_return
        if context is None or not self.valid():
            return False
        epoch = self.document.cancel_open()
        if not await self.document.prepare_leave(epoch=epoch) or self._search_return is not context:
            return False
        await self.remember_position()
        if not self.document.accepts(epoch) or self._search_return is not context:
            return False

        self._search_return = self._document_return_side = None
        path = self.clear_document()
        self.back_button.enabled = self.forward_button.enabled = False
        self.refresh_reader_actions()
        self.sidebar.show_sidebar()
        self.host.render()
        self.restore_search(context)
        await self.document.release_media(path)
        return True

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

    def close(self, widget=None, **kwargs):
        if self.session is not None:
            return self.host.close_session(self.session.id)

    async def save_and_close_notebook(self, widget=None, **kwargs):
        editor = self.embedded
        if (getattr(editor, 'kind', None) == 'notebook' and editor.writable
                and await self.prepare_leave(save=True) and self.embedded is editor):
            return self.close()

    async def browse_parent(self, widget=None, **kwargs):
        if self.path is not None:
            # A notebook stored in a board shows the board's folder.
            await self.reveal_folder(posixpath.dirname(split_board_path(self.path)[0]))

    def present(self, *, destination=None):
        if self.valid() and self.session is not None:
            self.destination = destination or self.host.destination()
            self.host.workspace.activate(self.session.id)
            return self.host.show_view(
                self.view,
                destination=self.destination,
                route="notes-library:" + self.session.id,
                title=self.session.title,
            )

    def cancel_links(self):
        self.links_generation += 1
        task, self.links_refresh_task = self.links_refresh_task, None
        if task is not None:
            task.cancel()

    def refresh_library_indexes(self, path=None):
        context = self._search_return
        preserve_viewport = (context is not None and context.scope == self._search_scope
                             and context.query == (self.search.value or ''))
        self.library.connection_index.invalidate(path)
        self.invalidate_search_interfaces()
        if not self.valid():
            return
        if self.search.value:
            self.search_changed(preserve_viewport=preserve_viewport)
        self.cancel_links()
        if self.sidebar.side == 'links':
            self.links_refresh_task = self.host.loop.create_task(self.show_links(refresh=True))

    def select_links_tab(self, key):
        self.links_tab = key
        rows = self.link_rows if key == 'outgoing' else self.backlink_rows
        if self.links_scroll.content is not rows:
            self.links_scroll.content = rows
        for name, button in self.link_tab_buttons.items():
            selected = name == key
            self.host.tab_style(button, selected)
            self.host.presentation.surface(button, radius=0, background='transparent',
                foreground='accent' if selected else 'muted', outlined=False, eink_outlined=False)
            label = 'Outgoing links' if name == 'outgoing' else 'Backlinks'
            accessible_name(button, label + (' selected' if selected else ''))

    def render_link_rows(self, rows, result, key):
        rows.clear()
        title = 'Outgoing links' if key == 'outgoing' else 'Backlinks'
        rows.add(toga.Label(f'{title} ({len(result[key])})', style=Pack(font_weight='bold')))
        if not result[key]:
            rows.add(toga.Label('No ' + title.lower() + '.'))
        names = Counter(PurePosixPath(target).name.casefold() for target in result[key])
        for target in result[key]:
            async def choose(widget=None, target=target, **kwargs):
                await self.open_note(target)
            relative = PurePosixPath(target).relative_to(self.root or '.')
            button = self.host.list_button(toga.Button(relative.name, on_press=choose,
                style=Pack(height=BUTTON_HEIGHT, font_size=self.host.style_font(FILENAME_SIZE))))
            accessible_name(button, str(relative))
            rows.add(button)
            if names[relative.name.casefold()] > 1:
                parent = str(relative.parent) if relative.parent != PurePosixPath('.') else 'Top level'
                hint = toga.Label(parent, style=Pack(font_size=self.breadcrumb_font, margin_left=12, margin_bottom=6))
                self.host.presentation.surface(hint, radius=0, foreground='muted', background='transparent',
                                               outlined=False)
                rows.add(hint)
        if key == 'outgoing':
            if result['unresolved']:
                rows.add(toga.Label('Unresolved links', style=Pack(font_weight='bold')))
                for target in result['unresolved']:
                    rows.add(toga.Label(target))

    async def show_links(self, widget=None, *, refresh=False, toggle=True, **kwargs):
        if not self.valid():
            return
        if refresh and self.sidebar.side != 'links':
            return
        if self.sidebar.side == 'links' and not refresh:
            if toggle:
                self.sidebar.show_detail()
                self.links_generation += 1
            return
        self.sidebar.show_links()
        self.link_rows.clear()
        self.backlink_rows.clear()
        if self.path is None:
            self.link_rows.add(toga.Label('Open a note to see its connections.'))
            return
        if PurePosixPath(self.path).suffix.lower() not in MARKDOWN:
            self.link_rows.add(toga.Label('Connections are available for Markdown documents.'))
            return
        self.links_generation += 1
        generation, path = self.links_generation, self.path
        cancelled = lambda: not self.valid() or generation != self.links_generation
        self.link_rows.add(toga.Label('Loading outgoing links…'))
        self.backlink_rows.add(toga.Label('Finding backlinks…'))
        spinner = busy_spinner()
        self.backlink_rows.add(spinner)
        spinner.start()
        rows = self.link_rows
        try:
            from features.notes_library.notes_links import connections, outgoing_connections
            result = await asyncio.to_thread(outgoing_connections, self.library, path,
                cancelled=cancelled, visible=self.host.folder_visible)
            if cancelled():
                return
            self.render_link_rows(self.link_rows, result, 'outgoing')
            rows = self.backlink_rows
            result = await asyncio.to_thread(connections, self.library, path,
                cancelled=cancelled, visible=self.host.folder_visible)
            if cancelled():
                return
            self.render_link_rows(self.backlink_rows, result, 'incoming')
        except OperationCancelled:
            pass
        except (OSError, ValueError, UnicodeError) as error:
            if not cancelled():
                rows.clear()
                rows.add(toga.Label(fill(str(error)[:180], width=30)))
                if rows is self.link_rows:
                    self.backlink_rows.clear()
                    self.backlink_rows.add(toga.Label('Connections unavailable.'))
        finally:
            spinner.stop()
            self.sidebar.refresh_gestures()

    def selected_parent(self):
        selected = self.selected_path
        if selected in self.folders or selected in self.expanded:
            return selected
        rows = (row for entries in self.folders.values() for row in entries)
        if any(row['path'] == selected and row['directory'] for row in rows) or any(
                row['path'] == selected and row['directory'] for row in self.search_rows):
            return selected
        return posixpath.dirname(selected) if selected else self.root

    async def _create_document(self, name, extension, parent, *, current):
        path = await asyncio.to_thread(self.library.create, name, parent, extension=extension,
                                      cancelled=lambda: not current())
        if not self.valid():
            return
        await self.load_folder(parent)
        if not self.valid():
            return
        self.invalidate_search_interfaces()
        if self.search.value:
            self.search_changed()
        if current() and self.present() and await self.open_note(path) and extension == 'md':
            await self.open_editor()

    async def _create_folder(self, name, parent):
        self.file_command_busy = True
        try:
            await asyncio.to_thread(self.library.create_folder, name, parent,
                                    cancelled=lambda: not self.valid())
            if not self.valid():
                return False
            self.document.cancel_open()
            paths = set(self.folders) | {parent, self.root}
            self.folders.clear()
            for path in sorted(paths):
                await self.load_folder(path)
            if not self.valid():
                return False
            self.refresh_library_indexes()
            return True
        finally:
            self.file_command_busy = False

    async def move_entry_to(self, source, destination):
        if not self.valid() or self.file_command_busy or not self.library.supports('rename'):
            return False
        self.file_command_busy = True
        article_enabled = self.article.enabled
        side = self.sidebar.side
        origin = self.host.destination()
        action_view = getattr(self, 'file_action_view', None)
        from contextlib import ExitStack
        moving = ExitStack()

        def current_view():
            return self.valid() and self.host.destination() == origin and (
                action_view is None or (self.file_action_current(action_view) and self.host.view_current(action_view)))

        try:
            source, destination = self.contained(source), self.contained(destination)
            for path in (source, destination):
                moving.callback(self.host.hold_document(self.provider, path, subtree=True))
            moving_open = bool(self.path and (self.path == source or self.path.startswith(source + '/')))
            if moving_open and not await self.prepare_leave():
                return False
            if not current_view():
                return False
            self._moving_entry = True
            self.article.enabled = False
            self.document.cancel_open()
            cancel = Event()
            worker = self._move_worker = asyncio.create_task(self._move_and_reconcile(
                source, destination, moving_open=moving_open, side=side, current_view=current_view,
                cancelled=lambda: cancel.is_set() or not self.valid()))
            try:
                return await asyncio.shield(worker)
            except asyncio.CancelledError:
                # The worker may have committed already. Keep the guard until
                # the provider and browser have finished applying its result.
                cancel.set()
                await drain_worker(worker)
                raise
        except OperationCancelled:
            return False
        except (OSError, ValueError) as error:
            if current_view():
                self.notice.text = fill(str(error)[:180], width=28)
            return False
        finally:
            self._move_worker = None
            moving.close()
            self._moving_entry = False
            self.article.enabled = article_enabled
            self.file_command_busy = False

    def _publish_entry_move(self, source, destination, *, cancelled):
        change = self.library.move_with_change(source, destination, cancelled=cancelled)
        mutation = MutationResult(change)
        for before, after in change.reference_moves():
            try:
                self.host.relocate_references(self.provider, before, after)
            except (OSError, ValueError):
                mutation.reference_errors.append('Some saved references could not be updated.')
        return mutation

    async def _move_and_reconcile(self, source, destination, *, moving_open, side, current_view, cancelled):
        mutation = await asyncio.to_thread(self._publish_entry_move, source, destination, cancelled=cancelled)
        if not self.valid():
            return False

        change = mutation.change
        if moving_open:
            self.document.retire_editor()
        self.history, self.history_index = change.history(self.history, self.history_index)
        self.document.positions = change.positions(self.positions)
        self.document.path, self.selected_path = change.remap(self.path), change.destination
        new_parent = posixpath.dirname(change.destination)
        self.expanded = {change.remap(path) for path in self.expanded} | {new_parent}
        paths = {change.remap(path) for path in self.folders} | {
            self.root, posixpath.dirname(change.source), new_parent}
        self.folders.clear()
        self.folder_pages.clear()
        for path in sorted(paths):
            await self.load_folder(path)
            if not self.valid():
                return False

        if moving_open:
            await self._open_note(self.path, remember=False)
        if not self.valid():
            return False
        if side is not None and current_view():
            self.sidebar.show(side)
        self.refresh_library_indexes()
        self.refresh_reader_actions()
        self.notice.text = ('Moved ' + PurePosixPath(change.destination).name
                            + ('; some saved references could not be updated.' if mutation.reference_errors else ''))
        return True

    def show_page_search(self, widget=None, **kwargs):
        if self.valid() and self.path is not None:
            self.sidebar.show_detail()
            self.page_search.show()

    def dispose(self):
        if self.cancelled.is_set():
            return
        self.cancelled.set()
        self.cancel_note_frame()
        self.library_title = 'Notes Library'
        self._search_return = self._document_return_side = None
        if hasattr(self, 'file_drag'):
            self.file_drag.dispose()
        self.cancel_tree_render()
        self.dispose_panel_rows()
        self.dispose_panels()
        self.document.dispose()
        self.sidebar.dispose()
        self.cancel_links()
        self.link_rows.clear()
        self.reader_actions.dispose()
        self.library.close()
        if self.search_task is not None:
            self.search_task.cancel()
        self.search_rows.clear()
        if self.search is not None:
            self.search.value = ""
        self.folders.clear()
        self.folder_pages.clear()
        self.expanded.clear()
        self.rows.clear()
        self.selected_path = None
        self.refresh_breadcrumbs()
        self.root = ""
        self.title.text = "Notes Library closed"
        self.edit.enabled = False
        self.notice.text = "Reopen Notes Library from the location actions."
        self.history.clear()
        self.recent_notes.clear()
        if self.session is not None and self.session.id in self.host.workspace.sessions:
            self.host.workspace.close(self.session.id, guard=lambda session: True)
        self.session = None
        release, self.release_provider = self.release_provider, lambda: None
        if self._move_worker is None or self._move_worker.done():
            release()
        else:
            # A committed provider move may still be updating references.
            self._move_worker.add_done_callback(lambda worker: release())
