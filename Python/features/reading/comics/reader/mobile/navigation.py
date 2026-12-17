"""Portable native-reader spread loading and spread-aware page commands."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from features.reading.comics.reader.spreads import visible_pages
from services.documents.raster.validation import image_dimensions


class ComicNavigation:
    def __init__(self, read_page, count, *, double_pages=(), right_to_left=False):
        self.read_page, self.count = read_page, count
        self.double_pages, self.right_to_left = set(double_pages), right_to_left
        self.sizes = {}
        self.visible = ()
        self.page = None
        self.half = 0
        self.split = False
        self.requested_half = None
        self.prepared = None
        self.right_anchored = False
        self.resume_half = 0
        self.layout_reload = False
        from services.documents.page_visits import PageVisits
        self.visits = PageVisits()

    def commit(self, indices):
        """Publish navigation only after native rendering succeeds."""
        if self.page != self.prepared[0]:
            self.resume_half = 0
        self.visible = indices
        self.page, self.half, self.split = self.prepared
        if not self.layout_reload:
            self.visits.visit((self.page, self.half))
        self.viewport = self.prepared_viewport
        self.right_anchored = self.prepared_right_anchored
        if self.split or not self.prepared_relayout:
            self.resume_half = self.half

    @property
    def crop(self):
        """Normalized horizontal crop, with 8% of the full image shared."""
        _, half, split = self.prepared
        if not split:
            return None
        right = bool(half) != self.right_to_left
        return (0.46, 1.0) if right else (0.0, 0.54)

    @property
    def progress_label(self):
        from features.reading.comics.reader.spreads import page_progress
        return page_progress(self.visible or (self.page or 0,), self.count,
                             half=self.half if self.split else None)

    def percentage(self):
        from services.documents.completion import page_percent

        page = max(self.visible, default=self.page or 0)
        at_end = page == self.count - 1 and (not self.split or self.half == 1)
        return page_percent(page, self.count, within=self.half / 2, at_end=at_end)

    @property
    def part_label(self):
        return f' · {self.half + 1}/2' if self.split else ''

    def can_previous(self, start):
        return start > 0 or (self.page == start and self.split and self.half == 1)

    def load(self, start, *, viewport, mode='auto', split_wide=True, anchor_right=False):
        """Load a spread and stage its position until native rendering succeeds."""
        requested_half, self.requested_half = self.requested_half, None
        relayout = self.layout_reload
        indices, data = self._read_spread(start, viewport=viewport, mode=mode, anchor_right=anchor_right)
        wide = self.sizes[start][0] > self.sizes[start][1]
        split = split_wide and not anchor_right and wide and viewport[1] > viewport[0] > 1
        if requested_half is not None:
            half = requested_half
        elif self.page == start:
            half = self.resume_half if relayout else self.half
        else:
            half = 0
        self.prepared_relayout = relayout
        self.prepared_right_anchored = anchor_right
        self.prepared_viewport = viewport
        self.prepared = (start, half if split else 0, split)
        return indices, data

    def _read_spread(self, start, *, viewport, mode, anchor_right=False):
        """Read candidate pages and cache dimensions without staging navigation."""
        if mode not in {'single', 'auto', 'double'}:
            raise ValueError('Choose single, auto or double page layout.')
        if not 0 <= start < self.count:
            raise IndexError('Page does not exist.')
        # Mobile auto layout follows the actual reading pane, including split
        # screens and rotation, rather than the desktop fit-at-full-height rule.
        if mode == 'auto':
            mode = 'double' if viewport[0] > viewport[1] > 1 else 'single'
        data = {start: self.read_page(start)[0]}
        self.sizes[start] = image_dimensions(data[start])
        # The record's page is an anchor, not necessarily the spread's first
        # index. On Duo keep that anchor physically on the right in either
        # reading direction; closing can then reuse it without advancing.
        first = start
        neighbor = start - 1 if anchor_right and not self.right_to_left else start + 1
        if (mode != 'single' and 0 <= neighbor < self.count
                and start not in self.double_pages and neighbor not in self.double_pages
                and self.sizes[start][0] <= self.sizes[start][1]):
            data[neighbor] = self.read_page(neighbor)[0]
            self.sizes[neighbor] = image_dimensions(data[neighbor])
            if self.sizes[neighbor][0] <= self.sizes[neighbor][1]:
                first = min(start, neighbor)
        indices = visible_pages(first, {i: self.sizes[i] for i in data}, viewport, mode, self.double_pages)
        if first == start and anchor_right and not self.right_to_left:
            indices = (start,)
        if start not in indices:
            indices = (start,)
        return indices, [data[index] for index in indices]

    def previous(self, start, *, viewport, mode='auto'):
        if self.page == start and self.split and self.half == 1:
            return start
        if start <= 0:
            return None
        if self.right_anchored and not self.right_to_left:
            return max(0, start - (2 if len(self.visible) == 2 else 1))
        if start >= 2 and mode != 'single':
            indices, _ = self._read_spread(start - 2, viewport=viewport, mode=mode)
            if len(indices) == 2:
                return start - 2
        return start - 1

    def next(self, start):
        if self.page == start and self.split and self.half == 0:
            return start
        if self.right_anchored and not self.right_to_left and len(self.visible) > 1:
            target = min(self.count - 1, start + 2)
            return target if target > start else None
        target = (self.visible[-1] + 1) if self.visible and self.visible[0] == start else start + 1
        return target if target < self.count else None


def provider_navigation(reader):
    """Adapt an injected provider reader without taking ownership of its source."""
    from features.reading.comics.reader.pages import double_page_indices
    try:
        double_pages = double_page_indices(reader.comic.info, len(reader.pages))
    except (OSError, ValueError, SyntaxError):
        double_pages = ()
    return ComicNavigation(lambda index: (reader.page(index)[1], 'image'), len(reader.pages), double_pages=double_pages,
                           right_to_left=getattr(reader, 'right_to_left', False))


def adjacent_comic(entries, current, direction):
    """Alphabetical filenames, with a stable tie-break for case-only names."""
    ordered = sorted(entries, key=lambda item: (item[1].casefold(), item[1], item[0]))
    index = next((i for i, item in enumerate(ordered) if item[0] == current), None)
    if index is None:
        return None
    target = index + (1 if direction > 0 else -1)
    return ordered[target][0] if 0 <= target < len(ordered) else None


def folder_comics(rows, current):
    """Scope neighboring volumes to the current provider folder."""
    from pathlib import PurePosixPath
    folder = current.rpartition('/')[0]
    return [(row['path'], row['name']) for row in rows
            if not row['directory'] and row['path'].rpartition('/')[0] == folder
            and PurePosixPath(row['name']).suffix.lower() in {'.cbz', '.zip'}]
