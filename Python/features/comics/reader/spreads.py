"""Page-spread decisions and naturally ordered neighbouring comic files."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.search.names import natural_name_key

SPREAD_GAP = 0


def comic_siblings(path):
    from commonUtils.filesystem.directories import Directory
    path = Path(path)
    return sorted((item.path for item in Directory(path.parent).list_files(recursive=False, filter_extension='cbz')
                   if item.path.is_file() and not item.path.is_symlink()), key=lambda item: natural_name_key(item.name))


def visible_pages(start, sizes, viewport, mode='auto', double_pages=()):
    first = sizes.get(start)
    second = sizes.get(start + 1)
    if first is None or second is None or mode == 'single':
        return (start,)
    if start in double_pages or start + 1 in double_pages:
        return (start,)
    ratios = [width / height for width, height in (first, second)]
    if any(ratio > 1 for ratio in ratios):
        return (start,)
    width, height = viewport
    if mode == 'double' or width >= sum(ratios) * max(1, height) + SPREAD_GAP:
        return (start, start + 1)
    return (start,)


def page_progress(indices, count, *, half=None):
    """Describe source pages, independently of slide count or visual RTL order."""
    numbers = ' & '.join(str(index + 1) for index in sorted(set(indices)))
    part = f' {half + 1}/2' if half is not None else ''
    return f'{numbers}{part} / {count}'
