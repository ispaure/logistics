"""Embedded Markdown over the shared provider-backed library text draft."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import toga
from services.mobile_sizes import BUTTON_HEIGHT
from toga.style import Pack
from .text import LibraryText
from services.documents.authoring.markdown_editor import FormattedMarkdownInput, prepare_editor


class LibraryMarkdown(LibraryText):
    kind = 'markdown'

    def document_actions(self):
        from services.editor_controls import Control
        return [Control('formatted', 'Formatted editing', run=self.choose_mode),
                Control('source', 'Source editing', run=lambda: self.choose_mode(False)),
                Control('properties', 'Properties', run=self.show_properties),
                Control('edit-yaml', 'Edit YAML…', run=self.edit_yaml)]

    @classmethod
    def preparation_inputs(cls, library, path):
        from ...core.extensions import property_types
        # The library's property types are small and local; the editor reuses this copy.
        library.property_types = property_types(library.library, writable=library.library.writable)
        return dict(font_size=library.host.presentation.font_size('markdown'),
                    stylesheet=library.host.presentation.css_variables(),
                    image_source=library.library.image_source(path),
                    properties=True, property_types=library.property_types)

    @classmethod
    def prepare(cls, text, **inputs):
        return prepare_editor(text, **inputs) if len(text.encode('utf-8')) <= 1024 * 1024 else None

    def build_input(self, prepared):
        from services.documents.authoring.media_attachments import AttachmentDraft
        self.attachments = AttachmentDraft()
        library, path = self.library, self.path
        self.open_warning = None
        self.formatted = FormattedMarkdownInput(self.changed,
            font_size=library.host.presentation.font_size('markdown'),
            image_source=lambda: library.library.image_source(path), private=not library.access.policy.persistent,
            stylesheet=library.host.presentation.css_variables(), presentation=library.host.presentation,
            properties=True, property_types=getattr(library, 'property_types', None), open_link=self.open_link,
            on_save=self.save, paste_picture=self.paste_picture)
        self.formatted.scroll_top = library.positions.get(path, 0)
        library.host.presentation.bind_font(self.formatted.view, 'markdown', web=True, formatted=self.formatted)
        try:
            self.formatted.load(self.text, prepared=prepared)
            self.view.add(self.formatted.view)
        except ValueError as error:
            self.open_warning = str(error)
            self.view.add(self.source_input())

    async def paste_picture(self, picture, refused=None):
        """A picture pasted into the note: saved in the library's attachment folder, linked ``![[…]]``."""
        from types import SimpleNamespace
        from ...files.drops import link_label, prepare_drop
        library, path = self.library, self.path
        title = 'Picture Not Added'
        if refused or self.closed or not library.valid():
            if refused and not self.closed:
                await library.host.show_error(title, refused)
            return None
        if not library.library.writable:
            await library.host.show_error(title, 'This Notes Library is read-only.')
            return None
        try:
            prepared = await asyncio.to_thread(prepare_drop, library.library, 'markdown', path, [picture],
                                               local=True, cancelled=lambda: self.closed)
        except (OSError, ValueError) as error:
            if not self.closed:
                await library.host.show_error(title, str(error))
            return None
        if self.closed or not library.valid():
            return None
        # Show the new file in Files.
        import posixpath
        await library.load_folder(posixpath.dirname(prepared.copied[0]))
        library.refresh_library_indexes()
        link = prepared.content[0]
        return SimpleNamespace(markdown=link, label=link_label(link), image=True, url='#')

    def open_link(self, target):
        """Open a link tapped in Properties, resolving wiki names across the library."""
        from urllib.parse import urlsplit
        if self.closed or not self.library.valid() or urlsplit(target).scheme:
            return
        async def follow():
            if not self.closed and self.library.valid():
                await self.library.open_note(target, resolve_link=True)
        self.library.host.loop.create_task(follow())

    async def choose_mode(self, formatted=True):
        if self.closed or not self.library.valid():
            return False
        self.mode_generation += 1
        generation = self.mode_generation
        def current():
            return not self.closed and self.library.valid() and generation == self.mode_generation
        panel = None
        try:
            await self.flush()
            if not current():
                return False
            if formatted:
                def cancel(widget=None, **kwargs):
                    self.mode_generation += 1
                    if panel in self.view.children:
                        self.view.remove(panel)
                panel = toga.Box(children=[toga.Label('Preparing for editing…'),
                    toga.Button('Cancel', on_press=cancel, style=Pack(height=BUTTON_HEIGHT))],
                    style=Pack(direction='column'))
                self.view.insert(0, panel)
                text = self.text
                prepared = await asyncio.to_thread(prepare_editor, text, **self.formatted.preparation_inputs())
                if not current() or self.text != text:
                    return False
                self.formatted.load(text, prepared=prepared)
                surface = self.formatted.view
            else:
                surface = self.source_input()
            finding = hasattr(self, 'finder') and self.finder.box in self.view.children
            self.view.clear()
            self.view.add(surface)
            if not formatted and finding:
                self.view.insert(0, self.finder.box)
            self.library.file_drag.document_drop.attach()
            return True
        except ValueError as error:
            if current():
                await self.library.document_error('Formatted editing unavailable', error)
            return False
        finally:
            if panel is not None and panel in self.view.children:
                self.view.remove(panel)

    async def flush(self):
        if self.formatted.view in self.view.children:
            await self.formatted.flush()
        await super().flush()

    def changed(self, text):
        self.attachments.generation += 1
        super().changed(text)

    async def save(self, widget=None, **kwargs):
        result = await super().save(widget, **kwargs)
        if self.snapshot is not None:
            self.attachments.saved(self.snapshot.text)
        return result

    def dispose(self):
        self.attachments.retire()
        super().dispose()
