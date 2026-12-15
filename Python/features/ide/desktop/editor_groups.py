"""IDE workspace editor groups: up to three tab columns, splitting, closing and dragging files between them."""

from commonUtils.ui import pyside as qt
from commonUtils.ui.workspaces.scoped_tabs import ScopedTabBar


class _FileTabBar(ScopedTabBar):
    def tabInserted(self, index):
        super().tabInserted(index)
        button = self.tabButton(index, qt.QTabBar.ButtonPosition.RightSide)
        if button is not None:
            button.setFixedSize(20, 20)
            button.setIconSize(qt.QSize(16, 16))

    def mouseReleaseEvent(self, event):
        clicked = None
        if event.button() == qt.Qt.MouseButton.LeftButton and not self.dragging:
            index = self.tabAt(event.position().toPoint())
            if index >= 0 and self.group.widget(index) is self.view:
                clicked = self.view
        super().mouseReleaseEvent(event)
        # A click finishes tab navigation. Keyboard navigation and drag gestures
        # still use the tab bar's own focus handling.
        if clicked is not None and clicked is self.group.currentWidget():
            clicked.setFocus(qt.Qt.FocusReason.MouseFocusReason)


class EditorGroupsMixin:
    """Editor column behaviour for ``ProjectWorkspace``."""

    def add_group(self):
        if len(self.groups) >= 3:
            return None
        group = qt.QTabWidget()
        group.setTabBar(_FileTabBar(group, self.editors, lambda: self.groups, self.drop_editor, self.can_drop_editor))
        # Keep file tabs compact independently of the outer project headers.
        group.tabBar().setStyleSheet('QTabBar::tab { padding: 0px 10px; }')
        group.setMinimumWidth(max(160, self.fontMetrics().horizontalAdvance('M') * 16))
        group.setTabsClosable(True)
        group.tabCloseRequested.connect(lambda index: self.close_document(group.widget(index)))
        group.currentChanged.connect(lambda index: self.activate(group))
        group.tabBar().tabMoved.connect(self.changed)
        self.groups.append(group)
        self.editors.addWidget(group)
        self.active_group = group
        self.editors.setSizes([1] * len(self.groups))
        self.changed.emit()
        return group

    def split_right(self):
        source = self.current
        group = self.add_group()
        if source and group:
            self.navigate_to(source.path, group=group, position=source.textCursor().position(),
                             scroll=source.verticalScrollBar().value())

    def close_group(self):
        if len(self.groups) == 1:
            return
        group = self.active_group
        # Closing a layout column retains every buffer by moving its tabs.
        target = self.groups[max(0, self.groups.index(group) - 1)]
        if target is group:
            target = self.groups[1]
        while group.count():
            doc = group.widget(0)
            if self.view_for(doc.path, target):
                self.close_document(doc, prune=False)
            else:
                group.removeTab(0)
                target.addTab(doc, self.document_icon(doc), doc.title)
        self.groups.remove(group)
        group.setParent(None)
        group.deleteLater()
        self.activate(target)

    def remove_empty_groups(self):
        for group in tuple(self.groups):
            if group.count() == 0 and len(self.groups) > 1:
                self.groups.remove(group)
                group.setParent(None)
                group.deleteLater()
        if self.active_group not in self.groups:
            self.activate(self.groups[0])

    def can_drop_editor(self, doc, target, placement='tabs', index=None):
        source = self.group_for(doc)
        if source is None or target not in self.groups or self.closing:
            return False
        if placement == 'tabs' or (placement in ('left', 'right') and not target.count()):
            return True
        if placement not in ('left', 'right'):
            return False
        # A single-file column is repositioned, not duplicated. Its own edge
        # would make no layout change and should not show a misleading preview.
        if source.count() == 1:
            return source is not target
        return len(self.groups) < 3

    def drop_editor(self, doc, target, placement='tabs', index=None):
        if not self.can_drop_editor(doc, target, placement, index):
            return False
        source = self.group_for(doc)
        if not target.count():
            placement = 'tabs'
        if placement != 'tabs':
            if source.count() == 1:
                self.groups.remove(source)
                position = self.groups.index(target) + (placement == 'right')
                self.groups.insert(position, source)
                self.editors.insertWidget(position, source)
                self.activate(source)
                doc.setFocus()
                self.changed.emit()
                return True
            position = self.groups.index(target) + (placement == 'right')
            target = self.add_group()
            self.groups.remove(target)
            self.groups.insert(position, target)
            self.editors.insertWidget(position, target)
        if source is target:
            destination = max(0, min(index if index is not None else target.count()-1, target.count()-1))
            target.tabBar().moveTab(source.indexOf(doc), destination)
        else:
            existing = self.view_for(doc.path, target)
            if existing:
                self.close_document(doc)
                doc = existing
            else:
                source.removeTab(source.indexOf(doc))
                target.insertTab(target.count() if index is None else index, doc, self.document_icon(doc), doc.title)
        target.setCurrentWidget(doc)
        self.activate(target)
        self.remove_empty_groups()
        doc.setFocus()
        self.changed.emit()
        return True

    def move(self, direction):
        doc = self.current
        if not doc:
            return
        index = self.groups.index(self.active_group) + direction
        if index == len(self.groups) and len(self.groups) < 3:
            self.add_group()
        if 0 <= index < len(self.groups):
            self.drop_editor(doc, self.groups[index])
