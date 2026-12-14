"""Library Settings (File menu): settings the library keeps in ``.noteslibrary/settings.json``."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from commonUtils.ui import pyside as qt
from commonUtils.ui.settings.forms import settings_form
from ui_toolkit.qt.prompts import show_error
from ..config.library_folder import (
    BESIDE_NOTE, DEFAULT_ATTACHMENT_FOLDER, LibrarySettings, clean_folder, read_settings, save_settings)
from ..obsidian_compat.vault_config import attachment_folder_setting


class LibrarySettingsDialog(qt.QDialog):
    def __init__(self, library, parent=None):
        super().__init__(parent)
        self.library = library
        self.setWindowTitle('Library Settings')
        settings = read_settings(library)
        vault = attachment_folder_setting(library) if settings.attachment_folder is None else None

        heading = qt.QLabel('Pasted and dropped files')
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        explanation = qt.QLabel('Pictures pasted into a note, and files dropped in from outside the library, '
                                'are saved here. Links to them follow the library when it moves.')
        explanation.setWordWrap(True)
        self.beside = qt.QRadioButton('Next to the note they are added to')
        self.in_folder = qt.QRadioButton('In one folder of the library')
        self.folder = qt.QLineEdit(DEFAULT_ATTACHMENT_FOLDER if settings.folder is None else settings.folder)
        self.folder.setPlaceholderText('Top level of the library')
        self.folder.setAccessibleName('Attachment folder')
        self.choose = qt.QPushButton('Choose…')
        self.choose.clicked.connect(self.choose_folder)
        folder_row = qt.QHBoxLayout()
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(self.choose)
        form = settings_form()
        form.addRow('Folder', folder_row)
        (self.beside if settings.folder is None else self.in_folder).setChecked(True)
        self.beside.toggled.connect(self.sync)
        note = qt.QLabel(f'Until you choose here, the vault’s own setting is used (“{vault}”).' if vault else '')
        note.setWordWrap(True)
        note.setVisible(bool(vault))

        buttons = qt.QDialogButtonBox(qt.QDialogButtonBox.StandardButton.Save
                                      | qt.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        self.save_button = buttons.button(qt.QDialogButtonBox.StandardButton.Save)
        self.save_button.setEnabled(library.writable)
        layout = qt.QVBoxLayout(self)
        for widget in (heading, explanation, self.beside, self.in_folder):
            layout.addWidget(widget)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addStretch(1)
        layout.addWidget(buttons)
        self.resize(460, self.sizeHint().height())
        self.sync()

    def sync(self):
        enabled = self.in_folder.isChecked() and self.library.writable
        self.folder.setEnabled(enabled)
        self.choose.setEnabled(enabled)

    def library_folder(self):
        return Path(self.library.provider.root) / (self.library.root or '')

    def choose_folder(self):
        base = self.library_folder()
        start = base / (self.folder.text().strip() or '')
        chosen = qt.QFileDialog.getExistingDirectory(self, 'Choose the Attachment Folder',
                                                     str(start if start.is_dir() else base))
        if not chosen:
            return
        try:
            relative = Path(chosen).resolve().relative_to(base.resolve()).as_posix()
            self.folder.setText(clean_folder(relative))
        except ValueError:
            show_error(self, 'Library Settings', 'Choose a folder inside this Notes Library.')

    def chosen(self):
        if self.beside.isChecked():
            return LibrarySettings(BESIDE_NOTE)
        return LibrarySettings.in_folder(self.folder.text())

    def save(self):
        try:
            save_settings(self.library, self.chosen())
        except (OSError, ValueError) as error:
            show_error(self, 'Library Settings', str(error))
            return
        self.accept()


def open_library_settings(window):
    library = getattr(window, 'library', None)
    if library is None:
        return None
    dialog = LibrarySettingsDialog(library, window)
    dialog.exec()
    return dialog
