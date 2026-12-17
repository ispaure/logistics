"""Logistics Open/Save browser catalog and private document handoffs."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.ui import pyside as qt
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.selection import ResourceChoice
from commonUtils.runtime.platform import get_os, OS
from commonUtils.ui.resources.picker import choose_resource, ResourceTaskDialog
from ui_toolkit.qt.prompts import show_error

_windows = []


def favourite_document(window):
    """Project a document into the desktop's credential-aware favourites list."""
    from desktop.documents.catalog import remember
    remember(window, favourite=True)


def open_document_resource(provider, path, parent=None):
    """Use the desktop's format dispatcher while retaining the supplied provider."""
    from desktop.documents.catalog import open_resource
    return open_resource(provider, path, parent)


def local_document_choice(path):
    path = Path(path)
    return ResourceChoice(LocalFiles(path.parent), path.name, lambda: None)


def choose_editor_resource(parent, mode, provider=None, name='', *, markdown=False, extensions=None, directory=None):
    from features.rclone.localcrypt.mapping import connections
    from features.rclone.composition.desktop_service import service
    from features.rclone.localcrypt.desktop.views import ensure_session
    from features.rclone.localcrypt.storage_locations import install_local_storage_policy
    install_local_storage_policy()
    locations = []
    if provider is not None:
        locations.append(('Current storage', lambda: (provider, provider.acquire() if hasattr(provider, 'acquire') else lambda: None)))
    local_root = Path.home().anchor
    locations.append(('Local files', lambda: (LocalFiles(local_root), lambda: None)))
    if get_os() is OS.WIN:
        for letter in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
            drive = Path(letter + ':/')
            if drive.exists() and str(drive) != local_root:
                locations.append((str(drive), lambda drive=drive: (LocalFiles(drive), lambda: None)))
    from feature_registry.application import registry
    from collections import Counter
    from services.folders.labels import encrypted_copy_label
    from ui_toolkit.qt.workspace_visibility import workspace_visibility
    copies = connections() if registry.is_feature_enabled('rclone') else ()
    # Storages follow Settings → Workspaces → Show Legacy like every other location list.
    copies = workspace_visibility().filter(copies, workspace=lambda item: item.remote,
                                           credential=lambda item: item.package)
    counts = Counter(item.remote for item in copies)
    for item in copies:
        if item == getattr(provider, 'connection', None):
            continue
        def factory(item=item):
            if not ensure_session(item.context, package=item.package, parent=parent):
                raise ValueError('Unlock this storage to browse it.')
            backend = service.localcrypt.open(item)
            try:
                return backend, backend.acquire()
            except BaseException:
                backend.close()
                raise
        label = item.remote if counts[item.remote] == 1 else f'{item.remote} · {item.package.name}'
        locations.append((encrypted_copy_label(label), factory))
    if directory is None:
        directory = '' if provider else Path.home().relative_to(local_root).as_posix()
    return choose_resource(locations, parent=parent, mode=mode, name=name,
                           extensions=extensions if extensions is not None else (('.md', '.markdown') if markdown else ()), directory=directory)


def retain(window):
    from commonUtils.ui.document_host import close_document, host_keeps_document, show_document
    if window not in _windows:
        _windows.append(window)
        window.destroyed.connect(lambda: _windows.remove(window) if window in _windows else None)
    if show_document(window) is None:
        if not host_keeps_document(window):
            close_document(window)
        return None
    return window


def make_private_editor(choice, session, *, markdown=False, edit=True):
    if markdown:
        from ui_toolkit.qt.documents.markdown.window import MarkdownStorage, PrivateMarkdownWindow
        def open_link(path, fragment=''):
            linked = ResourceChoice(choice.provider, choice.provider.relative(path),
                                    choice.provider.acquire() if hasattr(choice.provider, 'acquire') else lambda: None)
            open_editor_choice(linked, window, markdown=True, edit=False)
        storage = MarkdownStorage(choice.provider, choice.provider.root / choice.path, session.text.data,
                                  getattr(session, 'resources', {}), open_link)
        window = PrivateMarkdownWindow(storage.path, storage, edit=edit)
        window.destroyed.connect(choice.close)
    else:
        from ui_toolkit.qt.documents.reading_position.resource_text import ResourceTextReader
        window = ResourceTextReader(choice, session, choose_editor_resource, open_editor_choice)
    from ui_toolkit.qt.documents.protection.private_views import protect_private_view
    protect_private_view(window, choice.provider)
    return retain(window)


