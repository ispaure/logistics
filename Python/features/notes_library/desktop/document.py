"""Document panes own editors, history and resources without Files/Calendar UI."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path, PurePosixPath
from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.status_line import StatusLine
from ui_toolkit.qt.prompts import ask_to_save, show_error, CANCEL, SAVE
from commonUtils.ui.file_browser.navigation import BreadcrumbSeparator
from commonUtils.ui.tasks.operation_progress import OperationProgress
from commonUtils.ui.markdown.navigation import MarkdownNavigation
from ..obsidian_compat.dataview.desktop.views import NotesMarkdownViewer
from .library_connections import LibraryConnections
from .library_icons import breadcrumb_chevron_source, breadcrumb_icon_source
from ..core.preparation import prepare_document
from ..core.documents import NEURAL_VIEW_ENTRY, NEURAL_VIEW_TITLE, MAX_NOTE
from ..core.library import NotesLibrary
from ..core.breadcrumbs import breadcrumb_folders


class BreadcrumbViewport(qt.QScrollArea):
    """Center the trail and allow horizontal scrolling when two lines overflow."""
    def __init__(self, label):
        super().__init__()
        self.setFrameShape(qt.QFrame.Shape.NoFrame)
        self.setMinimumWidth(0)
        self.setFixedHeight(max(28, label.sizeHint().height() + 4))
        self.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        self.setWidget(label)
        # The trail sits on its row's colour: no fill of its own (editor-controls.md).
        self.viewport().setAutoFillBackground(False)
        label.setAutoFillBackground(False)
        self.horizontalScrollBar().rangeChanged.connect(
            lambda minimum, maximum: self.horizontalScrollBar().setValue(maximum))
        qt.QScroller.grabGesture(self.viewport(), qt.QScroller.ScrollerGestureType.TouchGesture)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.widget().render_path()

    def wheelEvent(self, event):
        delta = event.pixelDelta()
        movement = delta.x() or delta.y()
        if not movement:
            delta = event.angleDelta()
            movement = (delta.x() or delta.y()) / 3
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - int(movement))
        event.accept()


class NotesBreadcrumbs(qt.QLabel):
    """The full folder path beside history, with every ancestor reachable."""
    def __init__(self, owner):
        super().__init__()
        self.owner, self.entries, self.folders = owner, [], []
        self._path = None
        self.setMinimumWidth(0)
        self.setSizePolicy(qt.QSizePolicy.Policy.Ignored, qt.QSizePolicy.Policy.Preferred)
        self.setTextFormat(qt.Qt.TextFormat.RichText)
        self.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        self.setTextInteractionFlags(qt.Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                     qt.Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.linkActivated.connect(self.activate)

    def activate(self, index):
        try:
            index = int(index)
        except (TypeError, ValueError):
            return
        if not 0 <= index < len(self.entries):
            return
        target = self.entries[index][1]
        if target and target != self._path:
            self.owner.open_note(target)
        elif index < len(self.folders):
            self.owner.reveal_folder(self.folders[index])

    def clear_path(self):
        self._path = None
        self.entries.clear()
        self.folders.clear()
        self.setToolTip('')
        self.setAccessibleName('')
        self.render_path()

    def show_path(self, path):
        changed = path != self._path
        self._path = path
        if path == NEURAL_VIEW_ENTRY:
            # The Neural view has no folder trail; its title stands alone.
            self.folders, self.entries = [], [(NEURAL_VIEW_TITLE, None)]
        else:
            self.folders = breadcrumb_folders(self.owner.library.root, path)
            # A board holding the open notebook opens the board itself.
            self.entries = [(PurePosixPath(folder).name,
                             folder if folder.lower().endswith('.bettercanvas')
                             else self.owner.folder_pages.get(folder))
                            for folder in self.folders]
            self.entries.append((PurePosixPath(path).name, None))
        self.setToolTip(' > '.join(label for label, _ in self.entries))
        self.setAccessibleName(self.toolTip())
        self.render_path()
        viewport = getattr(self.owner, 'breadcrumb_viewport', None)
        if changed and viewport is not None:
            # Equal-width paths do not emit rangeChanged. A new document must
            # still reveal its end, while refreshes of the same path preserve
            # the user's manual scroll position.
            bar = viewport.horizontalScrollBar()
            bar.setValue(bar.maximum())

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, 'entries') and event.type() in (qt.QEvent.Type.PaletteChange, qt.QEvent.Type.FontChange):
            self.render_path()

    def render_path(self):
        from html import escape
        from itertools import accumulate

        viewport = getattr(self.owner, 'breadcrumb_viewport', None)
        chevron_width = BreadcrumbSeparator.WIDTH
        muted = self.palette().color(qt.QPalette.ColorRole.PlaceholderText).name(qt.QColor.NameFormat.HexArgb)
        chevron = breadcrumb_chevron_source(muted)
        separator = (f'<img src="{chevron}" width="{chevron_width}" height="{chevron_width}" '
                     'style="vertical-align:middle">')
        icon_size = 14
        palette_key = qt.QApplication.palette().cacheKey()
        color = self.palette().color(qt.QPalette.ColorRole.WindowText).name()
        parts = []
        for i, (label, page) in enumerate(self.entries):
            directory = i < len(self.folders)
            source = breadcrumb_icon_source(directory, bool(page), palette_key)
            title = escape(label)
            if page:
                title = f'<span style="text-decoration:underline">{title}</span>'
            crumb = (title if self._path == NEURAL_VIEW_ENTRY else
                     f'<img src="{source}" width="{icon_size}" height="{icon_size}" '
                     f'style="vertical-align:middle">&nbsp;{title}')
            if directory:
                crumb = f'<a href="{i}" style="color:{color};text-decoration:none">{crumb}</a>'
            parts.append(crumb)
        lines = [separator.join(parts)]
        if viewport is not None and len(parts) > 1:
            measure = qt.QFontMetricsF(self.font()).horizontalAdvance
            gap = chevron_width
            icon_width = icon_size + measure('\u00a0')
            widths = list(accumulate(icon_width + measure(label) + gap for label, _ in self.entries))
            if widths[-1] - gap > viewport.viewport().width():
                # Leave the chevron at the line break so the trail reads continuously.
                split = min(range(1, len(parts)),
                            key=lambda i: abs(2 * widths[i - 1] - widths[-1] + chevron_width))
                lines = [separator.join(parts[:split]) + separator, separator.join(parts[split:])]
        self.setText('<br>'.join(lines))
        size = self.sizeHint()
        self.resize(size)
        if viewport is not None:
            viewport.setFixedHeight(max(28, size.height() + 4))


class NotesStatusLine(StatusLine):
    """Keep an empty nested document footer out of the workspace layout."""
    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))


class PageStorage:
    def __init__(self, window):
        self.window, self.data, self.path = window, b'', None
        self.resources = {}
        self.private = True  # Never render diagrams through a temporary file.
    def read_bytes(self, path):
        if path != self.path:
            raise ValueError('Open notes through the Notes Library navigation.')
        return self.data
    def submit_write(self, path, data, expected, completed):
        owner = self.window
        if owner.progress.busy or owner.locked or owner.library is None:
            completed('Notes Library is busy or locked.')
            return
        if path != self.path:
            completed('Save notes through their selected library context.')
            return
        relative = owner.library.contained(path.relative_to(owner.provider.root.resolve()).as_posix())
        owner.pending = ('save', relative, data, completed)
        owner.set_navigation_enabled(False)
        owner.viewer.setEnabled(False)
        def write(report, cancelled):
            from services.documents.storage import DocumentResource
            with DocumentResource(owner.provider, relative, max_bytes=MAX_NOTE, independent=False) as resource:
                if resource.read(cancelled=cancelled) != expected:
                    raise ValueError('Note changed. Reopen it before saving.')
                resource.save(data, cancelled=cancelled)
        owner.progress.start(write, message='Saving note…')

    def load_resource(self, kind, url):
        if self.window.locked or self.path is None or not self.window.check_provider():
            return qt.QImage() if kind == qt.QTextDocument.ResourceType.ImageResource else qt.QByteArray()
        if not url.isLocalFile():
            url = qt.QUrl.fromLocalFile(str(self.path.parent) + '/').resolved(url)
        target = Path(url.toLocalFile()).resolve()
        data = self.resources.get(target)
        if kind == qt.QTextDocument.ResourceType.ImageResource:
            from commonUtils.ui.markdown.images import prepared_image
            return prepared_image(data, getattr(self.resources, 'errors', {}).get(target))
        return qt.QByteArray(data or b'')

    def video_source(self, url):
        if self.window.locked or not self.window.check_provider():
            return None
        return getattr(self.resources, 'videos', {}).get(Path(url.toLocalFile()).resolve())
    def open_markdown_link(self, target):
        from urllib.parse import urlsplit
        link = urlsplit(target)
        if link.scheme == 'file' or link.path.startswith('/'):
            if qt.QUrl(target).host() != qt.QUrl.fromLocalFile(str(self.path)).host():
                self.window.viewer.status.setText('Choose a note inside this Notes Library.')
                return
            import posixpath
            base = qt.QUrl.fromLocalFile(str(self.path.parent)).path(qt.QUrl.ComponentFormattingOption.FullyEncoded)
            name = posixpath.relpath(link.path, base)
            target = link._replace(scheme='', netloc='', path=name).geturl()
        self.window.open_note(target, fragment=link.fragment, resolve_link=True)

    def open_link(self, path, fragment=''):
        owner = self.window
        if owner.library is not None:
            try:
                import posixpath
                from urllib.parse import quote
                relative = path.relative_to(owner.provider.root.resolve()).as_posix()
                current = self.path.relative_to(owner.provider.root.resolve()).as_posix()
                owner.open_note(quote(posixpath.relpath(relative, posixpath.dirname(current) or '.'), safe='/'),
                                fragment=fragment, resolve_link=True)
            except ValueError as error:
                owner.viewer.status.setText(str(error))


class DocumentPresentation:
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
        """Use the vault's types.json for property types in the open note."""
        from commonUtils.formats.markdown.property_editing import PropertyTypes
        types = PropertyTypes()
        if self.library is not None:
            from ..obsidian_compat.property_types import load_property_types
            types = load_property_types(self.library, writable=self.viewer.allow_edit)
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
        # Line 2 ends with the document's ⋯ menu, as on mobile: its own commands, then
        # the file actions of the Files tree. Line 3 (tools_bar, or the editor's own
        # row) holds the controls of that document type. See editor-controls.md.
        from commonUtils.ui.readers.reader_chrome import plain_menu_button, reader_button
        self.document_actions = reader_button(self, 'Document actions', text='⋯')
        self.document_actions.setPopupMode(qt.QToolButton.ToolButtonPopupMode.InstantPopup)
        # ⋯ already says "menu", as on mobile; no extra arrow under it.
        plain_menu_button(self.document_actions)
        self.document_menu = qt.QMenu(self.document_actions)
        self.document_menu.aboutToShow.connect(self.fill_document_menu)
        self.document_actions.setMenu(self.document_menu)
        controls.addWidget(self.document_actions)
        self.tools_bar = qt.QWidget()
        self.document_tools = qt.QHBoxLayout(self.tools_bar)
        self.document_tools.setContentsMargins(*controls.getContentsMargins())
        self.document_tools.setSpacing(4)
        # Tools keep their own width from the left; the rest of the row stays empty.
        self.document_tools.addStretch(1)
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
        """Files dropped on the open note or notebook (see desktop/library_drops.py)."""
        if not self.document_stack.isAncestorOf(widget):
            return None
        from .library_drops import MarkdownDrops, NotebookDrops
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
        """The ⋯ menu: the editor's File commands, then the Files tree's actions for this file."""
        menu = self.document_menu
        menu.clear()
        path = self.document_path()
        if path is None:
            return
        from ui_toolkit.qt.menus.commands import fill_command_menu
        from .library_commands import document_commands
        own = [command for command in document_commands(self) if command.menu == 'File']
        fill_command_menu(menu, own)
        viewer = self.viewer
        if (self.document_stack.currentWidget() is viewer and viewer.allow_edit
                and viewer.edit_button.isChecked()):
            # The editor's own properties commands, which its hidden "…" button held.
            if not menu.isEmpty():
                menu.addSeparator()
            menu.addActions(viewer.properties_menu.actions())
        owner = getattr(self, 'workspace', None) or self
        add = getattr(owner, 'add_entry_actions', None)
        if add is not None and not owner.progress.busy and not owner.locked:
            if not menu.isEmpty():
                menu.addSeparator()
            add(menu, path, False, new_tab=False)

    def place_navigation(self, *args):
        markdown = self.document_stack.currentWidget() is self.viewer
        self.controls_bar.setVisible(not markdown and self.document_stack.currentWidget() is not self.welcome)
        self.links_panel.setVisible(markdown and self.links_button.isChecked())
        if not markdown:
            self.cancel_connections()
            self.links_tree.clear()
            self.backlinks_tree.clear()
        if markdown:
            self.viewer.place_navigation(self.navigation)
            toolbar = self.viewer.navigation_toolbar
            for index in range(toolbar.count()):
                if toolbar.itemAt(index).spacerItem() is not None:
                    toolbar.setStretch(index, 0)
            toolbar.setStretchFactor(self.navigation, 1)
            # The Markdown viewer's row is line 2 here: Save and ⋯ end it too, before
            # the Links toggle, which stays beside the pane it opens.
            links = getattr(self, 'links_button', None)
            at = toolbar.indexOf(links) if links is not None else -1
            at = at if at >= 0 else toolbar.count()
            toolbar.insertWidget(at, self.save_button)
            toolbar.insertWidget(at + 1, self.document_actions)
        else:
            self.document_controls.insertWidget(0, self.navigation, 1)
            self.document_controls.addWidget(self.save_button)
            self.document_controls.addWidget(self.document_actions)
        neural_view = self.neural_view_page
        in_front = neural_view is not None and self.document_stack.currentWidget() is neural_view
        if in_front:
            # The Neural view's filter and panels are its own controls: line 3.
            self.document_tools.insertWidget(0, neural_view.controls)
            neural_view.controls.show()
        self.tools_bar.setVisible(in_front)
        self.document_actions.setVisible(self.document_path() is not None)


    def playlist_speech(self):
        panel = getattr(getattr(self, 'workspace', self), 'playlist_panel', None)
        return panel.speech if panel is not None else None

    def sync_speech_action(self):
        speech = self.playlist_speech()
        active = speech is not None and speech.active
        self.viewer.speech.action.setText('Playlist read aloud…' if active else 'Read aloud…')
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
            from features.notebooks.desktop_storage import open_file_notebook
            open_notebook = open_file_notebook
        current = self.history[self.index] if self.index >= 0 else ''
        def read(report, cancelled):
            from ..better_canvas.members import split_member_path
            board, member = split_member_path(path)
            if member:
                from ..better_canvas.embedded_notebooks import prepare_board_notebook
                return prepare_board_notebook(self.library, board, member, cancelled=cancelled)
            result = prepare_document(self.library, path, current=current, resolve_link=resolve_link,
                cancelled=cancelled, open_notebook=open_notebook,
                stage=lambda message: self.progress.progress_changed.emit(0, 0, message))
            if result.preview is not None and result.rendered is not None:
                from commonUtils.runtime.operations import check_cancelled
                from .file_preview import prepare_file_preview
                try:
                    check_cancelled(cancelled)
                    result.rendered = prepare_file_preview(result.rendered)
                    check_cancelled(cancelled)
                except BaseException:
                    result.close()
                    raise
            return result
        self.progress.start(read, message='Finding file…' if resolve_link else 'Reading ' + PurePosixPath(path).name + '…')


    def show_neural_view(self, *, remember=True, index=None):
        """Show the Neural view as this tab's current history entry."""
        current = self.history[self.index] if self.index >= 0 else None
        if current == NEURAL_VIEW_ENTRY and self.neural_view_page is not None:
            self.neural_view_page.web.setFocus()
            return
        if not self.can_leave_document():
            self.defer_after_save(lambda: self.show_neural_view(remember=remember, index=index))
            return
        from ..neural_view.desktop.page import NeuralViewPage
        self.viewer.speech.stop()
        self.remember_position()
        self.clear_document()
        self.library.release_media(None)
        self.document_resource_path = self.document_provider = None
        if remember:
            del self.history[self.index + 1:]
            self.history.append(NEURAL_VIEW_ENTRY)
            self.index = len(self.history) - 1
        elif index is not None:
            self.index = index
        # The Neural view centers on the file it was opened from, when there is one.
        page = self.neural_view_page = NeuralViewPage(self, current if current != NEURAL_VIEW_ENTRY else None)
        self.document_stack.addWidget(page)
        self.document_stack.setCurrentWidget(page)
        self.back.setEnabled(self.index > 0)
        self.forward.setEnabled(self.index < len(self.history) - 1)
        self.up.setEnabled(False)
        self.refresh_breadcrumb_path()
        page.web.setFocus()
        self.idle.emit()
        return self

    def leave_neural_view(self, *args):
        page = self.neural_view_page
        if page is not None and self.document_stack.currentWidget() is not page:
            self.neural_view_page = None
            self.document_stack.removeWidget(page)
            page.dispose()

    def open_video_file(self, path):
        if self.closing or self.locked or not self.check_provider():
            return
        try:
            from ui_toolkit.qt.documents.opening.editors import open_document_resource
            window = open_document_resource(self.provider, self.library.contained(path), self)
            for view in (self.viewer.browser, self.viewer.formatted_editor):
                for card in view.inline_videos.cards.values():
                    card.pause()
            return window
        except (OSError, ValueError, PermissionError) as error:
            self.viewer.status.setText(str(error))


    def open_other_file(self, path):
        return self.open_note(path)


    @staticmethod
    def discard_note_result(result):
        if result is not None:
            result.close()


    def can_leave_document(self):
        preview = getattr(self, 'file_preview', None)
        if preview is not None and self.document_stack.currentWidget() is preview:
            return True
        if self.document_stack.currentWidget() in self.structured_editors.values():
            return self.document_stack.currentWidget().can_leave()
        if self.text_document is not None and self.document_stack.currentWidget() is self.text_document:
            return self.text_document.can_leave()
        if self.canvas is None or self.document_stack.currentWidget() is not self.canvas:
            from .autosave import autosaves, unsaved
            if autosaves(self) and unsaved(self):
                # Like every library document here: save, then carry on (resume_after_save).
                self.viewer.save_document()
                return False
            return self.viewer.can_close()
        if self.canvas.busy:
            return False
        if self.canvas.document is not None and self.canvas.document.dirty:
            from .autosave import autosaves
            if autosaves(self) and self.canvas.document.can_autosave:
                self.canvas.save_document()
                return False
            answer = ask_to_save(self, 'Unsaved document changes', 'Save changes before leaving?')
            if answer == CANCEL:
                return False
            if answer == SAVE:
                self.canvas.save_document()
                return False
            try:
                self.canvas.document.discard()
            except (OSError, ValueError, KeyError) as error:
                show_error(self, 'Notebook could not close',
                    'Could not discard the changes. Your draft remains open. ' + str(error))
                return False
        return True


    def defer_after_save(self, callback):
        if self.document_saving:
            self._after_document_save = callback


    @property
    def document_saving(self):
        return (self.viewer.document_state.save_pending or bool(self.canvas and self.canvas.busy)
                or bool(self.text_document and self.text_document.busy)
                or any(editor.busy for editor in self.structured_editors.values()))


    def refresh_save(self):
        """Show Save for the document in front by the shared save rule
        (``autosave.shows_save``): hidden where the library saves it itself.
        Boards and text pages share it; files and the Neural view have none."""
        if getattr(self, 'save_button', None) is None:
            return
        from .autosave import autosaves, shows_save
        current = self.document_stack.currentWidget()
        if current is self.canvas and self.canvas is not None and self.canvas.document is not None:
            from services.documents.storage import shows_save as rule
            document = self.canvas.document
            shown = rule(writable=document.writable, autosaves=autosaves(self) and document.can_autosave)
        elif current in self.structured_editors.values():
            shown = shows_save(self, writable=bool(getattr(current, 'writable', False)))
        elif current is self.text_document and self.text_document is not None:
            shown = shows_save(self, writable=bool(getattr(current, 'writable', False)))
        elif current is self.viewer:
            # Markdown shows Save while it is being edited.
            shown = shows_save(self, writable=self.viewer.allow_edit and self.viewer.edit_button.isChecked())
        else:
            shown = False
        self.save_button.setVisible(shown)

    def save_current_document(self):
        current = self.document_stack.currentWidget()
        if current is getattr(self, 'file_preview', None):
            return False
        if current in self.structured_editors.values():
            return current.save()
        if current is self.text_document and self.text_document is not None:
            return self.text_document.save()
        if current is self.canvas and self.canvas is not None:
            return self.canvas.save_document()
        return self.viewer.save_document()


    def show_file(self, preview, content):
        self.clear_document()
        self.viewer.status.clear()
        if getattr(self, 'file_preview', None) is None:
            from .file_preview import LibraryFilePreview
            self.file_preview = LibraryFilePreview(self)
            self.document_stack.addWidget(self.file_preview)
        self.file_preview.load(preview, content)
        self.document_resource_path = self.provider.root / preview.path
        self.document_provider = self.provider
        self.document_stack.setCurrentWidget(self.file_preview)


    def show_text(self, resource, snapshot):
        self.clear_structured()
        self.viewer.status.clear()
        if getattr(self, 'file_preview', None) is not None:
            self.file_preview.clear()
        self.viewer.clear_data_views()
        if self.canvas is not None:
            self.canvas.dispose()
        self.viewer.editor.document().setModified(False)
        self.viewer.formatted_editor.document().setModified(False)
        self.storage.path = None
        self.document_resource_path = self.provider.root / resource.path
        self.document_provider = self.provider
        if self.text_document is None:
            from .library_text import LibraryTextEditor
            self.text_document = LibraryTextEditor(self, status=NotesStatusLine())
            # The pane's row above shows Save (line 2); the page keeps Find in its own row.
            self.text_document.save_button.hide()
            self.text_document.saved.connect(self.text_saved)
            self.text_document.idle.connect(lambda: self.close_soon() if self.closing or self.locked else None)
            self.operation_footer.layout().addWidget(self.text_document.operation, 1)
            self.operation_footer.layout().addWidget(self.text_document.status, 1)
            self.document_stack.addWidget(self.text_document)
        self.text_document.load(resource, snapshot, writable=self.library.writable)
        self.document_stack.setCurrentWidget(self.text_document)
        self.refresh_save()


    def clear_structured(self):
        for editor in self.structured_editors.values():
            editor.clear()

    def show_structured(self, result):
        self.clear_document()
        kind = result.kind
        editor = self.structured_editors.get(kind)
        if editor is None:
            if kind == 'canvas':
                from .library_canvas import LibraryCanvasEditor as Editor
            elif kind == 'kanban':
                from ..kanban.desktop.editor import KanbanBoardEditor as Editor
            else:
                from ..obsidian_compat.bases.desktop.editor import BaseTableEditor as Editor
            editor = self.structured_editors[kind] = Editor(self)
            self.document_stack.addWidget(editor)
            if hasattr(editor, 'commands_changed'):
                editor.commands_changed.connect(self.commands_changed)
            editor.saved.connect(self.text_saved)
            editor.idle.connect(lambda: self.close_soon() if self.closing or self.locked else None)
        if kind == 'canvas':
            editor.load(result.resource, result.snapshot, writable=self.library.writable, source=result.rendered)
        else:
            editor.load(result.resource, result.snapshot, writable=self.library.writable)
        self.document_resource_path = self.provider.root / result.path
        self.document_provider = self.provider
        self.document_stack.setCurrentWidget(editor)
        self.refresh_save()
        self.refresh_breadcrumb_path()
        # A note or file chosen inside a board in Files: select its card.
        pending, self.pending_member = getattr(self, 'pending_member', None), None
        if kind == 'canvas' and pending and pending[0] == result.path:
            editor.show_member(pending[1])

    def show_board_member(self, board, member, *, load=True):
        """Show the card for ``member`` of ``board``, opening the board here
        first unless it is showing (or, with ``load`` off, already on its way)."""
        editor = self.structured_editors.get('canvas')
        if (editor is not None and self.document_stack.currentWidget() is editor
                and editor.resource is not None and editor.resource.path == board):
            editor.show_member(member)
            return self
        self.pending_member = (board, member)
        if load:
            self.open_note(board)
        return self

    def text_saved(self, error):
        if not error and not self.locked and self.library is not None:
            path = self.provider.relative(self.document_resource_path)
            self.library.connection_index.invalidate(path)
            self.document_saved.emit()
        if self.closing or self.locked or self.pending_close and not error:
            self.close_soon()
            return
        self.pending_close = False
        if not self.resume_after_save(error) and not error:
            if self.search is not None and self.search.text():
                self.filter()
            self.refresh_connections()


    def close_soon(self):
        """Close once the editor that just finished has returned from its signal.

        Closing a tab can delete its editors; doing that while one of them is
        still emitting ``saved`` or ``idle`` crashes Qt.
        """
        from shiboken6 import isValid
        qt.QTimer.singleShot(0, self, lambda: self.close() if isValid(self) else None)


    def resume_after_save(self, error):
        callback, self._after_document_save = self._after_document_save, None
        if callback is not None and not error and not self.closing and not self.locked and not self.pending_close:
            callback()
            return True
        return False


    def show_canvas(self, document, path):
        self.clear_structured()
        self.viewer.status.clear()
        if getattr(self, 'file_preview', None) is not None:
            self.file_preview.clear()
        self.viewer.clear_data_views()
        if self.text_document is not None:
            self.text_document.clear()
        self.storage.path = None
        self.document_resource_path = self.provider.root / path
        self.document_provider = self.provider
        self.viewer.editor.document().setModified(False)
        self.viewer.formatted_editor.document().setModified(False)
        self.viewer.document_state.new()
        self.viewer.document_title.setText('')
        if self.canvas is None:
            from features.notebooks.desktop.workspace import NotebookWorkspace
            owner = self
            class LibraryCanvas(NotebookWorkspace):
                def open(self, book, key):
                    super().open(book, key)
                    owner.operation_footer.layout().addWidget(self.operation, 1)

                def clear(self):
                    operation = getattr(self, 'operation', None)
                    if operation is not None:
                        self.layout.addWidget(operation)
                    super().clear()
                    self.operation = None

                def saved(self, document, error):
                    super().saved(document, error)
                    if error:
                        owner.pending_close = False
                    if owner.pending_close:
                        owner.close()
                    else:
                        owner.resume_after_save(error)
            self.canvas = LibraryCanvas(self, library=False)
            self.document_stack.addWidget(self.canvas)
        else:
            self.canvas.dispose()
        self.canvas.open_resource(document)
        self.document_stack.setCurrentWidget(self.canvas)
        self.refresh_save()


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


    def request_close(self):
        from commonUtils.ui.document_host import CloseOutcome, close_document
        if not self.prepare_close():
            return CloseOutcome.PENDING if self.closing or self.pending_close or self.document_saving else CloseOutcome.VETOED
        return CloseOutcome.ACCEPTED if close_document(self) else CloseOutcome.PENDING


    def remember_position(self):
        if self.storage.path is not None:
            path = self.storage.path.relative_to(self.provider.root.resolve()).as_posix()
            surface = self.viewer.active_editor() if self.viewer.edit_button.isChecked() else self.viewer.browser
            self.positions[path] = surface.verticalScrollBar().value()

    def restore_position(self, path):
        if path in self.positions:
            surface = self.viewer.active_editor() if self.viewer.edit_button.isChecked() else self.viewer.browser
            surface.verticalScrollBar().setValue(self.positions[path])

    def complete_save(self, values, error):
        path, data, completed = values
        if not error:
            self.storage.data = data
            self.library.connection_index.invalidate(path)
        completed(error)
        if not error:
            self.document_saved.emit()
        self.progress.hide()
        self.idle.emit()
        if self.pending_close and not error:
            self._after_document_save = None
            self.close()
        else:
            self.pending_close = False
            if self.resume_after_save(error):
                return
            if not error:
                if self.search is not None and self.search.text():
                    self.filter()
                self.refresh_connections()
        return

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
        if result.kind in ('text', 'base', 'canvas', 'kanban'):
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


