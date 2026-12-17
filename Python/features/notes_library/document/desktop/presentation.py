"""Desktop document presentation shared by library windows and document tabs: opening, navigating and publishing notes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath
from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress
from commonUtils.ui.markdown.navigation import MarkdownNavigation
from .viewer import NotesMarkdownViewer
from ...core.extensions import document_type
from ...core.preparation import prepare_document
from ...core.documents import NEURAL_VIEW_ENTRY
from .saving import DocumentSaving
from .editor_pages import EditorPages
from .page_storage import PageStorage
from .breadcrumbs import BreadcrumbViewport, NotesBreadcrumbs, NotesStatusLine


class DocumentPresentation(DocumentSaving, EditorPages):
    """Shared document behavior; each host supplies navigation and refresh hooks."""

    def search_library_tag(self, tag):
        """Search the library for a tag clicked in Properties."""
        search, tabs = getattr(self, 'search', None), getattr(self, 'panel_tabs', None)
        if search is None or tabs is None or not hasattr(self, 'search_panel'):
            self.viewer.status.setText(f'Tag: #{tag}')
            return
        if hasattr(self, 'show_sidebar'):
            self.show_sidebar(True)
        tabs.setCurrentWidget(self.search_panel)
        if hasattr(self, 'search_mode'):
            self.search_mode.setCurrentIndex(0)  # Text search covers YAML tags and inline #tags.
        search.setText(tag)
        search.setFocus()

    def refresh_property_types(self):
        """Use the property types the library keeps for the open note."""
        from commonUtils.formats.markdown.property_editing import PropertyTypes
        types = PropertyTypes()
        if self.library is not None:
            from ...core.extensions import property_types
            types = property_types(self.library, writable=self.viewer.allow_edit)
        self.viewer.properties.set_types(types)

    def init_document(self, *, remote=False):
        self.provider = self.library = None
        self.release = self.unsubscribe = lambda: None
        self.closing = self.locked = False
        self.pending_close = False
        self._after_document_save = None
        self.history, self.index = [], -1
        self.storage = PageStorage(self)
        self.viewer = NotesMarkdownViewer(storage=self.storage, allow_edit=not remote)
        old_status = self.viewer.status
        self.viewer.status = NotesStatusLine(old_status.text(), self.viewer)
        self.viewer.layout().replaceWidget(old_status, self.viewer.status)
        old_status.hide()
        old_status.deleteLater()
        self.viewer.layout().setContentsMargins(0, 0, 0, 0)
        self.viewer.layout().setSpacing(2)
        self.viewer.set_editing(False)
        self.viewer.path_changed.connect(lambda path: self.refresh_property_types())
        self.viewer.properties.tag_activated.disconnect()
        self.viewer.properties.tag_activated.connect(self.search_library_tag)
        self.viewer.browser.setPlaceholderText('Choose a document from the sidebar.')
        self.canvas = None
        self.text_document = None
        self.structured_editors = {}
        self.neural_view_page = None
        self.document_stack = qt.QStackedWidget()
        self.welcome = qt.QWidget()
        welcome = qt.QVBoxLayout(self.welcome)
        welcome.addStretch()
        welcome.setContentsMargins(40, 32, 40, 32)
        welcome.setSpacing(14)
        self.welcome_title = qt.QLabel('Notes Library')
        title_font = self.welcome_title.font()
        title_font.setPointSizeF(24)
        title_font.setBold(True)
        self.welcome_title.setFont(title_font)
        welcome.addWidget(self.welcome_title)
        hint = qt.QLabel('Choose a file from the sidebar, or create a document to start writing.')
        hint.setWordWrap(True)
        hint.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
        welcome.addWidget(hint)
        self.open_card = qt.QPushButton('Open Document')
        self.open_card.clicked.connect(lambda: self.show_sidebar(True))
        self.open_card.hide()
        self.new_card = qt.QPushButton('New Document')
        self.new_card.clicked.connect(self.new_note)
        for card in (self.open_card, self.new_card):
            card.setMinimumHeight(44)
            card.setMaximumWidth(280)
            welcome.addWidget(card, 0, qt.Qt.AlignmentFlag.AlignLeft)
        self.new_card.setVisible(not remote)
        welcome.addStretch()
        self.document_stack.addWidget(self.welcome)
        self.document_stack.addWidget(self.viewer)
        if remote:
            self.viewer.find_action.setVisible(False)
            self.viewer.find_action.setEnabled(False)
            self.viewer.find_action.setShortcuts([])
        self.viewer.new_action.triggered.disconnect()
        self.viewer.new_action.triggered.connect(self.new_note)
        self.viewer.speech.action.triggered.disconnect(self.viewer.speech.show)
        self.viewer.speech.action.triggered.connect(self.show_read_aloud)
        self.idle.connect(self.sync_speech_action)
        self.viewer.open_action.setEnabled(False)
        self.viewer.save_as_action.setEnabled(False)
        self.navigation = MarkdownNavigation(self, up=True)
        self.breadcrumbs = NotesBreadcrumbs(self)
        self.idle.connect(self.refresh_breadcrumb_path)
        self.breadcrumb_viewport = BreadcrumbViewport(self.breadcrumbs)
        self.navigation.layout().addWidget(self.breadcrumb_viewport, 1, qt.Qt.AlignmentFlag.AlignVCenter)
        self.navigation.setMinimumWidth(0)
        self.navigation.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Preferred)
        self.back = self.navigation.back_button
        self.forward = self.navigation.forward_button
        self.up = self.navigation.up_button
        for button, label in ((self.back, 'Previous note'), (self.forward, 'Next note'),
                              (self.up, 'Browse parent folder')):
            button.setAccessibleName(label)
            button.setToolTip(label)
        self.back.clicked.connect(lambda: self.navigate(-1))
        self.forward.clicked.connect(lambda: self.navigate(1))
        self.up.clicked.connect(self.parent_folder)
        self.back.setEnabled(False)
        self.forward.setEnabled(False)
        self.up.setEnabled(False)
        self.controls_bar = qt.QWidget()
        controls = qt.QHBoxLayout(self.controls_bar)
        controls.setContentsMargins(0, 0, 0, 0)
        self.viewer.place_navigation(self.navigation)
        controls.addWidget(self.navigation, 1)
        self.document_controls = controls
        self.document_stack.currentChanged.connect(self.leave_neural_view)
        self.document_stack.currentChanged.connect(self.place_navigation)
        self.document_stack.currentChanged.connect(self.commands_changed)
        self.document_stack.currentChanged.connect(lambda *_: self.refresh_save())
        controls.addStretch()
        # One Save for the document in front (notebooks, Markdown, bases and
        # Kanban); refresh_save shows it only where the shared rule says so.
        self.save_button = qt.QPushButton('Save')
        self.save_button.setVisible(False)
        self.save_button.clicked.connect(self.save_current_document)
        controls.addWidget(self.save_button)
        # The shared document menu stays next to Links in the navigation row.
        from commonUtils.ui.readers.reader_chrome import plain_menu_button, reader_button
        self.document_actions_button = reader_button(self, 'Document actions', text='⋯')
        self.document_actions_button.setPopupMode(qt.QToolButton.ToolButtonPopupMode.InstantPopup)
        # ⋯ already says "menu", as on mobile; no extra arrow under it.
        plain_menu_button(self.document_actions_button)
        self.document_menu = qt.QMenu(self.document_actions_button)
        self.document_menu.aboutToShow.connect(self.fill_document_menu)
        self.document_actions_button.setMenu(self.document_menu)
        controls.addWidget(self.document_actions_button)
        from commonUtils.ui.readers.reader_chrome import document_tool_row
        tools_container = qt.QWidget()
        tools_layout = qt.QVBoxLayout(tools_container)
        tools_layout.setContentsMargins(0, 0, 0, 0)
        self.document_tools = document_tool_row(tools_layout)
        self.tools_bar = tools_container
        self.tools_bar.hide()
        self.viewer.edit_button.toggled.connect(lambda *_: self.refresh_save())
        self.save_action = qt.QAction('Save document', self)
        self.save_action.setShortcut(qt.QKeySequence.StandardKey.Save)
        self.save_action.triggered.connect(self.save_current_document)
        self.addAction(self.save_action)
        from .autosave import LibraryAutoSave
        self.autosave = LibraryAutoSave(self)
        self.progress = OperationProgress(self)
        self.progress.completed.connect(self.completed)
        self.operation_footer = qt.QWidget()
        footer = qt.QHBoxLayout(self.operation_footer)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(0)
        footer.setSizeConstraint(qt.QLayout.SizeConstraint.SetMinAndMaxSize)
        self.operation_footer.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Fixed)
        footer.addWidget(self.progress, 1)
        self.viewer.page_loading.setMaximumWidth(140)
        footer.addWidget(self.viewer.page_loading, 0, qt.Qt.AlignmentFlag.AlignRight)
        footer.addWidget(self.viewer.status, 1)
        self.positions = {}
        self.folder_pages = {}
        self.search = None
        from ui_toolkit.qt.documents.file_drops import enable_file_drops
        enable_file_drops()
        self.markdown_drops = self.notebook_drops = None

    def file_drop_surface(self, widget):
        """Files dropped on the open note or notebook (see document/desktop/drops.py)."""
        if not self.document_stack.isAncestorOf(widget):
            return None
        from .drops import MarkdownDrops, NotebookDrops
        current = self.document_stack.currentWidget()
        if current is self.viewer:
            if self.markdown_drops is None:
                self.markdown_drops = MarkdownDrops(self)
            return self.markdown_drops if widget in self.markdown_drops.areas() else None
        if current is not None and current is self.canvas:
            if self.notebook_drops is None:
                self.notebook_drops = NotebookDrops(self, self.canvas)
            return self.notebook_drops
        return None

    def commands_changed(self, *args):
        """Ask the library window to rebuild its menus for the document now in front."""
        owner = getattr(self, 'workspace', None) or self
        refresh = getattr(owner, 'refresh_commands', None)
        if refresh is not None:
            qt.QTimer.singleShot(0, owner, refresh)

    def refresh_breadcrumb_path(self):
        if self.library is not None and not self.locked and not self.closing and self.index >= 0:
            self.breadcrumbs.show_path(self.history[self.index])


    def document_path(self):
        """The library path of the document in front, or None (welcome page, Neural view)."""
        current = self.document_stack.currentWidget()
        if (self.library is None or self.index < 0 or current is self.welcome
                or current is self.neural_view_page):
            return None
        return self.history[self.index]

    def fill_document_menu(self):
        """Show the focused document's commands and the common file and library actions."""
        menu = self.document_menu
        menu.clear()
        path = self.document_path()
        if path is None:
            return
        from commonUtils.ui.menus import menu_group
        from services.editor_controls import Control, document_action_sections
        from ui_toolkit.qt.menus.commands import adopt_action, commands_from, fill_command_menu
        from ...browser.desktop.commands import document_commands, show_library_settings
        available = [command for command in document_commands(self) if command.menu == 'File']
        own = [command for command in available if command.id != 'save']
        saving = [command for command in available if command.id == 'save' and command.enabled()]
        viewer = self.viewer
        if (self.document_stack.currentWidget() is viewer and viewer.allow_edit
                and viewer.edit_button.isChecked()):
            own.extend(adopt_action(action, id=f'properties-{index}', menu='File', group='properties')
                       for index, action in enumerate(viewer.properties_menu.actions()) if not action.isSeparator())
        owner = getattr(self, 'workspace', None) or self
        files, library = (), []
        if not owner.progress.busy and not owner.locked:
            entries = getattr(owner, 'entry_action_groups', None)
            if entries is not None:
                files = [commands_from(group) for group in entries(path, False, new_tab=False)]
            if self.up.isEnabled():
                library.append(Control('parent', 'Browse parent folder', run=self.parent_folder))
            library.append(Control('library-settings', 'Library Settings…', run=lambda: show_library_settings(owner)))
        for section in document_action_sections(document=own, saving=saving, files=files,
                                                library=commands_from(library)):
            with menu_group(menu):
                fill_command_menu(menu, section)

    def place_navigation(self, *args):
        markdown = self.document_stack.currentWidget() is self.viewer
        self.controls_bar.setVisible(self.document_stack.currentWidget() is not self.welcome)
        if markdown:
            self.viewer.toolbar.addWidget(self.save_button)
        elif self.document_controls.indexOf(self.save_button) < 0:
            self.document_controls.insertWidget(self.document_controls.indexOf(self.document_actions_button), self.save_button)
        neural_view = self.neural_view_page
        in_front = neural_view is not None and self.document_stack.currentWidget() is neural_view
        if in_front:
            # The Neural view's filter and panels are its own controls: line 3.
            self.document_tools.insertWidget(0, neural_view.controls)
            neural_view.controls.show()
        self.tools_bar.setVisible(in_front)
        has_document = self.document_path() is not None
        self.document_actions_button.setVisible(has_document)
        self.links_button.setVisible(has_document)
        self.links_panel.setVisible(has_document and self.links_button.isChecked())
        if not has_document:
            self.cancel_connections()
            self.links_tree.clear()
            self.backlinks_tree.clear()


    def playlist_speech(self):
        panel = getattr(getattr(self, 'workspace', self), 'playlist_panel', None)
        return panel.speech if panel is not None else None

    def sync_speech_action(self):
        speech = self.playlist_speech()
        active = speech is not None and speech.active
        self.viewer.speech.action.setText('Playlist read aloud' if active else 'Read aloud…')
        self.viewer.speech.action.setToolTip('Control the active playlist. Stop it to read this note on its own.'
                                           if active else 'Read selected text, or this document')

    def show_read_aloud(self):
        speech = self.playlist_speech()
        if speech is not None and speech.active:
            speech.play(speech.playlist_id, anchor=self.viewer.speech.anchor)
        else:
            self.viewer.speech.show()

    def open_note(self, path, *, remember=True, fragment='', index=None, resolve_link=False):
        if self.progress.busy or self.library is None or self.locked:
            return
        if path == NEURAL_VIEW_ENTRY:
            return self.show_neural_view(remember=remember, index=index)
        try:
            if not resolve_link:
                path = self.library.contained(path)
        except ValueError as error:
            self.viewer.status.setText(str(error))
            return
        if not self.can_leave_document():
            self.defer_after_save(lambda: self.open_note(path, remember=remember, fragment=fragment,
                                                        index=index, resolve_link=resolve_link))
            return
        from features.notes_library.files.previews import is_video_file
        if not resolve_link and is_video_file(path):
            return self.open_video_file(path)
        self.viewer.speech.stop()
        self.remember_position()
        self.viewer.status.clear()
        self.pending = ('note', path, remember, fragment, index)
        self.viewer.setEnabled(False)
        self.set_navigation_enabled(False)
        from feature_registry.application import registry
        open_notebook = None
        if registry.is_feature_enabled('notebooks'):
            from features.notebooks.documents.desktop.storage import open_file_notebook
            open_notebook = open_file_notebook
        current = self.history[self.index] if self.index >= 0 else ''
        def read(report, cancelled):
            from ...better_canvas.members import split_member_path
            board, member = split_member_path(path)
            if member:
                from ...better_canvas.embedded_notebooks import prepare_board_notebook
                return prepare_board_notebook(self.library, board, member, cancelled=cancelled)
            result = prepare_document(self.library, path, current=current, resolve_link=resolve_link,
                cancelled=cancelled, open_notebook=open_notebook,
                stage=lambda message: self.progress.progress_changed.emit(0, 0, message))
            if result.preview is not None and result.preview.document is not None and result.rendered is None:
                from services.documents.embedded_readers import provided
                if not provided('pdf', 'desktop'):
                    # No feature lends a PDF reader: show the first page as an image.
                    result.rendered = result.preview.content()
            if result.preview is not None and result.rendered is not None:
                from commonUtils.runtime.operations import check_cancelled
                from ...files.desktop.preview import prepare_file_preview
                try:
                    check_cancelled(cancelled)
                    result.rendered = prepare_file_preview(result.rendered)
                    check_cancelled(cancelled)
                except BaseException:
                    result.close()
                    raise
            return result
        self.progress.start(read, message='Finding file…' if resolve_link else 'Reading ' + PurePosixPath(path).name + '…')


    def resource_provider(self):
        return self.provider


    def prepare_credential_lock(self):
        return not self.progress.busy and self.can_leave_document()


    def retire_private_content(self):
        self.retire()


    def credentials_revoked(self):
        self.revoked.emit()


    def check_provider(self):
        try:
            from services.documents.storage import check_document_access
            check_document_access(self.provider)
            return True
        except (OSError, ValueError):
            self.retire()
            return False


    def navigate(self, offset):
        index = self.index + offset
        if 0 <= index < len(self.history):
            self.open_note(self.history[index], remember=False, index=index)


    def clear_document(self):
        self.clear_structured()
        self.viewer.status.clear()
        self.breadcrumbs.clear_path()
        if getattr(self, 'file_preview', None) is not None:
            self.file_preview.clear()
        self.viewer.browser.inline_videos.clear()
        self.viewer.formatted_editor.inline_videos.clear()
        self.viewer.clear_data_views()
        if self.text_document is not None:
            self.text_document.clear()
        self.up.setEnabled(False)
        if self.canvas is not None:
            self.canvas.dispose()
        self.viewer.speech.stop()
        self.storage.data = b''
        self.storage.resources = {}
        self.storage.path = None
        self.viewer.document_state.new()
        self.viewer.document_title.setText('')
        self.viewer.location.clear()
        self.viewer.history.clear()
        self.viewer.history_index = -1
        self.viewer.browser.clear()
        self.viewer.editor.clear()
        self.viewer.formatted_editor.clear()
        self.document_stack.setCurrentWidget(self.welcome)
        self.refresh_save()


    def remember_position(self):
        if self.storage.path is not None:
            path = self.storage.path.relative_to(self.provider.root.resolve()).as_posix()
            surface = self.viewer.active_editor() if self.viewer.edit_button.isChecked() else self.viewer.browser
            self.positions[path] = surface.verticalScrollBar().value()

    def restore_position(self, path):
        if path in self.positions:
            surface = self.viewer.active_editor() if self.viewer.edit_button.isChecked() else self.viewer.browser
            surface.verticalScrollBar().setValue(self.positions[path])


    def publish_note(self, values, result):
        if not self.check_provider():
            self.discard_note_result(result)
            return
        path, remember, fragment, index = values
        path = result.path
        if result.kind == 'video':
            self.open_video_file(path)
            self.discard_note_result(result)
            return
        self.folder_pages.update(result.folder_pages)
        self.refresh_document_entries()
        if remember:
            del self.history[self.index + 1:]
            self.history.append(path)
            self.index = len(self.history) - 1
        elif index is not None:
            self.index = index
        self.viewer.browser.inline_videos.clear()
        self.viewer.formatted_editor.inline_videos.clear()
        if result.kind != 'markdown':
            self.library.release_media(path)
        if result.kind is None:
            self.show_file(result.preview, result.rendered)
            self.back.setEnabled(self.index > 0)
            self.forward.setEnabled(self.index < len(self.history) - 1)
            self.up.setEnabled(True)
            self.refresh_connections()
            self.idle.emit()
            return
        if result.kind == 'notebook':
            self.show_canvas(result.notebook, path)
            self.back.setEnabled(self.index > 0)
            self.forward.setEnabled(self.index < len(self.history) - 1)
            self.up.setEnabled(True)
            self.refresh_connections()
            self.idle.emit()
            return
        if result.kind in ('text', 'canvas') or document_type(result.kind) is not None:
            if result.kind == 'text':
                self.show_text(result.resource, result.snapshot)
            else:
                self.show_structured(result)
            self.back.setEnabled(self.index > 0)
            self.forward.setEnabled(self.index < len(self.history) - 1)
            self.up.setEnabled(True)
            self.refresh_connections()
            self.idle.emit()
            return
        if self.canvas is not None:
            self.canvas.dispose()
        if self.text_document is not None:
            self.text_document.clear()
        if getattr(self, 'file_preview', None) is not None:
            self.file_preview.clear()
        self.clear_structured()
        self.document_stack.setCurrentWidget(self.viewer)
        self.viewer.clear_data_views()
        self.storage.path = (self.provider.root / path).resolve()
        self.document_resource_path = self.provider.root / path
        self.document_provider = self.provider
        self.storage.data, self.storage.resources = result.data, result.resources
        self.library.release_media(path)
        self.viewer.history.clear()
        self.viewer.history_index = -1
        # Leaving was confirmed before the read. Keep the old draft on read
        # failure, then retire it here without prompting a second time.
        self.viewer._sync_formatted()
        self.viewer.editor.document().setModified(False)
        self.viewer.formatted_editor.document().setModified(False)
        self.viewer.open_document(self.storage.path, fragment=fragment)
        if getattr(self, 'edit_created', None) == path:
            self.edit_created = None
            self.viewer.set_editing(True)
        self.refresh_save()
        if not fragment:
            self.restore_position(path)
        self.back.setEnabled(self.index > 0)
        self.forward.setEnabled(self.index < len(self.history) - 1)
        self.up.setEnabled(True)
        self.refresh_connections()


