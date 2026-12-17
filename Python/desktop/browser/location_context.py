"""Desktop storage identity shared by document tabs and browser location rows."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from pathlib import Path

from commonUtils.ui import pyside as qt


@dataclass(frozen=True)
class LocationContext:
    storage: str
    name: str = ''
    unlocked: bool = False
    session_only: bool = False
    locked: bool = False
    network: bool = False
    source_label: str = ''

    @property
    def suffix(self):
        return f'[{self.storage}: {self.name}]'

    @property
    def status(self):
        parts = [self.source_label or ('Cloud' if self.storage == 'Remote' else 'Network' if self.network else 'Local')]
        if self.locked:
            parts.append('Locked')
        elif self.unlocked:
            parts.append('Unlocked')
        if self.name:
            parts.append(self.name)
        if self.session_only:
            parts.append('🕵️ Session-Only')
        return ' · '.join(parts)


class LocationCatalog(qt.QObject):
    changed = qt.Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.roots = ()
        self._local_root = None

    def publish(self, sources):
        from desktop.pages.workspaces.source_categories import local_entries
        self.roots = tuple((entry.local.path, entry.name) for entry in local_entries(sources))
        self.changed.emit()

    def local(self, path):
        path = Path(path).absolute()
        matches = [(Path(root).absolute(), name) for root, name in self.roots
                   if path == Path(root).absolute() or Path(root).absolute() in path.parents]
        if matches:
            return LocationContext('Local', max(matches, key=lambda item: len(item[0].parts))[1])
        if self._local_root is None:
            import config
            self._local_root = Path(config.LogisticsConfig(create_resources=False).path_remote_local).absolute()
        try:
            relative = path.relative_to(self._local_root)
        except ValueError:
            return LocationContext('Local')
        return LocationContext('Local', relative.parts[0] if relative.parts else '')


def location_catalog():
    app = qt.QApplication.instance()
    if not hasattr(app, '_logistics_location_catalog'):
        app._logistics_location_catalog = LocationCatalog(app)
    return app._logistics_location_catalog


def location_context(path, provider=None):
    if provider is not None:
        connection = getattr(provider, 'connection', None)
        if connection is not None:
            return LocationContext('Local', connection.remote, unlocked=True, session_only=True)
        if getattr(provider, 'remote_storage', False):
            # Buffer privacy is independent of credential persistence.
            return LocationContext('Remote', provider.remote,
                unlocked=bool(getattr(provider, 'encrypted', False)),
                session_only=bool(getattr(provider, 'session_only', False)),
                source_label=getattr(provider, 'storage_label', 'Cloud'))
    return location_catalog().local(path)


def document_location(window):
    """Read the active identity, including Save As and adjacent reader navigation."""
    guard = getattr(window, '_private_view_guard', None)
    if guard is not None and guard.locked:
        return None, None
    current = getattr(window, 'current', None)
    if current is not None and getattr(current, 'path', None):
        return current.path, getattr(window, 'document_provider', None) or getattr(current, 'source', None)
    choice = getattr(window, 'choice', None)
    if choice is not None:
        return choice.provider.root / choice.path, choice.provider
    viewer = getattr(window, 'viewer', None)
    if viewer is not None and getattr(viewer, 'current_path', None):
        return viewer.current_path, (getattr(window, 'document_provider', None)
                                     or getattr(getattr(viewer, 'storage', None), 'provider', None))
    book = getattr(getattr(window, 'reader', None), 'book', None)
    if book is not None:
        return book.path, book.source
    pages = getattr(window, 'pages', None)
    if pages is not None:
        return pages.path, getattr(pages.document, 'source', None)
    path = (getattr(window, 'document_resource_path', None) or window.windowFilePath()
            or getattr(getattr(window, 'editor', None), 'path', None))
    return path, getattr(window, 'document_provider', None)


def document_title(window, original=None, *, include_modified=True):
    container_title = getattr(window, 'document_container_title', None)
    if container_title:
        return container_title
    original = window.windowTitle() if original is None else original
    path, provider = document_location(window)
    if not path:
        return original.removesuffix(' *') if not include_modified else original
    context = location_context(path, provider)
    modified = ' *' if include_modified and document_modified(window, original) else ''
    suffix = (f' {context.suffix}' if context.name and context.storage != 'Remote'
              and not context.session_only else '')
    return f'{Path(path).name}{modified}{suffix}'


def document_modified(window, title=None):
    title = window.windowTitle() if title is None else title
    return window.isWindowModified() or title.endswith(' *') or ' * — ' in title


def tab_location(path, provider=None):
    """Use a provider-relative identity for protected and remote resources."""
    if provider is None or not (getattr(provider, 'private', False) or getattr(provider, 'remote_storage', False)):
        return str(path)
    relative = getattr(provider, 'relative', None)
    try:
        return str(relative(path)) if relative is not None else ''
    except (OSError, TypeError, ValueError):
        return ''


class BrowserLocationRow(qt.QWidget):
    """A browser's safe storage identity and state, shown as its tab tooltip.

    Desktop browsers never spend a line on storage. Inside a workspace tab the
    status is the tab's hover tooltip. Elsewhere (such as the Workspaces page) it
    is a compact badge at the start of the path row: the storage icon, plus 🕵️ for
    session-only access, with the full status as the badge tooltip.
    """
    def __init__(self, browser, provider=None):
        super().__init__(browser)
        self.browser, self.provider = browser, provider
        row = qt.QHBoxLayout(self)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(2)
        self.icon = qt.QLabel()
        self.label = qt.QLabel()
        self.label.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.label.hide()
        self.session_mark = qt.QLabel('🕵️')
        self.session_mark.hide()
        row.addWidget(self.icon)
        row.addWidget(self.session_mark)
        row.addWidget(self.label)
        controls = getattr(browser, 'workspace_controls', None)
        if controls is not None:
            controls.insertWidget(0, self)
        self.hide()
        browser.installEventFilter(self)
        signal = getattr(browser, 'directory_changed', None)
        if signal is None:
            signal = browser.views.directory_changed
        signal.connect(self.refresh)
        location_catalog().changed.connect(self.refresh)
        self.refresh()

    def _in_tab(self):
        widget = self.browser
        while widget is not None:
            if isinstance(widget, qt.QDockWidget):
                return True
            widget = widget.parentWidget()
        return False

    def eventFilter(self, watched, event):
        if watched is self.browser and event.type() in (qt.QEvent.Type.Show, qt.QEvent.Type.ParentChange):
            self._sync_badge()
        return False

    def _sync_badge(self):
        self.setVisible(bool(self.property('workspace_tab_tooltip')) and not self._in_tab()
                        and self.parentWidget() is not None and self.parentWidget().layout() is not None)

    def refresh(self, *_):
        if self.browser.navigation.directory is None:
            self.setProperty('workspace_tab_tooltip', None)
            self._sync_badge()
            return
        context = location_context(self.browser.navigation.directory, self.provider)
        if self.provider is not None and getattr(self.provider, 'private', False):
            from features.rclone.credentials import application_session as session
            locked = (getattr(self.provider, 'closed', False)
                      or session.credentials(self.provider.context) is None)
            if locked:
                context = LocationContext(context.storage, locked=True, session_only=context.session_only,
                                          source_label=context.source_label)
        if self.provider is None:
            from commonUtils.filesystem.network import is_network_location
            if is_network_location(self.browser.navigation.directory):
                context = LocationContext('Local', context.name, network=True)
        from desktop.pages.workspaces.icons import folder_icon
        icon = folder_icon(self, 'locked' if context.locked else 'unlocked' if context.unlocked else
                           'cloud' if context.storage == 'Remote' else None)
        self.icon.setPixmap(icon.pixmap(20, 20))
        self.label.setText(context.status)
        self.setAccessibleName('Storage location: ' + context.status)
        self.setToolTip(context.status + (' · Read-only' if context.storage == 'Remote' else ''))
        self.session_mark.setVisible(context.session_only)
        identity = '' if context.locked else tab_location(self.browser.navigation.directory, self.provider)
        self.setProperty('workspace_tab_tooltip', '\n'.join(filter(None, (identity, self.toolTip()))))
        self._sync_badge()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == qt.QEvent.Type.PaletteChange and hasattr(self, 'label'):
            self.refresh()


def install_browser_location(browser, provider=None):
    if provider is not None and hasattr(browser, 'renamed'):
        def relocated(source, destination):
            from desktop.documents.catalog import relocate
            try:
                relocate(provider, source, destination)
            except (OSError, ValueError, PermissionError):
                qt.QMessageBox.warning(browser, 'Rename', 'Files changed; some saved references could not be updated.')
        browser.renamed.connect(relocated)
    row = BrowserLocationRow(browser, provider)
    browser.storage_location = row
    return row


class DocumentLocationRow(qt.QWidget):
    """Storage identity for a desktop document, shown as its tab tooltip.

    Desktop tabs keep the document's chrome free of storage rows; hovering the tab
    shows this text instead. Mobile keeps its own visible location row.
    """
    def __init__(self, window, parent):
        super().__init__(parent)
        self.document = window
        self.text = ''
        row = qt.QHBoxLayout(self)
        row.setContentsMargins(6, 0, 6, 0)
        row.setSpacing(6)
        self.icon, self.label = qt.QLabel(), qt.QLabel()
        self.label.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        row.addWidget(self.icon)
        row.addWidget(self.label, 1)
        self.hide()
        # Favourites live in the document's File menu (see install_favourite_menu).
        self.refresh()

    def refresh(self):
        path, provider = document_location(self.document)
        if not path:
            self.text = ''
            self.label.clear()
            return
        context = location_context(path, provider)
        from services.documents.storage import document_writable
        readonly = (getattr(self.document, 'document_read_only', False)
                    or not document_writable(provider))
        if getattr(self.document, 'document_editor_id', None) != 'text':
            readonly = readonly or getattr(self.document, 'read_only', False)
        from desktop.pages.workspaces.icons import folder_icon
        icon = folder_icon(self, 'unlocked' if context.unlocked else
                           'cloud' if context.storage == 'Remote' else None)
        self.icon.setPixmap(icon.pixmap(20, 20))
        text = context.status + (' · (Read-Only)' if readonly else '')
        self.text = text
        self.label.setText(text)
        self.setAccessibleName('Storage location: ' + text)
        self.setToolTip(text)
