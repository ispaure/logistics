"""Desktop recovery prompt for an unlocked credential package."""

from commonUtils.ui import pyside as qt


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
