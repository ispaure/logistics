"""
Generic folder sources, selection, and feature actions.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from collections import Counter
from pathlib import PosixPath, WindowsPath

from commonUtils.ui import pyside

from services.folders.managed_folders import LocalFolder
from services.folders.policy import folder_parts
from desktop.pages.workspaces.source_categories import LocalCategories, local_entries, remote_entries


LOCAL_SOURCE_NAME = 'Local'


class FolderTreePresentation:
    """Project discovered copies into the selectable desktop folder tree."""
    def __init__(self, page):
        self.page = page
        self._source_key = None
        self._indexed_sources = None
        self._items = {}
        self._branches = {}

    def refresh(self):
        page = self.page
        if page._closing or page._sources is None:
            return
        tree = page.folder_tree
        entries, entry_labels = self._selected_entries()
        with pyside.QSignalBlocker(tree):
            self._render_entries(entries, entry_labels)
            selected_item = page._entry_items.get(page._selected_entry_key)
            if selected_item is None:
                tree.setCurrentItem(None)
                tree.clearSelection()

        if selected_item is None:
            page._show_empty_state('Select a folder to browse its files.' if entries else None)
        elif tree.currentItem() is selected_item:
            # Details and connection state can change even if the selected row did not move.
            if not selected_item.isSelected():
                tree.setCurrentItem(selected_item)
            page._selection_changed(selected_item, selected_item)
        else:
            tree.setCurrentItem(selected_item)

    def _selected_entries(self):
        page = self.page
        selected_source = page._get_selected_source()
        credential = page.credential_combo.currentData()
        is_local = not selected_source.remote
        if is_local:
            if self._indexed_sources is not page._sources:
                self._categories = LocalCategories(page._sources)
                self._indexed_sources = page._sources
            entries, entry_labels = self._selected_local_entries(credential)
        else:
            entries, entry_labels = self._selected_remote_entries(selected_source.sources, credential)

        from features.rclone.smb.desktop_servers import is_server_context

        managed_server_keys = {
            page._entry_key(entry)
            for entry in entries
            if entry.remote_source == 'rclone'
            and entry.remote_context is not None
            and is_server_context(entry.remote_context)
        }
        if not is_local:
            # Reverse traversal keeps the first entry for each key and sets the order for sort ties.
            unique = {}
            for entry in reversed(entries):
                entry_key = page._entry_key(entry)
                deduplication_key = entry_key if entry_key in managed_server_keys else entry.name
                unique[deduplication_key] = entry
            entries = list(unique.values())

        # Show Legacy is about rclone remotes and their copies, not ordinary local folders.
        entries = [entry for entry in entries if page._entry_key(entry) in managed_server_keys
                   or (is_local and self._categories.category(entry) != 'Rclone')
                   or page.visibility.visible(workspace=entry.name)]
        entries.sort(key=lambda entry: (entry.name.casefold(), str(entry.remote_context)))
        return entries, entry_labels

    def _selected_local_entries(self, credential):
        page = self.page
        entries = local_entries(page._sources)
        category = page.local_source_tabs.tabData(page.local_source_tabs.currentIndex())
        if category is not None:
            entries = [entry for entry in entries if self._categories.category(entry) == category]

        hidden = self._hidden_credential_sources()
        if hidden and credential is None:
            # Copies that only a hidden (legacy) credential owns follow Show Legacy too.
            def paths(sources):
                return {entry.local.path for source in sources
                        for entry in remote_entries(source, page._local_folders) if entry.local is not None}
            shown = [source for source in page._remote_sources if source not in hidden]
            only_hidden = paths(hidden) - paths(shown)
            entries = [entry for entry in entries if entry.local.path not in only_hidden]

        if category == 'Rclone' and credential is not None:
            credential_paths = set()
            for source in page._remote_sources:
                if source.source.context == credential:
                    credential_paths.update(
                        entry.local.path for entry in remote_entries(source, page._local_folders)
                        if entry.local is not None
                    )
            entries = [entry for entry in entries if entry.local.path in credential_paths]

        entry_labels = {page._entry_key(entry): str(entry.local.path) for entry in entries}
        return entries, entry_labels

    def _selected_remote_entries(self, sources, credential):
        page = self.page
        entries = []
        entry_labels = {}
        hidden = self._hidden_credential_sources()
        for source in sources:
            if credential is not None and source.source.context != credential:
                continue
            if credential is None and source in hidden:
                continue

            for entry in remote_entries(source, page._local_folders):
                entries.append(entry)
                entry_labels[page._entry_key(entry)] = source.source.name

        return entries, entry_labels

    def _hidden_credential_sources(self):
        """Rclone credential sources hidden by Show Legacy, as in the Credential choices."""
        page = self.page
        return [source for source in page._remote_sources
                if source.feature_name == 'rclone' and not page.visibility.visible(credential=source.source.name)]

    def _render_entries(self, entries, entry_labels):
        page = self.page
        source_key = page._source_key(page.source_tabs.currentIndex())
        same_source = source_key == self._source_key
        previous_items = self._items if same_source else {}
        expanded = {path: item.isExpanded() for path, item in self._branches.items()} if same_source else {}
        paths, folder_rows = self._entry_paths(entries)
        root = page.folder_tree.invisibleRootItem()
        path_items = {(): root}
        children = {root: []}
        tree_items = {}
        entry_items = {}
        branches = {}

        for path, (parent_path, label) in paths.items():
            entry_key, entry = folder_rows.get(path, (None, None))
            key = ('group', path) if entry is None else ('entry', entry_key)
            item = previous_items.get(key)
            if item is None:
                item = pyside.QTreeWidgetItem([label])
                if entry is None:
                    font = item.font(0)
                    font.setBold(True)
                    item.setFont(0, font)
                    item.setFlags(item.flags() & ~pyside.Qt.ItemFlag.ItemIsSelectable)
            if entry is not None:
                self._update_entry_item(item, entry, entry_labels.get(entry_key, ''))
                entry_items[entry_key] = item

            parent = path_items[parent_path]
            if parent_path:
                branches[parent_path] = parent
            children[parent].append(item)
            children[item] = []
            path_items[path] = tree_items[key] = item

        for parent, ordered in children.items():
            self._reconcile_children(root, parent, ordered)
        for path, item in branches.items():
            is_expanded = expanded.get(path, True)
            if item.isExpanded() != is_expanded:
                item.setExpanded(is_expanded)

        self._source_key = source_key
        self._items = tree_items
        self._branches = branches
        page._entry_items = entry_items

    def _entry_paths(self, entries):
        """Lay out ordered paths, with a separate row for each same-named copy."""
        name_counts = Counter(entry.name for entry in entries)
        paths = {}
        folder_rows = {}
        for entry in entries:
            parts = folder_parts(entry.name)
            entry_key = self.page._entry_key(entry)
            parent_path = ()
            for index, label in enumerate(parts):
                path = (*parent_path, label)
                if index == len(parts) - 1:
                    if name_counts[entry.name] > 1:
                        path = (*path, entry_key)
                    folder_rows[path] = (entry_key, entry)
                paths.setdefault(path, (parent_path, label))
                parent_path = path
        return paths, folder_rows

    @staticmethod
    def _reconcile_children(root, parent, ordered):
        current = [parent.child(index) for index in range(parent.childCount())]
        if current == ordered:
            return
        keep = set(ordered)
        for index in reversed(range(len(current))):
            if current[index] not in keep:
                parent.takeChild(index)
        for index, item in enumerate(ordered):
            if parent.child(index) is item:
                continue
            old_parent = item.parent()
            if old_parent is None and item.treeWidget() is not None:
                old_parent = root
            if old_parent is not None:
                old_parent.takeChild(old_parent.indexOfChild(item))
            parent.insertChild(index, item)

    def _update_entry_item(self, item, entry, source_label):
        role = pyside.Qt.ItemDataRole.UserRole
        previous = item.data(0, role)
        if previous is None or self._entry_data(previous) != self._entry_data(entry):
            item.setData(0, role, entry)
        copy_label = getattr(entry.local, 'storage_label', 'Local') if entry.local is not None else 'Remote'
        tooltip = '\n'.join(filter(None, (entry.name, copy_label.replace('LocalCrypt', 'Encrypted Copy'),
                                          source_label, str(entry.local.path) if entry.local is not None else '')))
        if item.toolTip(0) != tooltip:
            item.setToolTip(0, tooltip)
        self.page._style_folder_item(item, entry)

    @staticmethod
    def _entry_data(entry):
        # Standard discovery recreates path wrappers. Keep new opaque provider payloads
        # even when their display keys match the previous snapshot.
        local = entry.local.path if type(entry.local) is LocalFolder else id(entry.local)
        context = entry.remote_context
        if type(context) not in (str, PosixPath, WindowsPath):
            context = id(context)
        return entry.name, local, entry.remote_name, entry.remote_source, context, entry.storage_scope
