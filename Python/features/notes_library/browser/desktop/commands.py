"""Menus and shortcuts for a desktop Notes Library window.

Commands come in layers (see ``ui_toolkit.qt.menus.commands``):

1. The library: create documents and folders, close tabs, switch panels.
2. The open document: Save, plus whatever its editor offers. Editors that
   define ``commands()`` (canvas, board) publish their own list; the others
   are adapted here from the actions and widgets they already have.

Whenever the focused tab or the kind of document in it changes, the window
calls ``refresh_commands`` and the menus and shortcuts follow.
"""

from services.documents.keymap import qt_keys
from services.editor_controls import document_actions
from commonUtils.ui import pyside as qt
from commonUtils.ui.document_host import close_document
from ui_toolkit.qt.menus.commands import Command, CommandMenus, adopt_action, commands_from, merge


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
        Command("new-document", "New Document…", window.new_note, "File", qt_keys('features.notes_library.browser', 'new-document'), creatable, group="new"),
        Command("new-folder", "New Folder", lambda: window.new_entry(folder=True), "File", qt_keys('features.notes_library.browser', 'new-folder'),
                creatable, group="new"),
        Command("library-settings", "Library Settings…", lambda: show_library_settings(window), "File", None,
                usable, group="settings"),
        Command("files-panel", "Files", lambda: window.panel_tabs.setCurrentWidget(window.files_panel), "View",
                qt_keys('features.notes_library.browser', 'files-panel'), usable, group="panels"),
        Command("search-panel", "Search Library", lambda: _show_search(window), "View", qt_keys('features.notes_library.browser', 'search-panel'),
                lambda: usable() and window.panel_tabs.isTabEnabled(window.panel_tabs.indexOf(window.search_panel)),
                group="panels"),
        # Each document pane binds Alt+Left/Right to its own history.
        Command("back", "Back", window.back.click, "View", None, window.back.isEnabled, group="history"),
        Command("forward", "Forward", window.forward.click, "View", None, window.forward.isEnabled,
                group="history"),
    ]
    tabs = getattr(window, "document_tabs", None)
    if tabs is not None:
        commands.append(Command("close-tab", "Close Tab", tabs.close_active_tab,
                                "File", qt_keys('features.notes_library.browser', 'close-tab'),
                                lambda: tabs.current is not None and not tabs.current.closing, group="close"))
    commands.append(Command("close-library", "Close Library", lambda: close_document(window),
                            "File", qt_keys('features.notes_library.browser', 'close-library'),
                            lambda: not window.closing, group="close"))
    return commands


def show_library_settings(window):
    from ...desktop.settings_dialog import open_library_settings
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
        commands = own()
    elif editor is getattr(pane, "canvas", None) and editor is not None:
        commands = notebook_commands(editor)
    elif editor is getattr(pane, "text_document", None) and editor is not None:
        commands = text_commands(editor)
    elif editor is getattr(pane, "viewer", None):
        commands = markdown_commands(pane.viewer)
    else:
        commands = []
    extras = merge([commands, commands_from(document_actions(editor))])
    return [save, *(command for command in extras if command.id != 'save')]


def text_commands(editor):
    text = editor.editor
    return [
        Command("undo", "Undo", text.undo, "Edit", qt_keys('features.notes_library.browser', 'undo', section='text'), lambda: text.document().isUndoAvailable(),
                group="history", scope="document"),
        Command("redo", "Redo", text.redo, "Edit", qt_keys('features.notes_library.browser', 'redo', section='text'), lambda: text.document().isRedoAvailable(),
                group="history", scope="document"),
        Command("find", "Find / Replace…", lambda: editor.search.open(True), "Edit", qt_keys('features.notes_library.browser', 'find', section='text'), group="find"),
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
    keys = lambda name: qt_keys('features.notebooks.ink', name)
    return [
        Command("undo", "Undo", command("undo"), "Edit", keys('undo'), lambda: state("undo"), group="history",
                scope="document"),
        Command("redo", "Redo", command("redo"), "Edit", keys('redo'), lambda: state("redo"), group="history",
                scope="document"),
        Command("ink", "Draw", ui("ink"), "Edit", None, ready, group="tools"),
        Command("erase", "Eraser", ui("erase"), "Edit", None, ready, group="tools"),
        Command("select", "Select and Move", ui("select"), "Edit", None, ready, group="tools"),
        Command("zoom-in", "Zoom In", ui("zoom-in"), "View", keys('zoom-in'), ready, group="zoom"),
        Command("zoom-out", "Zoom Out", ui("zoom-out"), "View", keys('zoom-out'), ready, group="zoom"),
        Command("fit-page", "Fit Page", ui("zoom", "page"), "View", keys('fit-page'), ready, group="zoom"),
        Command("previous-page", "Previous Page", lambda: workspace.request_command(
            {"op": "page", "index": workspace.editor.index - 1}), "View", qt_keys('features.notebooks.ink', 'previous-page', section='library'),
            lambda: ready() and workspace.editor.index > 0, group="pages", scope="document"),
        Command("next-page", "Next Page", lambda: workspace.request_command(
            {"op": "page", "index": workspace.editor.index + 1}), "View", qt_keys('features.notebooks.ink', 'next-page', section='library'),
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
