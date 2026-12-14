"""The mobile Links panel: a note's outgoing links and backlinks."""

from collections import Counter
import asyncio
from pathlib import PurePosixPath
from textwrap import fill
import toga
from services.mobile_sizes import BUTTON_HEIGHT
from toga.style import Pack
from services.mobile_busy import busy_spinner
from features.notes_library.core.documents import MARKDOWN
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.ui.native.appearance import accessible_name
from .panels import FILENAME_SIZE


class LinksPanel:
    """List the open note's links and backlinks."""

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
            from features.notes_library.links.connections import connections, outgoing_connections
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
