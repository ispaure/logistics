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
        from features.video.playback.mobile.player import open_video
        if fullscreen:
            return await open_video(app, provider, path, fullscreen=True)
        return await open_video(app, provider, path)
    if _opens_in_notes(app, provider, path):
        # Canvas, Better Canvas and base files open in their structured editor,
        # rooted at the nearest Notes Library (or their own folder).
        from features.notes_library.core.discovery import standalone_root
        from features.notes_library.mobile.sessions import open_library_note
        return await open_library_note(app, provider, standalone_root(provider, path), path, destination)
    if document.kind == 'notebook':
        from features.notebooks.documents.mobile.workspace import open_notebook
        from features.notebooks.documents.notebook import MAX_ARCHIVE
        if getattr(provider, 'remote_storage', False):
            raise ValueError('Cloud notebooks are read-only. Create a local copy before opening.')
        return await open_notebook(app, resource=DocumentResource(provider, path, max_bytes=MAX_ARCHIVE), destination=destination)
    # ProviderDocuments owns format validation and bounded text fallback. Keep
    # local sources here too; routing them through imports duplicates the file.
    return await app.open_crypt(copies=copies, key=key, destination=destination, **options)


def _opens_in_notes(app, provider, path):
    from pathlib import PurePosixPath
    from features.notes_library.core.documents import standalone_suffixes
    from features.notes_library.core.discovery import local_library
    return (PurePosixPath(path).suffix.lower() in standalone_suffixes() and app.feature_enabled('notes_library')
            and local_library(provider))


def remember_video(app, content):
    """Publish reopen references through existing ordinary/encrypted history owners."""
    history = getattr(app, 'recent_documents', None)
    if history is None:
        return
    from pathlib import Path
    from services.mobile_host import host_object
    file_source, Session = host_object('file_source'), host_object('workspace_session')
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
    from services.mobile_host import host_object
    host_object('refresh_browsers')(app)
    host_object('refresh_cards')(app, 'video')


def restore_notebook_resource(recovery, key):
    """Host-built local resource for a relocated notebook source binding."""
    from commonUtils.runtime.resources.local import LocalFiles
    from services.documents.storage import DocumentResource
    from features.notebooks.documents.notebook import MAX_ARCHIVE
    from features.notebooks.documents.mobile.source_bindings import notebook_source_binding
    source_root, value = notebook_source_binding(recovery, key)
    if source_root is None or not source_root.is_dir():
        return None, value
    provider = LocalFiles(source_root)
    return DocumentResource(provider, value['path'], max_bytes=MAX_ARCHIVE), value


class TextDocumentCopies(ProviderDocuments):
    """Compatibility name for storage-neutral provider document sessions."""

    def archive_content(self, provider, key, *, password, cancelled):
        from pathlib import PurePosixPath
        from commonUtils.runtime.resources.local import LocalFiles
        if (password and isinstance(self.provider, LocalFiles) and not provider.private
                and not getattr(provider, 'remote_storage', False)
                and PurePosixPath(key).suffix.lower() in {'.cbz', '.zip', '.epub'}):
            from features.reading.comics.reader.mobile.password_archive import LocalPasswordContent
            from services.mobile_host import host_object
            return LocalPasswordContent(provider, key, password=password, cancelled=cancelled,
                                        archive_client=host_object('local_image_bridge'))
        return super().archive_content(provider, key, password=password, cancelled=cancelled)


async def confirm_export(app, resource):
    """An OS export or ordinary recovery target publishes outside private storage."""
    if resource is None or resource.policy.persistent:
        return True
    from services.mobile_prompts import confirm as prompt_confirm
    return await prompt_confirm(app.main_window,
        'Export to unencrypted storage?',
        'This creates a decrypted copy outside private storage. Continue?')


