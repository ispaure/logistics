"""The File/Edit/View/Navigate menus every desktop reader shares, as Commands.

Books and comics keep real ``QAction`` objects: their toolbar buttons, full
screen toggle and enabled states are bound to them. Each action is adopted
as a ``Command`` and ``CommandMenus`` builds the menu bar, so readers use the
same menu system as the PDF reader, image viewer, video player and Notes.
"""

from commonUtils.ui import pyside as qt
from commonUtils.ui.readers.reader_menus import RecentFiles

from .commands import CommandMenus, adopt_action, adopt_menu

READER_MENUS = ("File", "Edit", "View", "Navigate")


def _slug(text):
    return "".join(ch if ch.isalnum() else "-" for ch in text.lower().replace("…", "")).strip("-")


class ReaderCommandMenus(qt.QObject):
    """Reader menus with platform-standard shortcuts, built through ``CommandMenus``.

    ``bar`` is the menu bar to fill (a window's own, or an in-page bar for an
    embedded reader). Add reader-specific entries with ``action``, ``adopt``
    and ``submenu``; the menus are rebuilt as entries are added.
    """

    def __init__(self, owner, bar, *, open_file, edit_metadata, close, fullscreen,
                 open_path=None, find=None, open_label='Open…', suffixes=(), history=None):
        super().__init__(owner)
        from commonUtils.ui.menu_policy import install_menu_policy
        install_menu_policy()
        self.shortcut_widget = owner
        while self.shortcut_widget is not None and not isinstance(self.shortcut_widget, qt.QWidget):
            self.shortcut_widget = self.shortcut_widget.parent()
        self.bar = bar
        self.entries = []
        self.command_menus = None
        self.history = history or RecentFiles()
        self._open_path = open_path
        self._suffixes = suffixes
        self.open_action = self.action('File', open_label, open_file, qt.QKeySequence.StandardKey.Open,
                                       group='open')
        self.recent = self.submenu('File', 'Open recent', group='open')
        self.recent.aboutToShow.connect(self._refresh_recent)
        self.close_action = self.action('File', 'Close', close, qt.QKeySequence.StandardKey.Close, group='close')
        self.metadata_action = self.action('Edit', 'Edit metadata…', edit_metadata, 'Ctrl+I')
        self.find_action = self.action('Edit', 'Find…', find, qt.QKeySequence.StandardKey.Find) if find else None
        self.fullscreen_action = self.action('View', 'Full screen', fullscreen, 'F11', checkable=True)
        window = self.shortcut_widget if self.shortcut_widget is not None else owner
        self.command_menus = CommandMenus(window, lambda: [self.entries], bar=bar, menus=READER_MENUS,
                                          mnemonics=True)

    def _parent(self):
        return self.shortcut_widget if self.shortcut_widget is not None else self

    def _unique(self, menu, label):
        base = f"{menu.lower()}-{_slug(label)}"
        taken = {entry.id for entry in self.entries}
        identity, number = base, 2
        while identity in taken:
            identity, number = f"{base}-{number}", number + 1
        return identity

    def _add(self, command):
        self.entries.append(command)
        if self.command_menus is not None:
            self.command_menus.rebuild()

    def action(self, menu, label, callback, shortcut=None, *, checkable=False, group=''):
        """Add a reader action to ``menu`` ("File", "Edit", "View" or "Navigate")."""
        action = self._make(label, callback, shortcut, checkable=checkable)
        self.adopt(menu, action, group=group)
        return action

    def _make(self, label, callback, shortcut=None, *, checkable=False):
        action = qt.QAction(label, self._parent())
        action.setCheckable(checkable)
        action.setAutoRepeat(False)
        if shortcut is not None:
            action.setShortcut(qt.QKeySequence(shortcut))
            action.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            if self.shortcut_widget is not None:
                self.shortcut_widget.addAction(action)
        action.triggered.connect(lambda checked=False: callback())
        return action

    def adopt(self, menu, action, *, group=''):
        """Show an action made elsewhere (such as Read aloud) in ``menu``."""
        self._add(adopt_action(action, id=self._unique(menu, action.text()), menu=menu, group=group))
        return action

    def submenu(self, menu, title, *, group=''):
        """Add a submenu to ``menu`` and return it for the caller to fill."""
        popup = qt.QMenu(title, self._parent())
        self._add(adopt_menu(popup, id=self._unique(menu, title), menu=menu, group=group))
        return popup

    def _refresh_recent(self):
        self.recent.clear()
        paths = self.history.paths(self._suffixes)
        if not paths or self._open_path is None:
            self.recent.addAction('No recent files').setEnabled(False)
            return
        for path in paths[:12]:
            action = self.recent.addAction(path.name.replace('&', '&&'))
            action.setToolTip(str(path))
            action.triggered.connect(lambda checked=False, path=path: self._open_path(path))

    def remember(self, path):
        try:
            self.history.add(path)
        except OSError:
            pass  # Reading must not depend on writable history storage.
