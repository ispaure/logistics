"""One native editor and callback owner per open text/Markdown session."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from services.mobile_sizes import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN, ROW
from services.documents.names import document_name
from services.documents.storage import DocumentPolicy, shows_save
from services.documents import status_text
from commonUtils.ui.native.editor_search import EditorSearch
from commonUtils.ui.native.code_input import CodeInput
from commonUtils.formats.code_language import LANGUAGE_CHOICES
from services.documents.authoring.markdown_editor import FormattedMarkdownInput

FIELDS = ('selector', 'name', 'editor', 'status', 'recovery_notice', 'import_button',
          'save_button', 'export_button', 'document_view')


def document_status(document):
    if not DocumentPolicy.for_provider(document).persistent:
        return status_text.UNSAVED_SESSION_ONLY if document.modified else status_text.SESSION_ONLY
    if document.conflict:
        return status_text.CHANGED_OUTSIDE_SAVE_COPY
    return status_text.UNSAVED_RECOVERY_KEPT if document.modified else status_text.SAVED_ON_DEVICE


class TextEditorView:
    def __init__(self, app):
        self.app, self.document, self.session = app, None, None
        icon_button, apply_icon = app.presentation.icon_button, app.presentation.apply_icon
        ActionMenu = app.presentation.ActionMenu
        self.loading = True
        self.formatted = None
        self.preview = self.preview_box = None
        self.selector = toga.Selection(on_change=self.selected, style=Pack(flex=1, height=BUTTON_HEIGHT))
        self.name = toga.TextInput(placeholder='Document name', on_change=self.name_changed, style=Pack(flex=1, height=BUTTON_HEIGHT))
        self.editor = CodeInput(loop=app.loop, on_change=self.text_changed,
            highlighting=app.preferences.values.get('android_eink') != 'true',
            style=Pack(flex=1, font_size=app.presentation.font_size('text'), margin_top=4))
        self.language_selection = self.editor.language_selection
        app.presentation.bind_font(self.editor, lambda: self.session.kind if self.session else 'text')
        if self.editor.backend_name.startswith('toga_iOS.'):
            # The source editor constructs its own native text view, bypassing
            # the ordinary Toga input creation hook used by host appearance.
            from rubicon.objc import SEL
            native = self.editor._impl.native
            for edge in ('topEdgeEffect', 'bottomEdgeEffect'):
                if native.respondsToSelector(SEL(edge)):
                    getattr(native, edge).hidden = True
        self.language_choice = toga.Selection(items=LANGUAGE_CHOICES.labels,
            on_change=self.language_changed, style=Pack(flex=1, height=BUTTON_HEIGHT))
        self.line_count = toga.Label('1 line', style=Pack(margin=8))
        self.edit_mode = toga.Selection(items=['Formatted', 'Source'], on_change=self.mode_changed,
            style=Pack(flex=1, height=BUTTON_HEIGHT))
        self.status = toga.Label('', style=Pack(font_size=12, margin_top=4))
        self.recovery_notice = toga.Label('', style=Pack(font_size=12))
        # Import/Export are commands in the shared ⋯ menu (action_items below). These two
        # buttons are never mounted: managed_documents uses them as busy flags only.
        # "Save a copy…" is a body button on purpose: it is the recovery choice after a conflict.
        self.import_button = toga.Button('Import…', on_press=app.import_document, style=Pack(flex=1, height=BUTTON_HEIGHT))
        self.save_button = icon_button('save', 'Save document', on_press=app.save_document)
        self.export_button = toga.Button('Export…', on_press=app.export_document, style=Pack(flex=1, height=BUTTON_HEIGHT))
        # The editor area is the route's bottom, so it can reach the display edge.
        box = self.document_view = toga.Box(style=Pack(direction=COLUMN, flex=1, margin=12, margin_bottom=0))
        self.actions_button = icon_button('more', 'Document actions')
        self.conflict_actions = toga.Box(style=Pack(direction=COLUMN))
        self.conflict_copy = toga.Button('Save a copy…',
            on_press=lambda widget, **kw: self.actions.invoke(app.save_copy), style=Pack(height=BUTTON_HEIGHT))
        self.action_items = [
            ('Find and replace…', self.toggle_search),
            ('Formatted editing', lambda: self.choose_mode('Formatted')),
            ('Source editing', lambda: self.choose_mode('Source')),
            ('Add image or video…', self.add_attachment),
            ('View document', self.read),
            ('Open documents', app.show_documents_hub), ('New document', app.choose_document_type),
            ('Open beside another document', lambda: app.adaptive.show_pair_picker()),
            ('Import…', lambda: app.import_document(origin=self)), ('Open from Files…', app.show_editor_open),
            ('Save', self.save), ('Save a copy', app.save_copy),
            ('Save As…', app.show_document_save_as), ('Export…', lambda: app.export_document(origin=self)),
            ('Close document', lambda: app.request_close_session(self.session.id)),
            ('Delete document…', lambda: app.request_delete_document(self.session.id))]
        self.save_visible = False
        self.actions = ActionMenu(self.actions_button, self,
            [item for item in self.action_items if item[0] != 'Save'])
        # A visible left-hand editor still owns its toolbar commands.
        self.save_button.on_press = lambda widget, **kw: self.actions.invoke(self.save)
        self.preview_button = icon_button('view', 'View document',
            on_press=lambda widget, **kw: self.actions.invoke(self.read))
        self.find_button = icon_button('find', 'Find and replace', on_press=self.toggle_search)
        self.toolbar = toga.Box(children=[self.name,
            self.find_button,
            self.preview_button, self.actions_button], style=Pack(direction=ROW))
        box.add(self.toolbar)
        box._workspace_toolbar = self.toolbar
        box._keyboard_actions_required = True
        box._native_reader_toolbar = self.toolbar
        box._native_reader_status = self.status
        box._native_reader_title = lambda: self.document.name if self.document else 'New document'
        box._document_path = lambda: app.managed_document_location(self)
        box._native_reader_buttons = lambda: [
            self.save_button if self.document is not None and self.shows_save() else
            self.preview_button if self.session is not None and self.session.kind == 'markdown' else self.find_button,
            self.actions_button]
        self.source_tools = toga.Box(children=[self.language_choice, self.line_count], style=Pack(direction=ROW))
        box.add(self.source_tools)
        # Host rows sit above the document; the source or formatted editor fills
        # the document area below them (services/documents/mobile_views.py).
        box.add(self.status)
        box.add(self.conflict_actions)
        from services.documents.mobile_views import document_area
        self.editor_area = document_area(toga.Box(children=[self.editor], style=Pack(direction=ROW, flex=1)))
        box.add(self.editor_area)
        self.search = EditorSearch(self.editor, self.document_view)
        self.search.box.children[0].children[1].on_press = self.toggle_search
        previous, next_match = self.search.box.children[1].children
        previous.style.flex = next_match.style.flex = 0
        apply_icon(previous, 'back', 'Previous match')
        apply_icon(next_match, 'forward', 'Next match')
        app.register_transfer_status(box)

    def toggle_search(self, widget=None, **kwargs):
        if self.session is not None and self.session.kind == 'markdown':
            self.edit_mode.value = 'Source'
        self.search.toggle()
        self.app.refresh_reader_exit(self.document_view)
        self.app.adaptive.render()

    async def choose_mode(self, value):
        if self.session is not None and self.session.kind == 'markdown':
            if not await self.flush():
                return
            self.edit_mode.value = value

    async def flush(self):
        session = self.session
        try:
            if self.formatted is not None and self.formatted.view in self.editor_area.children:
                await self.formatted.flush()
            return (self.app.active_host and self.session is session
                    and session is not None and session.id in self.app.workspace.sessions)
        except ValueError as error:
            self.status.text = str(error)
            return False

    async def read(self):
        if await self.flush() and self.app.editor_view is self:
            self.app.show_preview()

    async def add_attachment(self):
        await self.app.request_managed_attachment(self)

    async def save(self):
        document, session = self.document, self.session
        try:
            if self.formatted is not None and self.formatted.view in self.editor_area.children:
                await self.formatted.flush()
            if (not self.app.active_host or self.session is not session
                    or session.id not in self.app.workspace.sessions):
                return
            self.app.store.save(document)
            self.app.refresh_documents()
            self.refresh_status()
        except (OSError, ValueError) as error:
            self.status.text = str(error)

    def rename_document(self, widget=None, **kwargs):
        name = toga.TextInput(value=self.document.name, style=Pack(height=BUTTON_HEIGHT))
        status = toga.Label('')
        def apply(widget=None, **kwargs):
            try:
                value = document_name(name.value)
            except ValueError as error:
                status.text = str(error)
                return
            self.name.value = value
            self.app.show_documents(edit=True, destination='documents')
        content = toga.Box(children=[toga.Label('Document name'), name, status,
            toga.Button('Apply name', on_press=apply, style=Pack(height=BUTTON_HEIGHT))],
            style=Pack(direction=COLUMN, margin=12))
        self.app.show_view(content, destination='documents', route='document-name', title='Rename document')

    def load(self, document, session):
        if self.document is not document:
            self.editor.set_language(None)
        self.document, self.session = document, session
        self.loading = True
        self.name.value, self.editor.value = document.name, document.text
        self.editor.set_filename(document.name)
        self._sync_language()
        session.view.setdefault('markdown_editor', 'formatted')
        session.view.pop('markdown_split', None)
        self.edit_mode.value = 'Source' if session.view['markdown_editor'] == 'source' else 'Formatted'
        self.update_source_info()
        self.apply_split(0)
        self.refresh_status()
        self.loading = False

    def shows_save(self):
        # The shared save rule: managed documents show the checkmark once edited.
        return shows_save(writable=True, dirty=self.document.modified)

    def refresh_status(self):
        status = document_status(self.document)
        if self.status.text != status:
            self.status.text = status
        dirty = self.shows_save()
        self.save_button.enabled = dirty
        folder_actions = self.app.presentation.folder_actions(self.session)
        markdown = self.session.kind == 'markdown'
        menu_state = dirty, bool(folder_actions), markdown
        toolbar_changed = menu_state != getattr(self, '_action_state', None)
        if toolbar_changed:
            self._action_state = menu_state
            self.save_visible = dirty
            self.actions.dispose()
            actions = [item for item in self.action_items if (dirty or item[0] != 'Save')
                       and (markdown or item[0] not in ('Formatted editing', 'Source editing',
                                                           'Add image or video…'))] + folder_actions
            self.actions = self.app.presentation.ActionMenu(self.actions_button, self, actions)
            if dirty and self.save_button not in self.toolbar.children:
                self.toolbar.insert(1, self.save_button)
            elif not dirty and self.save_button in self.toolbar.children:
                self.toolbar.remove(self.save_button)
        conflict = DocumentPolicy.for_provider(self.document).persistent and self.document.conflict
        if conflict and self.conflict_copy not in self.conflict_actions.children:
            self.conflict_actions.add(self.conflict_copy)
        elif not conflict and self.conflict_copy in self.conflict_actions.children:
            self.conflict_actions.remove(self.conflict_copy)
        if toolbar_changed and self.document is not None and hasattr(self.app, 'adaptive'):
            self.app.adaptive.render()

    def bind(self):
        self.app.editor_view = self
        self.app.current = self.document
        for field in FIELDS:
            setattr(self.app, field, getattr(self, field))
        if isinstance(getattr(self.app, '_main_window', None), toga.Window):
            self.apply_split(self.app.main_window.size.width)

    def selected(self, widget, **kwargs):
        if not self.loading and self.app.editor_view is self:
            self.app.select_document(widget, **kwargs)

    def name_changed(self, widget, **kwargs):
        if (self.loading or not self.app.active_host or self.document is None or self.session.id not in self.app.workspace.sessions
                or (self.app.loading and self.app.editor_view is self)):
            return
        try:
            self.document.name = document_name(widget.value)
            self.session.title = self.document.name
            self.session.kind = 'markdown' if self.document.name.lower().endswith(('.md', '.markdown')) else 'text'
            self.editor.set_filename(self.document.name)
            self.update_source_info()
            self.apply_split(self.app.main_window.size.width)
            self.preserve()
            self.app.routes.update_title(self.document_view, self.document.name)
            self.app.adaptive.update_title(self.document_view, self.document.name)
        except ValueError:
            pass

    def text_changed(self, widget, **kwargs):
        if (self.loading or not self.app.active_host or self.document is None or self.session.id not in self.app.workspace.sessions
                or (self.app.loading and self.app.editor_view is self)):
            return
        self.document.text = widget.value
        self.search.document_changed()
        self.update_source_info()
        self.preserve()
        self.schedule_preview()

    def update_source_info(self):
        self._sync_language()
        count = len(self.editor.line_starts)
        caption = f'{count} line' + ('s' if count != 1 else '')
        if self.line_count.text != caption:
            self.line_count.text = caption
        if self.session is not None:
            markdown = self.session.kind == 'markdown'
            source = not markdown or self.session.view.get('markdown_editor') == 'source'
            if markdown and source and self.edit_mode not in self.source_tools.children:
                self.source_tools.insert(0, self.edit_mode)
            elif (not markdown or not source) and self.edit_mode in self.source_tools.children:
                self.source_tools.remove(self.edit_mode)
            for control in (self.language_choice, self.line_count):
                if source and control not in self.source_tools.children:
                    self.source_tools.add(control)
                elif not source and control in self.source_tools.children:
                    self.source_tools.remove(control)

    def _sync_language(self):
        if self.document is None:
            return
        label = LANGUAGE_CHOICES.by_id(self.language_selection.selected_id).label
        if self.language_choice.value != label:
            self.language_choice.value = label

    def language_changed(self, widget, **kwargs):
        if self.loading or self.document is None:
            return
        choice = LANGUAGE_CHOICES.from_label(widget.value)
        self.editor.set_language(choice.id)
        self._sync_language()

    def mode_changed(self, widget=None, **kwargs):
        if self.loading or self.session is None:
            return
        self.session.view['markdown_editor'] = 'source' if self.edit_mode.value == 'Source' else 'formatted'
        self.apply_split(0)
        self.update_source_info()
        self.app.save_workspace()

    def apply_split(self, width):
        """Keep one editing surface at every width, including restored old splits."""
        if self.session is None:
            return
        self.editor._font_binding.apply(self.app.presentation.font_size(self.session.kind))
        rich = self.session.kind == 'markdown' and self.session.view.get('markdown_editor', 'formatted') == 'formatted'
        surface = self.editor
        if rich:
            try:
                if self.formatted is None:
                    self.formatted = FormattedMarkdownInput(self.formatted_changed,
                        font_size=self.app.presentation.font_size('markdown'),
                        stylesheet=self.app.presentation.css_variables(), presentation=self.app.presentation, private=not DocumentPolicy.for_provider(self.document).persistent,
                        properties=True, on_save=self.save)
                    self.app.presentation.bind_font(self.formatted.view, 'markdown', web=True, formatted=self.formatted)
                self.formatted.load(self.document.text)
                surface = self.formatted.view
            except ValueError as error:
                self.status.text = str(error)
                self.session.view['markdown_editor'] = 'source'
                self.edit_mode.value = 'Source'
        if self.editor_area.children != [surface]:
            self.editor_area.clear()
            self.editor_area.add(surface)

    def formatted_changed(self, text):
        if (self.loading or not self.app.active_host or self.session is None
                or self.session.id not in self.app.workspace.sessions
                or self.formatted is None or self.formatted.view not in self.editor_area.children):
            return
        # Keep the native source input as the canonical buffer used by search,
        # save, recovery and export. Do not reload the WebView during typing.
        self.editor.value = text

    def schedule_preview(self):
        # Source callbacks may also come from find/replace or external reloads.
        if self.formatted is not None and self.formatted.view in self.editor_area.children:
            try:
                self.formatted.load(self.document.text)
            except ValueError as error:
                self.status.text = str(error)

    def dispose(self):
        self.search.dispose()
        if hasattr(self, "preview_search"):
            self.preview_search.dispose()
        speech = getattr(self, "markdown_speech", None)
        if speech is not None:
            speech.close()
        binding = getattr(self.editor, '_font_binding', None)
        if binding is not None:
            binding.dispose()
        self.editor.dispose()
        self.actions.dispose()
        if hasattr(self, 'preview_actions'):
            self.preview_actions.dispose()
        if self.formatted is not None:
            self.formatted.dispose()
        if self.preview is not None:
            from services.documents.mobile_views import retire_webview
            retire_webview(self.preview)

    def preserve(self):
        if self.session.id not in self.app.workspace.sessions:
            return
        self.session.dirty = self.document.modified
        if not DocumentPolicy.for_provider(self.document).persistent:
            self.refresh_status()
            return
        try:
            def failed(error):
                if self.session.id in self.app.workspace.sessions and self.app.active_host:
                    self.status.text = 'Could not preserve edits: ' + str(error)
            self.app.store.queue_checkpoint(self.document, self.app.loop, failed=failed)
            self.refresh_status()
        except (OSError, ValueError) as error:
            self.status.text = 'Could not preserve edits: ' + str(error)

    def capture(self):
        if self.session is None:
            return
        backend = self.editor.backend_name
        native = getattr(self.editor._impl, 'native', None)
        if backend.startswith('toga_android.'):
            start, end = max(0, int(native.getSelectionStart())), max(0, int(native.getSelectionEnd()))
            self.session.view.update(cursor=start, selection_length=max(0, end - start),
                scroll_x=max(0, int(native.getScrollX())), scroll_y=max(0, int(native.getScrollY())))
        elif backend.startswith('toga_iOS.'):
            selection, offset = native.selectedRange, native.contentOffset
            size = len(self.document.text.encode('utf-16-le')) // 2
            self.session.view.update(cursor=min(size, int(selection.location)), selection_length=min(size, int(selection.length)),
                scroll_x=max(0, int(offset.x)), scroll_y=max(0, int(offset.y)))

    def restore(self):
        if self.session is None:
            return
        state = self.session.view
        size = len(self.document.text.encode('utf-16-le')) // 2
        start = min(size, state.get('cursor', 0))
        end = min(size, start + state.get('selection_length', 0))
        backend = self.editor.backend_name
        native = getattr(self.editor._impl, 'native', None)
        if backend.startswith('toga_android.'):
            native.setSelection(start, end)
            native.scrollTo(state.get('scroll_x', 0), state.get('scroll_y', 0))
        elif backend.startswith('toga_iOS.'):
            from rubicon.objc import NSRange, CGPoint
            native.selectedRange = NSRange(start, end - start)
            native.setContentOffset(CGPoint(state.get('scroll_x', 0), state.get('scroll_y', 0)), animated=False)
