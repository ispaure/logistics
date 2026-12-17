"""Settings entry for the shared native Markdown wiki and bundled Logistics guides."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
from posixpath import normpath
from urllib.parse import parse_qs, quote, unquote, urlsplit
from commonUtils.ui.native.markdown import MarkdownWikiView
from commonUtils.ui.native.text_size import native_backend
from commonUtils.formats.markdown.image_sources import local_image_source
from services.documents.raster.pipeline import web_raster
from ..ui.markdown_preview import markdown_preview
from features.reading.speech.mobile.markdown import MarkdownSpeech
from ..files.browser.presentation import entry_icon, middle_filename
from commonUtils.ui.native.appearance import accessible_name
from ..ui.appearance.controls import hierarchy_row_style
import toga
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import CENTER, COLUMN, ROW


def open_external_source(app, url):
    backend = native_backend(app.main_window)
    if backend.startswith('toga_android.'):
        from java import jclass

        Intent, Uri = jclass('android.content.Intent'), jclass('android.net.Uri')
        app._impl.native.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    elif backend.startswith('toga_iOS.'):
        from rubicon.objc import ObjCClass

        application = ObjCClass('UIApplication').sharedApplication
        address = ObjCClass('NSURL').URLWithString(url)
        if not application.canOpenURL(address):
            return False
        application.openURL(address, options={}, completionHandler=None)
    else:
        from commonUtils.integrations.web import open_url

        open_url(url)
    return True


class _WikiSearchCapture:
    """Capture the catalog results used by the shared row builder."""

    def __init__(self, catalog):
        self._catalog = catalog
        self.query = ''
        self.searched_entries = ()

    def __getattr__(self, name):
        return getattr(self._catalog, name)

    def search(self, query='', mode='filename'):
        self.query = query
        self.searched_entries = self._catalog.search(query, mode)
        return self.searched_entries


class DocumentationReader(MarkdownWikiView):
    """Add host-owned speech without changing the shared wiki's navigation API."""
    def __init__(self, app, *args, help_root=None, **kwargs):
        self.host_app = app
        self.help_root = help_root
        self.public_base = ''
        self.public_paths = frozenset()
        if help_root is not None:
            try:
                source = json.loads((help_root / 'public-source.json').read_text(encoding='utf-8'))
                base, paths = source['base'], source['paths']
                if isinstance(base, str) and isinstance(paths, list):
                    self.public_paths = frozenset(paths)
                    self.public_base = base
            except (OSError, ValueError, TypeError, KeyError):
                pass  # Older payloads and sources without public provenance use checkout guidance.
        self.speech = None
        # Root companions share the wiki catalog, but their images are relative
        # to the companion's own folder.
        kwargs.setdefault('image_source_factory', lambda path, root:
            local_image_source(path, root if path.is_relative_to(root) else path.parent, raster_transform=web_raster))
        super().__init__(*args, **kwargs)
        # The guide page is a document like any other: it reaches the display edge.
        from ..documents.area import document_area
        document_area(self.article)
        from ..reading.font_scaling import bind
        bind(app, self.web, 'markdown', web=True)
        self.speech = MarkdownSpeech(app, self.web, self.article,
            document_title=lambda: self.path,
            valid=lambda: app.active_host and getattr(app, 'documentation', None) is self and self.path is not None)
        self.speech.button.on_press = self.show_speech
        self.speech.button.enabled = self.path is not None
        from ..ui.control_icons import apply_icon
        apply_icon(self.page_search.button, 'find', 'Find in this page')
        apply_icon(self.back_button, 'back', 'Previous page')
        apply_icon(self.forward_button, 'forward', 'Next page')
        for button in (self.back_button, self.forward_button):
            button._toolbar_group = 'page-history'
            button._toolbar_priority = True
        self.navigation.add(self.speech.button)
        from ..documents.navigation_bar_items import menu_button
        from ..ui.control_icons import icon_button
        self.reader_menu = menu_button(self.toggle_browse, label='Browse documentation')
        self.reader_actions_button = icon_button('more', 'Documentation actions')
        self.close_button = icon_button('close', 'Close documentation',
            on_press=lambda widget=None, **kw: app.routes.back())
        self.navigation.insert(0, self.close_button)
        self.view._reader_close_button = self.close_button
        self.view._workspace_menu_button = self.reader_menu
        self.view._native_reader_toolbar = self.navigation
        # History and reading tools keep full touch targets without consuming
        # the document title's horizontal space in the native navigation bar.
        self.commands = toga.Box(style=Pack(direction=ROW, height=BUTTON_HEIGHT, gap=4))
        for button in (self.back_button, self.forward_button):
            if button.parent is not None:
                button.parent.remove(button)
            self.commands.add(button)
        self.commands.add(toga.Box(style=Pack(flex=1)))
        if self.speech.button.parent is not None:
            self.speech.button.parent.remove(self.speech.button)
        self.commands.add(self.speech.button)
        if app.routes.apple:
            self.view._document_title_controls = (self.reader_menu, self.reader_actions_button)
        else:
            self.commands.add(self.reader_actions_button)
        self.view._native_reader_buttons = lambda: []
        self.view._document_title_parent = self.article if self.wide else self.view
        self.reflow(app.adaptive.content_width('settings', margin=0))
        self.view._native_reader_title = lambda: self.title.text
        self.view._document_path = lambda: self.path
        self.view._native_reader_hidden = [self.title]
        self.refresh_reader_actions()
        from ..ui.layout_participants import participants
        participants(app).register('documentation', self,
            lambda owner, frame: owner.reflow(frame.content_width('settings', margin=0)), order=40)

    def back_action(self):
        """Close compact browsing before retracing documentation links."""
        if not self.sidebar.expanded and self.sidebar.sidebar_open and self.path is not None:
            def close_sidebar():
                self.sidebar.show_detail()
                self.reading = True
            return close_sidebar
        if self.history_index > 0:
            return lambda: self.navigate_history(-1)
        return None

    def reflow(self, width):
        previous_wide = self.wide
        super().reflow(width)
        parent = self.article if self.wide else self.view
        self.view._document_title_parent = parent
        header = getattr(self.view, '_document_title_header', None)
        if header is not None and header.parent is not parent:
            if header.parent is not None:
                header.parent.remove(header)
            parent.insert(0, header)
        if hasattr(self, 'commands') and self.commands.parent is not parent:
            if self.commands.parent is not None:
                self.commands.parent.remove(self.commands)
            index = list(parent.children).index(header) + 1 if header is not None and header.parent is parent else 0
            parent.insert(index, self.commands)
        if not self.host_app.routes.apple and self.navigation.parent is not parent:
            if self.navigation.parent is not None:
                self.navigation.parent.remove(self.navigation)
            parent.insert(0, self.navigation)
        if hasattr(self, 'reader_actions_button'):
            self.reader_menu.enabled = not self.wide
            if previous_wide != self.wide:
                self.refresh_reader_actions()

    def refresh_reader_actions(self):
        if hasattr(self, 'reader_actions'):
            self.reader_actions.dispose()
        from ..ui.action_menu import FeatureCommands
        actions = []
        if self.up_button.enabled:
            actions.append(('Parent folder page', self.up))
        actions.append(('Find in this page…', self.show_page_search))
        if not self.wide:
            actions.append(('Browse documentation', self.toggle_browse))
        self.reader_actions = FeatureCommands(self.reader_actions_button, self.host_app, actions, self.show_browse)

    def update_navigation(self):
        super().update_navigation()
        # A native controller pop would skip the wiki's page history. Keep
        # UIKit's pop gesture disabled while the Back button retraces pages.
        self.view.page_swipes_at_edges = self.history_index > 0
        if hasattr(self, 'reader_actions_button'):
            self.refresh_reader_actions()

    def navigate_history(self, offset):
        opened = super().navigate_history(offset)
        if hasattr(self, 'reader_actions_button'):
            self.host_app.adaptive.render()
        return opened

    def filter(self, widget=None, **kwargs):
        if not hasattr(self, 'rows'):
            return
        mounted = self.rows
        catalog = self.catalog
        search_capture = _WikiSearchCapture(catalog)
        # The shared builder and our decoration are synchronous. Prepare a
        # detached tree so each style/icon change cannot relayout all results.
        # Keep the scroll content itself mounted to preserve its native owner.
        self.rows = toga.Box(style=Pack(direction=COLUMN))
        try:
            self.catalog = search_capture
            try:
                super().filter(widget, **kwargs)
            finally:
                self.catalog = catalog

            def visible(entries):
                for entry in entries:
                    yield entry
                    if search_capture.query or entry.location in self.expanded:
                        yield from visible(entry.children)

            for row, entry in zip(self.rows.children, visible(search_capture.searched_entries)):
                button = row.children[-1]
                button.text = entry.title
                middle_filename(button)
                button.wiki_path = entry.page
                row.style.align_items = CENTER
                directory = entry.location != entry.page
                row.insert(2, entry_icon(directory, landing_page=entry.page is not None))
                accessible_name(button, entry.title + (' — Open folder page' if directory and entry.page is not None else ''))
                selected = self.path is not None and entry.page == self.path
                hierarchy_row_style(row, selected)
            prepared = tuple(self.rows.children)
            self.rows.clear()
        finally:
            self.rows = mounted
        mounted.clear()
        mounted.add(*prepared)

    def show_page_search(self, widget=None, **kwargs):
        self.reading = True
        self.layout()
        self.page_search.show()

    def show_speech(self, widget=None, **kwargs):
        self.reading = True
        self.layout()
        self.speech.show()

    def open_page(self, *args, **kwargs):
        if self.speech is not None:
            self.speech.close()
        return super().open_page(*args, **kwargs)

    def follow_link(self, widget, url, **kwargs):
        page = self.path
        if self.help_root is not None and page is not None and page.is_relative_to(self.help_root):
            parsed = urlsplit(url)
            if (parsed.scheme == 'https' and parsed.netloc == 'markdown.invalid'
                    and parsed.path.startswith(self.url_prefix)):
                target = parse_qs(parsed.query).get('target', [''])[0]
                parsed = urlsplit(target)
            if (not parsed.scheme and not parsed.netloc and parsed.path
                    and not parsed.path.startswith(('/', '\\')) and parsed.query == 'checkout'):
                parent = page.parent.relative_to(self.help_root).as_posix()
                target = normpath(parent + '/' + unquote(parsed.path))
                online = None
                if self.public_base and target in self.public_paths:
                    online = self.public_base + quote(target)
                    if parsed.fragment:
                        online += '#' + quote(unquote(parsed.fragment), safe='')
                self.host_app.loop.create_task(self.follow_checkout_link(page, online))
                return False
        return super().follow_link(widget, url, **kwargs)

    async def follow_checkout_link(self, page, online):
        from services.mobile_prompts import Action, ChoicePrompt, Role, choose, message

        app = self.host_app

        def valid():
            return app.active_host and app.documentation is self and self.path == page

        if online is None:
            await message(app.main_window, 'Repository checkout required',
                'Open this guide from a Logistics source checkout to follow this link.', valid=valid)
            return
        selected = await choose(app.main_window, ChoicePrompt('View public source',
            'Open this Logistics file in your browser?',
            [Action('open', 'Open on GitHub'), Action('cancel', 'Cancel', Role.CANCEL)], valid=valid))
        if selected != 'open' or not valid():
            return
        try:
            if open_external_source(app, online):
                return
        except Exception:  # A platform may have no browser to handle the request.
            pass
        await message(app.main_window, 'Could not open the browser', online, valid=valid)

    def _show_page(self, *args, **kwargs):
        opened = super()._show_page(*args, **kwargs)
        if self.speech is not None:
            self.speech.button.enabled = self.path is not None
        if hasattr(self, 'reader_actions_button'):
            self.refresh_reader_actions()
            self.host_app.adaptive.render()
        return opened


