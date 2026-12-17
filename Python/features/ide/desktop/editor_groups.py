"""IDE workspace editor groups: up to three tab columns, splitting, closing and dragging files between them."""

from shiboken6 import isValid

from commonUtils.ui import pyside as qt
from commonUtils.ui.workspaces.scoped_groups import ScopedGroups
from commonUtils.ui.workspaces.scoped_tabs import ScopedTabBar
from commonUtils.ui.workspaces.tab_commands import add_tab_action, focus_tab_page, populate_scoped_menu


class EditorGroupsMixin:
    """Editor column behaviour for ``ProjectWorkspace``."""

    def init_groups(self):
        self.group_controller = ScopedGroups(
            self.editors, self._editor_group, self._active_editor_changed,
            movable=lambda doc: not self.closing,
            duplicate=lambda doc, target: self.view_for(doc.path, target),
            release_duplicate=self._release_duplicate)
        self.groups = self.group_controller.groups
        self.add_group()

    @property
    def active_group(self):
        return self.group_controller.active

    def _editor_group(self):
        group = qt.QTabWidget()
        bar = ScopedTabBar(group, self.editors, lambda: self.groups, self.drop_editor, self.can_drop_editor,
                           focus_page=focus_tab_page)
        group.setTabBar(bar)
        bar.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
        bar.customContextMenuRequested.connect(lambda point: self.editor_tab_menu(group, point))
        group.setMinimumWidth(max(160, self.fontMetrics().horizontalAdvance('M') * 16))
        group.setTabsClosable(True)
        group.tabCloseRequested.connect(lambda index: self.close_document(group.widget(index)))
        group.tabBar().tabMoved.connect(self.editor_layout_changed)
        return group

    def editor_tab_menu(self, group, point):
        bar = group.tabBar()
        doc = group.widget(bar.tabAt(point))
        if doc is None:
            return
        menu = qt.QMenu(bar)
        populate_scoped_menu(menu, self.group_controller, doc, self.close_document,
                             closable=lambda tab: not self.closing and self.group_for(tab) is not None, merge=True)
        if getattr(doc, 'path', None):
            add_tab_action(menu, 'Reveal in Browser',
                           lambda: self.group_for(doc) is not None and self.browser.locate(doc.path))
            from ui_toolkit.qt.documents.tab_paths import copy_local_path
            add_tab_action(menu, 'Copy Path',
                           lambda: self.group_for(doc) is not None and copy_local_path(doc.path))
        menu.exec(bar.mapToGlobal(point))
        if isValid(menu):
            menu.deleteLater()

    def editor_layout_changed(self, *args):
        if not self.group_controller.changing:
            self.changed.emit()

    def _release_duplicate(self, doc, surviving):
        self.documents[doc.path] = surviving
        doc.release()

    def add_group(self):
        return self.group_controller.add()

    def split_right(self):
        source = self.current
        def open_split(group):
            if source:
                self.navigate_to(source.path, group=group, position=source.textCursor().position(),
                                 scroll=source.verticalScrollBar().value())
        self.group_controller.split(self.active_group, 'right', open_split)

    def close_group(self):
        return self.group_controller.merge(self.active_group)

    def remove_empty_groups(self):
        self.group_controller.prune()

    def can_drop_editor(self, doc, target, placement='tabs', index=None):
        return self.group_controller.can_move(doc, target, placement, index)

    def drop_editor(self, doc, target, placement='tabs', index=None):
        return self.group_controller.move(doc, target, placement, index)

    def move(self, direction):
        doc = self.current
        if not doc:
            return
        index = self.groups.index(self.active_group) + direction
        if index == len(self.groups):
            self.drop_editor(doc, self.active_group, 'right')
        elif 0 <= index < len(self.groups):
            self.drop_editor(doc, self.groups[index])
