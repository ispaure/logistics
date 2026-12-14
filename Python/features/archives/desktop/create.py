"""Source basket and format options for the archive workspace."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path
from commonUtils.ui import pyside as qt
from commonUtils.ui.settings.forms import settings_form
from features.archives.desktop.password_prompt import confirmed_password
from services.documents.zip_passwords import configured_password


def archive_password(parent, sources):
    """The password for a new ZIP: the sources' saved password, or a confirmed new one.

    Returns None when the user cancels the prompt. Sources whose saved passwords
    differ raise ValueError, as does a typed password that differs from a saved one.
    """
    from commonUtils.archives.zip_access import password_bytes
    passwords = [configured_password(path) for path in sources]
    configured = {password_bytes(password) for password in passwords if password}
    if len(configured) > 1:
        raise ValueError('The selected items use different saved ZIP passwords. Create separate archives.')
    if all(passwords):
        return next(password for password in passwords if password)
    password = confirmed_password(parent, 'Protect file contents with AES-256. Filenames remain visible. '
                                          'The password is kept only for this operation.')
    if password is not None and configured and password_bytes(password) not in configured:
        raise ValueError('The password differs from the saved ZIP password for some items. Create separate archives.')
    return password


class NewArchiveDialog(qt.QDialog):
    def __init__(self, sources=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle('Create archive')
        self.resize(640, 440)
        self.password = None
        layout = qt.QVBoxLayout(self)
        label = qt.QLabel('Choose files and folders to pack. Each folder keeps its name and structure.')
        label.setWordWrap(True)
        layout.addWidget(label)
        self.sources = qt.QListWidget()
        self.sources.setSelectionMode(qt.QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.sources, 1)
        row = qt.QHBoxLayout()
        for title, callback in [('Add files…', self._files), ('Add folder…', self._folder), ('Remove selected', self._remove)]:
            button = qt.QPushButton(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        layout.addLayout(row)
        self.format = qt.QComboBox()
        for title, value in [('ZIP • compatible & fast', 'zip'), ('TAR + gzip • Linux sharing', 'tar.gz'),
                             ('TAR + xz • smaller archives', 'tar.xz'), ('TAR • no compression', 'tar')]:
            self.format.addItem(title, value)
        self.level = qt.QComboBox()
        for title, value in [('Store • no compression', 0), ('Fast • low CPU use', 1),
                             ('Balanced • recommended', 6), ('Maximum • smaller ZIP', 9)]:
            self.level.addItem(title, value)
        self.level.setCurrentIndex(2)
        self.encrypt = qt.QCheckBox('Protect ZIP with an AES-256 password')
        self.encrypt.setToolTip('Encrypts file contents. Entry names remain visible.')
        self.encrypt.toggled.connect(self._update_password_note)
        self.format.currentIndexChanged.connect(self._format_changed)
        self.output = qt.QLineEdit()
        self.output.setPlaceholderText('Choose an output archive outside your source folders')
        destination_row = qt.QHBoxLayout()
        destination_row.addWidget(self.output, 1)
        browse = qt.QPushButton('Browse…')
        browse.clicked.connect(self._destination)
        destination_row.addWidget(browse)
        form = settings_form()
        form.addRow('Format', self.format)
        form.addRow('ZIP compression', self.level)
        form.addRow('Destination', destination_row)
        form.addRow('', self.encrypt)
        self.password_note = qt.QLabel('Uses the saved ZIP password for these items.')
        self.password_note.setWordWrap(True)
        self.password_note.setEnabled(False)
        self.password_note.hide()
        form.addRow('', self.password_note)
        layout.addLayout(form)
        self.message = qt.QLabel('New archives are verified before publication. Sources are kept.')
        self.message.setWordWrap(True)
        self.message.setTextFormat(qt.Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        buttons = qt.QDialogButtonBox(qt.QDialogButtonBox.StandardButton.Save | qt.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(qt.QDialogButtonBox.StandardButton.Save).setText('Create archive')
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.add_sources(sources)
        self._suggest_destination()
        # A folder with a saved ZIP password starts protected with that password.
        self.encrypt.setChecked(self._saved_password() is not None)
        self._update_password_note()

    def _format_changed(self):
        is_zip = self.format.currentData() == 'zip'
        self.encrypt.setEnabled(is_zip)
        self.level.setEnabled(is_zip)
        self._update_password_note()

    def _source_paths(self):
        return [Path(self.sources.item(i).text()) for i in range(self.sources.count())]

    def _saved_password(self):
        try:
            return next((password for password in map(configured_password, self._source_paths()) if password), None)
        except (OSError, ValueError):
            return None

    def _update_password_note(self, *_):
        self.password_note.setVisible(self.encrypt.isChecked() and self.encrypt.isEnabled()
                                      and self._saved_password() is not None)

    def _suggest_destination(self):
        paths = self._source_paths()
        if not paths or self.output.text().strip():
            return
        folder = Path(os.path.commonpath([str(path.parent) for path in paths]))
        name = (paths[0].name if paths[0].is_dir() else paths[0].stem) if len(paths) == 1 else 'Selection'
        self.output.setText(str(folder / f'{name}.{self.format.currentData()}'))

    def add_sources(self, paths):
        existing = {self.sources.item(i).text() for i in range(self.sources.count())}
        for path in paths:
            value = str(Path(path).absolute())
            if value not in existing:
                self.sources.addItem(value)
                existing.add(value)

    def _files(self):
        paths, _ = qt.QFileDialog.getOpenFileNames(self, 'Add files')
        self.add_sources(paths)

    def _folder(self):
        path = qt.QFileDialog.getExistingDirectory(self, 'Add folder')
        if path:
            self.add_sources([path])

    def _remove(self):
        for item in self.sources.selectedItems():
            self.sources.takeItem(self.sources.row(item))

    def _destination(self):
        extension = self.format.currentData()
        path, _ = qt.QFileDialog.getSaveFileName(self, 'New archive destination', self.output.text(), f'Archives (*.{extension})')
        if path:
            if not path.lower().endswith('.' + extension):
                path += '.' + extension
            self.output.setText(path)

    def _accept(self):
        if not self.sources.count() or not self.output.text().strip():
            self.message.setText('Add a source and choose a destination.')
            return
        if Path(self.output.text()).exists():
            self.message.setText('That output already exists. Choose another filename.')
            return
        if self.encrypt.isChecked() and self.format.currentData() == 'zip':
            try:
                self.password = archive_password(self, self._source_paths())
            except (OSError, ValueError) as error:
                self.message.setText(str(error))
                return
            if self.password is None:
                return
        self.accept()

    def options(self):
        return dict(sources=self._source_paths(),
                    destination=Path(self.output.text().strip()), format=self.format.currentData(),
                    level=self.level.currentData(), password=self.password)
