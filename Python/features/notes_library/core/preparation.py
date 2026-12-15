"""Prepared document ownership before a platform publishes its new view."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from .documents import MAX_NOTE, document_kind, document_limit
from .extensions import document_type, note_type
from .breadcrumbs import breadcrumb_folders


@dataclass
class PreparedDocument:
    path: str
    kind: str | None
    folder_pages: dict = field(default_factory=dict)
    data: bytes = b''
    resources: object = None
    resource: object = None
    snapshot: object = None
    notebook: object = None
    preview: object = None
    rendered: object = None

    def close(self):
        """Dispose an unpublished result, including late cancelled reads."""
        for name in ('resources', 'resource', 'notebook', 'preview'):
            owned = getattr(self, name)
            setattr(self, name, None)
            if owned is not None:
                getattr(owned, 'close', lambda: None)()
        self.data, self.rendered, self.snapshot = b'', None, None


def prepare_document(library, path, *, current='', resolve_link=False,
                     cancelled=lambda: False, stage=lambda message: None,
                     open_notebook=None):
    """Read a desktop document without publishing UI or changing history."""
    from commonUtils.runtime.operations import check_cancelled
    from services.documents.storage import DocumentResource
    provider = library.provider
    path, _, data = library.load_note(path, current=current, resolve_link=resolve_link,
                                    cancelled=cancelled, stage=stage)
    result = PreparedDocument(path, document_kind(path))
    try:
        folders = breadcrumb_folders(library.root, path)
        result.folder_pages = library.folder_pages(
            [{'path': folder, 'directory': True} for folder in folders], cancelled=cancelled)
        from features.notes_library.files.previews import is_video_file
        if is_video_file(path):
            result.kind = 'video'
        if result.kind == 'video':
            pass  # The UI opens the platform player; no preview transport is needed.
        elif result.kind is None:
            from features.notes_library.files.previews import FilePreview
            result.preview = FilePreview.open(provider, path, cancelled=cancelled)
            if result.preview.document is None:
                result.rendered = result.preview.content()
        elif result.kind in ('text', 'canvas') or document_type(result.kind) is not None:
            from commonUtils.persistence.text import decode_bytes
            result.resource = DocumentResource(provider, path, max_bytes=document_limit(path))
            data = result.resource.read(cancelled=cancelled)
            if result.kind == 'canvas':
                from ..canvas.json_canvas import CanvasSource
                from ..canvas.runtime import canvas_snapshot
                result.snapshot = canvas_snapshot(data, provider.root / path)
                result.rendered = CanvasSource(result.snapshot.text)
            else:
                result.snapshot = decode_bytes(data, path=provider.root / path)
        elif result.kind == 'notebook':
            if open_notebook is None:
                raise ValueError('Enable Notebooks to open Remarkable Documents.')
            from features.notebooks.documents.notebook import DESKTOP_MAX_ARCHIVE
            resource = DocumentResource(provider, path, max_bytes=DESKTOP_MAX_ARCHIVE)
            result.notebook = open_notebook(resource, cancelled=cancelled)
        elif result.kind == 'markdown' and (stored := note_type(data)) is not None:
            from commonUtils.persistence.text import decode_bytes
            result.kind = stored.kind
            result.resource = DocumentResource(provider, path, max_bytes=MAX_NOTE)
            result.snapshot = decode_bytes(result.resource.read(cancelled=cancelled), path=provider.root / path)
        else:
            from services.documents.markdown import prepare_markdown
            stage('Preparing embedded images…')
            result.data, result.resources = prepare_markdown(provider, provider.root / path, data=data,
                cancelled=cancelled, image_source=library.image_source(path, cancelled=cancelled, batch=True),
                deferred_video=lambda target, stopped: library.open_embedded_video(path, target, cancelled=stopped))
        check_cancelled(cancelled)
        return result
    except BaseException:
        result.close()
        raise
