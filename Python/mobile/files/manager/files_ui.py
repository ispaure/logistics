"""Native local file management; shared operations own transfer correctness."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


import toga
from toga.style import Pack
from .browsing import FileBrowsing
from .item_actions import FileItemActions
from .picker_delegation import EditorPickerDelegation
from .selection import FileSelectionUI


class FilesUI(FileBrowsing, FileItemActions, EditorPickerDelegation, FileSelectionUI):
    """Host commands of the Workspaces file manager.

    Browsing, item actions, bulk selection and the editor picker's entry points
    live in the sibling modules named in the bases.
    """

    def file_operations(self):
        if not hasattr(self, '_file_operations'):
            from ...app.composition.presentation import file_operations
            self._file_operations = file_operations(self)
        return self._file_operations

    def set_file_items(self, items):
        self.file_selection.items = ['Select an item…', *items]
        # Toga 0.5.7's iOS picker can retain its previous row count after a
        # source update, selecting the wrong item until the picker is opened.
        picker = getattr(self.file_selection._impl, 'native_picker', None)
        if picker is not None:
            picker.reloadAllComponents()
        if items:
            self.file_selection.value = 'Select an item…'

    def build_file_manager(self):
        return toga.Button('Manage local files and folders', on_press=self.show_files, style=Pack(height=48))


    async def edit_local_comic_folder(self, widget=None, **kwargs):
        return await self.comic_batch_controller().edit_local_comic_folder(widget, **kwargs)

    def retire_private_comic_batch(self, *, view=None, stale_only=False):
        return self.comic_batch_controller().retire_private_comic_batch(view=view, stale_only=stale_only)

    async def edit_private_comic_folder(self, **kwargs):
        return await self.comic_batch_controller().edit_private_comic_folder(**kwargs)
