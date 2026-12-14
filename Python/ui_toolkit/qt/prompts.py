"""One wording and button order for desktop questions and error boxes.

Desktop windows ask the same few things: save before closing, replace an
existing item, or report that something failed. These helpers keep the
buttons, default choice and icon the same everywhere. They go through
``QMessageBox.question``/``warning``/``information`` so tests can patch those.

Cancel (or No) is always the default, so pressing Return or Escape never
loses or overwrites work.
"""

from commonUtils.ui import pyside as qt

SAVE, DISCARD, CANCEL = "save", "discard", "cancel"


def ask_to_save(parent, title, text="Save changes before closing?", *, can_save=True):
    """Ask Save / Discard / Cancel; return ``SAVE``, ``DISCARD`` or ``CANCEL``.

    ``can_save=False`` offers only Discard and Cancel, for content that could
    not be saved (the caller explains why in ``text``).
    """
    buttons = qt.QMessageBox.StandardButton
    choices = buttons.Discard | buttons.Cancel
    if can_save:
        choices |= buttons.Save
    answer = qt.QMessageBox.question(parent, title, text, choices, buttons.Cancel)
    if answer == buttons.Save and can_save:
        return SAVE
    return DISCARD if answer == buttons.Discard else CANCEL


def confirm(parent, title, text):
    """Ask Yes / No with No as the default; return True for Yes."""
    buttons = qt.QMessageBox.StandardButton
    return qt.QMessageBox.question(parent, title, text, buttons.Yes | buttons.No, buttons.No) == buttons.Yes


def confirm_replace(parent, name, *, title="Replace existing item?"):
    """Ask before overwriting ``name``; return True to replace it."""
    return confirm(parent, title, f"“{name}” already exists. Replace it?")


def show_error(parent, title, text):
    """Report a failure the user should read before continuing."""
    qt.QMessageBox.warning(parent, title, str(text))


def show_info(parent, title, text):
    """Report a finished action or a limitation that is not an error."""
    qt.QMessageBox.information(parent, title, str(text))
