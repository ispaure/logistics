"""rclone's settings page: personal push exclusions (which never authorize local deletion) and the software downloads note."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from features.rclone.transfers.push_policy import load_excludes, save_excludes, DEFAULT_EXCLUDES


def software_downloads_note(parent):
    """The note above the software downloads INI file."""
    note = qt.QLabel('When changing a version, update its URLs and SHA-256 hashes together.', parent)
    note.setWordWrap(True)
    return note


class PushSettings(qt.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = qt.QVBoxLayout(self)
        note = qt.QLabel('Push exclusions, one pattern per line. Push skips matching local files and deletes '
                        'matching files at the destination. System thumbnail files such as .DS_Store and Thumbs.db '
                        'are always removed. With LocalCrypt, patterns match encrypted names.')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.patterns = qt.QPlainTextEdit()
        layout.addWidget(self.patterns)
        self.status = qt.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        try:
            self.patterns.setPlainText('\n'.join(load_excludes()))
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
        save = qt.QPushButton('Save push exclusions')
        reset = qt.QPushButton('Restore defaults')
        save.clicked.connect(self.save)
        reset.clicked.connect(lambda: self.patterns.setPlainText('\n'.join(DEFAULT_EXCLUDES)))
        layout.addWidget(save)
        layout.addWidget(reset)

    def save(self):
        try:
            save_excludes(self.patterns.toPlainText().splitlines())
            self.status.setText('Push exclusions saved.')
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
