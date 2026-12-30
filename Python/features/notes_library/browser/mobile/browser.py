"""Feature-owned provider Notes Library browser with explicit host services."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


from pathlib import PurePosixPath
from threading import Event
from textwrap import fill
import toga
from services.mobile_sizes import BUTTON_HEIGHT, COMPACT_BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN, ROW, CENTER
from features.notes_library.core.library import NotesLibrary
from ...core.documents import NEURAL_VIEW_TITLE
from commonUtils.ui.native.adaptive import allocated_width

from ...mobile.drawers.drawers import NotesDrawers


from ...file_commands.mobile.forms import LibraryFileForms
from ...panels.mobile.panels import FILENAME_SIZE, PATH_SIZE, TAB_SIZE, LibraryPanels
from ...document.mobile.documents import LibraryDocuments
from .header import BrowserHeader
from .history import NoteHistory
from ...panels.mobile.tree_browsing import TreeBrowsing
from ...panels.mobile.search_results import SearchResults
from ...panels.mobile.links import LinksPanel
from ...file_commands.mobile.entries import EntryCommands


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


class NotesLibraryBrowser(BrowserHeader, NoteHistory, TreeBrowsing, SearchResults, LinksPanel, EntryCommands, LibraryFileForms, LibraryPanels):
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
            ],
            style=Pack(direction=ROW),
        )
        host.presentation.surface(self.toolbar, radius=0, background='alternate', outlined=False)
        self.view = toga.Box(
            children=[self.toolbar, self.notice, self.sidebar.view],
            style=Pack(direction=COLUMN, flex=1),
        )
        self.view._keyboard_actions_required = True
        self.document_actions_button = self.host.presentation.icon_button(
            "more", "Note actions"
        )
        self.contents_button = self.host.presentation.icon_button(
            'contents', 'Contents', on_press=self.show_markdown_contents)
        self.find_button = self.host.presentation.icon_button(
            'find', 'Find in this page', on_press=self.find_in_markdown)
        # The checkmark: its own pinned button in the system bar, shown by the
        # shared save rule (refresh_save) where the library does not save itself.
        self.save_button = self.host.presentation.icon_button(
            "save", "Save document", on_press=self.save_shown_document
        )
        self.toolbar.remove(self.up_button)
        self.toolbar.add(self.links_button)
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
        self.secondary = host.presentation.surface(toga.Box(style=Pack(direction=ROW, gap=4)),
                                                   radius=0, background='alternate', outlined=False)
        for button in (self.back_button, self.forward_button, self.document_actions_button):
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
        self.view._notes_header_rows = (self.secondary,)
        self.view._native_reader_title_size = FILENAME_SIZE
        if host.apple:
            for button in self.view._notes_title_controls:
                button.style.height = COMPACT_BUTTON_HEIGHT
            self.view._document_title_controls = (self.menu, self.links_button)
            self.view._document_title_parent = self.article
        # When the article reaches the display edge, the Files pane beside it
        # keeps its last row and footer clear of the system bar (both platforms).
        self.view._reader_bottom_extension = self.sidebar.extend_files_bottom
        self.view._native_reader_buttons = self.native_note_buttons
        self.sidebar.on_change = self.refresh_chrome
        self.sidebar.canvas_document = lambda: self.embedded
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
        from ...file_commands.mobile.drag import LibraryDrag
        self.file_drag = LibraryDrag(self)
        self.file_drag.files_drop.bind(getattr(self.rows, 'native_list', None))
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
        self.file_drag.document_drop.attach()
        self.host.render()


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


    def close(self, widget=None, **kwargs):
        if self.session is not None:
            return self.host.close_session(self.session.id)

    async def save_and_close_notebook(self, widget=None, **kwargs):
        editor = self.embedded
        if (getattr(editor, 'kind', None) == 'notebook' and editor.writable
                and await self.prepare_leave(save=True) and self.embedded is editor):
            return self.close()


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


    def show_page_search(self, widget=None, **kwargs):
        if self.valid() and self.web.parent is self.article:
            self.sidebar.show_detail()
            self.page_search.insertion_index = list(self.article.children).index(self.web)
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
