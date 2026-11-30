"""Open and recover desktop notebooks consistently from each file entry point."""

import logging
from pathlib import Path

from commonUtils.persistence.publication import serialize_mutation
from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.resources.local import LocalFiles
from services.documents.storage import DocumentResource
from .notebook import DESKTOP_MAX_ARCHIVE, Notebook
from .recovery import Repository
from .source_binding import binding_path, read_binding, remember_source
from .storage import NotebookDocument


def desktop_repository(root=None):
    if root is None:
        from commonUtils.ui import pyside as qt

        location = qt.QStandardPaths.writableLocation(qt.QStandardPaths.StandardLocation.AppLocalDataLocation)
        root = Path(location) / 'notebooks'
    return Repository(root, max_bytes=DESKTOP_MAX_ARCHIVE)


def _find_binding(recovery, resource, cancelled):
    target = resource.provider.root.resolve() / resource.path
    matches = []
    for path in recovery.root.glob('*/source.json'):
        check_cancelled(cancelled)
        key = path.parent.name
        try:
            binding = read_binding(recovery, key)
            if binding is not None and Path(binding['root']).resolve() / binding['path'] == target:
                matches.append((binding['dirty'], path.stat().st_mtime_ns, key, binding))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            continue
    if matches:
        _, _, key, binding = max(matches)
        return key, binding
    return None, None


@serialize_mutation
def open_file_notebook(resource, *, recovery=None, key=None, binding=None, cancelled=lambda: False):
    """Take ownership of the resource and resume a matching durable draft."""
    try:
        if resource.policy.persistent and isinstance(resource.provider, LocalFiles):
            if recovery is None:
                recovery = desktop_repository()
            if key is None:
                key, binding = _find_binding(recovery, resource, cancelled)
        else:
            recovery = None
        if binding and binding['dirty']:
            book = recovery.open(key)
            try:
                resource.read(cancelled=cancelled, track_local_content=True)
            except (OSError, ValueError):
                check_cancelled(cancelled)
                resource.close()
                resource = None
            if resource is not None and list(resource.revision) != binding['revision']:
                resource.close()
                resource = None
            document = NotebookDocument(book, resource=resource, recovery=recovery, key=key, changed=remember_source)
            document.dirty = True
            document.source_unavailable = resource is None
            return document

        data = resource.read(cancelled=cancelled, track_local_content=recovery is not None)
        book = Notebook.read(data, max_bytes=DESKTOP_MAX_ARCHIVE)
        check_cancelled(cancelled)
        if recovery is not None:
            if key is None:
                key = recovery.create(book, source_bytes=data)
            else:
                recovered = recovery.open(key)
                recovery.adopt(key, book, recovered)
                if list(resource.revision) != binding['revision']:
                    recovery.save(key, book, source_bytes=data)
        document = NotebookDocument(book, resource=resource, recovery=recovery, key=key, changed=remember_source)
        if recovery is not None and (binding is None or list(resource.revision) != binding['revision']):
            remember_source(document)
        return document
    except BaseException:
        if resource is not None:
            resource.close()
        raise


@serialize_mutation
def open_draft_notebook(recovery, key):
    binding = read_binding(recovery, key)
    if binding is None:
        return NotebookDocument(recovery.open(key), recovery=recovery, key=key)
    if not Path(binding['root']).is_dir() and binding['dirty']:
        document = NotebookDocument(recovery.open(key), recovery=recovery, key=key)
        document.dirty = document.source_unavailable = True
        return document
    resource = DocumentResource(LocalFiles(binding['root']), binding['path'], max_bytes=recovery.max_bytes)
    return open_file_notebook(resource, recovery=recovery, key=key, binding=binding)


def bind_published_notebook(book, resource, recovery, *, expected_revision, cancelled):
    data = resource.read(cancelled=cancelled, track_local_content=recovery is not None)
    if resource.revision != expected_revision:
        raise ValueError('The new notebook changed after saving. Reopen it to check the saved copy.')
    key = recovery.create(book, source_bytes=data) if recovery is not None else None
    document = NotebookDocument(book, resource=resource, recovery=recovery, key=key, changed=remember_source)
    remember_source(document)
    return document


@serialize_mutation
def release_source_binding(document):
    """After Save As, leave the previous recovery available as a standalone draft."""
    if document.recovery is None or not document.dirty:
        return
    path = binding_path(document.recovery, document.key)
    try:
        document.recovery.check_revision(document.key, document.book)
        path.unlink(missing_ok=True)
    except (OSError, ValueError) as error:
        # Saving the new file succeeded. Another editor may still own a
        # newer draft of the original, so leave that recovery available.
        logging.getLogger(__name__).warning('Kept the previous notebook source binding: %s', error)
