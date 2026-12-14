"""One description of a document's commands for menus, shortcuts and context menus.

An editor lists what it can do as ``Command`` values. A host stacks the lists
of everything that encloses the focused document, outermost first: the
Notes library, then the open document, then an item edited inside it. A
command declared by an inner layer replaces an outer command with the same
``id``, so Undo in a notebook embedded on a board undoes the notebook stroke,
while Save, still declared only by the library's document layer, saves the
file. ``CommandMenus`` turns the stack into a window's File/Edit/Insert/View
menus and live keyboard shortcuts; ``fill_context_menu`` reuses the same
commands for right-click menus, so all three always agree.
"""

from dataclasses import dataclass, field
from typing import Any, Callable

from commonUtils.ui import pyside as qt

MENUS = ("File", "Edit", "Insert", "View")


@dataclass(frozen=True)
class Command:
    id: str
    label: str
    run: Callable[[], Any]
    menu: str = "Edit"
    # A QKeySequence.StandardKey, a key string such as "Ctrl+Shift+I", or a tuple of either.
    shortcut: Any = None
    enabled: Callable[[], bool] = lambda: True
    checked: Callable[[], bool] | None = None
    # Commands sharing a group sit together; a separator divides groups.
    group: str = ""
    # Shown in right-click menus for the current selection as well.
    context: bool = False
    # Submenu title inside ``menu`` ("Zoom"), if any.
    submenu: str = ""
    # "window": the key works anywhere in the window. "document": only while
    # focus is inside the document view, for keys such as Delete or a single
    # letter that other panes (a file tree, a search box) use themselves.
    scope: str = "window"
    keywords: tuple = field(default=())
    # An existing QAction this command stands for (see adopt_action). Menus
    # show that action itself, so its own shortcut and scope keep working.
    action: Any = field(default=None, compare=False)
    # An existing QMenu this command stands for (see adopt_menu): shown as a
    # submenu that fills itself, such as Open Recent or a choice of modes.
    popup: Any = field(default=None, compare=False)


def merge(layers):
    """Commands of every layer, outermost first.

    An inner layer wins twice over: a command with the same ``id`` replaces
    the outer one, and a key an inner command uses is dropped from outer
    commands, so one key press never has two meanings.
    """
    from dataclasses import replace
    merged = {}
    for layer in layers:
        for command in layer or ():
            merged.pop(command.id, None)
            merged[command.id] = command
    commands = list(merged.values())
    taken, result = set(), []
    # Walk inner (later) commands first so they claim their keys.
    for command in reversed(commands):
        keys = [key.toString() for key in key_sequences(command.shortcut)]
        free = [key for key in keys if key not in taken]
        taken.update(free)
        if len(free) != len(keys):
            command = replace(command, shortcut=tuple(free) or None)
        result.append(command)
    return result[::-1]


def adopt_action(action, *, id, menu="Edit", group="", context=False, submenu=""):
    """A Command that runs an existing QAction, keeping its label and state.

    Menus show the action itself, so it keeps its own shortcut and scope;
    its keys still count when ``merge`` decides which layer owns a key.
    """
    shortcut = tuple(key.toString() for key in action.shortcuts())
    return Command(id=id, label=action.text().replace("&", ""), run=action.trigger, menu=menu,
                   shortcut=shortcut or None, enabled=action.isEnabled, group=group, context=context,
                   checked=action.isChecked if action.isCheckable() else None, action=action,
                   submenu=submenu)


def adopt_menu(popup, *, id, menu="File", group=""):
    """A Command that shows an existing QMenu as a submenu, keeping its own items.

    Give the QMenu a parent other than the menu bar's menus, so rebuilding the
    menus does not delete it.
    """
    return Command(id=id, label=popup.title().replace("&", ""), run=lambda: None, menu=menu,
                   enabled=popup.isEnabled, group=group, popup=popup)


