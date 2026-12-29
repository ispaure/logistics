"""File mutations shared by the Notes Library's document and Files menus."""

from services.editor_controls import Control


def entry_mutations(library, *, rename, move, copy, delete, duplicate=None):
    organise = []
    if library.supports('rename'):
        organise.extend((Control('rename', 'Rename…', run=rename), Control('move', 'Move To…', run=move)))
    if all(library.supports(action) for action in ('create', 'rename', 'delete')):
        if duplicate is not None:
            organise.append(Control('duplicate', 'Duplicate', run=duplicate))
        organise.append(Control('copy', 'Copy To…', run=copy))
    removal = [Control('delete', 'Delete…', run=delete)] if library.supports('delete') else []
    return organise, removal
