"""Session unlock, provider-backed browsing and existing private document hosts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from features.video.playback.formats import VIDEO_EXTENSIONS
from pathlib import Path

from commonUtils.ui import pyside as qt
from commonUtils.ui.resources.browser import ResourceBrowser
from commonUtils.ui.tasks.operation_progress import OperationProgress
from commonUtils.ui.document_host import show_document
from features.rclone.credentials import application_session as session
from features.rclone.remote import executable
from features.rclone.composition.desktop_service import service

_windows = []


def ensure_session(config_path, *, package=None, parent=None):
    path = Path(config_path)
    if path.suffix != '.session':
        return True
    if session.credentials(path) is not None and (package is None or session.package_path(path) == Path(package)):
        return True
    package = Path(package) if package else session.package_path(path)
    if package is None:
        qt.QMessageBox.warning(parent, 'Unlock credentials', 'Select and unlock the matching credential ZIP in Settings first.')
        return False
    from ui_toolkit.qt.documents.archive_password import ask_validated_password
    from features.rclone.credentials.desktop_publication import DesktopCredentialLoad
    values = ask_validated_password(package, 'Unlock the crypt settings and cloud credentials in this ZIP.',
                                    lambda password: service.credentials.prepare_load(DesktopCredentialLoad(package, path), password), parent)
    if values is None:
        return False
    try:
        service.credentials.unlock(values)
    except ValueError:
        qt.QMessageBox.warning(parent, 'Unlock credentials', 'Credentials changed while loading. Try again.')
        return False
    return True


from ui_toolkit.qt.documents.markdown.window import MarkdownStorage, PrivateMarkdownWindow, choose_destination
from services.documents.markdown import prepare_markdown


class CryptBrowserView(qt.QMainWindow):
    title_changed = qt.Signal(str)
    idle = qt.Signal()
    close_in_background = True
    def __init__(self, item, parent=None, *, directory=None):
        super().__init__(parent)
        self.closing = False
        self.extensions = []
        self._extensions_by_feature = {}
        self.provider = None
        self.file_browser = None
        self.item = item
        content = qt.QWidget(self)
        layout = qt.QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setCentralWidget(content)
        self.open_operation = OperationProgress(self)
        self.open_operation.completed.connect(self._opened)
        self.provider = service.localcrypt.open(item) if ensure_session(item.context, package=item.package, parent=self) else None
        # Cancellation leaves a locked browser with an explicit retry button.
        if self.provider is None:
            self.retry = qt.QPushButton('Unlock credential ZIP', self)
            self.retry.clicked.connect(self._unlock)
            layout.addWidget(self.retry)
            self.file_browser = None
            self.workspace_controls = qt.QHBoxLayout()
            self.folder_sizes = qt.QCheckBox()
            return
        self._install_browser(directory)

    def _unlock(self):
        if ensure_session(self.item.context, package=self.item.package, parent=self):
            try:
                self.provider = service.localcrypt.open(self.item)
                self.retry.hide()
                self._install_browser(None)
                self.title_changed.emit(self.view_title)
            except Exception:
                qt.QMessageBox.warning(self, 'Encrypted copy', 'The local crypt view could not be opened.')

    def _install_browser(self, directory):
        from ui_toolkit.qt.documents.protection.private_views import protect_private_view
        from services.documents.zip_passwords import FolderArchivePasswords
        self._thumbnail_passwords = FolderArchivePasswords()
        protect_private_view(self, self.provider)
        self._release_provider = self.provider.acquire()
        self.destroyed.connect(self._release_provider)
        from services.documents.storage import display_path
        self.file_browser = ResourceBrowser(self.provider, self, directory=directory, thumbnail=self._thumbnail, details=self._details,
            path_label=lambda path: display_path(self.provider, path), actions=(
            ('Move to…', lambda row: True, self.move_item),
            ('Edit comic metadata…', lambda row: row['directory'] or Path(row['path']).suffix.lower() in {'.cbz', '.zip'}, self.edit_metadata),
            ('Edit EPUB metadata…', lambda row: not row['directory'] and Path(row['path']).suffix.lower() == '.epub', self.edit_epub_metadata),))
        self.centralWidget().layout().addWidget(self.file_browser)
        self.centralWidget().layout().addWidget(self.open_operation)
        from desktop.browser.moves import install_private_browser_moves
        self.move_actions = install_private_browser_moves(self, self.centralWidget().layout())
        self._private_view_guard.revoked.connect(self._thumbnail_passwords.clear)
        self._private_view_guard.revoked.connect(self.move_actions.clear_private_cut)
        self._private_view_guard.revoked.connect(self.move_actions.stop)
        self._move_shortcuts = []
        for key, callback in ((qt.QKeySequence.StandardKey.Cut, self.move_actions.cut_selected),
                              (qt.QKeySequence.StandardKey.Paste, self.move_actions.paste)):
            shortcut = qt.QShortcut(qt.QKeySequence(key), self.file_browser)
            shortcut.setContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
            self._move_shortcuts.append(shortcut)
        self.file_browser.activated.connect(self.open_document)
        self.file_browser.directory_changed.connect(self._folder_loaded)
        self.file_browser.idle.connect(self.idle)
        from desktop.browser.location_context import install_browser_location
        install_browser_location(self.file_browser, self.provider)
        self._private_view_guard.revoked.connect(self.file_browser.storage_location.refresh)
        self.workspace_controls = self.file_browser.workspace_controls
        from commonUtils.ui.file_browser.controls import navigation_button
        self.import_button = navigation_button(self, 'Move into this folder…', qt.QStyle.StandardPixmap.SP_DialogOpenButton)
        import_menu = qt.QMenu(self.import_button)
        for label, folder in (('Move file into this folder…', False), ('Move folder into this folder…', True)):
            import_menu.addAction(label, lambda checked=False, folder=folder: self.import_item(folder))
        self.import_button.setMenu(import_menu)
        self.import_button.setPopupMode(qt.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.workspace_controls.addWidget(self.import_button)
        self.folder_sizes = qt.QCheckBox('Background indexing')
        self.folder_sizes.setEnabled(False)
        self.folder_sizes.hide()
        file_menu = self.menuBar().addMenu('File')
        file_menu.addAction('Close', self._close_tab, qt.QKeySequence(qt.QKeySequence.StandardKey.Close))
        from desktop.browser.export import BrowserExport
        self.browser_export = BrowserExport(self, self.centralWidget().layout(), file_menu)
        edit = self.menuBar().addMenu('Edit')
        edit.addAction('Cut Selected Items', self.move_actions.cut_selected)
        edit.addAction('Paste into Current Folder', lambda: self.move_actions.paste())
        qt.QApplication.instance().aboutToQuit.connect(self.provider.close)

    def _folder_loaded(self, path):
        self._thumbnail_passwords.discard(path)
        covers = self.file_browser.views.covers
        for item in tuple(covers.requested | covers.icons.keys()):
            if item.parent == path and item.suffix.lower() in {'.cbz', '.zip'}:
                covers.invalidate(item)
        self.title_changed.emit(self.view_title)

    def _thumbnail(self, relative, size, cancelled):
        """Domain previews read through the active provider and stay in RAM."""
        from commonUtils.runtime.operations import check_cancelled
        path = self.provider.root / relative
        suffix = path.suffix.lower()
        check_cancelled(cancelled)
        if suffix in {'.cbz', '.zip'}:
            from features.reading.comics.metadata.comic_document import ComicDocument
            from features.reading.comics.reader.pages import ComicPages

            def lookup(path):
                return self._thumbnail_passwords.resolve(path, self.provider.archive_password, cancelled=cancelled)

            return ComicPages(path, ComicDocument(path, source=self.provider, password_lookup=lookup)).cover(size)
        if suffix == '.epub':
            from features.reading.epub.package import EPUBBook
            from features.reading.library.metadata_editor.desktop.cover_preview import cover_thumbnail
            return cover_thumbnail(EPUBBook(path, source=self.provider), size)[0]
        if suffix in {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'}:
            from features.images.viewer.desktop.decoding import image_thumbnail
            with self.provider.open(relative) as stream:
                data = stream.read(16 * 1024 * 1024 + 1)
            check_cancelled(cancelled)
            return image_thumbnail(data, size) if len(data) <= 16 * 1024 * 1024 else b''
        return b''

    def _details(self, row, cancelled):
        """Supply domain metadata to the shared information panel, without disk state."""
        from commonUtils.filesystem import BrowserDetails
        from commonUtils.runtime.operations import check_cancelled
        path = self.provider.root / row['path']
        with self.provider.operation(cancelled):
            check_cancelled(cancelled)
            if path.suffix.lower() in {'.cbz', '.zip'}:
                from features.reading.comics.metadata.comic_document import ComicDocument
                from features.reading.comics.reader.pages import ComicPages
                document = ComicDocument(path, source=self.provider)
                pages = ComicPages(path, document)
                fields = [('Pages', len(pages.pages))]
                for field in document.info.FIELDS:
                    try:
                        value = document.info.get_field(field)
                    except ValueError:
                        continue
                    if value:
                        fields.append((field, value))
                cover = pages.cover((360, 500))
                check_cancelled(cancelled)
                return [('Comic Metadata', BrowserDetails(tuple(fields), cover))]
            if path.suffix.lower() == '.epub':
                from features.reading.epub.package import EPUBBook
                from features.reading.library.metadata_editor.desktop.cover_preview import cover_thumbnail
                book = EPUBBook(path, source=self.provider)
                fields = [('Title', book.title)]
                for key, label in (('creator', 'Author'), ('language', 'Language'), ('publisher', 'Publisher'),
                                   ('date', 'Published'), ('subject', 'Tags'), ('description', 'Description')):
                    values = book.values(key)
                    if values:
                        fields.append((label, '\n'.join(values)))
                cover, message = cover_thumbnail(book, (360, 500))
                check_cancelled(cancelled)
                return [('Book Metadata', BrowserDetails(tuple(fields), cover, message))]
            if path.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'}:
                from features.images.viewer.desktop.decoding import image_thumbnail
                with self.provider.open(path) as stream:
                    data = stream.read(16 * 1024 * 1024 + 1)
                check_cancelled(cancelled)
                if len(data) > 16 * 1024 * 1024:
                    return [('Image Information', BrowserDetails(message='The image exceeds the preview memory limit.'))]
                buffer = qt.QBuffer()
                buffer.setData(qt.QByteArray(data))
                buffer.open(qt.QIODevice.OpenModeFlag.ReadOnly)
                decoder = qt.QImageReader(buffer)
                dimensions = decoder.size()
                from features.images.viewer.orientation import image_orientation
                if image_orientation(data) >= 5:
                    dimensions.transpose()
                fields = (('Width', dimensions.width()), ('Height', dimensions.height())) if dimensions.isValid() else ()
                return [('Image Information', BrowserDetails(fields, image_thumbnail(data, (360, 500))))]
            return ()

    def import_item(self, folder=False):
        from desktop.browser.moves import MoveSource
        from features.rclone.localcrypt.mapping import for_path, storage_root
        if self.file_browser.operation.busy:
            return
        selected = (qt.QFileDialog.getExistingDirectory(self, 'Move local folder into encrypted copy') if folder else
                    qt.QFileDialog.getOpenFileName(self, 'Move local file into encrypted copy')[0])
        if not selected:
            return
        path = Path(selected)
        boundary = storage_root().absolute()
        if for_path(path) or path == boundary or boundary in path.parents:
            qt.QMessageBox.warning(self, 'Move', 'Use Move to from the unlocked encrypted-copy browser for encrypted files.')
            return
        self.move_actions.start((MoveSource.local(path),), self.file_browser.navigation.directory)

    def move_item(self, path):
        from desktop.browser.moves import MoveSource
        selected = choose_destination(self, self.provider, Path(path).name, 'Move')
        if selected is None:
            return
        destination, target, release = selected
        try:
            folder, _, name = target.rpartition('/')
            self.move_actions.start((MoveSource(self.provider, self.provider.relative(path)),),
                                    destination=(destination, folder), name=name)
        finally:
            release()

    @property
    def view_title(self):
        directory = self.file_browser.navigation.directory if self.file_browser else self.item.data
        return f'🕵️ Private - {self.item.remote} · {directory.name if directory != self.item.data else "Encrypted Copy"}'

    def edit_epub_metadata(self, path):
        from features.reading.library.metadata_editor.desktop.window import MetadataWindow
        release = self.provider.acquire()
        try:
            window = MetadataWindow(path, source=self.provider)
        except Exception:
            release()
            raise
        window.destroyed.connect(release)
        from ui_toolkit.qt.documents.protection.private_views import protect_private_view
        protect_private_view(window, self.provider)
        _windows.append(window)
        window.destroyed.connect(lambda: _windows.remove(window) if window in _windows else None)
        window.show()
        return window

    def edit_metadata(self, path):
        from features.reading.comics.metadata.desktop.editor import MetadataEditor
        rows = self.file_browser.selected_rows() if self.file_browser else []
        selected = [self.provider.root / row['path'] for row in rows]
        targets = [self.provider.root / row['path'] for row in rows
                   if row['directory'] or Path(row['path']).suffix.lower() in {'.cbz', '.zip'}] if path in selected else [path]
        release = self.provider.acquire()
        try:
            window = MetadataEditor(targets, source=self.provider)
        except Exception:
            release()
            raise
        window.destroyed.connect(release)
        from ui_toolkit.qt.documents.protection.private_views import protect_private_view
        protect_private_view(window, self.provider)
        _windows.append(window)
        window.destroyed.connect(lambda: _windows.remove(window) if window in _windows else None)
        window.saved.connect(self._comic_metadata_saved)
        window.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        window.show()
        return window

    def _comic_metadata_saved(self, path):
        browser = self.file_browser
        if self.closing or browser is None or browser.preview is None:
            return
        relative = self.provider.relative(path)
        if any(row['path'] == relative for row in browser.selected_rows()):
            # Re-read metadata through the existing cancellable preview worker.
            # It coalesces batch notifications and rejects older in-flight reads.
            browser.preview.request()

    def open_document(self, path, fragment='', *, password=None):
        if self.closing or self.open_operation.busy:
            return
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix in VIDEO_EXTENSIONS:
            from features.video.playback.desktop.player import open_video_choice
            from commonUtils.runtime.resources.selection import ResourceChoice
            return open_video_choice(ResourceChoice(self.provider, self.provider.relative(path), self.provider.acquire()), self)
        from features.images.viewer.document import IMAGE_EXTENSIONS
        if suffix in IMAGE_EXTENSIONS:
            from features.images.viewer.desktop.viewer import open_image_choice
            from commonUtils.runtime.resources.selection import ResourceChoice
            return open_image_choice(ResourceChoice(self.provider, self.provider.relative(path), self.provider.acquire()), self)
        if suffix == '.rmdoc':
            from ui_toolkit.qt.documents.opening.notebooks import open_notebook_choice
            from commonUtils.runtime.resources.selection import ResourceChoice
            return open_notebook_choice(ResourceChoice(self.provider, self.provider.relative(path), self.provider.acquire()), self)
        if suffix in {'.pdf', '.epub', '.cbz', '.zip'}:
            from ui_toolkit.qt.documents.opening.readers import open_reader_choice
            from commonUtils.runtime.resources.selection import ResourceChoice
            return open_reader_choice(ResourceChoice(self.provider, self.provider.relative(path), self.provider.acquire()),
                                      self, 'pdf' if suffix == '.pdf' else 'epub' if suffix == '.epub' else 'comic', password=password)
        from commonUtils.formats.code_syntax import SOURCE_EXTENSIONS
        if suffix in SOURCE_EXTENSIONS and suffix not in {'.md', '.markdown'}:
            from ui_toolkit.qt.documents.opening.editors import open_editor_choice
            from commonUtils.runtime.resources.selection import ResourceChoice
            open_editor_choice(ResourceChoice(self.provider, self.provider.relative(path), self.provider.acquire()), self)
            return
        self.pending_document = (path, fragment, password)
        self.pending_markdown_edit = bool(qt.QApplication.keyboardModifiers() & qt.Qt.KeyboardModifier.AltModifier)
        if suffix in {'.md', '.markdown'}:
            callback = lambda report, cancelled: ('markdown', prepare_markdown(self.provider, path))
        else:
            qt.QMessageBox.information(self, 'Private file', 'This browser opens notebooks, PDF, text/source files, Markdown, EPUB and comic ZIP/CBZ files.')
            return
        def open_private(report, cancelled):
            with self.provider.operation(cancelled):
                return callback(report, cancelled)
        self.open_operation.start(open_private, message='Opening private document…')

    def _opened(self, result, error):
        resources = result[1][1] if result is not None and result[0] == 'markdown' else None
        failure = None
        try:
            if self.closing or self.open_operation.cancelled.is_set():
                self.idle.emit()
                return
            path, fragment, password = self.pending_document
            if error or result is None:
                from services.documents.zip_passwords import is_password_error
                if is_password_error(error):
                    from ui_toolkit.qt.documents.archive_password import ask_password
                    password = ask_password(path, error, self, source=self.provider)
                    if password:
                        self.open_document(path, fragment, password=password)
                return
            kind, payload = result
            if kind == 'markdown':
                data, resources = payload
                storage = MarkdownStorage(self.provider, path, data, resources, self._open_link)
                release = self.provider.acquire()
                try:
                    window = PrivateMarkdownWindow(path, storage, edit=self.pending_markdown_edit)
                except Exception:
                    release()
                    raise
                resources = None  # The window now owns the prepared media through storage.
                window.destroyed.connect(release)
                if fragment:
                    window.viewer.browser.scrollToAnchor(fragment)
                _windows.append(window)
                window.destroyed.connect(lambda: _windows.remove(window) if window in _windows else None)
                show_document(window)
            self.open_operation.hide()
        except BaseException as caught:
            failure = caught
            raise
        finally:
            # A discarded or failed handoff must retire its retained media.
            try:
                getattr(resources, 'close', lambda: None)()
            except Exception as cleanup_error:
                if failure is not None:
                    raise failure from cleanup_error
                raise

    def _open_link(self, path, fragment=''):
        if self.closing:
            browser = open_browser(self.item)
            if browser is not None:
                browser.open_document(path, fragment)
        else:
            self.open_document(path, fragment)

    def _close_tab(self):
        parent = self.parentWidget()
        (parent if isinstance(parent, qt.QDockWidget) else self).close()

    def prepare_close(self):
        from commonUtils.ui.resources.picker import resource_tasks_pending
        if resource_tasks_pending(self):
            return False
        self.closing = True
        self.open_operation.request_cancel()
        browser_busy = self.file_browser.stop() if self.file_browser else False
        move_actions = getattr(self, 'move_actions', None)
        if move_actions is not None:
            move_actions.clear_private_cut()
        move_busy = move_actions is not None and move_actions.stop()
        browser_export = getattr(self, 'browser_export', None)
        export_busy = browser_export is not None and browser_export.stop()
        ready = not (browser_busy or self.open_operation.busy or move_busy or export_busy)
        if ready and self.provider is not None:
            self._thumbnail_passwords.clear()
            self._release_provider()
        return ready

    def closeEvent(self, event):
        if self.prepare_close():
            event.accept()
        else:
            event.ignore()


def open_browser(item, parent=None):
    binary = executable.ensure_rclone()
    if binary is None:
        return None
    if not ensure_session(item.context, package=item.package, parent=parent):
        return None
    window = CryptBrowserView(item, parent)
    window.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
    window.resize(1100, 750)
    window.setWindowTitle(f'🕵️ Private - File Browser — {item.remote}')
    window.title_changed.connect(lambda title: window.setWindowTitle(f'🕵️ Private - File Browser — {title.removeprefix("🕵️ Private - ")}'))
    _windows.append(window)
    window.destroyed.connect(lambda: _windows.remove(window) if window in _windows else None)
    window.show()
    return window
