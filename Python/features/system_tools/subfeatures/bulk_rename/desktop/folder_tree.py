"""Bulk rename folder tree: a lightweight folder view and revealing the current folder in it."""

from pathlib import Path

from commonUtils.ui import pyside as qt


class FolderIconProvider(qt.QFileIconProvider):
    """Avoid MIME/content inspection of unrelated files in ancestor folders."""

    def type(self, info):
        return 'Folder' if info.isDir() else 'File'

    def icon(self, value):
        if isinstance(value, qt.QFileInfo):
            value = self.IconType.Folder if value.isDir() else self.IconType.File
        return super().icon(value)


class FolderTree(qt.QTreeView):
    """Preserve a visible selection across deferred model layout changes."""

    def __init__(self, model):
        super().__init__()
        self.setModel(model)
        self.setHorizontalScrollMode(qt.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._was_visible = False
        self._layout_timer = qt.QTimer(self)
        self._layout_timer.setSingleShot(True)
        self._layout_timer.timeout.connect(self._restore_visibility)
        model.layoutAboutToBeChanged.connect(self._remember_visibility)
        model.rowsAboutToBeInserted.connect(self._remember_visibility)
        model.layoutChanged.connect(self._layout_changed)
        model.rowsInserted.connect(self._layout_changed)

    def scrollTo(self, index, hint=qt.QAbstractItemView.ScrollHint.EnsureVisible):
        super().scrollTo(index, hint)
        rectangle = self.visualRect(index)
        if (not rectangle.isEmpty()
                and (rectangle.left() >= self.viewport().width() or rectangle.right() < 0)):
            # QTreeView can align the column instead of the indented label.
            # Preserve the requested row's visibility after deferred layouts too.
            scrollbar = self.horizontalScrollBar()
            scrollbar.setValue(scrollbar.value() + rectangle.left() - self.indentation())

    def _remember_visibility(self, *_):
        if not self.isVisible():
            return
        rectangle = self.visualRect(self.currentIndex())
        self._was_visible |= not rectangle.isEmpty() and self.viewport().rect().intersects(rectangle)

    def _layout_changed(self, *_):
        if self._was_visible:
            self._layout_timer.start(0)

    def _restore_visibility(self):
        self._was_visible = False
        if not self.isVisible():
            return
        self.doItemsLayout()
        index = self.currentIndex()
        # Preserve selection visibility across queued sorting/insertion, without
        # reopening collapsed branches or following a user who scrolled away.
        if not self.visualRect(index).isEmpty():
            self.scrollTo(index, qt.QAbstractItemView.ScrollHint.EnsureVisible)

    def hideEvent(self, event):
        self._layout_timer.stop()
        self._was_visible = False
        super().hideEvent(event)


class FolderRevealMixin:
    """Reveal ``BulkRenameWidget``'s current folder as Qt loads the tree asynchronously."""

    def _folder_directory_loaded(self, path):
        self._loaded_tree_directories.add(Path(path))
        pending = self._folder_reveal_pending
        # Qt populates directories asynchronously. Retry only loads on the
        # requested branch, and leave user-expanded/collapsed branches alone.
        if pending is not None and Path(path) in (pending, *pending.parents):
            # Let Qt apply its queued directory sorting/layout before scrolling.
            self._folder_reveal_timer.start(0)

    def _reveal_current_folder(self):
        path = self._folder_reveal_pending
        if path is None:
            return
        branch = (*reversed(path.parents), path)
        # A leaf index may not exist until its parent has been fetched. Load
        # and expand from the filesystem root down, so retrying a missing leaf
        # cannot leave its ancestors permanently unloaded.
        for folder in branch:
            index = self.folder_model.index(str(folder))
            if not index.isValid():
                self._folder_reveal_timer.start(50)
                return
            # Empty folders need an explicit load even when Qt will not expand
            # them. Expansion alone does not guarantee directoryLoaded.
            if self.folder_model.canFetchMore(index):
                self.folder_model.fetchMore(index)
            self.folder_tree.expand(index)
        depth = len(branch)
        # A deep branch can indent beyond a narrow sidebar column, giving its
        # row a zero-width visual rect and preventing scrollTo from revealing it.
        width = depth * self.folder_tree.indentation() + self.folder_tree.fontMetrics().horizontalAdvance(path.name) + 48
        if self.folder_tree.columnWidth(0) < width:
            self.folder_tree.setColumnWidth(0, width)
        self.folder_tree.setCurrentIndex(index)
        self.folder_tree.doItemsLayout()
        self.folder_tree.scrollTo(index, qt.QAbstractItemView.ScrollHint.PositionAtCenter)
        # An index can exist before its parents' rows have arrived. Keep the
        # pending reveal until the selected folder is actually in the view.
        rectangle = self.folder_tree.visualRect(index)
        # Some already-populated ancestors never emit directoryLoaded for this
        # model. Require stable visible geometry instead of waiting forever for
        # every ancestor notification, then respect manual tree scrolling.
        geometry = (path, rectangle.getRect(), self.folder_tree.verticalScrollBar().maximum())
        settled = geometry == getattr(self, '_folder_reveal_geometry', None)
        self._folder_reveal_geometry = geometry
        if settled and not rectangle.isEmpty() and self.folder_tree.viewport().rect().intersects(rectangle):
            self._folder_reveal_pending = None
            self._folder_reveal_geometry = None
        else:
            # Directory notifications can precede queued row insertion/layout.
            # Keep retrying the active request until its row has settled.
            self._folder_reveal_timer.start(50)
