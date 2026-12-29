"""Bounded image documents and folder-scoped navigation over resource providers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath

from .pipeline import IMAGE_EXTENSIONS


class ImageReader:
    editable = False
    book = None
    read_only = True
    image_document = True

    def __init__(self, name, data, source):
        from .validation import image_dimensions
        image_dimensions(data, bounded=False)
        self.name, self.data, self.source = name, data, source
        self.kind = PurePosixPath(name).suffix.lower()
        self.labels = [PurePosixPath(name).name]

    def page(self, index):
        if index != 0:
            raise ValueError('Image does not exist.')
        check = getattr(self.source, 'check', None)
        if check is not None:
            check()
        return 'image', self.data


def folder_images(rows, current):
    folder = PurePosixPath(current).parent
    return [(row['path'], row['name']) for row in rows
            if not row['directory'] and PurePosixPath(row['path']).parent == folder
            and PurePosixPath(row['name']).suffix.lower() in IMAGE_EXTENSIONS]


def image_position(rows, current, direction=0):
    """Return the requested image and its two neighbors from one folder ordering."""
    from commonUtils.filesystem.traversal import natural_path_key
    images = sorted(folder_images(rows, current), key=lambda item: natural_path_key(PurePosixPath(item[1])))
    index = next((i for i, item in enumerate(images) if item[0] == current), None)
    if index is None:
        return (current if direction == 0 else None), (None, None)

    def path_at(position):
        return images[position][0] if 0 <= position < len(images) else None

    target = index + (direction > 0) - (direction < 0)
    path = path_at(target)
    position = target if path is not None else index
    return path, (path_at(position - 1), path_at(position + 1))
