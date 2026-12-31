"""Document-tree publication behind the host storage policy."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import nullcontext
from pathlib import Path
from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.resources.mutations import copy_resource, delete_resource, inventory
from commonUtils.persistence.publication import mutation_lock
from .storage import document_operation, document_writable


def delete_document_tree(provider, path, *, cancelled=lambda: False, expected=None):
    if not document_writable(provider):
        raise PermissionError('This storage cannot delete documents.')
    with document_operation(provider, cancelled):
        return delete_resource(provider, path, cancelled=cancelled, expected=expected)


def copy_path(source, *, directory=False, number=1):
    """A sibling name, retaining a file's extension and a folder's full name."""
    from pathlib import PurePosixPath
    path = PurePosixPath(source)
    suffix = '' if directory else path.suffix
    stem = path.name[:-len(suffix)] if suffix else path.name
    label = ' - Copy' + (f' ({number})' if number > 1 else '')
    return str(path.with_name(stem + label + suffix))


def copy_document_sibling(provider, source, *, expected_revision=None, cancelled=lambda: False):
    """Choose a free sibling under the same lock used for verified publication."""
    if not document_writable(provider):
        raise PermissionError('This storage cannot copy documents.')
    source = provider.relative(source)
    if not source:
        raise ValueError('Select a file or folder inside this storage.')
    with document_operation(provider, cancelled), mutation_lock:
        directory = provider.entry(source)['directory']
        number = 1
        while True:
            check_cancelled(cancelled)
            target = copy_path(source, directory=directory, number=number)
            try:
                provider.entry(target)
            except FileNotFoundError:
                try:
                    return copy_document_tree(provider, source, target, expected_revision=expected_revision,
                                              cancelled=cancelled)
                except FileExistsError:
                    pass  # Another process published this name; preserve it and retry.
            number += 1


def copy_document_tree(provider, source, target, *, destination=None, expected_revision=None,
                       cancelled=lambda: False, progress=None, preflight=None):
    """Stage and verify a captured tree before a collision-safe provider rename."""
    destination = provider if destination is None else destination
    if not document_writable(destination) or (
            not document_writable(provider) and not getattr(provider, 'external_storage', False)):
        raise PermissionError('This storage cannot copy documents.')
    source, target = provider.relative(source), destination.relative(target)
    if not source or not target:
        raise ValueError('Choose a new path outside the selected folder.')
    if (provider.storage_id == destination.storage_id and
            provider.storage_namespace == destination.storage_namespace and
            (source == target or target.startswith(source + '/'))):
        raise ValueError('Choose a new path outside the selected folder.')
    target_operation = nullcontext() if destination is provider else document_operation(destination, cancelled)
    with document_operation(provider, cancelled), target_operation, mutation_lock:
        try:
            destination.entry(target)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError('Destination already exists.')
        rows = inventory(provider, source, cancelled=cancelled)
        if expected_revision is not None and rows['']['revision'] != expected_revision:
            raise ValueError('The selected item changed. Select it again before copying.')
        if not provider.private and not destination.private:
            origin = (Path(provider.root) / source).resolve()
            output = (Path(destination.root) / target).resolve()
            if origin == output or origin in output.parents:
                raise ValueError('Choose a new path outside the selected folder.')
        if not rows['']['directory']:
            from pathlib import PurePosixPath
            if PurePosixPath(source).suffix.lower() != PurePosixPath(target).suffix.lower():
                raise ValueError('Keep the document filename extension.')
        if preflight is not None:
            preflight(destination, target, rows)
        copy_resource(provider, source, destination, target, rows=rows, cancelled=cancelled,
                      staging_prefix='.notes-copy-', progress=progress)
    return target
