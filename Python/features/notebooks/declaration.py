"""What the Notebooks feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from . import FEATURE_DESCRIPTION


def launch(parent=None):
    from ui_toolkit.qt.documents.opening.notebooks import choose_notebook_document
    return choose_notebook_document(parent)


def new_document(parent=None):
    from ui_toolkit.qt.documents.opening.notebooks import new_notebook_document
    return new_notebook_document(parent)


def activate(context):
    from .desktop.workspace import open_workspace
    return open_workspace(path=context.path)


def retrieve_remarkable(data=None, parent=None):
    from .remarkable.desktop.retrieval import RetrievalDialog
    return RetrievalDialog(parent).exec()


def declare():
    from commonUtils.ui.features import FileType, BrowserExtension, FileActivation
    from feature_registry.contributions import (DebugActionContribution, DocumentLauncherContribution,
                                        Feature, SettingsContribution, WorkflowContribution)
    from pathlib import Path
    return Feature(id='notebooks', label='Notebooks',
        debug_actions=[DebugActionContribution(
            name='Retrieve RMDOC from reMarkable Tablet…',
            description='Browse the tablet over SSH and save a native notebook archive.',
            workflow_id='retrieve_remarkable_rmdoc')],
        workflows=[WorkflowContribution(workflow_id='retrieve_remarkable_rmdoc', handler=retrieve_remarkable)],
        settings=[SettingsContribution('Notebook preview', 'notebooks.preview',
            config_files=(Path(__file__).with_name('config') / 'config.ini',))],
        file_types=[FileType('features.notebooks.documents.file_type:RMDOCFile', extensions=('rmdoc',))],
        browser=BrowserExtension(activation=[FileActivation('features.notebooks.documents.file_type:RMDOCFile', activate)]),
        document_launchers=[DocumentLauncherContribution('rmdoc', 'Notebook (.rmdoc)', launch,
            'notebooks', 15, new_document=new_document, description=FEATURE_DESCRIPTION)])
