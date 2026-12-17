"""What Obsidian compatibility plugs into Notes Library's extension slots.

Everything here is portable: desktop hooks live in the package ``__init__``,
and editors load only when a document of their type opens.
"""

from features.notes_library.core import extensions

OWNER = 'notes_library.obsidian_compat'


def _base_desktop_editor():
    from features.notes_library.subfeatures.obsidian_compat import desktop_editor
    return desktop_editor('base')


def _base_mobile_editor():
    from .bases.mobile.editor import BaseTableView
    return BaseTableView


def _kanban_desktop_editor():
    from features.notes_library.subfeatures.obsidian_compat import desktop_editor
    return desktop_editor('kanban')


def _kanban_mobile_editor():
    from .plugins.kanban.mobile.editor import KanbanBoardView
    return KanbanBoardView


def _new_base():
    from .bases.config import NEW_BASE
    return NEW_BASE


def _new_kanban():
    from .plugins.kanban.board import NEW_KANBAN
    return NEW_KANBAN


def _base_card(library, path, **kwargs):
    from .bases.query import base_card
    return base_card(library, path, **kwargs)


def _base_references(text, path, references):
    from .bases.expression import rewrite_references
    return rewrite_references(text, path, references)


def _is_kanban(text):
    from .plugins.kanban.board import is_kanban
    return is_kanban(text)


def _kanban_session(library, resource, snapshot):
    from .plugins.kanban.surface import KanbanSession
    return KanbanSession(library, resource, snapshot)


def _kanban_preview(text, *, cards=12):
    """The lists of a Kanban note, small enough to draw on its card."""
    from .plugins.kanban.board import Board
    model = Board(text).model()
    return {"lanes": [{"title": lane["title"], "total": len(lane["cards"]),
                       "cards": [{"text": card["text"][:200], "checked": card["checked"], "task": card["task"]}
                                 for card in lane["cards"][:cards]]}
                      for lane in model["lanes"]]}


def _attachment_folder(library, cancelled):
    from .vault_config import attachment_folder_setting
    return attachment_folder_setting(library, cancelled)


def _excluded_patterns(library, cancelled):
    from .vault_config import excluded_patterns
    return excluded_patterns(library, cancelled)


def _property_types(library, *, writable=True, cancelled=lambda: False):
    from .property_types import load_property_types
    return load_property_types(library, writable=writable, cancelled=cancelled)


def _plan(text):
    from .plugins.dataview.blocks import view_plan
    return view_plan(text)


def _desktop_views(viewer, text):
    from features.notes_library.subfeatures.obsidian_compat import desktop_note_views
    return desktop_note_views(viewer, text)


def _page_views(web, library, plan):
    from .plugins.dataview.mobile.views import PageDataViews
    return PageDataViews(web, library, plan)


def _page_policy(html):
    from .plugins.dataview.js_runtime import worker_policy
    return worker_policy(html)


BASE = extensions.DocumentType(
    'base', 'Base', _new_base, suffix='.base', description='Table views of notes and their properties.',
    desktop_editor=_base_desktop_editor, mobile_editor=_base_mobile_editor, canvas_card=_base_card,
    rewrite_references=_base_references)
KANBAN = extensions.DocumentType(
    'kanban', 'Kanban', _new_kanban, detect=_is_kanban, description='Lists of cards kept in a Markdown note.',
    desktop_editor=_kanban_desktop_editor, mobile_editor=_kanban_mobile_editor,
    canvas_session=_kanban_session, canvas_preview=_kanban_preview)


def install():
    from .vault_config import VAULT_FOLDER
    extensions.document_types.provide(OWNER, BASE)
    extensions.document_types.provide(OWNER, KANBAN)
    extensions.library_settings.provide(OWNER, extensions.LibrarySettings(
        marker=VAULT_FOLDER, attachment_folder=_attachment_folder,
        excluded_patterns=_excluded_patterns, property_types=_property_types))
    extensions.note_views.provide(OWNER, extensions.NoteViews(
        plan=_plan, desktop=_desktop_views, page_views=_page_views, page_policy=_page_policy))
