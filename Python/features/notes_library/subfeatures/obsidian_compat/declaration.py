"""What Obsidian compatibility declares to the desktop app: vault folder actions and the Base launcher."""

from functools import partial

from . import FEATURE_LABEL


def _launch(action, kind, parent):
    from features.notes_library.desktop import standalone_document
    return getattr(standalone_document, action)(kind, parent)


def declare():
    from feature_registry.contributions import DocumentLauncherContribution, Feature
    from .vaults import folder_actions as vault_actions
    return Feature(
        id='notes_library.obsidian_compat', label=FEATURE_LABEL,
        document_launchers=[DocumentLauncherContribution(
            'base', 'Base', partial(_launch, 'open_format', 'base'), 'notes_library', 24,
            partial(_launch, 'new_format', 'base'), 'Table views of notes and their properties.')],
        folder_features=[vault_actions.folder_feature()],
        workflows=[vault_actions.workflow()])
