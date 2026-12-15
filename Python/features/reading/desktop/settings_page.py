"""Reading's settings page: the note above the reader defaults (the INI editor is generated)."""

from commonUtils.ui import pyside as qt


def reader_defaults_note(parent=None):
    """Explain where the reader defaults apply and which font they share."""
    label = qt.QLabel('Applies to every book. The Reading font is shared with Markdown in Appearance & shared controls.', parent)
    label.setWordWrap(True)
    return label
