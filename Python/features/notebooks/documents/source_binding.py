"""Durable source revisions for ordinary file-backed notebook recovery."""

import json
from pathlib import Path

from commonUtils.persistence.publication import mutation_lock, serialize_mutation
from .notebook import identifier
from ..ink.protocol import RecoveryIncomplete


def binding_path(recovery, key):
    return Path(recovery.root) / identifier(key) / 'source.json'


def read_binding(recovery, key):
    path = binding_path(recovery, key)
    if not path.exists():
        return None
    if path.is_symlink() or path.stat().st_size > 16384:
        raise ValueError('Invalid notebook source binding.')
    value = json.loads(path.read_text(encoding='utf-8'))
    relative = Path(value['path'])
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Invalid notebook source path.')
    return value


def write_binding(recovery, key, state):
    """Publish a binding and return a rollback for this exact write."""
    from commonUtils.persistence import atomic_write_json
    from commonUtils.persistence.atomic import atomic_write_bytes

    path = binding_path(recovery, key)
    expected = json.dumps(state, ensure_ascii=False, allow_nan=False).encode('utf-8')

    def observed():
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None

    with mutation_lock:
        previous = observed()

        def rollback():
            with mutation_lock:
                def validate():
                    if observed() != expected:
                        raise ValueError('Notebook source binding changed in another window.')

                if observed() == previous:
                    return
                validate()
                try:
                    if previous is None:
                        path.unlink()
                    else:
                        atomic_write_bytes(path, previous, validate=validate)
                except Exception:
                    if observed() != previous:
                        raise

        try:
            atomic_write_json(path, state, durable_directory=True)
        except Exception:
            try:
                rollback()
            except Exception as error:
                raise RecoveryIncomplete('Notebook source binding could not be restored. '
                                         'Keep this draft open and use Save As.', published=None) from error
            raise
        return rollback


def remember_source(document, storage_root=str):
    resource = document.resource
    if resource is None or not resource.policy.persistent or document.recovery is None:
        return
    state = dict(root=storage_root(resource.provider.root), path=resource.path,
                 revision=resource.revision, dirty=document.dirty)
    return write_binding(document.recovery, document.key, state)


@serialize_mutation
def release_binding(recovery, key, notebook):
    """Detach the current ordinary draft from its source after Save As."""
    recovery.check_revision(key, notebook)
    binding_path(recovery, key).unlink(missing_ok=True)


@serialize_mutation
def copy_page_to_draft(recovery, key, notebook, index):
    from .storage import NotebookDocument

    target = recovery.open(key)
    target.copy_page(notebook, index)
    binding = read_binding(recovery, key)
    document = NotebookDocument(target, recovery=recovery, key=key)
    if binding is not None:
        document.source_unavailable = True  # The copy modifies the draft without opening its source.
        document.changed = lambda _: write_binding(recovery, key, dict(binding, dirty=True))
    document.checkpoint(target)
    return binding is not None
