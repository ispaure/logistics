"""Desktop favourites/recent projection and credential-aware resource reopening."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from types import SimpleNamespace
from commonUtils.ui import pyside as qt
from commonUtils.filesystem.storage import cache_directory
from services.documents.catalog import DocumentCatalog
from services.documents.credential_state import DesktopCredentialCipher


class _CatalogSignals(qt.QObject):
    favourites_changed = qt.Signal()


signals = _CatalogSignals()


def catalog(*, recent=False):
    return DocumentCatalog(cache_directory(create=False), recent=recent)


def unlocked_ciphers():
    from features.rclone import session
    result, seen = [], set()
    for context in session.paths():
        cipher = DesktopCredentialCipher(SimpleNamespace(context=context))
        try:
            identity = cipher.identity
        except PermissionError:
            continue
        if identity not in seen:
            result.append(cipher)
            seen.add(identity)
    return result


def source_reference(path, provider=None):
    path = Path(path)
    cipher = None
    if provider is None or not getattr(provider, 'private', False):
        source = dict(type='local', path=str(path.resolve()))
    elif getattr(provider, 'connection', None) is not None:
        item = provider.connection
        source = dict(type='crypt', package=str(item.package), root=str(item.root),
                      remote=item.remote, path=provider.relative(path))
    elif getattr(provider, 'remote_storage', False):
        source = dict(type='remote', config=str(provider.config_path), remote=provider.remote,
                      path=provider.relative(path))
    else:
        raise ValueError('This document has no reusable storage reference.')
    if provider is not None and getattr(provider, 'session_only', False):
        cipher = DesktopCredentialCipher(provider)
        cipher.identity  # Fail closed before any plaintext write.
    return source, cipher


def reference(window):
    from .location_context import document_location
    path, provider = document_location(window)
    if not path:
        raise ValueError('Save or open a file before adding it to favourites.')
    path = Path(path)
    source, cipher = source_reference(path, provider)
    opener = dict(editor=getattr(window, 'document_editor_id', '') or path.suffix.lower())
    from features.notes_library.ui.notes_library import NotesLibraryWindow
    if isinstance(window, NotesLibraryWindow):
        opener = dict(editor='notes', root=str((provider.root / window.library.root).resolve())
                      if source['type'] == 'local' else window.library.root)
    return source, path.name, opener, cipher


def relocate(provider, source, destination, *, deleted=None):
    origin = source_reference(provider.root / (deleted or source), provider)
    target = (None if deleted is not None else
              source_reference(provider.root / destination, provider)[0])
    relocate_reference(origin, target)


def relocate_reference(origin, target=None):
    source, cipher = origin
    errors = []
    for recent in (False, True):
        try:
            catalog(recent=recent).relocate(source, target, cipher=cipher)
        except (OSError, ValueError, PermissionError) as error:
            errors.append(error)
    if errors:
        raise errors[0]


def remember(window, *, favourite=False):
    source, title, opener, cipher = reference(window)
    from services.documents.help_history import is_documentation
    if not favourite and is_documentation(source):
        return
    catalog(recent=not favourite).remember(source, title, opener, favourite=favourite, cipher=cipher)
    if favourite:
        signals.favourites_changed.emit()


def favourite(window):
    try:
        remember(window, favourite=True)
    except (OSError, ValueError, PermissionError) as error:
        qt.QMessageBox.warning(window, 'Add to Favourites', str(error))


def window_favourite(window):
    """Return whether the open document is a favourite, or None when it has no saved reference."""
    try:
        source, _title, opener, cipher = reference(window)
        return catalog().is_favourite(source, opener, cipher=cipher)
    except (OSError, ValueError, PermissionError):
        return None


def change_window_favourite(window):
    """Add the open document with its viewer/editor context, or remove an existing favourite."""
    if not window_favourite(window):
        favourite(window)
        return
    try:
        source, _title, opener, cipher = reference(window)
        store = catalog()
        store.remove(store.favourite_id(source, opener, cipher=cipher), cipher=cipher)
        signals.favourites_changed.emit()
    except (OSError, ValueError, PermissionError) as error:
        qt.QMessageBox.warning(window, 'Remove from Favourites', str(error))


def install_favourite_menu(window):
    """Place the favourite toggle in the viewer/editor's own File menu.

    Desktop favourites are created only from an open document so the saved
    opener records the context (for example a Notes library) to reopen it in.
    """
    if not isinstance(window, qt.QMainWindow) or hasattr(window, 'favourite_button'):
        return None
    bar = window.menuBar()
    menu = next((action.menu() for action in bar.actions()
                 if action.menu() is not None and action.text().replace('&', '') == 'File'), None)
    if menu is None:
        from .location_context import document_location
        if not getattr(window, 'document_editor_id', None) and not document_location(window)[0]:
            return None
        menu = qt.QMenu('File', bar)
        first = next(iter(bar.actions()), None)
        bar.insertMenu(first, menu) if first is not None else bar.addMenu(menu)
    action = qt.QAction('Add to Favourites', menu)
    action.triggered.connect(lambda checked=False: change_window_favourite(window))
    close = next((item for item in menu.actions() if item.text().replace('&', '').startswith('Close')), None)
    if close is not None:
        index = menu.actions().index(close)
        previous = menu.actions()[index - 1] if index else None
        # Keep the favourite with the document actions, above Close's group.
        menu.insertAction(previous if previous is not None and previous.isSeparator() else close, action)
    else:
        if menu.actions():
            menu.addSeparator()
        menu.addAction(action)

    def update():
        state = window_favourite(window)
        action.setEnabled(state is not None)
        action.setText('Remove from Favourites' if state else 'Add to Favourites')

    menu.aboutToShow.connect(update)
    update()
    window.favourite_action = action
    return action


def add_resource_menu(parent, menu, item):
    """Offer the drag handoff for browser rows; favourites are added from open documents."""
    from .browser_export import offer_local_file
    from services.documents.storage import DocumentPolicy
    if DocumentPolicy.for_provider(item.provider).persistent:
        menu.addAction('Drag File to App…', lambda: offer_local_file(parent, item))


def provider_for(source):
    from commonUtils.runtime.resources.local import LocalFiles
    if source['type'] == 'local':
        path = Path(source['path'])
        return LocalFiles(path.parent), path.name
    from features.rclone.desktop_service import service
    if source['type'] == 'crypt':
        from features.rclone.localcrypt.mapping import Connection
        return service.localcrypt.open(Connection(Path(source['package']), source['remote'], Path(source['root']))), source['path']
    if source['type'] == 'remote':
        from features.rclone.remote_access import DesktopRemoteLocation
        return service.remotes.open(DesktopRemoteLocation(Path(source['config']), source['remote'])), source['path']
    raise ValueError('Unknown document source.')


def open_resource(provider, path, parent=None, *, editor=''):
    from commonUtils.runtime.resources.selection import ResourceChoice
    release = provider.acquire() if hasattr(provider, 'acquire') else lambda: None
    choice = ResourceChoice(provider, path, release)
    suffix = Path(path).suffix.lower()
    try:
        if suffix in {'.pdf', '.epub', '.cbz', '.zip'}:
            from services.documents.ui.readers import open_reader_choice
            return open_reader_choice(choice, parent, 'pdf' if suffix == '.pdf' else 'epub' if suffix == '.epub' else 'comic')
        if suffix == '.rmdoc':
            from services.documents.ui.notebooks import open_notebook_choice
            return open_notebook_choice(choice, parent)
        from features.video.formats import VIDEO_EXTENSIONS
        if suffix in VIDEO_EXTENSIONS:
            from features.video.ui.player import open_video_choice
            return open_video_choice(choice, parent)
        from features.images.document import IMAGE_EXTENSIONS
        if suffix in IMAGE_EXTENSIONS:
            from features.images.ui.viewer import open_image_choice
            return open_image_choice(choice, parent)
        if editor != 'text' and _opens_standalone(provider, suffix):
            from features.notes_library.ui.standalone_document import open_standalone_document
            return open_standalone_document(choice, parent)
        from services.documents.ui.editors import open_editor_choice
        return open_editor_choice(choice, parent, markdown=editor != 'text' and suffix in {'.md', '.markdown'}, edit=False)
    except BaseException:
        choice.close()
        raise


def _opens_standalone(provider, suffix):
    """Canvas, Better Canvas and base files open in their structured editor."""
    from features.application import registry
    from features.notes_library.notes import STANDALONE, local_library
    return (suffix in STANDALONE and registry.is_feature_enabled('notes_library')
            and local_library(provider))


def reopen(row, parent=None):
    try:
        if row['opener'].get('editor') == 'notes':
            from features.notes_library.ui.notes_library import open_notes
            if row['source']['type'] == 'local':
                from commonUtils.runtime.resources.local import LocalFiles
                library_root = Path(row['opener']['root'])
                factory = lambda: LocalFiles(library_root)
                path = Path(row['source']['path']).relative_to(library_root).as_posix()
                root = ''
            else:
                root = row['opener']['root']
                path = row['source']['path']
                factory = lambda: provider_for(row['source'])[0]
            window = open_notes(factory, row['title'], root=root)
            if window is None:
                return None
            def ready():
                if window.library is not None and not window.progress.busy:
                    window.idle.disconnect(ready)
                    window.open_note(path)
            if window.library is not None and not window.progress.busy:
                window.open_note(path)
            else:
                window.idle.connect(ready)
            return window
        provider, path = provider_for(row['source'])
        return open_resource(provider, path, parent, editor=row['opener'].get('editor', ''))
    except (OSError, ValueError, PermissionError) as error:
        qt.QMessageBox.warning(parent, 'Open document', str(error))


def populate(layout, parent, *, recent=False):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().hide()
            item.widget().deleteLater()
    try:
        store = catalog(recent=recent)
        rows = store.entries('recent' if recent else 'favourites', ciphers=unlocked_ciphers(), strict=False)
        if recent:
            from services.documents.help_history import is_documentation
            rows = [row for row in rows if not is_documentation(row['source'])]
    except (OSError, ValueError, PermissionError):
        rows = []
    title = qt.QLabel('Recent' if recent else 'Favourites')
    title.setObjectName('sectionTitle')
    layout.addWidget(title)
    if 'store' in locals() and store.errors:
        layout.addWidget(qt.QLabel(store.errors[0]))
    if not rows:
        layout.addWidget(qt.QLabel('No recent files.' if recent else 'No favourite files.'))
    for row in rows:
        container = qt.QWidget()
        line = qt.QHBoxLayout(container)
        line.setContentsMargins(0, 0, 0, 0)
        button = qt.QPushButton(row['title'])
        button.setSizePolicy(qt.QSizePolicy.Policy.Ignored, qt.QSizePolicy.Policy.Fixed)
        button.setToolTip(row['title'])
        button.clicked.connect(lambda checked=False, row=row: reopen(row, parent))
        line.addWidget(button, 1)
        # Desktop rows use the file name's context menu rather than a row button.
        button.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
        button.customContextMenuRequested.connect(
            lambda position, button=button, row=row: _show_row_menu(parent, button, row, position, recent=recent))
        if not recent:
            remove = qt.QToolButton()
            remove.setText('×')
            remove.setAccessibleName('Remove favourite ' + row['title'])
            remove.clicked.connect(lambda checked=False, row=row: _forget(parent, row))
            line.addWidget(remove)
        layout.addWidget(container)


def _row_cipher(row, field):
    return next((value for value in unlocked_ciphers()
                 if any(item['id'] == row['id']
                        for item in catalog(recent=field == 'recent').read(value)[field])), None)


def _forget(parent, row, *, recent=False):
    """Remove a listed favourite, or the favourite matching a Recent row."""
    try:
        if recent:
            cipher = _row_cipher(row, 'recent')
            store = catalog()
            store.remove(store.favourite_id(row['source'], row['opener'], cipher=cipher), cipher=cipher)
        else:
            catalog().remove(row['id'], cipher=_row_cipher(row, 'favourites'))
        signals.favourites_changed.emit()
    except (OSError, ValueError, PermissionError) as error:
        qt.QMessageBox.warning(parent, 'Remove from Favourites', str(error))


def catalog_row_menu(parent, row, *, recent, owner=None):
    """Right-click options for a main-page Recent/Favourites row.

    Rows never add favourites: only an open viewer/editor knows the context
    the file should reopen in.
    """
    menu = qt.QMenu(owner or parent)
    menu.addAction('Open', lambda: reopen(row, parent))
    if recent:
        try:
            favourite_row = catalog().is_favourite(row['source'], row['opener'],
                                                   cipher=_row_cipher(row, 'recent'))
        except (OSError, ValueError, PermissionError):
            favourite_row = False
    else:
        favourite_row = True
    if favourite_row:
        menu.addAction('Remove from Favourites', lambda: _forget(parent, row, recent=recent))
    return menu


def _show_row_menu(parent, button, row, position, *, recent):
    menu = catalog_row_menu(parent, row, recent=recent, owner=button)
    menu.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
    button.row_menu = menu
    menu.popup(button.mapToGlobal(position))
