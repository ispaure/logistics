"""Library-scoped document tabs with independent editor and resource lifetimes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath
from shiboken6 import isValid
from commonUtils.ui import pyside as qt
from commonUtils.ui.workspaces.scoped_groups import ScopedGroups
from commonUtils.ui.workspaces.scoped_tabs import ScopedTabBar
from commonUtils.ui.workspaces.tab_commands import add_tab_action, focus_tab_page, populate_scoped_menu
from .window import NotesLibraryWindow
from ...document.desktop.pane import NotesDocumentPane
from ...core.documents import NEURAL_VIEW_ENTRY, entry_name


class LibraryTabs(qt.QStackedWidget):
    def __init__(self, owner, label):
        super().__init__()
        self.owner, self.label = owner, label
        self.documents = {}
        self.splitter = qt.QSplitter()
        self.addWidget(owner.welcome)
        self.addWidget(self.splitter)
        self.group_controller = ScopedGroups(self.splitter, self._library_group, self._active_document_changed,
                                             movable=self._movable, transferred=self._transferred)
        self.groups = self.group_controller.groups
        self.add_group()
        self.setCurrentWidget(owner.welcome)

    @property
    def current(self):
        child = self.active_group.currentWidget() if self.active_group in self.groups else None
        return child if child in self.documents else None

    @property
    def active_group(self):
        return self.group_controller.active

    def _movable(self, child):
        return (child in self.documents and not (child.closing or child.locked or child.pending_close
                                                 or self.owner.closing or self.owner.locked))

    def _transferred(self, child, group):
        self.documents[child]['group'] = group

    def parent_folder(self, child):
        if child.index < 0 or child.closing or self.path(child) == NEURAL_VIEW_ENTRY:
            return
        group = self.documents[child]['group']
        group.setCurrentWidget(child)
        self.activate(group)
        parent = str(PurePosixPath(self.path(child)).parent)
        self.owner.reveal_folder('' if parent == '.' else parent)

    def add_group(self, position=None):
        return self.group_controller.add(position)

    def _library_group(self):
        group = qt.QTabWidget()
        group.setDocumentMode(True)
        group.setMinimumWidth(240)
        group.setTabBar(ScopedTabBar(group, self.splitter, lambda: self.groups, self.move, self.can_move,
                                     external_drop=self.drop_file, focus_page=self.focus_page))
        group.setTabsClosable(True)
        group.tabCloseRequested.connect(lambda index: self.close_tab(group.widget(index), frame=True))
        group.tabBar().setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
        group.tabBar().customContextMenuRequested.connect(lambda point: self.menu(group, point))
        return group

    def path(self, child):
        return child.history[child.index] if child.index >= 0 else self.documents[child]['path']

    def activate(self, group):
        self.group_controller.activate(group)

    def _active_document_changed(self, group):
        child = group.currentWidget()
        if child in self.documents and not child.closing:
            self.owner.activate_document(child)

    def drop_file(self, event, group, position, commit):
        from ui_toolkit.qt.documents.file_drops import LIBRARY_PATHS, library_token, read_drop
        owner = self.owner
        if (owner.library is None or owner.locked or owner.closing or owner.progress.busy
                or event.source() is not owner.tree or not event.mimeData().hasFormat(LIBRARY_PATHS)):
            return False
        files = read_drop(event.mimeData())
        if files is None or files.library != library_token(owner) or len(files.entries) != 1:
            return False
        path, directory = files.entries[0]
        if directory:
            return False
        if commit:
            owner.open_note(path, new_tab=True, group=group, position=position)
        return True

    def open(self, path, *, fragment='', remember=True, index=None, replace=False, group=None, position=None):
        if group is not None and group not in self.groups:
            return None
        if replace and self.current is not None:
            child = self.current
            if child.progress.busy or child.closing:
                return child
            if getattr(self.owner, 'edit_created', None) == path:
                child.edit_created, self.owner.edit_created = path, None
            if self.path(child) != path:
                child.open_note(path, fragment=fragment, remember=remember, index=index)
            elif fragment:
                child.viewer.browser.scrollToAnchor(fragment)
            return child
        for child in self.documents:
            if not child.closing and self.path(child) == path:
                moved = False
                if group is not None:
                    old_group = self.documents[child]['group']
                    if old_group is group and position is not None and old_group.indexOf(child) < position:
                        position -= 1
                    moved = self.group_controller.move(child, group, 'tabs', position, select=True)
                group = self.documents[child]['group']
                if not moved:
                    with self.group_controller.changing_layout():
                        group.setCurrentWidget(child)
                    self.activate(group)
                if fragment:
                    child.viewer.browser.scrollToAnchor(fragment)
                return child
        child = NotesDocumentPane(self.owner, self.label)
        self.owner.operation_footer.layout().addWidget(child.operation_footer, 1)
        child.open_card.hide()
        child.new_card.hide()
        child.viewer.new_action.triggered.disconnect()
        child.viewer.new_action.triggered.connect(self.owner.new_note)
        if getattr(self.owner, 'edit_created', None) == path:
            child.edit_created, self.owner.edit_created = path, None
        group = group if group is not None else self.active_group
        self.documents[child] = dict(group=group, path=path,
                                     pending=(path, fragment, remember, index))
        child.idle.connect(lambda child=child: self.ready(child))
        child.document_saved.connect(lambda child=child: self.refresh_connections(exclude=child))
        child.document_saved.connect(self.owner.invalidate_search_interfaces)
        # Board and text saves finish outside the tab's own progress; a window
        # waiting on them closes once they land.
        child.document_saved.connect(lambda: qt.QTimer.singleShot(
            0, self.owner, lambda: self.owner.close() if isValid(self.owner) and self.owner.pending_close else None))
        child.closed.connect(lambda child=child: self.detach(child))
        child.destroyed.connect(lambda obj=None, child=child: self.detach(child))
        child.viewer.editor.document().modificationChanged.connect(
            lambda dirty: self.update_tab_details(child, dirty=dirty))
        self.update_tab_details(child)
        group.insertTab(group.count() if position is None else position, child, entry_name(path))
        group.setCurrentWidget(child)
        self.setCurrentWidget(self.splitter)
        child.show()
        return child

    def update_tab_details(self, child, *, dirty=None):
        record = self.documents.get(child)
        if record is None:
            return
        if child.locked:
            return
        path = record['path']
        provider = self.owner.provider
        # Keep private identities inside their library's virtual namespace.
        identity = path if getattr(provider, 'private', False) else provider.root / path
        child.setProperty('workspace_tab_tooltip', str(identity))
        if dirty is not None:
            child.setProperty('workspace_tab_dirty', dirty)
        group = record['group']
        index = group.indexOf(child)
        if index >= 0:
            group.setTabText(index, entry_name(path))
            group.tabBar().refresh_tab_details(index)

    def refresh_connections(self, *, exclude=None):
        for child in self.documents:
            if child is not exclude and not child.progress.busy and not child.closing:
                child.refresh_connections()

    def ready(self, child):
        if child not in self.documents or not isValid(self.owner):
            return
        record = self.documents[child]
        for action in child.findChildren(qt.QAction):
            action.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            if action is not child.save_action and qt.QKeySequence(qt.QKeySequence.StandardKey.Save) in action.shortcuts():
                action.setShortcuts([])
        pending = record['pending']
        if pending is not None and child.library is not None and not child.closing:
            record['pending'] = None
            path, fragment, remember, index = pending
            child.open_note(path, fragment=fragment, remember=remember, index=index)
            return
        if child.index >= 0 and not child.closing:
            record['path'] = self.path(child)
            self.update_tab_details(child)
        if child is self.current and not child.closing:
            self.owner.activate_document(child)
        if child.progress._result[1]:
            self.owner.pending_close = False
        elif self.owner.pending_close or self.owner.closing:
            qt.QTimer.singleShot(0, self.owner, self.owner.close)
        self.owner.idle.emit()

    def detach(self, child):
        record = self.documents.pop(child, None)
        if record is not None and isValid(child.operation_footer) and isValid(self.owner.operation_footer):
            self.owner.operation_footer.layout().removeWidget(child.operation_footer)
            child.operation_footer.hide()
            child.operation_footer.deleteLater()
        if record is None or not isValid(self) or not isValid(self.owner) or not isValid(self.owner.up):
            return
        group = record['group']
        if not isValid(child):
            # QObject.destroyed can precede QStackedWidget removing its page.
            qt.QTimer.singleShot(0, self, self._finish_detach)
            return
        with self.group_controller.changing_layout():
            if isValid(group) and group.indexOf(child) >= 0:
                group.removeTab(group.indexOf(child))
        self._finish_detach()

    def _finish_detach(self):
        if not isValid(self.owner) or not isValid(self.owner.up):
            return
        with self.group_controller.changing_layout():
            self.trim_groups()
        if not self.documents and not self.owner.closing:
            self.owner.clear_document()
            self.setCurrentWidget(self.owner.welcome)
        elif self.documents:
            self.activate(self.active_group)

    def trim_groups(self):
        self.group_controller.prune()

    def close_tab(self, child, *, approved=False, frame=False):
        """``frame`` is a user close: show the closed note in Files afterwards."""
        if child not in self.documents or not isValid(child):
            return True
        path = self.path(child)
        if approved:
            child.closing = True
        if not child.prepare_close():
            return False
        if not child.close():
            return False
        if frame and isValid(self.owner) and not self.owner.closing:
            self.owner.frame_note(path)
        return True

    def close_all(self, *, approved=False):
        ready = True
        for child in list(self.documents):
            if not self.close_tab(child, approved=approved):
                ready = False
        return ready

    def can_leave(self, *, defer_discard=False):
        return all(child.closing or child.can_leave_document(defer_discard=defer_discard) for child in list(self.documents))

    def can_move(self, child, target, placement, index):
        return self.group_controller.can_move(child, target, placement, index)

    def move(self, child, target, placement='tabs', index=None):
        return self.group_controller.move(child, target, placement, index)

    def focus_page(self, child, reason):
        if child not in self.documents or child.locked or child.closing:
            return
        page = child.document_stack.currentWidget()
        editor = getattr(page, 'editor', None)
        if isinstance(editor, qt.QWidget) and editor.isVisibleTo(page) and editor.isEnabled():
            editor.setFocus(reason)
        else:
            focus_tab_page(page, reason)

    def close_active_tab(self):
        child = self.current
        return self.close_tab(child) if child is not None else False

    def menu(self, group, point):
        bar = group.tabBar()
        child = group.widget(bar.tabAt(point))
        if child not in self.documents:
            return
        menu = qt.QMenu(bar)
        populate_scoped_menu(menu, self.group_controller, child,
                             lambda tab: self.close_tab(tab, frame=True),
                             closable=lambda tab: tab in self.documents and not tab.closing, merge=True)
        def local_note_path():
            if (child not in self.documents or child.locked or child.closing or child.index < 0
                    or self.path(child) == NEURAL_VIEW_ENTRY):
                return None
            from ui_toolkit.qt.documents.tab_paths import local_tab_path
            return local_tab_path(self.path(child), child.provider)

        if local_note_path() is not None:
            from ui_toolkit.qt.documents.tab_paths import copy_local_path
            add_tab_action(menu, 'Reveal in Browser',
                           lambda: local_note_path() and self.parent_folder(child))
            add_tab_action(menu, 'Copy Path', lambda: copy_local_path(local_note_path()))
        menu.exec(bar.mapToGlobal(point))
        if isValid(menu):
            menu.deleteLater()

    def remap(self, change):
        for child in list(self.documents):
            current = self.path(child)
            if change.removes(current):
                self.close_tab(child, approved=True)
                continue
            # Preserve history occurrences and cursor, even when the same file
            # appears more than once or only an earlier visit was affected.
            child.history, index = change.history(child.history, child.index)
            child.index = index
            child.positions = change.positions(child.positions)
            path = change.remap(current)
            self.documents[child]['path'] = path
            self.update_tab_details(child)
            child.back.setEnabled(index > 0)
            child.forward.setEnabled(0 <= index < len(child.history) - 1)
            if path != current and not child.progress.busy:
                child.open_note(path, remember=False, index=index)
        self.activate(self.active_group)


class TabbedNotesLibrary(NotesLibraryWindow):
    document_destination = 'notes_library'
    def __init__(self, factory, label, **kwargs):
        self.document_tabs = None
        super().__init__(factory, label, **kwargs)
        tabs = LibraryTabs(self, label)
        old = self.split.replaceWidget(1, tabs)
        old.hide()
        old.setParent(self)
        self.document_tabs = tabs
        from ...neural_view.desktop.page import install_neural_view_button
        install_neural_view_button(self)
        self.viewer.status.clear()
        self.navigation.hide()
        self.controls_bar.hide()
        self.tools_bar.hide()
        self.links_button.hide()
        self.navigation.set_shortcuts_enabled(False)
        self.save_action.setShortcuts([])
        self.resize(1200, 800)

    @property
    def neural_view(self):
        """Neural view page of the focused tab, while it shows the Neural view."""
        from ...neural_view.desktop.page import current_neural_view
        return current_neural_view(self) if self.document_tabs is not None else None

    def open_note(self, path, *, remember=True, fragment='', index=None, resolve_link=False, new_tab=False,
                  group=None, position=None):
        if self.document_tabs is None:
            return super().open_note(path, remember=remember, fragment=fragment, index=index, resolve_link=resolve_link)
        if self.progress.busy or self.library is None or self.locked or self.closing:
            return
        if path == NEURAL_VIEW_ENTRY:
            return self.document_tabs.open(path, remember=remember, index=index, replace=not new_tab)
        if resolve_link and self.document_tabs.current is not None:
            return self.document_tabs.current.open_note(path, fragment=fragment, resolve_link=True)
        try:
            path = self.library.contained(path)
        except ValueError as error:
            self.viewer.status.setText(str(error))
            return
        from features.notes_library.files.previews import is_video_file
        if is_video_file(path):
            document = self.document_tabs.current
            return (document if document is not None else self).open_video_file(path)
        return self.document_tabs.open(path, fragment=fragment, remember=remember, index=index, replace=not new_tab,
                                       group=group, position=position)

    def activate_document(self, child, *, remember=True, index=None):
        for document in self.document_tabs.documents:
            document.operation_footer.setVisible(document is child)
        self.refresh_commands()
        if child.index < 0:
            self.clear_document()
            self.idle.emit()
            return
        self.document_resource_path = child.document_resource_path
        self.document_provider = child.provider
        # The outer owner projects the focused document for shared library tools.
        # Switching tabs must never append to any document's history.
        self.history, self.index = list(child.history), child.index
        self.back.setEnabled(child.index > 0)
        self.forward.setEnabled(0 <= child.index < len(child.history) - 1)
        self.up.setEnabled(child.history[child.index] != NEURAL_VIEW_ENTRY)
        self.refresh_connections()
        self.idle.emit()

    def navigate(self, offset):
        if self.document_tabs is None:
            return super().navigate(offset)
        child = self.document_tabs.current
        if child is not None:
            child.navigate(offset)

    def parent_folder(self):
        if self.document_tabs is None:
            return super().parent_folder()
        child = self.document_tabs.current
        if child is not None:
            self.document_tabs.parent_folder(child)

    @property
    def document_saving(self):
        if self.document_tabs is None:
            return super().document_saving
        return any(child.document_saving for child in self.document_tabs.documents if not child.closing)

    def can_leave_document(self, *, defer_discard=False):
        if self.document_tabs is None:
            return super().can_leave_document(defer_discard=defer_discard)
        return self.document_tabs.can_leave(defer_discard=defer_discard)

    def cancel_close_decision(self):
        super().cancel_close_decision()
        if self.document_tabs is not None:
            for child in self.document_tabs.documents:
                child.cancel_close_decision()

    def finish_close_decision(self):
        if self.document_tabs is None:
            return super().finish_close_decision()
        return all(child.finish_close_decision() for child in self.document_tabs.documents)

    def defer_after_save(self, callback):
        if self.document_tabs is None:
            return super().defer_after_save(callback)
        for child in self.document_tabs.documents:
            if child.document_saving:
                child.defer_after_save(callback)
                return

    def save_current_document(self):
        if self.document_tabs is None:
            return super().save_current_document()
        child = self.document_tabs.current
        return child.save_current_document() if child is not None and child.index >= 0 else False

    def mutate(self, *args, **kwargs):
        if self.document_tabs is not None and any(
                child.progress.busy and child.pending[0] == 'note'
                for child in self.document_tabs.documents):
            return
        deleted = kwargs.get('deleted')
        if self.document_tabs is not None and deleted and any(
                self.document_tabs.path(child) == deleted or
                self.document_tabs.path(child).startswith(deleted + '/')
                for child in self.document_tabs.documents):
            kwargs['leave'] = True
        super().mutate(*args, **kwargs)
        if self.document_tabs is not None and self.progress.busy:
            self.document_tabs.setEnabled(False)

    def completed(self, result, error):
        mutation = self.pending if self.pending[0] == 'mutation' else None
        super().completed(result, error)
        if self.document_tabs is not None and not self.locked:
            self.document_tabs.setEnabled(True)
            if mutation is not None and not error:
                self.document_tabs.remap(result.change)
                self.document_tabs.refresh_connections()

    def clear_document(self):
        if self.document_tabs is None:
            return super().clear_document()
        self.document_resource_path = None
        self.document_provider = None
        self.history, self.index = [], -1
        for button in (self.back, self.forward, self.up):
            button.setEnabled(False)
        self.cancel_connections()
        self.links_tree.clear()
        self.backlinks_tree.clear()

    def clear_content(self):
        if self.document_tabs is not None:
            for child in list(self.document_tabs.documents):
                child.retire()
        super().clear_content()

    def prepare_close(self):
        ready = super().prepare_close()
        if not ready or self.document_tabs is None:
            return ready
        ready = self.document_tabs.close_all(approved=True)
        if not ready and self.closing:
            # Tabs cancel their background reads; close once those stop.
            qt.QTimer.singleShot(100, self, lambda: self.close() if isValid(self) and self.closing else None)
        return ready

