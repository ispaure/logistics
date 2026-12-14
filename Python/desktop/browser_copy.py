"""Cancellable copy via browser providers, including encrypted destinations."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.persistence.publication import mutation_lock
from commonUtils.runtime.resources.mutations import copy_resource, inventory


def copy_item(source, path, destination, target, *, cancelled, progress, revision=None):
    """Publish a verified tree without replacing a destination or removing a source."""
    with mutation_lock:
        rows = inventory(source, path, cancelled=cancelled)
        if revision is not None and rows['']['revision'] != revision:
            raise ValueError('The selected item changed. Select it again before copying.')
        directory = rows['']['directory']
        origin = source.transfer_location(path, directory=directory)
        output = destination.transfer_location(target, directory=directory)
        if origin == output or origin in output.parents or output in origin.parents:
            raise ValueError('Source and destination overlap.')
        try:
            destination.entry(target)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError('Destination already exists.')
        copy_resource(source, path, destination, target, rows=rows, cancelled=cancelled, progress=progress,
                      staging_prefix='.drag-')
