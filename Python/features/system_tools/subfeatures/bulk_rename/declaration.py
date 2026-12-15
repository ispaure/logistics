"""What the Bulk Rename sub-feature of System Tools declares to the app, with the callbacks it binds.

The main window hosts the Bulk Rename page itself (rail button, Home card,
Logistics menu) while this feature is enabled; see the developer guide.
"""

from feature_registry.contributions import DebugActionContribution, Feature, WorkflowContribution

from . import FEATURE_LABEL

CHOOSE_FOLDER = 'bulk_rename_choose_folder'


def _choose_folder(data=None, parent=None):
    from pathlib import Path
    from commonUtils.ui import pyside as qt
    from .desktop.window import open_bulk_rename
    window = parent.window() if parent is not None else None
    directory = qt.QFileDialog.getExistingDirectory(window, 'Bulk Rename — Choose folder', str(Path.home()))
    if not directory:
        return None
    return open_bulk_rename(directory, parent=window)


def declare() -> Feature:
    return Feature(
        id='system_tools.bulk_rename', label=FEATURE_LABEL,
        debug_actions=[DebugActionContribution(
            name='Bulk Rename…', workflow_id=CHOOSE_FOLDER,
            description='Choose a folder, preview filename changes, and rename selected files or folders.')],
        workflows=[WorkflowContribution(workflow_id=CHOOSE_FOLDER, handler=_choose_folder)],
    )
