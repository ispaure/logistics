"""Conventional menus, published by the existing workspace menu router."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from ui_toolkit.qt.documents.protection.clipboard import guarded
from services.clipboard_policy import CLIPBOARD_COMMANDS


def add(view, menu, title, callback, shortcut=None):
    action = view.menus[menu].addAction(title)
    action.triggered.connect(lambda checked=False: callback())
    action.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
    if shortcut is not None:
        action.setShortcut(qt.QKeySequence(shortcut))
        view.addAction(action)
    return action


def build_menus(view):
    view.menuBar().setNativeMenuBar(False)
    view.menus = {name: view.menuBar().addMenu(name) for name in ('File', 'Edit', 'View', 'Navigate', 'Project')}
    key = qt.QKeySequence.StandardKey
    for title, callback, shortcut in (
        ('Open File…', view.open_dialog, key.Open),
        ('Save', view.save_current, key.Save),
        ('Save As…', lambda: view.save_current(True), key.SaveAs),
        ('Save All', lambda: save_all(view), 'Ctrl+Alt+S'),
        ('Reload', view.reload_current, None),
        ('Close File', lambda: view.close_document(view.current), key.Close),
        ('Close All in Group', view.close_all, None),
    ):
        add(view, 'File', title, callback, shortcut)
    autosave = view.menus['File'].addMenu('Auto Save')
    group = qt.QActionGroup(view)
    group.setExclusive(True)
    for label, mode in [('Off', 'off'), ('After 1 second', 'after_delay'), ('On focus change', 'focus_change')]:
        action = autosave.addAction(label)
        action.setCheckable(True)
        action.setChecked(view.project.autosave == mode)
        group.addAction(action)
        action.triggered.connect(lambda checked=False, mode=mode: view.set_autosave(mode))
    for title, method, shortcut in (
        ('Undo', 'undo', key.Undo), ('Redo', 'redo', key.Redo),
        ('Cut', 'cut', key.Cut), ('Copy', 'copy', key.Copy), ('Paste', 'paste', key.Paste),
        ('Select All', 'selectAll', key.SelectAll),
    ):
        def command(method=method):
            if view.current:
                if hasattr(view.current, 'edit_command'):
                    view.current.edit_command(method)
                else:
                    getattr(view.current, method)()
        add(view, 'Edit', title, guarded(command) if method in CLIPBOARD_COMMANDS else command, shortcut)
    add(view, 'Edit', 'Find / Replace', view.find, key.Find)
    from ui_toolkit.qt.code_editors.code_font import zoom_code_font
    add(view, 'View', 'Zoom In', lambda: zoom_code_font(1), key.ZoomIn)
    add(view, 'View', 'Zoom Out', lambda: zoom_code_font(-1), key.ZoomOut)
    add(view, 'View', 'Reset Zoom', lambda: zoom_code_font(0), 'Ctrl+0')
    for title, callback in (
        ('Split Editor Right', view.split_right), ('Move File Left', lambda: view.move(-1)),
        ('Move File Right', lambda: view.move(1)), ('Close Editor Group', view.close_group),
        ('Locate File in Browser', view.locate),
    ):
        add(view, 'View', title, callback)


def save_all(view):
    for doc in list(view.documents.values()):
        if not view.save_document(doc):
            return False
    return True


def install_project_menu(view, page):
    def in_owner(command):
        dock = page.dock_for(view)
        if dock is not None:
            return command(dock.workspace)
    add(view, 'File', 'Open Project…', lambda: in_owner(page.register_project))
    add(view, 'File', 'Close Project', lambda: page.close_project(view), 'Ctrl+Shift+W')
    add(view, 'Project', 'Project Settings…', lambda: page.settings(view))
    restore = view.menus['Project'].addAction('Restore Detached Project Windows on Startup')
    restore.setCheckable(True)
    restore.setChecked(page.store.restore_detached)
    restore.triggered.connect(page.set_restore_detached)
    page.detached_restore_changed.connect(restore.setChecked)
    add(view, 'Project', 'Reopen Project…', lambda: in_owner(page.reopen))
    add(view, 'Project', 'Remove Registration…', lambda: page.remove_registration(view))
