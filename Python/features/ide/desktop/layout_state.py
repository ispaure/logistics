"""IDE workspace layout state: saving and restoring open files, editor columns and pane widths."""

from pathlib import Path
from typing import NamedTuple
from uuid import uuid4

from features.ide.projects.layout_checkpoint import editor_columns, opaque_id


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
        if 'topology' in state:
            state = editor_columns(state)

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
        for record in records(state.get('unavailable')):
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
        files, columns = {}, []
        for group in self.groups:
            if not hasattr(group, 'layout_id'):
                group.layout_id = uuid4().hex
            tabs = []
            for i in range(group.count()):
                doc = group.widget(i)
                if not hasattr(doc, 'layout_id'):
                    doc.layout_id = uuid4().hex
                path = str(doc.path)
                cursor = doc.textCursor()
                files[doc.layout_id] = dict(path=path, cursor=cursor.position(), anchor=cursor.anchor(),
                                            scroll=doc.verticalScrollBar().value())
                tabs.append(dict(view=doc.layout_id, resource=opaque_id(path)))
            active = group.currentWidget()
            columns.append(dict(group=group.layout_id, tabs=tabs, active=active.layout_id if active else None))
        sizes = self.saved_sizes(self.editors, 'editors')
        tree = columns[0] if len(columns) == 1 else dict(axis='x', sizes=sizes, children=columns)
        window = dict(tree=tree, active_group=self.active_group.layout_id, placement=None)
        return dict(unavailable=self.unavailable, browser=self.browser.state(), files=files,
                    topology=dict(version=1, windows=[window]), editors=sizes,
                    splitter=self.saved_sizes(self.splitter, 'splitter'))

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
        saved_groups = []
        if 'topology' in state:
            from commonUtils.persistence.workspace_topology import groups
            saved_groups = list(groups(state['topology']['windows'][0]['tree']))
        for index, entry in enumerate(plan.groups):
            group = self.groups[0] if index == 0 else self.add_group()
            if saved_groups:
                group.layout_id = saved_groups[index]['group']
            self.unavailable.extend(file.record for file in entry.files[500:] if file is not None)
            for file in entry.files[:500]:
                if file is not None and not self._retain_if_missing(file):
                    self.open_path(file.path, group, file.cursor, restored_record=file.record)

        returned = []
        # Limit filesystem probes per launch. Carry the deferred tail into the
        # next checkpoint even if the provider stays offline for several launches.
        self.unavailable.extend(file.record for _, file in plan.unavailable[1500:])
        for index, file in plan.unavailable[:1500]:
            if self._retain_if_missing(file):
                continue
            while len(self.groups) <= index:
                self.add_group()
            self.open_path(file.path, self.groups[index], file.cursor, restored_record=file.record)
            returned.append((index, file))

        def restored(_):
            # An encoding retry can enqueue a new read behind this sentinel.
            if self.pending_opens:
                self.run(lambda: None, restored)
            else:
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
            if file is not None:
                doc = self.view_for(file.path.resolve(), group)
                if doc:
                    if 'view' in file.record:
                        from commonUtils.persistence.workspace_topology import token
                        if token(file.record['view']):
                            doc.layout_id = file.record['view']
                    anchor = file.record.get('anchor')
                    if type(anchor) is int:
                        cursor = doc.textCursor()
                        limit = doc.document().characterCount() - 1
                        cursor.setPosition(max(0, min(anchor, limit)))
                        cursor.setPosition(min(file.cursor, limit), cursor.MoveMode.KeepAnchor)
                        doc.setTextCursor(cursor)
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