def adopt_menu_bar(window, *, bar=None):
    """Move a window's hand-built menus onto ``CommandMenus``, keeping every action.

    For windows built in commonUtils, which cannot import this module: each
    menu's actions become adopted Commands in the same order, separators
    become group boundaries and submenus are adopted as they are. Window
    attributes that referred to an old menu now refer to its replacement.
    Returns the ``CommandMenus``.
    """
    bar = bar if bar is not None else window.menuBar()
    commands, names, replaced = [], [], {}
    titles = [top.text() for top in bar.actions() if top.menu() is not None]
    mnemonics = bool(titles) and all(title.startswith("&") for title in titles)
    for top in list(bar.actions()):
        menu = top.menu()
        if menu is None:
            continue
        name = top.text().replace("&", "")
        names.append(name)
        replaced[name] = menu
        group = 0
        for index, action in enumerate(menu.actions()):
            identity = f"{name.lower()}-{index}"
            if action.isSeparator():
                group += 1
            elif action.menu() is not None:
                popup = action.menu()
                popup.setParent(window, popup.windowFlags())
                commands.append(adopt_menu(popup, id=identity, menu=name, group=str(group)))
            else:
                if action.parent() is menu:
                    action.setParent(window)
                commands.append(adopt_action(action, id=identity, menu=name, group=str(group)))
        bar.removeAction(top)
    for menu in replaced.values():
        menu.deleteLater()
    menus = CommandMenus(window, lambda: [commands], bar=bar, menus=tuple(names), mnemonics=mnemonics)
    for attribute, value in list(vars(window).items()):
        for name, menu in replaced.items():
            if value is menu:
                setattr(window, attribute, menus.menus[name])
    return menus


def key_sequences(shortcut):
    if shortcut is None:
        return []
    values = shortcut if isinstance(shortcut, (tuple, list)) else (shortcut,)
    sequences = []
    for value in values:
        if isinstance(value, qt.QKeySequence.StandardKey):
            sequences.extend(qt.QKeySequence.keyBindings(value))
        else:
            sequences.append(qt.QKeySequence(value))
    return list(dict.fromkeys(sequence for sequence in sequences if not sequence.isEmpty()))


def _action(parent, command):
    action = qt.QAction(command.label, parent)
    action.setObjectName("command:" + command.id)
    action.setShortcuts(key_sequences(command.shortcut))
    action.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
    if command.checked is not None:
        action.setCheckable(True)
        action.setChecked(bool(command.checked()))
    action.setEnabled(bool(command.enabled()))
    # Enabled states shown in a menu are refreshed when it opens; a shortcut
    # asks again when pressed, so a key never acts on a stale state.
    action.triggered.connect(lambda checked=False, c=command: c.run() if c.enabled() else None)
    return action


def _fill(menu, commands, make_action):
    group, submenus = None, {}
    for command in commands:
        target = menu
        if command.submenu:
            target = submenus.get(command.submenu)
            if target is None:
                target = submenus[command.submenu] = menu.addMenu(command.submenu)
        elif group is not None and command.group != group:
            menu.addSeparator()
        if not command.submenu:
            group = command.group
        if command.popup is not None:
            target.addMenu(command.popup)
        else:
            target.addAction(make_action(command))


def fill_command_menu(menu, commands):
    """Add commands to a menu such as a row's ⋯ button, grouped by separators; return how many.

    Adopted commands show their own QAction, so a shortcut keeps a single owner.
    """
    chosen = list(commands)
    _fill(menu, chosen, lambda command: command.action if command.action is not None else _action(menu, command))
    return len(chosen)


def commands_from(controls, *, enabled=None):
    """Desktop menu commands for portable ``services.editor_controls.Control`` declarations.

    The same declarations place native buttons on mobile; here each one becomes a
    ``Command`` in its kind's menu (File for document actions, Edit for history…).
    ``enabled`` optionally maps a control to a live enabled check.
    """
    from services.editor_controls import menu_for
    return [Command(control.id, control.label, control.run, menu_for(control), control.shortcut,
                    (enabled(control) if enabled is not None else (lambda value=control.enabled: value)),
                    group=control.group or control.kind.value)
            for control in controls if control.visible and control.run is not None]


def fill_context_menu(menu, commands):
    """Add the selection's commands to a right-click menu; return how many were added."""
    chosen = [command for command in commands
              if command.context and command.popup is None and command.enabled()]
    _fill(menu, chosen, lambda command: _action(menu, command))
    return len(chosen)


