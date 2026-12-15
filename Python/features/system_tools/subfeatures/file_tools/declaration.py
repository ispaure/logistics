"""What the File Tools sub-feature of System Tools declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.features import BrowserExtension, SelectionAction
from commonUtils.filesystem.directories import Directory
from feature_registry.contributions import Feature

from . import FEATURE_LABEL


def _open_tool(context, dialog_class):
    dialog = dialog_class(initial_path=context.paths, parent=context.host or context.browser)
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()
        context.browser.refresh()


def _open_weird_characters(context):
    from .desktop.dialogs import WeirdCharactersDialog
    return _open_tool(context, WeirdCharactersDialog)


def _open_delete_pyc(context):
    from .desktop.dialogs import DeletePycDialog
    return _open_tool(context, DeletePycDialog)


def declare():
    return Feature(id='system_tools.file_tools', label=FEATURE_LABEL, browser=BrowserExtension(actions=[
        SelectionAction('weird_characters', 'List Weird Characters…', Directory,
                        _open_weird_characters, order=90),
        SelectionAction('delete_pyc', 'Bulk Delete PYC…', Directory,
                        _open_delete_pyc, order=100),
    ]))
