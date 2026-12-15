"""Native private EPUB reader, sharing the imported reader's safe HTML and bridge."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from services.mobile_sizes import BUTTON_HEIGHT, COMPACT_BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN, ROW
from features.reading.epub.locations import ChapterText, contents, link_destination
from .content import chapter_html
from .presentation import chapter_view
from .private_view import PrivateWebView, private_webview_supported
from .text_reader import TextBookView
from .navigation import ChapterList, chapter_sidebar


class RichBookView(toga.Box):
    def __init__(self, book, index, *, offset=0, font_size=16, margin=16, theme='system', typography=None, prepared=None, on_chapter, on_position, motion_enabled=True, sidebar_factory=None):
        self.book, self.index, self.offset = book, index, offset
        self.on_chapter, self.on_position = on_chapter, on_position
        self.disposed, self.loading = False, True
        self.position_ready = False
        if prepared is None:
            content = chapter_html(book, index, font_size, margin=margin, theme=theme, links=True, **(typography or {}))
            self.chapter = ChapterText(content)
        else:
            content, self.chapter = prepared
        self.offset = min(max(0, offset), self.chapter.length)
        self.choices = {f'{n+1}. ' + '  '*entry.depth + entry.label: entry
                        for n, entry in enumerate(contents(book))}
        selected = next((label for label, entry in self.choices.items() if entry.index == index), None)
        self.toc = toga.Selection(items=list(self.choices), value=selected,
            on_change=self.choose, style=Pack(height=COMPACT_BUTTON_HEIGHT))
        self.query = toga.TextInput(placeholder='Find in chapter…', on_confirm=self.find, style=Pack(height=COMPACT_BUTTON_HEIGHT, flex=1))
        self.status = toga.Label('Private reader · password-protected\nhistory when available')
        self.webview = chapter_view(content, PrivateWebView(style=Pack(flex=1)), offset=self.offset,
            on_event=self.event, on_link=self.link, motion_enabled=motion_enabled)
        from commonUtils.ui.native.adaptive import AdaptiveSidebar
        self.chapters = ChapterList(self.choices.values(), self.open_chapter, current=index)
        tree = toga.Box(children=[toga.Label('Chapters', style=Pack(font_size=20)),
            self.chapters.rows], style=Pack(direction=COLUMN, margin=8))
        sidebar = chapter_sidebar(tree)
        self.sidebar = (sidebar_factory or AdaptiveSidebar)(sidebar, self.webview, label='Browse book chapters')
        # Keep the host's existing hamburger contract, with no search field in
        # the chapter hierarchy. Find remains an explicit action.
        self.tools = self.sidebar
        self.tools.button = self.sidebar.menu_button
        self.tools.widget = self.sidebar.view
        self.tools.panel = tree
        self.tools.close = self.sidebar.show_detail
        super().__init__(children=[self.sidebar.view], style=Pack(direction=COLUMN, flex=1))
        self.find_box = toga.Box(children=[
            toga.Box(children=[self.query, toga.Button('Find next', on_press=self.find, style=Pack(height=BUTTON_HEIGHT)),
                toga.Button('Close', on_press=self.close_find, style=Pack(height=BUTTON_HEIGHT))], style=Pack(direction=ROW)),
            self.status], style=Pack(direction=COLUMN))
        self.loading = False

    def show_find(self):
        if not self.disposed and self.find_box not in self.children:
            self.sidebar.show_detail()
            self.insert(0, self.find_box)

    def close_find(self, widget=None, **kwargs):
        if self.find_box in self.children:
            self.remove(self.find_box)
            callback = getattr(self, 'on_tools_changed', None)
            if callback is not None:
                callback()

    def open_chapter(self, entry):
        if not self.disposed:
            self.sidebar.show_detail()
            self.on_chapter(entry.index, entry.fragment)

    def reflow(self, width, *, immersive=False):
        if not self.disposed:
            self.sidebar.reflow(0 if immersive else width)
            if immersive:
                self.sidebar.show_detail()
            self.webview.style.width = max(1, width - (272 if self.sidebar.expanded else 0))

    def event(self, action, offset):
        if self.disposed:
            return
        self.offset = min(max(0, offset), self.chapter.length)
        self.position_ready = True
        self.on_position(self.offset)
        if action in {'previous', 'next'}:
            target = self.index + (1 if action == 'next' else -1)
            if 0 <= target < len(self.book.spine):
                self.on_chapter(target, 0 if action == 'next' else 16 * 1024 * 1024)

    def choose(self, widget, **kwargs):
        if not self.loading and not self.disposed and widget.value in self.choices:
            entry = self.choices[widget.value]
            self.tools.close()
            self.on_chapter(entry.index, entry.fragment)

    def link(self, href):
        if not self.disposed:
            index, fragment = link_destination(self.book, self.index, href)
            self.on_chapter(index, fragment)

    def seek(self, offset):
        if not self.disposed:
            self.webview._chapter_bridge.seek(min(max(0, offset), self.chapter.length))

    def turn(self, direction):
        if self.disposed:
            return False
        self.webview._chapter_bridge.turn(direction)
        return True

    def find(self, widget=None, **kwargs):
        if self.disposed:
            return
        found = self.chapter.find(self.query.value, self.offset + 1)
        if found is None:
            self.status.text = 'No matching text in this chapter.'
            return
        start, end = found
        self.webview._chapter_bridge.seek(start, end)
        self.tools.close()
        self.close_find()

    def dispose(self):
        if self.disposed:
            return
        self.close_read_aloud()
        self.close_find()
        self.sidebar.show_detail()
        self.disposed = True
        self.webview._chapter_bridge.dispose()
        if self.webview in self.children:
            self.remove(self.webview)
        self.webview.clear_private_content()
        self.query.value = self.status.text = ''
        self.toc.items = []
        self.choices = {}
        self.chapters.entries.clear()
        self.chapters.rows.clear()
        self.book = self.chapter = None
        self.on_chapter = self.on_position = lambda *args: None


    def show_read_aloud(self, loop, *, app=None, presentation=None, highlight_allowed=None,
                        privacy_gate=lambda: None, valid=lambda: True, can_read=lambda: True,
                        read_chapter=None, show_chapter=None):
        panel = getattr(self, 'speech_panel', None)
        if panel is not None and not panel.closed:
            panel.toggle_over(self)
            return
        self.close_read_aloud()
        from ....speech.mobile.view import ReadAloudPanel
        from ....speech.mobile.epub import EpubReadAloudPanel
        from .presentation import speech_source
        async def source():
            view = panel.book_view
            return await speech_source(view.webview, view.chapter, view.offset)
        def follow(start, end):
            view = panel.book_view
            if not view.disposed:
                display = (highlight_allowed() if highlight_allowed is not None
                           else (app is None or not app.screen_privacy.inactive))
                if display:
                    view.webview._chapter_bridge.highlight(start, end)
                    if start >= 0:
                        view.event('position', start)
                elif start >= 0:
                    view.offset = min(start, view.chapter.length)

        options = dict(loop=loop, source=source, on_range=follow, close=self.close_read_aloud,
                       app=app, presentation=presentation, privacy_gate=privacy_gate, valid=valid)
        if read_chapter is None:
            panel = ReadAloudPanel(**options)
        else:
            panel = EpubReadAloudPanel(**options, location=lambda: (panel.book_view.index, len(panel.book_view.book.spine)),
                                       read_chapter=read_chapter, show_chapter=show_chapter, can_read=can_read)
        self.speech_panel = panel
        panel.book_view = self
        self.speech_panel.show_over(self)

    def close_read_aloud(self, widget=None, **kwargs):
        panel = getattr(self, 'speech_panel', None)
        if panel is not None:
            panel.dispose()
            if panel in self.children:
                self.remove(panel)
            del self.speech_panel


def provider_view(book, index, *, offset=0, font_size=16, margin=16, theme='system', typography=None, prepared=None, on_chapter, on_position, motion_enabled=True, sidebar_factory=None):
    if private_webview_supported():
        return RichBookView(book, index, offset=offset, font_size=font_size, margin=margin, theme=theme, typography=typography, prepared=prepared,
            on_chapter=on_chapter, on_position=on_position, motion_enabled=motion_enabled, sidebar_factory=sidebar_factory)
    return TextBookView(book, index, offset=offset, font_size=font_size, prepared=prepared,
        on_chapter=on_chapter, on_position=on_position, motion_enabled=motion_enabled)
