"""The mobile library header: title, history buttons, breadcrumbs, Save and the reader's actions."""

import asyncio
import posixpath
from pathlib import PurePosixPath
from textwrap import fill
import toga
from services.mobile_sizes import COMPACT_BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import ROW, CENTER
from ...core.documents import NEURAL_VIEW_ENTRY, NEURAL_VIEW_TITLE
from ...core.breadcrumbs import breadcrumb_folders
from ...better_canvas.members import is_board_path, split_board_path
from .header_layout import markdown_controls, refresh_library_chrome
from ...panels.mobile.tree_projection import (
    underline_folder_link,
)


class BrowserHeader:
    """Title, history and document buttons, breadcrumbs and reader actions of the browser."""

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
        """Put ⋯ in the Duo rail and keep Markdown editing in its own row."""
        save = [self.save_button] if getattr(self, '_save_shown', False) else []
        room = getattr(self.view, '_native_reader_room', None)
        rail = bool(self.host.apple and room is not None and room[1])
        if rail != getattr(self, '_rail', False):
            self._rail = rail
            # Move the buttons between the breadcrumb row and the rail after this bar update.
            import asyncio
            asyncio.get_event_loop().call_soon(self.refresh_chrome)
        if rail:
            actions = [] if self.neural_view_showing else [self.document_actions_button]
            return [*actions, *save]
        return ([] if self.host.apple else [self.links_button]) + save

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
        from ...document.mobile.autosave import shows_save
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
            key = (NEURAL_VIEW_ENTRY,)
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
        key = (self.path, tuple(entries))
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

    async def show_markdown_contents(self, widget=None, **kwargs):
        from ...editors.mobile.tools import show_contents
        return await show_contents(self)

    async def find_in_markdown(self, widget=None, **kwargs):
        if self.editing and getattr(self.embedded, 'kind', None) == 'markdown':
            return await self.embedded.show_find()
        self.show_page_search()

    def refresh_reader_actions(self):
        """Fill the document's ⋯ with its contributions and the shared host actions."""
        from services.editor_controls import document_actions, document_action_sections

        def action_rows(controls):
            return [(control.label, control.run) for control in controls
                    if control.visible and control.enabled and control.run is not None]

        if hasattr(self, "reader_actions"):
            self.reader_actions.dispose()
        controls = document_actions(self.embedded)
        document = action_rows(control for control in controls if control.group != 'saving')
        saving, files, library, closing = [], [], [], []
        if self.path is not None and not self.neural_view_showing and split_board_path(self.path)[1] is None:
            parent = posixpath.dirname(self.path)
            row = next((item for item in self.folders.get(parent, ())
                        if item['path'] == self.path), None)
            organise, removal = self.file_mutations(self.path)
            extra = self.host.file_actions(self, row or dict(path=self.path, directory=False))
            files = [action_rows(organise), *self.host.file_sections(extra), action_rows(removal)]
        kind = getattr(self.embedded, 'kind', None)
        if self.embedded is not None:
            if self.library.writable and kind != 'file' and getattr(self.embedded, 'writable', True):
                saving.append(('Save', self.embedded.save))
            saving.extend(action_rows(control for control in controls if control.group == 'saving'))
            if kind == 'notebook':
                if self.embedded.writable:
                    saving.append(('✓ Save and Close', self.save_and_close_notebook))
                else:
                    closing.append(('Close document', self.close))
        markdown = markdown_controls(self)
        if markdown:
            if self.host.add_attachment is not None:
                from services.documents.authoring.media_attachments import LABEL
                document.append((LABEL, lambda: self.host.add_attachment(self)))
        if markdown and not self.editing:
            async def add_to_playlist(widget=None, path=self.path, **kwargs):
                await self.playlist_panel.add_note(path)
            document.append(('Add to playlist…', add_to_playlist))
        if self.up_button.enabled:
            library.append(("Browse parent folder", self.browse_parent))
        from ...mobile.settings_form import show_library_settings
        async def library_settings(widget=None, **kwargs):
            return await show_library_settings(self)
        library.append(('Library Settings…', library_settings))
        groups = document_action_sections(document=document, saving=saving, files=files, library=library, closing=closing)
        self.reader_actions = self.host.commands(
            self.document_actions_button, [], self.browse_parent, groups=groups
        )