def show_documentation(app, directory=None, path=None):
    previous = getattr(app, 'documentation', None)
    if previous is not None and getattr(previous, 'speech', None) is not None:
        previous.speech.close()
    help_root = None
    if directory is None:
        # The curated payload mirrors documentation paths below mobile/help so
        # relative links between systemic and feature wikis also work offline.
        bundled = Path(__file__).resolve().parents[1] / 'help' / 'docs'
        if bundled.is_dir():
            directory, help_root = bundled, bundled.parent.resolve()
        else:
            directory = Path(__file__).resolve().parents[3] / 'docs'
        if path is None:
            path = directory / 'user_mobile/user_mobile.md'
    def open_file(path):
        from commonUtils.runtime.resources.local import LocalFiles
        from services.documents.mobile_storage import document_copies
        if not hasattr(app, 'cloud_client'):
            app.show_cloud(present=False)
        app.loop.create_task(app.open_crypt(copies=document_copies(LocalFiles(path.parent)), key=path.name))

    owner = DocumentationReader(app, directory, path, width=app.adaptive.content_width('settings', margin=0),
                             font_size=int(app.preferences.values['markdown_font_size']), render=markdown_preview,
                             open_file=open_file, help_root=help_root)
    if app.show_view(owner.view, route='documentation', title='Documentation') is not False:
        app.documentation = owner
    return owner
