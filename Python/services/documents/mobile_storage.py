"""Mobile host composition for document adapters; formats see provider sessions."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.documents.mobile_formats import classify_document
from services.documents.provider_documents import ProviderDocuments


def document_source(provider, path):
    """The sole mobile choice of provider-backed reader adapter and mapped key."""
    factory = getattr(provider, 'document_readers', None)
    key = getattr(provider, 'document_key', lambda path: path)(path)
    return (factory(), key) if factory is not None else (TextDocumentCopies(provider), key)


def document_copies(provider):
    return document_source(provider, '')[0]


async def open_provider_document(app, provider, path, *, destination=None, fullscreen=False, **options):
    """Resolve format dispatch before presenting a storage-neutral editor."""
    from pathlib import Path
    from services.documents.storage import DocumentResource
    if not app.require_document_feature(path):
        return False
    from services.documents.mobile_reading import reading_capabilities
    copies, key = document_source(provider, path)
    required = reading_capabilities(copies).required_feature
    if required is not None and not app.require_feature(required):
        return False
    document = classify_document(Path(path))
    if document.kind == 'video':
        from features.video.mobile.player import open_video
        if fullscreen:
            return await open_video(app, provider, path, fullscreen=True)
        return await open_video(app, provider, path)
    if _opens_in_notes(app, provider, path):
        # Canvas, Better Canvas and base files open in their structured editor,
        # rooted at the nearest Notes Library (or their own folder).
        from features.notes_library.notes import standalone_root
        from features.notes_library.mobile.library_sessions import open_vault_note
        return await open_vault_note(app, provider, standalone_root(provider, path), path, destination)
    if document.kind == 'notebook':
        from features.notebooks.mobile.documents import open_notebook
        from features.notebooks.notebook import MAX_ARCHIVE
        if getattr(provider, 'remote_storage', False):
            raise ValueError('Cloud notebooks are read-only. Create a local copy before opening.')
        return await open_notebook(app, resource=DocumentResource(provider, path, max_bytes=MAX_ARCHIVE), destination=destination)
    # ProviderDocuments owns format validation and bounded text fallback. Keep
    # local sources here too; routing them through imports duplicates the file.
    return await app.open_crypt(copies=copies, key=key, destination=destination, **options)


def _opens_in_notes(app, provider, path):
    from pathlib import PurePosixPath
    from features.notes_library.notes import STANDALONE, local_library
    return (PurePosixPath(path).suffix.lower() in STANDALONE and app.feature_enabled('notes_library')
            and local_library(provider))


def remember_video(app, content):
    """Publish reopen references through existing ordinary/encrypted history owners."""
    history = getattr(app, 'recent_documents', None)
    if history is None:
        return
    from pathlib import Path
    from mobile.documents.sources import file_source
    from mobile.documents.workspace import Session
    copies, key = document_source(content.provider, content.path)
    source = file_source(app, copies, key, session_only=True)
    if source is None:
        return
    session = Session('', 'file-reference', history.reference_id(source), 'video',
                      title=Path(content.path).name)
    manager = getattr(app, 'credential_document_lists', None)
    if manager is not None:
        manager.remember(session, source, opened=False)
    if not content.restricted:
        history.remember_file(session, file_source(app, copies, key))
    if manager is not None:
        manager.queue_views()


def refresh_video_completion(app):
    from mobile.documents.completion import refresh_browsers, refresh_cards
    refresh_browsers(app)
    refresh_cards(app, 'video')


class TextDocumentCopies(ProviderDocuments):
    """Compatibility name for storage-neutral provider document sessions."""

    def archive_content(self, provider, key, *, password, cancelled):
        from pathlib import PurePosixPath
        from commonUtils.runtime.resources.local import LocalFiles
        if (password and isinstance(self.provider, LocalFiles) and not provider.private
                and not getattr(provider, 'remote_storage', False)
                and PurePosixPath(key).suffix.lower() in {'.cbz', '.zip', '.epub'}):
            from features.comics.mobile.password_archive import LocalPasswordContent
            from mobile.files.browser_preview import local_image_bridge
            return LocalPasswordContent(provider, key, password=password, cancelled=cancelled,
                                        archive_client=local_image_bridge)
        return super().archive_content(provider, key, password=password, cancelled=cancelled)


async def confirm_export(app, resource):
    """An OS export or ordinary recovery target publishes outside private storage."""
    if resource is None or resource.policy.persistent:
        return True
    from services.mobile_prompts import confirm as prompt_confirm
    return await prompt_confirm(app.main_window,
        'Export to unencrypted storage?',
        'This creates a decrypted copy outside private storage. Continue?')


def notebook_binding(recovery, key):
    from features.notebooks.source_binding import binding_path
    return binding_path(recovery, key)


def notebook_source_binding(recovery, key):
    """Ordinary recovery references only; private sessions never call this adapter."""
    from pathlib import Path
    from features.notebooks.source_binding import read_binding
    value = read_binding(recovery, key)
    if value is None:
        return None, None
    source_root = value['root']
    relative = Path(value['path'])
    from .phone_storage_paths import split_alias
    from .progress_identity import local_document_path
    private_root = Path(recovery.root).parent
    if split_alias(source_root) is not None:
        return local_document_path(private_root, source_root), value
    original = Path(source_root) / relative
    relocated = local_document_path(private_root, original)
    if relocated == original:
        return Path(source_root), value
    from .phone_storage_paths import enabled, storage_reference
    from .migrations.mobile_layout import legacy_reference
    if enabled(private_root) and split_alias(storage_reference(private_root, relocated)) is not None:
        from commonUtils.filesystem.snapshots import file_revision
        _, binding = legacy_reference(private_root, relocated.resolve())
        if binding is not None and value.get('revision') == binding[0]:
            current = list(file_revision(relocated))
            if current[:4] == binding[1][:4]:
                value = dict(value, revision=current)
    relocated_root = local_document_path(private_root, source_root)
    if relocated.is_relative_to(relocated_root):
        return relocated_root, dict(value, path=relocated.relative_to(relocated_root).as_posix())
    return relocated.parent, dict(value, path=relocated.name)


def restore_notebook_resource(recovery, key):
    from commonUtils.runtime.resources.local import LocalFiles
    from services.documents.storage import DocumentResource
    from features.notebooks.notebook import MAX_ARCHIVE
    source_root, value = notebook_source_binding(recovery, key)
    if source_root is None or not source_root.is_dir():
        return None, value
    provider = LocalFiles(source_root)
    return DocumentResource(provider, value['path'], max_bytes=MAX_ARCHIVE), value


def remember_notebook_resource(document):
    """Publish ordinary references and return a rollback for this exact write."""
    from pathlib import Path
    from features.notebooks.source_binding import remember_source
    from .phone_storage_paths import storage_reference
    return remember_source(document, lambda root: storage_reference(Path(document.recovery.root).parent, root))


class NotesDocumentAccess:
    """Host-owned access/privacy policy for a retained Notes Library surface."""
    def __init__(self, provider, *, client, active, privacy_gate, privacy_gates):
        from services.documents.storage import DocumentPolicy
        self.provider, self.client, self.active = provider, client, active
        self.privacy_gate, self.privacy_gates = privacy_gate, privacy_gates
        self.policy = DocumentPolicy.for_provider(provider)
        capture = getattr(provider, 'capture_access', None)
        self._check_access = capture('') if capture is not None else lambda: None
        self.label = 'Remote' if getattr(provider, 'remote_storage', False) else ('Private storage' if not self.policy.persistent else 'Local')

    def valid(self):
        if not self.active():
            return False
        if not self.policy.persistent and any(gate.locked for gate in self.privacy_gates()):
            return False
        try:
            self._check_access()
        except ValueError:
            return False
        # Provider I/O validates its grant. Do not call check() from a cancellation
        # predicate: scoped provider checks themselves consult this predicate.
        return True

    def webview(self, *, max_bytes, **options):
        from types import SimpleNamespace
        from services.documents.mobile_views import document_webview
        view = document_webview(SimpleNamespace(policy=self.policy), inline_video=True, **options)
        if not self.policy.persistent:
            view.max_html_bytes = max_bytes
        return view

    def title(self, path):
        return path if self.policy.persistent else ''

    def speech_gate(self):
        return None if self.policy.persistent else self.privacy_gate()

    def validate_preview(self, html, max_bytes):
        if not self.policy.persistent and len(html.encode('utf-8')) > max_bytes:
            raise ValueError(f'This page exceeds the {max_bytes / (1024 * 1024):g} MiB '
                             'in-memory preview limit. Reduce its embedded media and try again.')


def attach_notes_return(app, library, owner):
    if owner is None:
        return
    workflow = owner._provider_markdown
    if workflow is None:
        return
    path = library.path
    destination = library.destination

    async def return_to_library():
        from services.documents.authoring.document_dialogs import DocumentDialog
        if not library.valid() or owner.session.id not in app.workspace.sessions:
            return
        try:
            await workflow.flush()
        except ValueError as error:
            owner.crypt_title.text = str(error)
            return
        if owner.private_dirty():
            from services.mobile_prompts import choose as prompt_choose
            choice = await prompt_choose(app.main_window, DocumentDialog(
                'Save changes before returning?', 'Save this note or discard its unsaved changes.',
                discard_label='Discard changes'))
            if not library.valid() or owner.session.id not in app.workspace.sessions:
                return
            if choice == 'save':
                await owner.save_crypt()
                if owner.private_dirty():
                    return
            elif choice != 'discard':
                return
        if not app.private_sessions.close(owner.session.id, discard=True):
            return
        library.present(destination=destination)
        await library.open_note(path, remember=False)

    workflow.action_items = [item for item in workflow.action_items if item[0] != 'Return to Notes Library']
    workflow.action_items.insert(0, ('Return to Notes Library', return_to_library))
    workflow.menu_state = None
    workflow.refresh_controls()
