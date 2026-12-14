"""What the Notes Library feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from . import FEATURE_DESCRIPTION


def create_page(parent=None):
    from .desktop.page import NotesLibraryPage
    return NotesLibraryPage(parent)


def _document_launchers():
    """Canvas, Better Canvas and base documents in the app-wide New / Open chooser."""
    from functools import partial
    from feature_registry.contributions import DocumentLauncherContribution

    def launch(action, kind, parent):
        from .desktop import standalone_document
        return getattr(standalone_document, action)(kind, parent)

    return [DocumentLauncherContribution(kind, name, partial(launch, 'open_format', kind), 'notes_library', order,
                                         partial(launch, 'new_format', kind), description)
            for kind, name, order, description in (
                ('canvas', 'Canvas', 22, 'Arrange cards, files and links on an open board.'),
                ('bettercanvas', 'Better Canvas', 23, 'A board that keeps its notes and files inside one package.'),
                ('base', 'Base', 24, 'Table views of notes and their properties.'))]


def declare():
    from feature_registry.contributions import Feature, PageContribution, FolderFeatureContribution
    from .desktop.folder_actions import available, actions
    from .obsidian_compat.vaults import folder_actions as vault_actions
    return Feature(id='notes_library', label='Notes Library', optional_requires=('notebooks', 'rclone', 'images', 'pdf'),
        pages=[PageContribution('Notes Library', 'notes_library.workspace', create_page,
            order=17, navigation_icon='notes_library', launch_description=FEATURE_DESCRIPTION)],
        document_launchers=_document_launchers(),
        folder_features=[FolderFeatureContribution('Notes Library', available, actions,
            order=5, supports_private_folders=True), vault_actions.folder_feature()],
        workflows=[vault_actions.workflow()])
