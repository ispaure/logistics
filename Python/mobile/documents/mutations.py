"""Keep live text drafts bound to verified Move/Rename results."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from contextlib import ExitStack
from pathlib import Path, PurePosixPath

from commonUtils.persistence.publication import mutation_lock
from commonUtils.runtime.operations import MutationIncomplete, MutationResult
from commonUtils.runtime.resources.paths import resource_name
from commonUtils.formats.code_syntax import SOURCE_EXTENSIONS


async def prepare_document_mutation(app, request, *, progress=None):
    # Native formatted edits can still be queued in the WebView. Flush them
    # before replacing the reader identity used by its change callbacks.
    manager = app.provider_sessions()
    for owner in list(manager.controllers.values()):
        reader = owner.crypt_reader
        copies = getattr(owner, '_crypt_reader_store', None)
        if reader is not None and _affected_text_path(copies, reader, request) is not None:
            if owner.operation_busy or owner._crypt_cancel is not None:
                raise ValueError('Wait for the affected document operation to finish.')
            workflow = getattr(owner, '_provider_markdown', None)
            if workflow is not None:
                await workflow.flush()
            reading = getattr(owner, '_provider_progress', None)
            if reading is not None:
                await reading.flush()
    return DocumentMutation(app, request, progress=progress)


def path_relative_to_mutation(provider, key, source, path):
    """Match ordinary aliases by physical path; private views by namespace."""
    if provider is None:
        return None
    if source is None or path is None:
        raise ValueError('Select a file or folder first.')
    if not provider.private and not source.private:
        origin = Path(source.root).resolve() / path
        candidate = Path(provider.root).resolve() / key
    elif (provider.storage_id == source.storage_id
          and provider.storage_namespace == source.storage_namespace):
        origin, candidate = PurePosixPath(path), PurePosixPath(key)
    else:
        return None
    try:
        relative = candidate.relative_to(origin).as_posix()
        return '' if relative == '.' else relative
    except ValueError:
        return None


def _affected_text_path(copies, reader, request):
    downloaded = getattr(request.provider, 'copies', None)
    if (downloaded is not None and getattr(copies, 'provider', None) is None
            and Path(copies.root).resolve() == Path(downloaded.root).resolve()
            and reader.key == request.provider.key):
        return ''
    return path_relative_to_mutation(getattr(copies, 'provider', None), reader.key,
                             request.provider, request.path)


@dataclass(frozen=True)
class TextDocumentBinding:
    owner: object
    reader: object
    copies: object
    relative: str
    token: tuple
    readonly: bool


@dataclass(frozen=True)
class ReopenedTextDocument:
    binding: TextDocumentBinding
    copies: object
    reader: object
    check_access: object
    progress: object


@dataclass(frozen=True)
class DocumentMutationHandoff:
    text_documents: tuple[ReopenedTextDocument, ...]
    notebooks: tuple
    reference_error: OSError | ValueError | None
    progress_error: OSError | ValueError | None
    history_kept_at_source: bool = False

    @property
    def notice(self):
        if self.progress_error is not None:
            return 'Files moved. Some reading progress could not be carried forward.'
        if self.history_kept_at_source:
            return 'Move finished. Reading positions and bookmarks stay in their original storage.'
        return ''


class DocumentMutation:
    """Capture on the UI thread, verify/move off-thread, adopt without rebuilding UI.

    The widget retains the draft, selection and undo state. Only the saved-byte
    baseline and resource identity change. A failed handoff never accepts edits
    as saved and never silently recreates the old source.
    """
    def __init__(self, app, request, *, progress=None):
        self.app, self.request = app, request
        self.progress = progress
        self.bindings = []
        self.locations = ExitStack()
        from features.notebooks.documents.mobile.mutations import NotebookMutations
        self.notebooks = NotebookMutations(app, request, relative_path=path_relative_to_mutation)
        manager = app.provider_sessions()
        owners = getattr(app.workspace, 'window_owners', None)
        hosts = list(owners.hosts.values()) if owners is not None else [app]
        try:
            for host in hosts:
                sessions = getattr(host, 'private_sessions', None)
                for owner in list(sessions.controllers.values()) if sessions else ():
                    reader = owner.crypt_reader
                    copies = getattr(owner, '_crypt_reader_store', None)
                    if reader is None:
                        continue
                    relative = _affected_text_path(copies, reader, request)
                    if relative is None:
                        continue
                    if host is not app:
                        raise ValueError('Close the affected document in the other window before moving it.')
                    if (not manager.available(owner.session.id) or owner.operation_busy
                            or owner._crypt_cancel is not None):
                        raise ValueError('Wait for the affected document operation to finish or unlock it again.')
                    if not reader.editable or getattr(reader, 'read_only', False):
                        raise ValueError('Close the affected reader before moving or renaming its file or folder.')
                    self.bindings.append(TextDocumentBinding(owner, reader, copies, relative,
                        app.workspace.token(owner.session.id), owner.crypt_text.readonly))
            for binding in self.bindings:
                binding.owner.set_cloud_busy(True)
                binding.owner.crypt_text.readonly = True
            from .window_owners import hold_document
            if not request.provider.private:
                self.locations.callback(hold_document(app, request.provider, request.path, subtree=True))
            if request.kind == 'rename':
                destination = request.provider
                target = '/'.join(filter(None, (request.path.rpartition('/')[0], request.target)))
            elif request.destination.location is None:
                destination, target = request.destination.resolve(), request.target
            else:
                destination, target = request.destination.location, request.target
            from services.documents.progress_identity import ordinary_local_provider
            if ordinary_local_provider(destination) is not None:
                self.locations.callback(hold_document(app, destination, target, subtree=True))
        except BaseException:
            self.release()
            raise

    def execute(self, cancelled):
        from services.documents.mobile_storage import document_source
        from services.documents.progress import prepare_local_progress_move

        request = self.request
        destination = request.provider if request.kind == 'rename' else request.destination.resolve()
        target = (('/'.join(p for p in (request.path.rpartition('/')[0], request.target) if p))
                  if request.kind == 'rename' else request.target)
        if request.kind == 'rename':
            resource_name(request.target)
        target = destination.relative(target)
        if request.provider.private and not destination.private and not request.plaintext_approved:
            raise ValueError('Use Move to confirm moving private content to unencrypted storage.')
        copies, destination_key = document_source(destination, target) if self.bindings else (None, target)
        with mutation_lock:
            if (request.expected_revision is not None
                    and request.provider.entry(request.path)['revision'] != request.expected_revision):
                raise ValueError('The selected item changed. Select it again before moving.')
            if request.expected_parent_revision is not None:
                folder = destination.entry(target.rpartition('/')[0])
                if not folder['directory'] or folder['revision'] != request.expected_parent_revision:
                    raise ValueError('The destination folder changed. Refresh before moving this item.')
            self._verify_text_bindings(target, cancelled)
            self.notebooks.prepare(destination, target, cancelled)
            reference_error = progress_error = None
            relocate_progress = None
            from services.documents.progress_identity import ordinary_local_provider
            from ..hubs.favourites import relocate, relocate_reference, resource_reference

            ordinary_move = (ordinary_local_provider(request.provider) is not None
                             and ordinary_local_provider(destination) is not None)
            origin = None
            if request.kind == 'move':
                try:
                    origin = resource_reference(self.app, request.provider, request.path, require_cipher=False)
                except (OSError, ValueError) as error:
                    reference_error = error
            try:
                relocate_progress = prepare_local_progress_move(
                    self.app, request.provider, request.path, destination, target, cancelled=cancelled,
                )
            except (OSError, ValueError) as error:
                progress_error = error
            try:
                result = request.execute(cancelled, destination=destination, progress=self.progress)
            except MutationIncomplete as error:
                # A verified destination can coexist with a partially removed
                # source. Retire references to confirmed deletions only.
                for removed in error.result.removed_paths:
                    try:
                        relocate(self.app, request.provider, removed)
                    except (OSError, ValueError):
                        pass
                raise
            if (relocate_progress is not None and result.destination_published
                    and result.source_state == 'removed'):
                try:
                    relocate_progress()
                except (OSError, ValueError) as error:
                    progress_error = error
            if result.source_state == 'removed':
                try:
                    if request.kind == 'rename':
                        relocate(self.app, request.provider, request.path, target)
                    elif origin is not None:
                        reference = (resource_reference(self.app, destination, target, require_cipher=False)[0]
                                     if ordinary_move and not getattr(destination, 'external_storage', False) else None)
                        relocate_reference(self.app, origin, reference)
                except (OSError, ValueError, PermissionError) as error:
                    reference_error = error
            text_documents = []
            try:
                notebooks = self.notebooks.reopen(destination)
                for binding in self.bindings:
                    key = '/'.join(p for p in (
                        destination_key, binding.relative) if p)
                    # Publication is complete. Late cancellation must not leave a
                    # surviving editor saving to a source that no longer exists.
                    reader = copies.open(key)
                    if reader.data != binding.reader.data:
                        raise ValueError('The moved document changed before reopening.')
                    capture = getattr(copies, 'capture_access', None)
                    access = capture(key) if capture is not None else lambda: None
                    progress = None
                    if getattr(binding.owner, '_provider_progress', None) is not None:
                        from .providers.progress import ProviderProgress

                        try:
                            progress = ProviderProgress(binding.owner, copies, reader, key, check=access)
                            progress.load()
                        except (OSError, ValueError) as error:
                            progress_error = error
                    text_documents.append(ReopenedTextDocument(binding, copies, reader, access, progress))
            except Exception as error:
                raise MutationIncomplete('The file was moved, but the editor could not follow it. '
                    'Edits are retained; use Save As and inspect the destination before retrying.',
                    MutationResult(destination_published=True, source_state='removed')) from error
        return DocumentMutationHandoff(
            tuple(text_documents), tuple(notebooks), reference_error, progress_error,
            request.kind == 'move' and not ordinary_move,
        )

    def _verify_text_bindings(self, target, cancelled):
        for binding in self.bindings:
            key = '/'.join(p for p in (target, binding.relative) if p)
            suffix = Path(key).suffix.lower()
            if (suffix not in SOURCE_EXTENSIONS
                    or (suffix in {'.md', '.markdown'}) != (binding.reader.kind in {'.md', '.markdown'})):
                raise ValueError('Close the affected document before changing its editor type.')
            current = binding.copies.open(binding.reader.key, cancelled=cancelled)
            if current.data != binding.reader.data or current.revision != binding.reader.revision:
                raise ValueError('An open document changed on disk. Reload or use Save As before moving it.')

    def apply(self, handoff: DocumentMutationHandoff):
        for document in handoff.text_documents:
            self._adopt_text_document(document)
        self.notebooks.apply(handoff.notebooks)
        self.app.save_workspace()
        if handoff.notice:
            self.app.recovery_notice.text = handoff.notice
        if handoff.reference_error is not None:
            raise ValueError('Files changed; some saved references could not be updated.') from handoff.reference_error

    def _adopt_text_document(self, document: ReopenedTextDocument):
        from .providers.provider_ui.labels import private_label
        from .sources import file_source
        app = self.app
        binding = document.binding
        copies, reader, progress = document.copies, document.reader, document.progress
        from services.documents.mobile_reading import reading_capabilities
        private = reading_capabilities(copies).private
        owner, session = binding.owner, binding.owner.session
        if (not app.active_host or not app.workspace.accepts(binding.token)
                or owner.crypt_reader is not binding.reader
                or not app.private_sessions.available(session.id)):
            if progress is not None:
                progress.close()
            return
        from .window_owners import hold_document
        old_identity = session.identity
        new_key = app.private_sessions.identity(copies, reader.key)
        owners = app.workspace.live_owners()
        protected = session.private_access or private
        if owners is not None:
            release = hold_document(app, copies, reader.key, private=protected)
            try:
                owners.claim(app.window_id, (session.provider, new_key), private=protected)
            except BaseException:
                release()
                raise
            if old_identity != (session.provider, new_key):
                owners.release(app.window_id, old_identity)
            if previous_release := getattr(session, 'release_source', None):
                previous_release()
            session.release_source = release
        previous_source = getattr(session, 'history_source', None)
        try:
            app.credential_document_lists.relocated(session)
            if previous_source is not None:
                from ..hubs.recent_documents import RecentDocuments
                app.recent_documents.forget('file-reference', RecentDocuments.reference_id(previous_source))
        except (OSError, ValueError):
            app.credential_document_lists.notice()
        owner.crypt_reader, owner._crypt_reader_store = reader, copies
        owner.document_access = document.check_access
        owner.credential_client = app.cloud_client
        owner.credential_generation = getattr(app.cloud_client, 'generation', None)
        session.resource = new_key
        session.protected = protected
        session.title = Path(reader.name).name
        app.workspace.invalidate(session.id)
        owner.crypt_text.set_filename(reader.name)
        owner.crypt_title.text = private_label(session.title)
        owner.crypt_page.items = reader.labels
        owner.crypt_page.value = reader.labels[0]
        owner.crypt_save.text = 'Save'
        previous = getattr(owner, '_provider_progress', None)
        if previous is not None:
            # The verified move already relocated durable local state.
            # Install a new handle instead of replaying stale observations
            # or carrying a private locator into a different trust domain.
            previous.close()
            owner._provider_progress = progress
            if progress is not None:
                progress.live = True
                progress.capture(initial=True)
        workflow = getattr(owner, '_provider_markdown', None)
        if workflow is not None:
            workflow.relocated(private=private)
        # Keep an existing session-only privacy gate across plaintext moves.
        # New encrypted locations adopt their current credential gate too.
        if private:
            if owner.privacy_gate is None:
                gate_for = getattr(copies, 'privacy_gate_for', None)
                owner.privacy_gate = (gate_for(reader.key) if gate_for is not None
                                      else getattr(copies, 'privacy_gate', None))
        session.history_source = None
        for name in ('cache_id', 'cache_source'):
            session.__dict__.pop(name, None)
        app.private_sessions.update_session(owner)
        try:
            if owner.privacy_gate is None:
                session.history_source = file_source(app, copies, reader.key)
            if owner.privacy_gate is None or private:
                app.credential_document_lists.remember(session, file_source(app, copies, reader.key, session_only=True))
            if session.history_source is not None:
                app.recent_documents.remember_file(session, session.history_source)
        except (OSError, ValueError):
            app.credential_document_lists.notice()

    def release(self):
        self.locations.close()
        self.notebooks.release()
        for binding in self.bindings:
            owner = binding.owner
            if (not self.app.active_host or self.app.private_sessions.controllers.get(owner.session.id) is not owner
                    or owner.crypt_reader is None):
                owner.operation_busy = False
                owner.operation_idle.set()
                continue
            owner.crypt_text.readonly = binding.readonly
            owner.set_cloud_busy(False)
            owner.refresh_private_text_controls()