class NotesDocumentPane(LibraryConnections, DocumentPresentation, qt.QWidget):
    idle = qt.Signal()
    document_saved = qt.Signal()
    revoked = qt.Signal()

    def __init__(self, workspace, label):
        super().__init__()
        self.workspace = workspace
        self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(label)
        self.init_document()
        self.init_connections()
        self.split = qt.QSplitter()
        self.split.addWidget(self.document_stack)
        self.split.addWidget(self.links_panel)
        self.split.setStretchFactor(0, 1)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.controls_bar)
        layout.addWidget(self.tools_bar)
        layout.addWidget(self.split, 1)
        layout.addWidget(self.operation_footer)
        self.place_navigation()
        self.revoked.connect(self.retire)
        self.pending = ('initial',)
        provider, root = workspace.provider, workspace.library.root
        def acquire(report, cancelled):
            release = provider.acquire() if hasattr(provider, 'acquire') else lambda: None
            try:
                return provider, release, NotesLibrary(provider, root, connection_index=workspace.library.connection_index)
            except BaseException:
                release()
                raise
        self.progress.start(acquire, message='Opening Notes Library…')
        self.viewer.setEnabled(False)

    def set_navigation_enabled(self, enabled):
        # Navigation lives in the workspace; document interaction is gated by
        # its own progress and editor state.
        return

    def refresh_document_entries(self):
        return

    def new_note(self, *args):
        return self.workspace.new_note(*args)

    def show_sidebar(self, visible):
        return self.workspace.show_sidebar(visible)

    def parent_folder(self):
        if self.index >= 0:
            self.workspace.document_tabs.parent_folder(self)

    def reveal_folder(self, path, *, frame=False):
        return self.workspace.reveal_folder(path, frame=frame)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_connections()

    def completed(self, result, error):
        kind, *values = self.pending
        if self.closing or self.locked:
            if result is not None:
                if kind == 'initial':
                    result[1]()
                elif kind == 'note':
                    self.discard_note_result(result)
            self.close()
            self.idle.emit()
            return
        self.progress.hide()
        if kind == 'note' and self.progress.cancelled.is_set():
            if result is not None:
                self.discard_note_result(result)
            result, error = None, error or 'Opening cancelled.'
        self.viewer.setEnabled(self.storage.path is not None or (kind == 'note' and not error))
        if kind == 'save':
            self.complete_save(values, error)
            return
        if error:
            if kind == 'note':
                self.library.release_media(self.history[self.index] if self.index >= 0 else None)
            self.viewer.status.setText(error)
        elif kind == 'initial':
            self.provider, self.release, self.library = result
            from ui_toolkit.qt.documents.protection.private_views import protect_private_view
            protect_private_view(self, self.provider)
            self.check_provider()
        else:
            self.publish_note(values, result)
        self.idle.emit()

    def clear_content(self):
        self._after_document_save = None
        if self.library is not None:
            self.library.close()
        self.cancel_connections()
        self.clear_document()
        self.history.clear()
        self.index = -1
        self.positions.clear()
        self.folder_pages.clear()
        self.links_tree.clear()
        self.backlinks_tree.clear()

    def retire(self):
        self.locked = True
        self.progress.request_cancel()
        self.clear_content()
        self.setEnabled(False)
        if not self.progress.busy and not self.connections_progress.busy:
            self.close()

    def prepare_close(self):
        if not self.closing and not self.locked and self.document_saving:
            self.pending_close = True
            self._after_document_save = None
            return False
        if not self.closing and not self.locked and not self.can_leave_document():
            self.pending_close = self.document_saving
            if self.pending_close:
                self._after_document_save = None
            return False
        self._after_document_save = None
        self.closing = True
        self.viewer.clear_data_views()
        for editor in self.structured_editors.values():
            # Card previews and other reads stop now instead of finishing.
            getattr(editor, 'cancel_reads', lambda: None)()
        self.progress.request_cancel()
        self.cancel_connections()
        if self.text_document is not None:
            self.text_document.operation.request_cancel()
            self.text_document.search.close_panel()
        return (not self.progress.busy and not self.connections_progress.busy
                and not (self.viewer.data_views and self.viewer.data_views.progress.busy)
                and not any(getattr(editor, 'settling', editor.busy) for editor in self.structured_editors.values())
                and not (self.text_document and (self.text_document.busy or self.text_document.search.busy)))

    def closeEvent(self, event):
        if not self.prepare_close():
            event.ignore()
            return
        self.clear_content()
        self.unsubscribe()
        self.release()
        event.accept()
