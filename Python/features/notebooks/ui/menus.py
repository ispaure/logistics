"""Notebook commands published through the shared desktop document menu host."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from commonUtils.ui.document_host import close_document, document_creation_scope


class NotebookMenus:
    def __init__(self, window):
        self.window = window
        self.actions = {}
        # Every entry is a Command; CommandMenus builds the menu bar from them.
        self.commands = []
        keys = qt.QKeySequence.StandardKey
        self.add('File', 'new', 'New Notebook', self.new, keys.New, document=False, group='new')
        self.add('File', 'open', 'Open Notebook…', self.open, keys.Open, document=False, group='new')
        self.add('File', 'save', 'Save', lambda: self.command('save'), keys.Save, group='save')
        self.add('File', 'save-as', 'Save As…', lambda: self.command('save-as'), keys.SaveAs, group='save')
        self.add('File', 'export', 'Export Copy…', lambda: self.command('export'), group='save')
        self.add('File', 'rename', 'Rename Notebook…', self.rename, group='save')
        self.add('File', 'close', 'Close Document', lambda: close_document(window), keys.Close, document=False,
                 group='close')
        self.add('Edit', 'undo', 'Undo', lambda: self.command('undo'), keys.Undo, group='history')
        self.add('Edit', 'redo', 'Redo', lambda: self.command('redo'), keys.Redo, group='history')
        for key, title in [('ink', 'Draw'), ('erase', 'Eraser Type and Size…'), ('select', 'Select and Move')]:
            self.add('Edit', key, title, lambda key=key: self.ui(key), group='tools')
        self.add('View', 'toolbar', 'Drawing Toolbar', lambda: self.ui('toolbar'), checkable=True)
        self.add('View', 'grayscale', 'Grayscale Preview', lambda: self.ui('grayscale'), checkable=True)
        paper = self.submenu('View', 'paper', 'Paper Appearance')
        group = qt.QActionGroup(paper)
        self.paper_actions = {}
        for value, label in (('system', 'Follow System'), ('light', 'Light'), ('dark', 'Dark')):
            action = paper.addAction(label)
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda checked=False, value=value: self.paper(value))
            self.paper_actions[value] = action
        paper.aboutToShow.connect(self.sync_paper)
        self.add('View', 'finger', 'Draw with Finger', lambda: self.ui('finger'), checkable=True)
        zoom = self.submenu('View', 'zoom', 'Zoom')
        zoom_in = [*qt.QKeySequence.keyBindings(keys.ZoomIn), qt.QKeySequence('Ctrl+='),
                   qt.QKeySequence('Ctrl+Shift+=')]
        self.add(zoom, 'zoom-in', 'Zoom In', lambda: self.ui('zoom-in'), zoom_in)
        self.add(zoom, 'zoom-out', 'Zoom Out', lambda: self.ui('zoom-out'), keys.ZoomOut)
        zoom.addSeparator()
        self.add(zoom, 'fit-page', 'Fit Page', lambda: self.ui('zoom', 'page'), 'Ctrl+0')
        for label, value in [('Fit Width', 'fit'), ('100%', '1'), ('150%', '1.5'), ('200%', '2')]:
            action = zoom.addAction(label)
            action.triggered.connect(lambda checked=False, value=value: self.ui('zoom', value))
        self.zoom_menu = zoom
        self.add('Page', 'template', 'Page Template…', lambda: self.ui('template'), group='setup')
        self.add('Page', 'pages-overview', 'Pages Overview…', lambda: self.ui('pagesOverview'), group='setup')
        for key, label, shortcut in [('prev', 'Previous Page', 'Alt+Left'), ('next', 'Next Page', 'Alt+Right'),
                                      ('add-page', 'Add Page', None), ('duplicate-page', 'Duplicate Page', None),
                                      ('delete-page', 'Delete Page…', None), ('move-earlier', 'Move Earlier', None),
                                      ('move-later', 'Move Later', None), ('transfer', 'Copy Page to Notebook…', None)]:
            self.add('Page', key, label, lambda key=key: self.page(key), shortcut, group='pages')
        from services.documents.ui.commands import CommandMenus
        self.command_menus = CommandMenus(window, lambda: [self.commands], menus=('File', 'Edit', 'View', 'Page'))
        self.menus = self.command_menus.menus
        self.update(None)
        self.actions['toolbar'].setChecked(True)
        for menu in self.menus.values():
            menu.aboutToShow.connect(self.refresh)
        self.menus['View'].aboutToShow.connect(self.read_view)

    @property
    def panel(self):
        return self.window.centralWidget()

    def submenu(self, menu, key, title):
        """A submenu of ``menu`` that this class fills itself (paper appearance, zoom levels)."""
        from services.documents.ui.commands import adopt_menu
        popup = qt.QMenu(title, self.window)
        self.commands.append(adopt_menu(popup, id=key, menu=menu))
        return popup

    def add(self, menu, key, label, callback, shortcut=None, *, checkable=False, document=True, group=''):
        """Add ``key`` to a top menu (by name, as a Command) or into one of this class's submenus."""
        from services.documents.ui.commands import adopt_action
        if isinstance(menu, str):
            action = qt.QAction(label, self.window)
        else:
            action = menu.addAction(label)
        action.setCheckable(checkable)
        action.setData(document)
        if shortcut is not None:
            if isinstance(shortcut, (tuple, list)):
                action.setShortcuts(list(dict.fromkeys(shortcut)))
            else:
                action.setShortcut(qt.QKeySequence(shortcut))
            action.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.window.addAction(action)
        action.triggered.connect(lambda checked=False: callback())
        self.actions[key] = action
        if isinstance(menu, str):
            self.commands.append(adopt_action(action, id=key, menu=menu, group=group))

    def refresh(self):
        self.update(self.panel.state() if self.panel.editor is not None else None)

    def update(self, state):
        ready = state is not None and not self.panel.busy
        for action in self.actions.values():
            action.setEnabled(ready if action.data() else not self.panel.busy)
        self.zoom_menu.setEnabled(ready)
        if state is not None:
            self.actions['template'].setEnabled(ready and state.get('template_editable', False))
            for key, enabled in [('undo', state['undo']), ('redo', state['redo']),
                                 ('prev', state['index'] > 0), ('next', state['index'] + 1 < state['count']),
                                 ('move-earlier', state['index'] > 0), ('move-later', state['index'] + 1 < state['count']),
                                 ('delete-page', state['count'] > 1)]:
                self.actions[key].setEnabled(ready and enabled)

    def sync_paper(self):
        from ..paper_appearance import load_appearance
        self.paper_actions[load_appearance()].setChecked(True)

    def paper(self, value):
        try:
            self.panel.set_paper_appearance(value)
        except (OSError, ValueError) as error:
            qt.QMessageBox.warning(self.window, 'Paper appearance', str(error))

    def command(self, op, **fields):
        self.panel.request_command(dict(op=op, **fields))

    def ui(self, name, value=None):
        self.panel.request_ui(name, value)

    def read_view(self):
        if self.panel.web is not None:
            self.panel.web.page().runJavaScript('window.notebookViewState && window.notebookViewState()', self.view_state)

    def view_state(self, state):
        if isinstance(state, dict):
            for key in ('toolbar', 'grayscale', 'finger'):
                self.actions[key].setChecked(bool(state.get(key)))

    def new(self):
        from services.documents.ui.notebooks import new_notebook_document
        with document_creation_scope(self.window):
            new_notebook_document(self.window)

    def open(self):
        from .. import launch
        with document_creation_scope(self.window):
            launch(self.window)

    def rename(self):
        name, accepted = qt.QInputDialog.getText(self.window, 'Rename Notebook', 'Notebook name',
                                                text=self.panel.editor.notebook.name)
        if accepted:
            self.command('rename', name=name)

    def page(self, key):
        editor = self.panel.editor
        if key == 'delete-page':
            if qt.QMessageBox.question(self.window, 'Delete Page', 'Delete this page? Undo is available.',
                    qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.Cancel,
                    qt.QMessageBox.StandardButton.Cancel) != qt.QMessageBox.StandardButton.Yes:
                return
        if key in ('prev', 'next'):
            self.command('page', index=editor.index + (-1 if key == 'prev' else 1))
        elif key in ('move-earlier', 'move-later'):
            self.command('move-page', index=editor.index + (-1 if key == 'move-earlier' else 1))
        else:
            self.command(key)
