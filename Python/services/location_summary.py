"""Read-only summaries of graph, history, index and file lists by saved location."""

from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class Saved:
    kind: str
    label: str
    folder: Path | None
    graphs: int
    graph_bytes: int
    positions: int
    bookmarks: int
    recent: int
    favourites: int
    indexes: int = 0
    graph_folders: tuple = ()
    # (store key, count, bytes) from stores plugged into the location cache manager.
    extra: tuple = ()
    index_bytes: int = 0

    @property
    def empty(self):
        return not (self.graphs or self.positions or self.bookmarks or self.recent or self.favourites
                    or self.indexes or self.index_bytes or any(count for _, count, _ in self.extra))

    def count(self, key):
        """How many of one kind of saved data this location keeps."""
        for name, count, _ in self.extra:
            if name == key:
                return count
        return getattr(self, key, 0) if key in _BUILT_IN else 0

    @property
    def size(self):
        return self.graph_bytes + self.index_bytes + sum(size for _, _, size in self.extra)


_BUILT_IN = ('graphs', 'positions', 'bookmarks', 'recent', 'favourites', 'indexes')


def _graph_stats(entry):
    from .location_data import LOCAL, _KEY, _is_location, _size

    if entry.kind == LOCAL:
        if _is_location(entry.folder):
            return 0, 0
        graph = entry.folder / 'graph.z'
        return (1, graph.stat().st_size) if graph.is_file() and not graph.is_symlink() else (0, 0)
    graphs = [child for child in entry.folder.iterdir() if child.is_dir() and _KEY.match(child.name)]
    return len(graphs), sum(_size(child) for child in graphs)


def summary(root, history_root, *, mobile):
    """Every location with saved data, merging graphs, history and lists.

    Local libraries' graphs are listed by folder; reading history and lists for
    ordinary files are listed once, as This device. Rows that match no saved
    folder (for example a remote only in Recent) are listed by connection name.
    """
    from .location_data import (DEVICE, DEVICE_LABEL, KINDS, LOCAL, _history_files,
                                _is_location, _read_meta, all_list_counts, copy_location,
                                entries, history_counts, index_stats, sealed_list_counts)

    found = []
    labels = set()
    grouped = {}
    # Read the history folders and lists once, not once per location.
    present = set(_history_files(history_root)) if history_root is not None else set()
    lists = all_list_counts(history_root, mobile=mobile)
    # Session-only connections' sealed lists count toward their own location.
    for place, (recent, favourites) in sealed_list_counts(history_root, mobile=mobile).items():
        old_recent, old_favourites = lists.get(place, (0, 0))
        lists[place] = (old_recent + recent, old_favourites + favourites)

    def counts_for(kind, label):
        return lists.get((kind, label), (0, 0))
    for entry in entries(root):
        graphs, size = _graph_stats(entry)
        if entry.kind == LOCAL and not _is_location(entry.folder):
            if not graphs:
                continue
            if mobile:
                # Mobile lists locations: a Neural view joins its rclone copy,
                # or This device.
                segment = _read_meta(entry.folder / 'location.json').get('copy')
                place = ((copy_location(root, segment)[1].name, segment) if isinstance(segment, str) and segment
                         else (DEVICE, DEVICE_LABEL))
                grouped.setdefault(place, []).append((entry.folder, size))
            else:
                found.append(Saved(LOCAL, entry.label, entry.folder, graphs, size, 0, 0, 0, 0,
                                   graph_folders=(entry.folder,)))
            continue
        positions, bookmarks = history_counts(root, history_root, entry.folder, present)
        recent, favourites = counts_for(entry.kind, entry.label)
        labels.add((entry.kind, entry.label))
        indexes, index_bytes = index_stats(history_root, entry.folder) if history_root is not None else (0, 0)
        found.append(Saved(entry.kind, entry.label, entry.folder, graphs, size, positions, bookmarks, recent, favourites,
                           indexes, index_bytes=index_bytes))
    # Neural views join the location they live in (mobile lists locations).
    for (name, label), libraries in grouped.items():
        size = sum(size for _, size in libraries)
        folders = tuple(folder for folder, _ in libraries)
        match = next((index for index, item in enumerate(found)
                      if item.kind == LOCAL and item.folder is not None and item.folder.name == name), None)
        if match is None:
            labels.add((LOCAL, label))
            recent, favourites = counts_for(LOCAL, label)
            found.append(Saved(LOCAL, label, Path(root) / LOCAL / name, len(folders), size, 0, 0, recent, favourites,
                               graph_folders=folders))
        else:
            item = found[match]
            found[match] = replace(item, graphs=item.graphs + len(folders), graph_bytes=item.graph_bytes + size,
                                   graph_folders=item.graph_folders + folders)
    # Lists name locations that have no folder yet (opened before this version).
    extra = set(lists)
    for kind, label in sorted(extra - labels):
        recent, favourites = counts_for(kind, label)
        if recent or favourites:
            found.append(Saved(kind, label, None, 0, 0, 0, 0, recent, favourites))
    found = [item for item in found if not item.empty]
    return sorted(found, key=lambda item: (KINDS.index(item.kind), item.folder is None or item.folder.name != DEVICE,
                                           item.label.casefold()))


def describe(item):
    """Plain words for what a location keeps, for the settings pages."""
    parts = []
    if item.graphs:
        parts.append('cached neural view' if item.graphs == 1 else f'{item.graphs} cached neural views')
    for count, one, many in ((item.positions, 'reading position', 'reading positions'),
                             (item.bookmarks, 'bookmark', 'bookmarks'),
                             (item.recent, 'recent file', 'recent files'),
                             (item.favourites, 'favourite', 'favourites'),
                             (item.indexes, 'cached encrypted folder listing', 'cached encrypted folder listings')):
        if count:
            parts.append(f'{count} {one if count == 1 else many}')
    return ', '.join(parts)
