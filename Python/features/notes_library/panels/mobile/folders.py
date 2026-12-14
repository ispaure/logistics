"""Collapsing and expanding the mobile Files tree's folders and marking the selected row."""

EXPAND_ALL_FOLDER_LOADS = 200


class FolderExpansion:
    """The folder toggle above the Files tree and the selected row's style."""

    def folders_collapsed(self):
        """True when folders exist below the root and none of them is open."""
        return not (self.expanded - {self.root}) and any(
            row['directory'] for row in self.folders.get(self.root, ()))

    def sync_folder_toggle(self):
        button = getattr(self, 'folder_toggle_button', None)
        mode = 'expand' if self.folders_collapsed() else 'collapse'
        if button is None or mode == self.folder_toggle_mode:
            return
        self.folder_toggle_mode = mode
        self.host.presentation.apply_icon(
            button, mode, 'Expand all folders' if mode == 'expand' else 'Collapse all folders',
            preserve_layout=True)

    def toggle_folders(self, widget=None, **kwargs):
        if getattr(self, 'folder_toggle_mode', 'collapse') == 'expand':
            self.expand_folders()
        else:
            self.collapse_folders()

    def collapse_folders(self, widget=None, **kwargs):
        self.expand_generation = getattr(self, 'expand_generation', 0) + 1
        if not self.valid():
            return
        self.expanded = {self.root}
        self.boards = {}
        self.render_tree()

    def expand_folders(self, widget=None, **kwargs):
        if not self.valid():
            return
        self.expand_generation = generation = getattr(self, 'expand_generation', 0) + 1
        task = self.host.loop.create_task(self._expand_folders(generation))
        self.expand_task = task
        return task

    async def _expand_folders(self, generation):
        """Open every folder, listing unloaded ones sequentially within a bound."""
        loads = EXPAND_ALL_FOLDER_LOADS
        while self.valid() and generation == self.expand_generation:
            self.expanded |= {row['path'] for rows in self.folders.values()
                              for row in rows if row['directory']}
            pending = next((path for path in sorted(self.expanded)
                            if path not in self.folders and path not in self.loading), None)
            if pending is None or loads <= 0:
                break
            loads -= 1
            if not await self.load_folder(pending):
                # Leave an unreadable folder closed rather than retrying it.
                self.expanded.discard(pending)
        if self.valid() and generation == self.expand_generation:
            self.render_tree()

    def update_tree_selection(self):
        if getattr(self.rows, 'recycled', False):
            self.rows.select_path()
            return
        # Opening changes only selection. Keep the detached native file rows
        # instead of rebuilding up to fifty buttons on the opening path.
        for row in self.rows.children:
            button = next((child for child in row.children if hasattr(child, 'tree_path')), None)
            if button is not None:
                selected = button.tree_path == self.selected_path
                if getattr(row, '_notes_selected', None) != selected:
                    self.style_tree_selection(row, button, selected)

    def style_tree_selection(self, row, button, selected):
        self.host.highlight_entry(row, selected)
        self.host.presentation.surface(row, radius=8 if selected else 0,
            background='notes_selection' if selected else 'transparent',
            outlined=False, eink_outlined=selected, eink_selected=selected)
        self.host.presentation.surface(button, radius=0, background='transparent',
            foreground='text', outlined=False, eink_outlined=False, eink_selected=selected)
        row._notes_selected = selected
