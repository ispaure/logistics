"""Menus and shortcuts for a desktop Notes Library window.

Commands come in layers (see ``services.documents.ui.commands``):

1. The library: create documents and folders, close tabs, switch panels.
2. The open document: Save, plus whatever its editor offers. Editors that
   define ``commands()`` (canvas, board) publish their own list; the others
   are adapted here from the actions and widgets they already have.

Whenever the focused tab or the kind of document in it changes, the window
calls ``refresh_commands`` and the menus and shortcuts follow.
"""

from commonUtils.ui import pyside as qt
from services.documents.ui.commands import Command, CommandMenus, adopt_action

KEYS = qt.QKeySequence.StandardKey


def current_pane(window):
    """The document pane in front: a tab of a tabbed library, else the window itself."""
    tabs = getattr(window, "document_tabs", None)
    if tabs is not None:
        return tabs.current
    return window


def current_editor(pane):
    return pane.document_stack.currentWidget() if pane is not None else None


def library_commands(window):
    usable = lambda: window.library is not None and not window.locked and not window.progress.busy
    creatable = lambda: usable() and window.library.supports("create")
    commands = [
        Command("new-document", "New Document…", window.new_note, "File", KEYS.New, creatable, group="new"),
        Command("new-folder", "New Folder", lambda: window.new_entry(folder=True), "File", "Ctrl+Shift+N",
                creatable, group="new"),
        Command("library-settings", "Library Settings…", lambda: _library_settings(window), "File", None,
                usable, group="settings"),
        Command("files-panel", "Files", lambda: window.panel_tabs.setCurrentWidget(window.files_panel), "View",
                "Ctrl+Shift+E", usable, group="panels"),
        Command("search-panel", "Search Library", lambda: _show_search(window), "View", "Ctrl+Shift+F",
                lambda: usable() and window.panel_tabs.isTabEnabled(window.panel_tabs.indexOf(window.search_panel)),
                group="panels"),
        # Each document pane binds Alt+Left/Right to its own history.
        Command("back", "Back", window.back.click, "View", None, window.back.isEnabled, group="history"),
        Command("forward", "Forward", window.forward.click, "View", None, window.forward.isEnabled,
                group="history"),
    ]
    tabs = getattr(window, "document_tabs", None)
    if tabs is not None:
        commands.append(Command("close-tab", "Close Tab", lambda: tabs.close_tab(tabs.current) if tabs.current else None,
                                "File", KEYS.Close, lambda: tabs.current is not None, group="close"))
    return commands


def _library_settings(window):
    from .library_settings_dialog import open_library_settings
    open_library_settings(window)


def _show_search(window):
    window.panel_tabs.setCurrentWidget(window.search_panel)
    target = window.search_inputs.currentWidget()
    if target is not None:
        target.setFocus()


def document_commands(pane):
    """Save for any document, then the focused editor's own commands."""
    if pane is None or pane.library is None:
        return []
    editor = current_editor(pane)
    # The pane's own Save action (Ctrl+S scoped to that pane) is the menu item.
    save = adopt_action(pane.save_action, id="save", menu="File", group="save")
    own = getattr(editor, "commands", None)
    if callable(own):
        return [save, *own()]
    if editor is getattr(pane, "canvas", None) and editor is not None:
        return [save, *notebook_commands(editor)]
    if editor is getattr(pane, "text_document", None) and editor is not None:
        return [save, *text_commands(editor)]
    if editor is getattr(pane, "viewer", None):
        return [save, *markdown_commands(pane.viewer)]
    return [save]


def text_commands(editor):
    text = editor.editor
    return [
        Command("undo", "Undo", text.undo, "Edit", KEYS.Undo, lambda: text.document().isUndoAvailable(),
                group="history", scope="document"),
        Command("redo", "Redo", text.redo, "Edit", KEYS.Redo, lambda: text.document().isRedoAvailable(),
                group="history", scope="document"),
        Command("find", "Find / Replace…", lambda: editor.search.open(True), "Edit", KEYS.Find, group="find"),
    ]


def markdown_commands(viewer):
    """The Markdown viewer already owns its actions; publish them as commands."""
    edit = [("undo", viewer.undo_action, "history"), ("redo", viewer.redo_action, "history"),
            ("cut", viewer.cut_action, "clipboard"), ("copy", viewer.copy_action, "clipboard"),
            ("paste", viewer.paste_action, "clipboard"), ("select-all", viewer.select_all_action, "clipboard"),
            ("find", viewer.find_action, "find")]
    insert = [("bold", viewer.bold_action, "format"), ("italic", viewer.italic_action, "format"),
              ("code", viewer.code_action, "format"), ("link", viewer.link_action, "format")]
    commands = [adopt_action(action, id=key, menu="Edit", group=group) for key, action, group in edit]
    commands += [adopt_action(action, id=key, menu="Insert", group=group) for key, action, group in insert]
    fullscreen = getattr(viewer, "fullscreen_action", None)
    if fullscreen is not None:
        commands.append(adopt_action(fullscreen, id="full-screen", menu="View", group="window"))
    return commands


def notebook_commands(workspace):
    """A .rmdoc open in the library: the same operations as the notebook window's menus."""
    ready = lambda: workspace.editor is not None and not workspace.busy
    state = lambda key: ready() and bool(workspace.state().get(key))
    command = lambda op: (lambda: workspace.request_command({"op": op}))
    ui = lambda name, value=None: (lambda: workspace.request_ui(name, value))
    return [
        Command("undo", "Undo", command("undo"), "Edit", KEYS.Undo, lambda: state("undo"), group="history",
                scope="document"),
        Command("redo", "Redo", command("redo"), "Edit", KEYS.Redo, lambda: state("redo"), group="history",
                scope="document"),
        Command("ink", "Draw", ui("ink"), "Edit", None, ready, group="tools"),
        Command("erase", "Eraser…", ui("erase"), "Edit", None, ready, group="tools"),
        Command("select", "Select and Move", ui("select"), "Edit", None, ready, group="tools"),
        Command("zoom-in", "Zoom In", ui("zoom-in"), "View", (KEYS.ZoomIn, "Ctrl+="), ready, group="zoom"),
        Command("zoom-out", "Zoom Out", ui("zoom-out"), "View", KEYS.ZoomOut, ready, group="zoom"),
        Command("fit-page", "Fit Page", ui("zoom", "page"), "View", "Ctrl+0", ready, group="zoom"),
        Command("previous-page", "Previous Page", lambda: workspace.request_command(
            {"op": "page", "index": workspace.editor.index - 1}), "View", "PgUp",
            lambda: ready() and workspace.editor.index > 0, group="pages", scope="document"),
        Command("next-page", "Next Page", lambda: workspace.request_command(
            {"op": "page", "index": workspace.editor.index + 1}), "View", "PgDown",
            lambda: ready() and workspace.editor.index + 1 < workspace.state().get("count", 0),
            group="pages", scope="document"),
        Command("add-page", "Add Page", command("add-page"), "Insert", None, ready, group="pages"),
    ]


def install_library_menus(window):
    """Give a library window its File/Edit/Insert/View menus and shortcuts."""
    def layers():
        return [library_commands(window), document_commands(current_pane(window))]

    def document():
        pane = current_pane(window)
        return getattr(pane, "document_stack", None)

    window.command_menus = CommandMenus(window, layers, document=document)
    return window.command_menus
