"""IDE workspace layout state: saving and restoring open files, editor columns and pane widths."""

from pathlib import Path
from typing import NamedTuple


class _RestoreFile(NamedTuple):
    path: Path
    cursor: int
    scroll: int | None
    record: dict

    @classmethod
    def decode(cls, record, group=None):
        if not isinstance(record, dict) or not isinstance(record.get('path'), str):
            return None
        cursor = record.get('cursor', 0)
        scroll = record.get('scroll', 0)
        retained = dict(record) if group is None else dict(record, group=group)
        return cls(Path(record['path']), max(0, cursor) if isinstance(cursor, int) else 0,
                   scroll if isinstance(scroll, int) else None, retained)


class _RestoreGroup(NamedTuple):
    active: Path | None
    files: tuple[_RestoreFile | None, ...]


class _RestorePlan(NamedTuple):
    """Decoded workspace state shared by file opens and delayed layout restore."""

    browser: object
    groups: tuple[_RestoreGroup, ...]
    unavailable: tuple[tuple[int, _RestoreFile], ...]
    active_group: int
    splitter: tuple[int, ...]
    editors: tuple[int, ...]

    @classmethod
    def decode(cls, state):
        def records(value):
            return value if isinstance(value, list) else []

        def group_index(value):
            return value if isinstance(value, int) and 0 <= value < 3 else 0

        def widths(key):
            sizes = records(state.get(key))
            if all(isinstance(n, int) and n >= 0 for n in sizes) and any(sizes):
                return tuple(sizes)
            return ()

        groups = []
        for index, entry in enumerate(records(state.get('groups'))[:3]):
            if not isinstance(entry, dict):
                entry = {}
            active = entry.get('active')
            # Keep slots for the open limit. Later entries can still supply scroll
            # positions for a file already open in this group.
            files = tuple(_RestoreFile.decode(record, index) for record in records(entry.get('files')))
            groups.append(_RestoreGroup(Path(active) if isinstance(active, str) else None, files))

        unavailable = []
        for record in records(state.get('unavailable'))[:1500]:
            file = _RestoreFile.decode(record)
            if file is not None:
                unavailable.append((group_index(file.record.get('group')), file))

        return cls(state.get('browser', {}), tuple(groups), tuple(unavailable),
                   group_index(state.get('active_group')), widths('splitter'), widths('editors'))


class LayoutStateMixin:
    """Layout persistence for ``ProjectWorkspace``."""

    def state(self):
        if self.restoring:
            return self.project.layout
        return {'unavailable': self.unavailable, 'browser': self.browser.state(), 'groups': [{'files': [{'path': str(g.widget(i).path), 'cursor': g.widget(i).textCursor().position(), 'scroll': g.widget(i).verticalScrollBar().value()} for i in range(g.count())],
                            'active': str(g.currentWidget().path) if g.currentWidget() else None} for g in self.groups],
                'active_group': self.groups.index(self.active_group) if self.active_group in self.groups else 0,
                'splitter': self.saved_sizes(self.splitter, 'splitter'),
                'editors': self.saved_sizes(self.editors, 'editors')}

    def saved_sizes(self, splitter, key):
        sizes = splitter.sizes()
        if any(sizes):
            return sizes
        previous = self.project.layout.get(key)
        if isinstance(previous, list) and len(previous) == splitter.count() and all(isinstance(n, int) and n >= 0 for n in previous) and any(previous):
            return previous
        return [1] * splitter.count()

    def restore(self, state):
        plan = _RestorePlan.decode(state)
        self.browser.restore(plan.browser)
        for index, entry in enumerate(plan.groups):
            group = self.groups[0] if index == 0 else self.add_group()
            for file in entry.files[:500]:
                if file is not None and not self._retain_if_missing(file):
                    self.open_path(file.path, group, file.cursor, restored_record=file.record)

        returned = []
        for index, file in plan.unavailable:
            if self._retain_if_missing(file):
                continue
            while len(self.groups) <= index:
                self.add_group()
            self.open_path(file.path, self.groups[index], file.cursor, restored_record=file.record)
            returned.append((index, file))

        def restored(_):
            self._finish_restore(plan, returned)
        self.run(lambda: None, restored)

    def _retain_if_missing(self, file):
        if file.path.is_file():
            return False
        self.unavailable.append(file.record)
        return True

    def _finish_restore(self, plan, returned):
        """Apply scroll positions, selection and widths after the queued reads."""
        def place_scroll(group, file):
            if file is not None and file.scroll is not None:
                doc = self.view_for(file.path.resolve(), group)
                if doc:
                    self.place_view(doc, scroll=file.scroll)

        self.restoring = False
        for index, file in returned:
            group = self.groups[index] if index < len(self.groups) else self.groups[0]
            place_scroll(group, file)
        for group, entry in zip(self.groups, plan.groups):
            doc = self.view_for(entry.active.resolve(), group) if entry.active is not None else None
            for file in entry.files:
                place_scroll(group, file)
            if doc and self.group_for(doc) is group:
                group.setCurrentWidget(doc)
        active = plan.active_group
        self.activate(self.groups[active] if active < len(self.groups) else self.groups[0])
        # plan.splitter is still written for older versions; the file tree's
        # width now comes from browser_width, which keeps pixels, not shares.
        if plan.editors:
            sizes = plan.editors
            # Earlier drag previews were accidentally QSplitter children.
            # Recover the real widths from those alternating hidden panes.
            if len(sizes) == 2 * self.editors.count() and not any(sizes[::2]):
                sizes = sizes[1::2]
            self.editors.setSizes(sizes)
