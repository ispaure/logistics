"""Per-document provider Markdown surfaces; storage and session policy stay hosted."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from dataclasses import dataclass
from typing import Callable
from uuid import uuid4

import toga
from services.mobile_sizes import BUTTON_HEIGHT
from commonUtils.ui.native.inline_html import set_inline_html
from toga.style import Pack
from commonUtils.ui.native.markdown_search import MarkdownPageSearch
from services.documents.authoring.markdown_editor import FormattedMarkdownInput, prepare_editor
from services.documents.mobile_views import markdown_webview
from services.documents.mobile_views import retire_webview


@dataclass(frozen=True)
class ProviderMarkdownHost:
    """Capabilities supplied by the mobile host, without an application object."""
    loop: object
    reader: Callable
    valid: Callable
    access_stamp: Callable
    render: Callable
    image_source: Callable
    font_size: Callable
    stylesheet: Callable
    bind_font: Callable
    busy: Callable
    transfer_busy: Callable
    speech: Callable
    commands: Callable
    sync_toolbar: Callable
    error: Callable
    icon_button: Callable
    apply_icon: Callable
    presentation: object = None
    attachment: Callable = None
    follow_attachment: Callable = None
    # ``async paste_picture(picture, refused=None)``: see FormattedMarkdownInput.
    paste_picture: Callable = None


class ProviderMarkdown:
    """Own view state and pending rendering, using the session's existing source input."""

    def __init__(self, host, *, source, content, toolbar, save, actions, footer,
                 action_items, actions_menu, read_only=False, private=False):
        self.host = host
        from services.documents.authoring.media_attachments import AttachmentDraft
        self.attachments = AttachmentDraft()
        self.source, self.content, self.toolbar = source, content, toolbar
        self.save, self.actions, self.footer = save, actions, footer
        self.action_items, self.actions_menu = list(action_items), actions_menu
        self.preview = self.formatted = self.search = self.speech = None
        self.preview_text = None
        self.pending = self.token = self.menu_state = self.mode = None
        self.closed = False
        self.private = private
        self.scroll_top = 0
        self.preview_button = host.icon_button('view', 'View Markdown', on_press=self.request_preview)
        toolbar.insert(len(toolbar.children) - 1, self.preview_button)
        host.apply_icon(save, 'save', 'Save Markdown')
        if save in footer.children:
            footer.remove(save)
        self.edit_mode = None
        self.initializing = True
        if not read_only:
            self.edit_mode = toga.Selection(items=['Formatted', 'Source'], on_change=self.edit_mode_changed,
                                            style=Pack(flex=1, height=BUTTON_HEIGHT))
        self.initializing = False
        self.native_buttons = [self.preview_button, actions]

    def press_save(self):
        """Ctrl/Cmd+S in the formatted editor presses Save while it is enabled."""
        if not self.closed and self.save.enabled and self.save.on_press is not None:
            return self.save.on_press()
        return None

    def refresh_controls(self, *, reader=None):
        if self.closed:
            return
        reader = reader or self.host.reader()
        if reader is None:
            return
        read_only = getattr(reader, 'read_only', False)
        # The shared save rule: the checkmark shows once there is an edit to save.
        from services.documents.storage import shows_save
        dirty = shows_save(writable=not read_only, dirty=self.source.value != reader.text)
        self.save.enabled = dirty and not self.host.busy()
        native_toolbar = type(self.toolbar._impl).__module__.startswith('toga_iOS.')
        if dirty and not native_toolbar and self.save not in self.toolbar.children:
            self.toolbar.insert(len(self.toolbar.children) - 1, self.save)
        elif not dirty and self.save in self.toolbar.children:
            self.toolbar.remove(self.save)
        self.footer.style.margin_top = 0
        if self.footer.children:
            del self.footer.style.height
        else:
            self.footer.style.height = 0
        self.native_buttons[:] = [self.save] if dirty else [self.preview_button]
        reading = self.speech is not None and self.preview is not None and self.preview in self.content.children
        state = dirty, reading, read_only
        if state != self.menu_state:
            actions = list(self.action_items)
            if not read_only:
                actions[0:0] = [('Formatted editing', lambda: self.choose_mode('Formatted')),
                                ('Source editing', lambda: self.choose_mode('Source'))]
            mode = ('View source text' if read_only else 'Edit Markdown') if reading else 'View Markdown'
            actions.insert(0, (mode, self.request_preview))
            if self.host.attachment is not None and not read_only:
                from services.documents.authoring.media_attachments import LABEL
                actions.insert(0, (LABEL, self.host.attachment))
            if reading:
                actions.insert(0, ('Read aloud…', self.speech.show))
                if self.search is not None:
                    actions.insert(0, ('Find in this page…', self.search.show))
            self.actions_menu.dispose()
            self.actions_menu = self.host.commands(actions)
            self.menu_state = state
        self.native_buttons.append(self.actions)
        self.host.sync_toolbar()

    def clear(self):
        """Suspend surfaces and invalidate work, retaining draft and chosen mode."""
        if self.closed:
            return
        if self.search is not None:
            self.search.dispose()
            self.search = None
        self.token = None
        preparing = getattr(self, 'preparing_formatted', None)
        if preparing is not None:
            preparing.dispose()
            self.preparing_formatted = None
        if self.edit_mode is not None and self.edit_mode in self.footer.children:
            self.footer.remove(self.edit_mode)
        if self.speech is not None:
            self.speech.close()
            if self.speech.button in self.toolbar.children:
                self.toolbar.remove(self.speech.button)
        if self.formatted is not None:
            self.scroll_top = self.formatted.scroll_top
            self.formatted.dispose()
            if self.formatted.view in self.content.children:
                self.content.remove(self.formatted.view)
            self.formatted = None
            if self.source not in self.content.children:
                self.content.add(self.source)
        if self.pending is not None:
            self.pending.cancel()
            self.pending = None
        if self.preview is not None:
            native = getattr(self.preview._impl, 'native', None)
            if native is not None:
                native.stopLoading()
            set_inline_html(self.preview, 'https://logistics.invalid/closed/', '<p>Preview closed.</p>')
            if self.preview in self.content.children:
                self.content.remove(self.preview)
                if self.source not in self.content.children:
                    self.content.add(self.source)
            self.host.apply_icon(self.preview_button, 'view', 'View Markdown')
        self.refresh_controls()

    def dispose(self):
        """Permanently retire the web surfaces when the owning document closes."""
        if self.closed:
            return
        self.clear()
        self.closed = True
        self.attachments.retire()
        self.actions_menu.dispose()
        if self.preview is not None:
            retire_webview(self.preview)
            self.preview = None

    def source_changed(self, widget, **kwargs):
        if widget is not self.source or self.closed:
            return
        self.attachments.generation += 1
        reader = self.host.reader()
        if not self.host.valid(reader):
            return
        self.refresh_controls()
        if self.formatted is not None and self.formatted.view in self.content.children:
            try:
                self.formatted.load(widget.value)
            except ValueError as error:
                self.host.error(str(error))
        if self.speech is not None:
            self.speech.close()
        if (self.preview is not None and self.preview in self.content.children
                and self.source.value != self.preview_text):
            self.schedule_preview(delay=.25)

    def schedule_preview(self, *, delay=0):
        if self.closed or self.preview is None or not self.host.valid(self.host.reader()):
            return
        if self.pending is not None:
            self.pending.cancel()
        token = object()
        self.token = token
        reader = self.host.reader()
        preview, text = self.preview, self.source.value
        size, access = self.host.font_size(), self.host.access_stamp()

        def current():
            return (not self.closed and self.token is token and self.host.valid(reader)
                    and self.source.value == text and self.preview is preview
                    and preview in self.content.children and self.host.access_stamp() == access)

        async def render():
            try:
                if not current():
                    return
                if delay:
                    await asyncio.sleep(delay)
                if not current():
                    return
                image_source = self.host.image_source(reader, video_links=True)
                content = await asyncio.to_thread(self.host.render, reader, text, size, image_source=image_source)
                if not current():
                    return
                if self.search is not None:
                    self.search.loading()
                self.preview_text = text
                set_inline_html(preview, 'https://logistics.invalid/live/', content)
            except (ValueError, OSError) as error:
                if current():
                    self.host.error(str(error))
            finally:
                if self.token is token:
                    self.pending = None
        if self.host.loop.is_running():
            self.pending = self.host.loop.create_task(render())
        else:
            self.host.loop.run_until_complete(render())

    def toggle_preview(self, widget=None, *, initial=False, rendered=None, **kwargs):
        reader = self.host.reader()
        if (self.closed or reader is None or not reader.editable or not self.host.valid(reader)
                or (not initial and self.host.busy() and not self.host.transfer_busy())):
            return
        if self.preview is not None and self.preview in self.content.children:
            self.mode = 'source'
            self.clear()
            if not getattr(reader, 'read_only', False):
                self.show_editor()
            return
        if self.host.follow_attachment is not None and not self.private and rendered is not None:
            from services.documents.authoring.media_attachments import preview_video_links
            # The prepared opening render already applies ordinary local links.
            rendered = preview_video_links(rendered, reader.key)
        content = rendered if rendered is not None else '<p>Loading preview…</p>'
        if self.preview is None:
            try:
                self.preview = markdown_webview(private=self.private, on_navigation_starting=lambda widget, url, **kw:
                    self.host.follow_attachment(url) if self.host.follow_attachment is not None else False, style=Pack(flex=1))
            except ValueError as error:
                self.host.error(str(error))
                return
        preview = self.preview
        self.host.bind_font(preview, web=True)
        self.mode = 'preview'
        if self.edit_mode is not None and self.edit_mode in self.footer.children:
            self.footer.remove(self.edit_mode)
        self.content.clear()
        self.content.add(preview)
        self.search = MarkdownPageSearch(preview, self.content, valid=lambda: not self.closed and self.host.valid(self.host.reader()))
        search = self.search
        search.box._panel_back = search.hide
        preview.on_webview_load = lambda widget=None, *args, **kwargs: search.loaded(widget, **kwargs)
        self.host.bind_font(preview, web=True)
        self.search.loading()
        self.preview_text = self.source.value if rendered is not None else None
        set_inline_html(preview, 'https://logistics.invalid/' + uuid4().hex + '/', content)
        if self.speech is None:
            self.speech = self.host.speech(preview, self.content,
                lambda: not self.closed and self.host.valid(self.host.reader()))
        self.speech.close()
        self.speech.web = preview
        if self.speech.button not in self.toolbar.children:
            self.toolbar.insert(len(self.toolbar.children) - 1, self.speech.button)
        self.host.apply_icon(self.preview_button, 'view' if getattr(reader, 'read_only', False) else 'edit',
                             'View source text' if getattr(reader, 'read_only', False) else 'Edit Markdown')
        self.refresh_controls()
        if rendered is None:
            self.schedule_preview()

    def edit_mode_changed(self, widget=None, **kwargs):
        if self.initializing:
            return
        reader = self.host.reader()
        if reader is None or getattr(reader, 'read_only', False) or self.closed:
            return
        if not self.host.valid(reader):
            return
        self.clear()
        self.show_editor()

    async def request_preview(self, widget=None, **kwargs):
        try:
            await self.flush()
        except ValueError as error:
            self.host.error(str(error))
            return
        self.toggle_preview()

    async def choose_mode(self, value):
        reader = self.host.reader()
        if (self.closed or reader is None or getattr(reader, 'read_only', False)
                or not self.host.valid(reader)):
            return
        try:
            await self.flush()
        except ValueError as error:
            self.host.error(str(error))
            return
        if self.closed or not self.host.valid(reader):
            return
        if self.edit_mode.value != value:
            self.edit_mode.value = value
        else:
            self.clear()
            self.show_editor()

    async def flush(self):
        if self.formatted is not None and self.formatted.view in self.content.children:
            await self.formatted.flush()

    def relocated(self, *, private):
        """Refresh relative resources, preserving the active editing surface."""
        if private and not self.private:
            # Moving into protected storage must replace ordinary WebViews with
            # memory-only ones. Flush has already retained their latest draft.
            self.private = True
            mode = self.mode
            self.clear()
            if self.preview is not None:
                retire_webview(self.preview)
                self.preview = None
            if mode == 'edit':
                self.show_editor()
            elif mode == 'preview':
                self.toggle_preview(initial=True)
        elif self.preview is not None and self.preview in self.content.children:
            self.schedule_preview()
        self.refresh_controls()

    def show_editor(self):
        reader = self.host.reader()
        if (reader is None or getattr(reader, 'read_only', False) or self.closed
                or not self.host.valid(reader)):
            return
        self.mode = 'edit'
        if getattr(self.edit_mode, 'value', 'Formatted') == 'Source':
            if self.edit_mode not in self.footer.children:
                self.footer.add(self.edit_mode)
            self.refresh_controls()
            return
        def changed(text):
            if (self.host.valid(self.host.reader()) and self.formatted is formatted
                    and formatted.view in self.content.children and not self.closed):
                self.source.value = text
        try:
            formatted = FormattedMarkdownInput(changed, font_size=self.host.font_size(),
                stylesheet=self.host.stylesheet(), image_source=lambda: self.host.image_source(self.host.reader()), private=self.private, presentation=self.host.presentation,
                properties=True, on_save=self.press_save, paste_picture=self.host.paste_picture)
        except ValueError as error:
            self.host.error(str(error))
            if self.edit_mode is not None:
                self.edit_mode.value = 'Source'
            return
        self.preparing_formatted = formatted
        formatted.scroll_top = self.scroll_top
        text = self.source.value
        inputs = formatted.preparation_inputs()
        token = self.token = object()
        retained = list(self.content.children)
        def cancel(widget=None, **kwargs):
            if self.token is token:
                self.clear()
                if self.host.valid(reader):
                    self.toggle_preview(initial=True)
        panel = toga.Box(children=[toga.Label('Preparing for editing…'),
            toga.Button('Cancel', on_press=cancel, style=Pack(height=BUTTON_HEIGHT))],
            style=Pack(direction='column', margin=16))
        self.content.clear()
        self.content.add(panel)

        def current():
            return (not self.closed and self.token is token and self.host.valid(reader)
                    and self.source.value == text and panel in self.content.children)

        async def prepare():
            published = False
            try:
                prepared = await asyncio.to_thread(prepare_editor, text, **inputs)
                if not current():
                    return
                formatted.load(text, prepared=prepared)
                self.host.bind_font(formatted.view, web=True, formatted=formatted)
                self.formatted = formatted
                self.content.clear()
                self.content.add(formatted.view)
                published = True
            except (ValueError, OSError) as error:
                if current():
                    self.host.error(str(error))
            finally:
                if not published:
                    formatted.dispose()
                if getattr(self, 'preparing_formatted', None) is formatted:
                    self.preparing_formatted = None
                if panel in self.content.children:
                    self.content.clear()
                    for child in retained:
                        self.content.add(child)
                if self.token is token:
                    self.pending = None
                self.refresh_controls()
        if self.host.loop.is_running():
            self.pending = self.host.loop.create_task(prepare())
        else:
            self.host.loop.run_until_complete(prepare())