class CommandMenus(qt.QObject):
    """A window's menu bar and shortcuts, rebuilt from its current command layers.

    ``layers`` returns the command lists of the focused document's
    enclosures, outermost first. Call ``rebuild`` whenever the focused
    document (or the item being edited inside it) changes. Shortcuts live on
    ``window`` so they work while menus are closed, but only while focus is
    inside that window.

    ``bar`` is the menu bar to fill (the window's own by default; an embedded
    page passes its in-page bar). ``menus`` names the menus in order, for
    windows that need one beyond File/Edit/Insert/View (readers add Navigate).
    ``mnemonics`` titles them "&File", "&Edit"… for Alt-key access.
    """

    def __init__(self, window, layers, *, document=lambda: None, bar=None, menus=MENUS, mnemonics=False):
        super().__init__(window)
        self.window, self.layers, self.document = window, layers, document
        self.actions = []
        self.commands = []
        # Bindings this object switched off, restored before every rebuild.
        self.claimed = []
        bar = bar if bar is not None else window.menuBar()
        self.menus = {name: bar.addMenu(("&" if mnemonics else "") + name) for name in menus}
        for menu in self.menus.values():
            menu.aboutToShow.connect(self.refresh)
            menu.aboutToHide.connect(self.arm_shortcuts)
        self.rebuild()

    def rebuild(self):
        from shiboken6 import isValid
        self.release_shortcuts()
        for action in self.actions:
            # A document's actions go with its pane when a tab closes.
            if not isValid(action):
                continue
            parent = action.parent()
            if isinstance(parent, qt.QWidget):
                parent.removeAction(action)
            action.deleteLater()
        self.actions = []
        self.commands = merge(self.layers())
        favourite = getattr(self.window, "favourite_action", None)
        if favourite is not None and favourite.parent() in self.menus.values():
            # QMenu.clear() deletes the actions a menu owns.
            favourite.setParent(self.window)
        for name, menu in self.menus.items():
            # Submenus made by the previous build; adopted ones belong elsewhere.
            for submenu in menu.findChildren(qt.QMenu, options=qt.Qt.FindChildOption.FindDirectChildrenOnly):
                submenu.deleteLater()
            menu.clear()
            _fill(menu, [command for command in self.commands if command.menu == name], self._track)
        # The app adds "Add to Favourites" to a document's File menu; keep it across rebuilds.
        if favourite is not None:
            self.menus["File"].addSeparator()
            self.menus["File"].addAction(favourite)
        for menu in self.menus.values():
            menu.menuAction().setVisible(not menu.isEmpty())
        self.claim_shortcuts()
        self.arm_shortcuts()

    def claim_shortcuts(self):
        """Switch off window-wide bindings that use the same keys as a command.

        Two active bindings for one key make Qt ignore the key. Bindings
        scoped to a widget (a pane's own Save, an editor's Find) only compete
        while that widget has focus, so they are left alone; window-wide
        ones would always collide. ``release_shortcuts`` restores them.
        """
        mine = {key.toString() for action in self.actions for key in action.shortcuts()}
        adopted = {command.action for command in self.commands if command.action is not None}
        wide = (qt.Qt.ShortcutContext.WindowShortcut, qt.Qt.ShortcutContext.ApplicationShortcut)
        for action in self.window.findChildren(qt.QAction):
            if action in self.actions or action in adopted or action.shortcutContext() not in wide:
                continue
            keys = action.shortcuts()
            kept = [key for key in keys if key.toString() not in mine]
            if len(kept) != len(keys):
                self.claimed.append((action, keys))
                action.setShortcuts(kept)
        for shortcut in self.window.findChildren(qt.QShortcut):
            if (shortcut.context() in wide and shortcut.isEnabled()
                    and shortcut.key().toString() in mine):
                self.claimed.append((shortcut, None))
                shortcut.setEnabled(False)

    def release_shortcuts(self):
        from shiboken6 import isValid
        for binding, keys in self.claimed:
            if not isValid(binding):
                continue
            if keys is None:
                binding.setEnabled(True)
            else:
                binding.setShortcuts(keys)
        self.claimed = []

    def _track(self, command):
        if command.action is not None:
            return command.action
        owner = (self.document() if command.scope == "document" else None) or self.window
        action = _action(owner, command)
        owner.addAction(action)
        self.actions.append(action)
        return action

    def arm_shortcuts(self):
        """Between menu openings, keep keyed actions live; triggering re-checks the state."""
        for action in self.actions:
            if not action.shortcuts():
                continue
            action.setEnabled(True)

    def refresh(self):
        """Update enabled and checked states just before a menu opens."""
        by_id = {command.id: command for command in self.commands}
        for action in self.actions:
            command = by_id.get(action.objectName().removeprefix("command:"))
            if command is None:
                continue
            action.setEnabled(bool(command.enabled()))
            if command.checked is not None:
                action.setChecked(bool(command.checked()))

    def trigger(self, command_id):
        """Run a command by id, as its menu item would (used by tests and palettes)."""
        for command in self.commands:
            if command.id == command_id and command.enabled():
                command.run()
                return True
        return False
