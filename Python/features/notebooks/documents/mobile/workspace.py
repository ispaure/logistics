"""Notebook documents in the shared mobile workspace, history and saved list.

Application services come from ``app.notebook_host``, composed by the mobile app."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import choose as prompt_choose, message as prompt_message

from pathlib import Path
from contextlib import ExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING
import sys

if TYPE_CHECKING:
    from ..storage import NotebookDocument

from ..recovery import Repository
from ...mobile.panel import NotebookPanel
from ...ink.mobile.viewport import is_boox


def repository(app):
    return Repository(Path(app.private_root) / 'notebooks')


def panels(app):
    return app.__dict__.setdefault('_notebook_views', {})


def refresh_notebook_previews(app):
    app.notebook_host.refresh_thumbnails()


def _read_large_local_notebook(resource, cache):
    from features.notebooks.documents.notebook import Notebook
    from features.notebooks.documents.storage import NotebookDocument

    before = resource.check()['revision']
    with resource.provider.open(resource.path) as stream:
        book = Notebook.read_large_pdf(stream, cache)
    try:
        if resource.check()['revision'] != before:
            raise ValueError('The document changed while opening; reopen it.')
        resource.revision = before
        return NotebookDocument(book, resource=resource)
    except BaseException:
        book.close_large_pdf()
        raise


@dataclass(frozen=True)
class _PreparedNotebook:
    """Own the worker result until the UI accepts it or abandons the open."""
    document: 'NotebookDocument'
    progress: tuple

    def close(self):
        try:
            owner, _ = self.progress
            if owner is not None:
                owner.retire()
        finally:
            self.document.close()


def _read_with_recovery(resource, recovery, key, binding):
    """A dirty draft wins. A changed or missing source must not receive its edits."""
    from ..notebook import Notebook

    try:
        data = resource.read(track_local_content=True)
        book = Notebook.read(data)
    except (OSError, ValueError):
        if recovery is None or key is None or (binding and not binding.get('dirty')):
            raise
        draft = recovery.open(key)
        resource.close()
        return draft, None, None

    if key is None or recovery is None:
        return book, resource, data
    draft = recovery.open(key)
    if binding is None:
        return draft, resource, data
    if binding.get('dirty'):
        if binding['revision'] != list(resource.revision):
            resource.close()
            return draft, None, None
        return draft, resource, data
    recovery.adopt(key, book, draft)
    recovery.save(key, book, source_bytes=data)
    return book, resource, data


def _load_document(app, resource, recovery, key, binding, name):
    from ..notebook import IS_ANDROID, STREAMED_PDF_THRESHOLD, Notebook, StreamedPDFUnavailable
    from ..storage import NotebookDocument
    from .source_bindings import remember_notebook_resource

    # Do not stream past a recovery draft that may hold unsaved changes.
    if (key is None and (IS_ANDROID or sys.platform == 'ios')
            and resource is not None and resource.policy.persistent):
        from services.documents.collection_drive import ordinary_index_provider
        if ordinary_index_provider(resource.provider) and resource.check()['size'] > STREAMED_PDF_THRESHOLD:
            try:
                return _read_large_local_notebook(resource, Path(app.paths.cache))
            except StreamedPDFUnavailable:
                pass
    if resource is None:
        if binding and not binding.get('dirty'):
            raise FileNotFoundError('The notebook moved or was deleted. Open it from its current folder.')
        book = recovery.open(key) if key else Notebook.new(name or 'Untitled notebook')
    else:
        book, resource, data = _read_with_recovery(resource, recovery, key, binding)
        if recovery is not None and key is None and resource is not None:
            key = recovery.create(book, source_bytes=data)
    document = NotebookDocument(book, resource=resource, recovery=recovery, key=key,
                                changed=remember_notebook_resource)
    document.dirty = bool(binding and binding.get('dirty'))
    document.source_unavailable = bool(binding and resource is None)
    try:
        remember_notebook_resource(document)
    except BaseException:
        document.close()
        raise
    return document


def _prepare_notebook(app, panel, resource, recovery, key, binding, name):
    document = _load_document(app, resource, recovery, key, binding, name)
    try:
        progress = panel.load_progress(document.book, document.key, document.resource)
        return _PreparedNotebook(document, progress)
    except BaseException:
        document.close()
        raise


async def open_notebook(app, *, path=None, resource=None, key=None, name=None, destination=None):
    with ExitStack() as opening:
        return await _open_notebook(app, opening, path, resource, key, name, destination)


def _existing_panel(app, *, resource=None, imported_key=None):
    """An attached source or a remembered import may already have a live draft."""
    for panel in panels(app).values():
        if panel.closed:
            continue
        if resource is not None:
            current = panel.document.resource if panel.document is not None else None
            if current is not None and current.identity == resource.identity:
                return panel
        elif imported_key is not None and panel.key == imported_key:
            return panel
    return None


async def _prepare_panel(app, panel, resource, recovery, key, binding, name, current):
    """Return a mounted document only while the original navigation and credentials are live."""
    import asyncio
    from commonUtils.runtime.operations import drain_worker

    worker = asyncio.create_task(asyncio.to_thread(
        _prepare_notebook, app, panel, resource, recovery, key, binding, name))
    try:
        prepared = await asyncio.shield(worker)
    except asyncio.CancelledError:
        await drain_worker(worker)
        if not worker.cancelled() and worker.exception() is None:
            worker.result().close()
        raise
    if not current():
        prepared.close()
        return None

    # From here the panel owns the document and its progress handle. The
    # opening task disposes that panel on cancellation or a stale result.
    panel.open_resource(prepared.document, mount=False, progress=prepared.progress)
    if resource is not None and not resource.policy.persistent:
        panel.privacy_gate = getattr(resource.provider, 'privacy_gate', None)
        app.notebook_host.protection_changed()
    if not await panel.prewarm_pdf() or not current():
        return None
    return prepared.document


def _opening_guard(app, generation, resource):
    provider = resource.provider if resource is not None and not resource.policy.persistent else None
    gate = getattr(provider, 'privacy_gate', None)
    gate_revision = getattr(gate, 'revision', None)
    client = getattr(provider, 'client', None)
    credential_generation = getattr(client, 'generation', None)

    def current():
        return (app.active_host and app.navigation_generation == generation
                and getattr(provider, 'privacy_gate', None) is gate
                and not getattr(gate, 'locked', False) and getattr(gate, 'revision', None) == gate_revision
                and getattr(provider, 'client', None) is client
                and getattr(client, 'generation', None) == credential_generation)
    return current


async def _open_notebook(app, opening, path, resource, key, name, destination):
    import asyncio
    host = app.notebook_host

    if not app.require_feature('notebooks'):
        if resource is not None:
            resource.close()
        return False
    if not app.active_host or not app.checkpoint():
        if resource is not None:
            resource.close()
        return False
    from ..notebook import MAX_ARCHIVE
    from services.documents.storage import DocumentResource
    from services.documents.mobile_storage import restore_notebook_resource
    generation = app.navigation_generation
    imports = None
    if path is not None:
        path = Path(path)
        resource = DocumentResource(host.local_folder(path.parent), path.name, max_bytes=MAX_ARCHIVE)
    if resource is not None:
        existing = _existing_panel(app, resource=resource)
        if existing is not None:
            resource.close()
            existing.document.resource.check()
            present(app, existing, destination=destination)
            return True
    session = next((s for s in app.workspace.sessions.values()
                    if s.identity == ('notebook', key)), None) if key else None
    panel = panels(app).get(session.id) if session else None
    if panel is not None:
        if resource is not None:
            resource.close()
        if panel.document and panel.document.resource:
            panel.document.resource.check()
        if panel.web is None and panel.editor is None:
            if not await panel.load(lambda: panel.repository.open(key), key, mount=False):
                return False
        present(app, panel, destination=destination)
        return True
    if session is None and len(app.workspace.sessions) >= host.max_sessions():
        if resource is not None:
            resource.close()
        raise ValueError('Close an open document before opening another (limit: 32).')
    panel = NotebookPanel(app, library=False)
    try:
        binding = None
        recovery = repository(app) if resource is None or resource.policy.persistent else None
        if resource is None and key is not None:
            resource, binding = restore_notebook_resource(recovery, key)
        current = _opening_guard(app, generation, resource)
        if resource is not None:
            opening.callback(host.hold_document(resource.provider, resource.path, private=not resource.policy.persistent))
        if resource is not None and resource.policy.persistent:
            from services.documents.collection_drive import collection_path
            source_path = resource.provider.root / resource.path
            collection_root = None
            if not source_path.resolve().is_relative_to(Path(app.private_root).resolve()):
                collection_root = collection_path(app.private_root)
            imports = host.resource_imports(app.private_root, collection_root=collection_root)
            imported = imports.find(source_path)
            if key is None and imported is not None and imported['provider'] == 'notebook':
                key = imported['resource']
                # Import identities are resolved after the initial key lookup.
                # Reuse the live owner rather than replacing its RAM draft/undo.
                existing = _existing_panel(app, imported_key=key)
                if existing is not None:
                    resource.close()
                    panel.dispose()
                    present(app, existing, destination=destination)
                    return True
                previous, binding = restore_notebook_resource(recovery, key)
                if previous is not None:
                    previous.close()
        if key is not None:
            opening.callback(app.workspace.hold(('notebook', key)))
        document = await _prepare_panel(app, panel, resource, recovery, key, binding, name, current)
        if document is None:
            panel.dispose()
            return False
        if imports is not None and not document.book.large_pdf_view:
            imports.remember(source_path, 'notebook', document.key)
        protected = resource is not None and not resource.policy.persistent
        session = app.workspace.open('notebook', document.key, 'notebook', document.book.name,
                                     transient=document.book.large_pdf_view or protected, protected=protected)
        if document.resource is not None:
            panel.release_document_source = host.hold_document(resource.provider, resource.path, private=protected)
    except asyncio.CancelledError:
        panel.dispose()
        if resource is not None:
            resource.close()
        raise
    except Exception as error:
        panel.dispose()
        if resource is not None:
            resource.close()
        if app.navigation_generation != generation or not app.active_host:
            return False
        if isinstance(error, host.document_already_open):
            await prompt_message(app.main_window, 'Could not open document', str(error))
            return False
        app.notebook_panel = panel
        panel.status.text = str(error)
        app.show_view(panel.view, destination=destination, route='notebook-error', title='Notebook')
        return False
    panel.session = session
    panel.view._reader_session_id = session.id
    panels(app)[session.id] = panel
    present(app, panel, destination=destination)
    return True


def present(app, panel, *, destination=None):
    session = panel.session
    app.notebook_panel = panel
    app.workspace.activate(session.id)
    remember_notebook(app, panel)
    boox = is_boox(panel.view)
    if not boox:
        app.notebook_host.install_document_location(panel.view, copies=panel.document.resource if panel.document is not None else None)
    panel.view._native_reader_title = lambda: notebook_title(panel) if panel.editor is not None else ''
    panel.view._document_path = lambda: notebook_location(panel)
    if (type(panel.view._impl).__module__.startswith('toga_android.')
            and not boox and not hasattr(panel, 'native_actions')):
        if app._impl.native.getSupportActionBar() is not None:
            install_notebook_controls(panel)
            panel.view._notebook_title_layout = 'native'
    app.show_view(panel.view, destination=destination, route='notebook:' + session.id,
                  title=notebook_title(panel))
    if panel.web is None:
        panel.mount_canvas()
    else:
        panel.refresh_fold()
    app.save_workspace()
    app.refresh_document_list()


def remember_notebook(app, panel, *, replacing=None):
    session, document = panel.session, panel.document
    resource = document.resource if document is not None else None
    if document is not None:
        session.dirty = document.dirty
    refresh = getattr(panel, 'refresh_save', None)
    if refresh is not None:
        refresh()
    if session.transient:
        return
    if resource is not None:
        path = Path(resource.provider.root) / resource.path
        session.title = path.name
        session.history_source = app.recent_documents.normalize_source(dict(type='local', path=str(path.resolve())))
    elif document is not None and document.source_unavailable:
        binding = app.recent_documents.notebook_binding(session.resource)
        if binding is not None:
            session.history_source, session.title, _ = binding
    app.recent_documents.remember(session, replacing=replacing)


def notebook_title(panel):
    path = getattr(getattr(panel.document, 'resource', None), 'path', None)
    return Path(path).name if path else panel.editor.notebook.name


def notebook_storage_identity(panel):
    host = panel.app.notebook_host
    label, remote, encrypted = host.storage_identity(panel.document.resource if panel.document is not None else None)
    names = ['storage_remote' if remote else 'storage_local']
    if encrypted:
        names.append('storage_unlocked')
    return label, [host.icon_image(name) for name in names]


def notebook_location(panel):
    from services.documents.storage import display_path
    if panel.editor is None or panel.closed:
        return None
    document = panel.document
    if document is not None and document.resource is not None:
        resource = document.resource
        return panel.app.notebook_host.workspace_display_path(display_path(resource.provider, resource.path))
    return f'{panel.editor.notebook.name}\n\nNotebook draft'


def close_notebook(app, key, choice, *, leaving_reader=False):
    panel = panels(app).get(key)
    if panel is not None and (panel.busy or (choice != 'discard' and getattr(panel, 'native_input_pending', False))):
        return False
    if panel is not None and panel.document is not None and panel.document.dirty:
        if choice != 'discard' and getattr(panel.editor, 'checkpoint_unconfirmed', False):
            show_notebook_close_error(app, panel, OSError('Recovery is unconfirmed. Use Save As before closing.'))
            return False
        if choice == 'save':
            # Native handlers use the async save action before requesting close.
            return False
        if choice != 'discard' and panel.document.recovery is None:
            return False
        if choice == 'discard':
            try:
                panel.document.discard()
            except (OSError, ValueError, KeyError) as error:
                show_notebook_close_error(app, panel, error)
                return False
    if panel is not None and panel.document is not None and panel.document.recovery_deleted and panel.document.resource is None:
        try:
            app.recent_documents.forget('notebook', panel.key)
            app.notebook_host.resource_imports(app.private_root).forget('notebook', panel.key)
        except (OSError, ValueError, KeyError) as error:
            show_notebook_close_error(app, panel, error)
            return False
    if panel is not None and panel.document is not None and panel.document.dirty and not panel.session.transient:
        app.recent_documents.remember(panel.session)
    if panel is not None:
        panel.dispose()
    panels(app).pop(key, None)
    app.workspace.close(key, guard=lambda session: True)
    app.save_workspace()
    app.reader_closed(key)
    app.refresh_document_list()
    return True


def show_notebook_close_error(app, panel, error):
    """A native close prompt must not leave failures in a detached status label."""
    message = 'Could not close the notebook. Your draft is retained. ' + str(error)
    panel.status.text = message
    async def explain():
        await prompt_message(app.main_window, 'Notebook could not close', message, severity='error')
    app.loop.create_task(explain())


async def retarget_notebook(app, panel, resource):
    """Adopt a verified Save As without rebuilding the canvas or its undo history."""
    import asyncio
    from features.notebooks.documents.notebook import Notebook
    from features.notebooks.documents.storage import NotebookDocument
    from features.notebooks.documents.mobile.source_bindings import remember_notebook_resource
    try:
        await asyncio.to_thread(lambda: Notebook.read(resource.read(track_local_content=True)))
        recovery = repository(app) if resource.policy.persistent else None
        document = NotebookDocument(panel.editor.notebook, resource=resource, recovery=recovery,
                                    changed=remember_notebook_resource)
        remember_notebook_resource(document)
    except Exception:
        resource.close()
        raise
    adopt_notebook_document(app, panel, document)
    present(app, panel)
    if panel.web is not None:
        from features.notebooks.ink.protocol import update_script
        await panel.web.evaluate_javascript(update_script(panel.state()))
    return True


def adopt_notebook_document(app, panel, document):
    resource = document.resource
    old = panel.document
    session = panel.session
    owners = app.workspace.live_owners()
    previous_identity = session.identity
    new_identity = 'notebook', document.key
    protected = not resource.policy.persistent or panel.privacy_gate is not None
    previous_release = getattr(panel, 'release_document_source', None)
    with ExitStack() as opening:
        if owners is not None:
            release = app.notebook_host.hold_document(resource.provider, resource.path, private=protected)
            opening.callback(release)
            owners.claim(app.window_id, new_identity, private=protected)
            if previous_identity != new_identity:
                opening.callback(owners.release, app.window_id, new_identity)
        progress, _ = panel.load_progress(document.book, document.key, resource)
        if progress is not None:
            opening.callback(progress.retire)
            from features.notebooks.ink.progress import notebook_progress_state
            progress.save(notebook_progress_state(panel.editor))
        panel.retire_progress()
        opening.pop_all()
    if owners is not None:
        panel.release_document_source = release
    panel.document, panel.key = document, document.key
    panel.progress = progress
    panel.editor.checkpoint = document.checkpoint
    panel.editor.checkpoint_stroke = document.checkpoint_stroke
    panel.editor.checkpoint_unconfirmed = False
    session.resource, session.transient = document.key, not resource.policy.persistent
    session.protected = protected
    session.history_source = None
    if not resource.policy.persistent:
        panel.privacy_gate = panel.privacy_gate or getattr(resource.provider, 'privacy_gate', None)
        app.notebook_host.protection_changed()
    app.workspace.invalidate(session.id)
    if not resource.policy.persistent and (old is None or old.resource is None or old.resource.policy.persistent):
        panel.mount_canvas()
    if old is not None:
        old.close()
    if previous_release:
        previous_release()
    if owners is not None and previous_identity != new_identity:
        owners.release(app.window_id, previous_identity)


def retire_stale_notebooks(app):
    for key, panel in list(panels(app).items()):
        resource = panel.document.resource if panel.document else None
        if resource is None or resource.policy.persistent:
            continue
        try:
            resource.check()
        except (OSError, ValueError):
            # Unexpected revocation retires access and displayed content immediately.
            picker = getattr(app, '_editor_picker', None)
            if picker is not None and picker.binary_owner is panel:
                picker.clear()
            panel.session.title = ''
            panel.session.view.clear()
            panel.dispose()
            app.workspace.close(key, guard=lambda session: True)
            panels(app).pop(key, None)
            app.reader_closed(key)
    app.save_workspace()


def prepare_notebook_lock(app, *, discard=False):
    private = [panel for panel in panels(app).values()
               if panel.document is not None and panel.document.resource is not None
               and not panel.document.resource.policy.persistent]
    for panel in private:
        if panel.busy or ((panel.document.dirty or getattr(panel, 'native_input_pending', False)) and not discard):
            present(app, panel)
            return False
    for panel in private:
        close_notebook(app, panel.session.id, 'discard')
    return True


def install_notebook_controls(panel):
    """Native reader chrome is host composition, independent of the canvas."""
    import toga
    import json
    from services.editor_controls import Control

    def action(name):
        async def invoke(widget=None, **kwargs):
            if panel.closed or not panel.app.active_host:
                return
            if name == 'library' and hasattr(panel, 'session'):
                # Native Close must remain usable when the WebView cannot answer.
                # The session owner flushes boundedly and presents Save/Discard/Cancel.
                panel.app.request_reader_close(panel.session.id)
                return
            if panel.web is None:
                return
            await panel.web.evaluate_javascript('window.notebookNativeAction?.(' + json.dumps(name) + ')')
        return invoke

    def controls(save_shown=False):
        """The notebook's document actions, in bar priority and ⋯ order (services/editor_controls.py).

        Pages, layers, view and Export may have bar buttons: as many as the bar has
        room for (all of them on the Duo's side rail), and ⋯ lists only the rest. The
        checkmark shows once a notebook opened on its own has unsaved changes (the
        shared save rule; it never saves itself there). Library notebooks use the
        library's checkmark instead. ``group`` sections the ⋯ menu: the page and
        view, then saving and sharing, then where the file is, then deleting."""
        buttons = {'pages', 'layers', 'view', 'export'}
        declared = (('pages', 'Pages Overview', 'contents', 'page'),
                    ('layers', 'Page template and layers', 'notes_links', 'page'),
                    ('view', 'View and input', 'appearance', 'page'),
                    ('add-page', 'Add page', '', 'page'), ('hide-tools', 'Hide tools', '', 'page'),
                    ('save', 'Save', 'save', 'file'), ('save-as', 'Save As…', '', 'file'),
                    ('export', 'Export .rmdoc', 'send_file', 'file'),
                    ('show-in-folder', 'Show in folder', '', 'place'),
                    ('document-location', 'Document location', '', 'place'),
                    ('library', 'Close document', 'close', 'close'),
                    ('delete-file', 'Delete document…', '', 'remove'))
        return [Control('close' if name == 'library' else name, label, run=action(name), icon=icon, group=group,
                        primary=name == 'save',
                        menu_only=name not in buttons and not (name == 'save' and save_shown)
                                  and name != 'library')
                for name, label, icon, group in declared]

    chrome = panel.native_actions = panel.app.notebook_host.document_chrome(
        panel.view, controls(), more_label='Notebook actions', fallback=action('document'))

    def refresh_save():
        from services.documents.storage import shows_save
        document = panel.document
        shown = (hasattr(panel, 'session') and document is not None and not panel.closed
                 and shows_save(writable=document.writable, dirty=document.dirty))
        if shown != getattr(panel, 'save_shown', False):
            panel.save_shown = shown
            chrome.update(controls(shown))
            if panel.view in panel.app.routes.body().children:
                panel.app.notebook_host.sync_reader_toolbar(panel.view)

    panel.refresh_save = refresh_save
    panel.view._native_reader_toolbar = toga.Box(children=list(chrome.trailing))
    # Drawing controls stay in the canvas, including beside its filename.
    # The native host owns only navigation and notebook actions.


async def show_notebook_in_folder(panel):
    if not panel.closed and panel.app.active_host:
        return await panel.app.notebook_host.show_in_folder(panel.session, panel)
    return False


async def delete_notebook(panel):
    """Confirm and retire one document through its storage/recovery owners."""
    import asyncio
    from services.documents.authoring.document_dialogs import DocumentDialog
    app, document, session = panel.app, panel.document, panel.session
    if panel.closed or not app.active_host or getattr(panel, '_delete_pending', False):
        return False
    if document is None or (not document.writable and not document.deletion_started):
        raise ValueError('This notebook cannot be deleted.')
    resource = document.resource
    binding = (resource.path, resource.revision) if resource is not None else None
    session_resource = session.resource
    def current():
        return (not panel.closed and app.active_host and panel.document is document
                and panel.session is session and session.resource == session_resource
                and document.resource is resource
                and (resource is None or (resource.path, resource.revision) == binding))
    def single_window():
        if len(app.scene_manager.owners.hosts) > 1:
            raise ValueError('Close other app windows before deleting a document.')
    single_window()
    warning = ('Permanently delete this notebook and its recovery draft? '
               'Unsaved changes will also be removed.')
    if document.deletion_started:
        warning = 'Notebook data was already deleted in part or in full. Retry the remaining cleanup?'
    elif resource is not None:
        warning += '\n\n' + notebook_location(panel)
    canvas = getattr(panel, 'bridge', None)
    was_busy, panel.busy = panel.busy, True
    panel._delete_pending = True
    try:
        choice = await prompt_choose(app.main_window, DocumentDialog(
            'Delete ' + notebook_title(panel) + '?', warning, delete=True))
        if choice != 'delete' or not current():
            return False
        single_window()
        worker = asyncio.create_task(asyncio.to_thread(document.delete))
        try:
            await asyncio.shield(worker)
        except asyncio.CancelledError:
            # A thread cannot be cancelled. Keep ownership until it settles so
            # a new canvas command or lock cannot overlap destructive work.
            while not worker.done():
                try:
                    await asyncio.shield(worker)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not worker.cancelled():
                worker.exception()  # observe a failure without hiding cancellation
            raise
        if not current():
            return False
        app.recent_documents.forget('notebook', session_resource)
        source = getattr(session, 'history_source', None)
        if source is not None:
            app.recent_documents.forget('file-reference', app.recent_documents.reference_id(source))
        imports = getattr(app, 'resource_imports', None) or app.notebook_host.resource_imports(app.private_root)
        imports.forget('notebook', session_resource)
        panel.busy = False
        returns = app.__dict__.setdefault('_reader_returns', {})
        closing = app.__dict__.setdefault('_reader_closing', set())
        had_return, previous_return = session.id in returns, returns.get(session.id)
        was_closing = session.id in closing
        returns[session.id] = ('home', None, False)
        closing.add(session.id)
        try:
            try:
                closed = app.close_session(session.id, choice='discard')
            except Exception as error:
                raise OSError('Notebook data was deleted, but session cleanup failed. Retry Delete or use Save As.') from error
            if not closed:
                raise OSError('Notebook data was deleted, but the editor could not close. Retry Delete or use Save As.')
            return True
        finally:
            if session.id in app.workspace.sessions:
                if had_return:
                    returns[session.id] = previous_return
                else:
                    returns.pop(session.id, None)
                if not was_closing:
                    closing.discard(session.id)
    finally:
        panel._delete_pending = False
        if panel.closed:
            panel.busy = False
        elif getattr(panel, 'bridge', None) is canvas:
            panel.busy = was_busy
