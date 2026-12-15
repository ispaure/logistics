"""Obsidian compatibility for Notes Library (sub-feature ``notes_library.obsidian_compat``).

Finds and opens Obsidian vaults, honours the settings a vault keeps in
``.obsidian``, and adds its ``.base`` tables, Kanban boards and Dataview
queries. Notes Library never imports this package: ``install()`` fills its
extension slots (``features.notes_library.core.extensions``) and
``register()`` declares the vault folder actions and the Base launcher.
"""

FEATURE_LABEL = 'Obsidian compatibility'
FEATURE_DESCRIPTION = 'Open Obsidian vaults with their settings, Base tables, Kanban boards and Dataview queries.'


def register():
    """Return this sub-feature's unified declaration."""
    from .declaration import declare
    return declare()


def install():
    """Fill Notes Library's extension slots (desktop and mobile)."""
    from .extension import install as fill
    fill()


# Desktop-only hooks stay here so the portable modules never import Qt code.

def desktop_editor(kind):
    """The desktop editor class for this sub-feature's ``base`` or ``kanban`` documents."""
    if kind == 'base':
        from .bases.desktop.editor import BaseTableEditor
        return BaseTableEditor
    from .plugins.kanban.desktop.editor import KanbanBoardEditor
    return KanbanBoardEditor


def desktop_note_views(viewer, text):
    """What the desktop note viewer shows for ``text``, with its Dataview blocks running."""
    from .plugins.dataview.desktop.views import render_note
    return render_note(viewer, text)