def open_editor_choice(choice, parent=None, *, markdown=False, fragment='', edit=True):
    """Load on a worker without putting a decrypted buffer in a persistent editor."""
    edit = bool(edit or qt.QApplication.keyboardModifiers() & qt.Qt.KeyboardModifier.AltModifier)
    from commonUtils.ui.document_host import document_creation_scope
    scope = document_creation_scope(parent)
    # The application close coordinator retains this worker if a detached
    # launch window disappears while the provider is reading.
    host = getattr(parent, 'document_service_owner', None)
    loading = ResourceTaskDialog(host.window() if host is not None else parent, 'Opening document')
    progress = loading.operation
    def completed(session, error):
        with scope as available:
            finish(session, error, available)

    def finish(session, error, available):
        try:
            if available is False or progress.cancelled.is_set():
                getattr(getattr(session, 'resources', None), 'close', lambda: None)()
                choice.close()
            elif error:
                choice.close()
                show_error(loading, 'Open', error)
            else:
                window = make_private_editor(choice, session, markdown=markdown, edit=edit)
                if window is not None and markdown and fragment:
                    window.viewer.browser.scrollToAnchor(fragment)
        except Exception as error:
            getattr(getattr(session, 'resources', None), 'close', lambda: None)()
            choice.close()
            show_error(loading, 'Open', str(error))
        finally:
            loading.accept()
            loading.deleteLater()
    progress.completed.connect(completed)
    loading.show()
    progress.start(lambda report, cancelled: prepare_editor(choice, markdown=markdown, cancelled=cancelled),
                   message='Opening session-only document…')
    return loading


from services.documents.preparation import prepare_editor


def markdown_action(viewer, mode):
    owner = getattr(viewer, "document_window", viewer.window())
    choice = choose_editor_resource(owner, mode, name=viewer.current_path.name if viewer.current_path else 'document.md', markdown=True)
    if not choice:
        return False
    if mode == 'open':
        if getattr(choice.provider, 'private', False):
            open_editor_choice(choice, owner, markdown=True)
            return False
        path = choice.provider.root / choice.path
        choice.close()
        return viewer.open_document(path)
    if not getattr(choice.provider, 'private', False):
        path = choice.provider.root / choice.path
        choice.close()
        return viewer.save_document(path)
    try:
        data = viewer.capture_save()
    except Exception as error:
        choice.close()
        show_error(owner, 'Save As', str(error))
        return False
    def completed():
        viewer.editor.document().setModified(False)
        viewer.formatted_editor.document().setModified(False)
        viewer.new_document()
        from commonUtils.ui.document_host import close_document
        close_document(owner)
    return publish_handoff(choice, data, owner, markdown=True, completed=completed)


def publish_handoff(choice, data, parent, *, markdown=False, completed=lambda: None, before=lambda: None):
    from services.documents.storage import DocumentResource
    dialog = ResourceTaskDialog(parent, 'Save As')
    operation = dialog.operation
    parent.setEnabled(False)
    def work(report, cancelled):
        before()
        def reopen():
            session = prepare_editor(choice, markdown=markdown)
            if session.text.data != data:
                raise ValueError('Saved document changed.')
            return session
        return DocumentResource.publish(choice.provider, choice.path, data, max_bytes=16 * 1024 * 1024,
            cancelled=cancelled, after_publish=lambda revision: reopen())
    from commonUtils.ui.document_host import document_creation_scope
    scope = document_creation_scope(parent)
    def done(session, error):
        with scope as available:
            finish(session, error, available)

    def finish(session, error, available):
        parent.setEnabled(True)
        transferred = False
        try:
            if available is False:
                getattr(getattr(session, 'resources', None), 'close', lambda: None)()
                choice.close()
                return
            if error:
                choice.close()
                show_error(parent, 'Save As', error)
            else:
                window = make_private_editor(choice, session, markdown=markdown)
                transferred = True
                if window is not None:
                    completed()
        except Exception as error:
            if not transferred:
                choice.close()
            show_error(parent, 'Save As', str(error))
        finally:
            dialog.accept()
            dialog.deleteLater()
    operation.completed.connect(done)
    dialog.show()
    operation.start(work, message='Saving verified copy…')
    return True


def open_linked_text(path, parent=None):
    from features.text_editor.documents.desktop.service import editor_service
    return editor_service().open(path)


def install_editor_dialogs():
    from features.rclone.localcrypt.storage_locations import install_local_storage_policy
    install_local_storage_policy()
    app = qt.QApplication.instance()
    if app:
        app._commonutils_markdown_resource_action = markdown_action
        app._commonutils_open_text_file = open_linked_text


def open_text_choice(choice, parent, ordinary_open):
    """Keep ordinary desktop recovery/encoding in its existing host adapter."""
    from services.documents.storage import DocumentPolicy
    if not DocumentPolicy.for_provider(choice.provider).persistent:
        return open_editor_choice(choice, parent)
    path = choice.provider.root / choice.path
    choice.close()
    return ordinary_open(path)


def text_save_choice(choice, parent, document, *, after=None):
    """Resolve the storage/recovery handoff outside the text editor feature."""
    from services.documents.storage import DocumentPolicy
    if DocumentPolicy.for_provider(choice.provider).persistent:
        path = choice.provider.root / choice.path
        choice.close()
        return path, False
    try:
        data = document.contents()
        scrub = parent.service.session.privatize(document)
    except Exception as error:
        choice.close()
        parent.show_error(str(error))
        return None, False
    def handed_off():
        document.replace(document.snapshot)
        from commonUtils.ui.document_host import close_document
        close_document(parent)
        if after:
            after()
    return None, publish_handoff(choice, data, parent, completed=handed_off, before=scrub)
