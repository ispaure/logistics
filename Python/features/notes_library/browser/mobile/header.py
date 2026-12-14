"""The mobile library header: title, history buttons, breadcrumbs, Save and the reader's actions."""

import asyncio
import posixpath
from pathlib import PurePosixPath
from textwrap import fill
import toga
from services.mobile_sizes import COMPACT_BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import ROW, CENTER
from features.notes_library.core.documents import MARKDOWN
from ...core.documents import NEURAL_VIEW_ENTRY, NEURAL_VIEW_TITLE
from ...core.breadcrumbs import breadcrumb_folders
from ...better_canvas.members import is_board_path
from .header_layout import refresh_library_chrome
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
        from .header_layout import edit_applies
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
            from ...editors.mobile.tools import show_contents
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
        from ...mobile.settings_form import show_library_settings
        async def library_settings(widget=None, **kwargs):
            return await show_library_settings(self)
        library.append(('Library settings…', library_settings))
        groups = [document, saving, *self.host.file_sections(file), library, closing]
        self.reader_actions = self.host.commands(
            self.reader_actions_button, [], self.browse_parent, groups=groups
        )
