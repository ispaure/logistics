"""Reader history settings, independent of the selected feature or credentials."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt


class ReaderHistoryPanel(qt.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = qt.QVBoxLayout(self)
        label = qt.QLabel(
            "Clear saved positions, recent files and favourites independently, across all readers and sources. "
            "Credentials need not be unlocked. Document files are kept."
        )
        label.setWordWrap(True)
        layout.addWidget(label)
        for positions, title in (
            (True, "Clear all saved positions…"),
            (False, "Clear all recent files…"),
        ):
            button = qt.QPushButton(title)
            button.clicked.connect(lambda checked=False, p=positions: self.clear(p))
            layout.addWidget(button)
        favourites = qt.QPushButton("Clear all favourites…")
        favourites.clicked.connect(self.clear_favourites)
        layout.addWidget(favourites)
        migrate_button = qt.QPushButton("Migrate protected reader history…")
        migrate_button.clicked.connect(self.migrate)
        layout.addWidget(migrate_button)
        layout.addStretch()

    def clear(self, positions):
        title = "Clear all saved positions?" if positions else "Clear all recent files?"
        detail = (
            "Open readers will not save their old position again until reopened. "
            "Document files and recent history are kept."
            if positions
            else "Document files and saved positions are kept."
        )
        if (
            qt.QMessageBox.question(self, title, detail)
            != qt.QMessageBox.StandardButton.Yes
        ):
            return
        from commonUtils.filesystem.storage import cache_directory
        from services.documents.history_controls import (
            clear_saved_positions,
            clear_recent_files,
        )

        try:
            (clear_saved_positions if positions else clear_recent_files)(
                cache_directory(create=False)
            )
        except (OSError, ValueError) as error:
            qt.QMessageBox.warning(
                self, "Could not finish clearing history", str(error)
            )

    def clear_favourites(self):
        if (
            qt.QMessageBox.question(
                self,
                "Clear all favourites?",
                "Removes every favourite, including those of locked connections. "
                "Document files, recent files and saved positions are kept.",
            )
            != qt.QMessageBox.StandardButton.Yes
        ):
            return
        from commonUtils.filesystem.storage import cache_directory
        from services.documents.history_controls import clear_favourites

        try:
            clear_favourites(cache_directory(create=False))
        except (OSError, ValueError) as error:
            qt.QMessageBox.warning(self, "Could not clear favourites", str(error))

    def migrate(self):
        password, accepted = qt.QInputDialog.getText(
            self,
            "Previous credential ZIP password",
            "Unlock the updated ZIP first. Enter its previous password to migrate protected history. Unreadable records are preserved.",
            qt.QLineEdit.EchoMode.Password,
        )
        if not accepted:
            return
        from commonUtils.filesystem.storage import cache_directory
        from services.documents.state_migration import migrate

        try:
            result = migrate(cache_directory(create=False), password)
            qt.QMessageBox.information(
                self,
                "Reader history migration",
                f"Migrated {result['migrated']} records; preserved {result['preserved']}. Reopen affected readers to restore positions.",
            )
        except (OSError, ValueError) as error:
            qt.QMessageBox.warning(self, "History was preserved", str(error))
        finally:
            password = None

    def can_close(self):
        return True


def recover_after_unlock(parent, context):
    """Ask for the previous ZIP password only when this package has locked history."""
    from commonUtils.filesystem.storage import cache_directory
    from services.documents.state_migration import migrate, previous_password_needed

    root = cache_directory(create=False)
    try:
        if not previous_password_needed(root, context=context):
            return
        password, accepted = qt.QInputDialog.getText(
            parent, 'Previous credential ZIP password',
            'The updated ZIP is unlocked. Enter the previous ZIP password to restore its saved history.',
            qt.QLineEdit.EchoMode.Password,
        )
        if not accepted or not password:
            return
        migrate(root, password, context=context)
        if previous_password_needed(root, context=context):
            qt.QMessageBox.information(parent, 'Protected history preserved',
                'Some saved history still needs its previous password. You can retry from Reader history.')
    except (OSError, ValueError, RuntimeError) as error:
        qt.QMessageBox.warning(parent, 'Protected history preserved', str(error))
