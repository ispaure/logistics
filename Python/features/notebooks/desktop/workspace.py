"""Desktop Notebooks page and .rmdoc activation using the same native-ink model."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
from time import monotonic

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.status_line import StatusLine
from ui_toolkit.qt.prompts import ask_to_save, show_error, CANCEL, DISCARD, SAVE
from services.documents.storage import read_local_bytes, local_document_resource, persistent_local_document
from PySide6 import QtQuick, QtQuickWidgets
from PySide6.QtWebEngineWidgets import QWebEngineView
from ..documents.notebook import DESKTOP_MAX_ARCHIVE, Notebook
from ..documents.desktop.storage import desktop_repository, open_draft_notebook, open_file_notebook
from ..documents.source_binding import copy_page_to_draft
from ..ink.commands import Editor
from ..ink.progress import (
    PAGE_DISPLAY_WAIT, notebook_progress_state, open_notebook_progress, page_display_expression,
    page_location, restore_notebook_progress,
)
from ..ink.bridge import Bridge
from ..ink.protocol import (
    brush_color_script, document_state, page_appended_script, save_status, stroke_script,
    update_script, validate_action,
)
from ..ink.web_canvas import editor_html
from ..ink.native_images import capture_clipboard, decode_picture
from .canvas_page import CanvasPage
from .document_saving import NotebookSavingMixin

# Register Quick wrapper types before WebEngine creates internal objects.
# PySide6 6.12 can otherwise crash while application event filters wrap them.
_WEBENGINE_TYPE_BINDINGS = (QtQuick, QtQuickWidgets)
_windows = []


class NotebookWorkspace(NotebookSavingMixin, qt.QWidget):
    idle = qt.Signal()

    def __init__(self, parent=None, *, root=None, library=True):
        super().__init__(parent)
        location = root or Path(qt.QStandardPaths.writableLocation(qt.QStandardPaths.StandardLocation.AppLocalDataLocation)) / 'notebooks'
        self.document_window = parent if isinstance(parent, qt.QMainWindow) else None
        self.repository_root = location
        self._repository = None
        self.document = None
        self.editor = None
        self.progress = None
        self.web = None
        self.busy = False
        # The page's one in-flight command, held while a save the host started runs.
        self._deferred_action = None
        qt.QApplication.instance().paletteChanged.connect(self.refresh_appearance)
        # A paper choice made in any notebook window applies to every open notebook.
        from services.documents.paper_appearance import watch
        watch(self)
        self.layout = qt.QVBoxLayout(self)
        if library:
            self.library()

    @property
    def repository(self):
        if self.document is not None and self.document.recovery is not None:
            self._repository = self.document.recovery
        if self._repository is None:
            self._repository = desktop_repository(self.repository_root)
        return self._repository

    def load_progress(self, book, key):
        from commonUtils.filesystem.storage import cache_directory

        resource = self.document.resource if self.document else None
        draft_path = self.repository_root / key / 'base.rmdoc' if resource is None and key else None
        return open_notebook_progress(book, cache_directory(create=False), resource=resource, draft_path=draft_path)

    def retire_progress(self):
        if self.progress is not None:
            self.progress.flush()
            self.progress.retire()
            self.progress = None

    def clear(self):
        self.retire_progress()
        if self.web is not None:
            self.web.page().retire()
        self.web = None
        while self.layout.count():
            item = self.layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def library(self):
        if not self.can_leave():
            return
        self.clear()
        title = qt.QLabel('Notebooks')
        self.layout.addWidget(title)
        self.layout.addWidget(qt.QLabel('Editable reMarkable ink. Imported originals stay untouched.'))
        actions = qt.QHBoxLayout()
        # Place the row in a widget so clear() owns its complete lifetime.
        row = qt.QWidget()
        row.setLayout(actions)
        self.layout.addWidget(row)
        from ui_toolkit.qt.documents.opening.notebooks import choose_notebook_document
        for label, callback in [('New notebook', self.new),
                                ('Open .rmdoc…', lambda: choose_notebook_document(self)),
                                ('Import copy…', self.choose_import)]:
            button = qt.QPushButton(label)
            button.clicked.connect(callback)
            actions.addWidget(button)
        self.status = StatusLine()
        listing = qt.QWidget()
        listing_layout = qt.QVBoxLayout(listing)
        for key, name in self.repository.list():
            button = qt.QPushButton(name)
            button.clicked.connect(lambda checked=False, key=key: self.reopen(key))
            listing_layout.addWidget(button)
        listing_layout.addStretch()
        scroll = qt.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(listing)
        self.layout.addWidget(scroll, 1)
        self.layout.addWidget(self.status)

    def new(self):
        try:
            from ..creation.desktop.setup import choose_new_notebook
            book = choose_new_notebook(self)
            if book is None:
                return
            key = self.repository.create(book)
            self.open(book, key)
        except Exception as error:
            self.status.setText(str(error))

    def choose_import(self):
        path, _ = qt.QFileDialog.getOpenFileName(self, 'Open reMarkable notebook', '', 'reMarkable notebook (*.rmdoc)')
        if path:
            self.import_path(path)

    def import_path(self, path):
        try:
            book = Notebook.read(read_local_bytes(path, max_bytes=DESKTOP_MAX_ARCHIVE), max_bytes=DESKTOP_MAX_ARCHIVE)
            key = self.repository.create(book)
            self.open(book, key)
        except Exception as error:
            self.library()
            self.status.setText(str(error))

    def reopen(self, key):
        try:
            self.open_resource(open_draft_notebook(self.repository, key))
        except Exception as error:
            self.status.setText(str(error))

    def open_resource(self, document):
        if not self.can_leave():
            if document is not self.document:
                document.close()
            return
        if self.document is not None and self.document is not document:
            self.document.close()
        self.document = document
        self.open(document.book, document.key)

    def can_leave(self):
        if getattr(self.editor, 'checkpoint_unconfirmed', False):
            show_error(self, 'Notebook recovery is unconfirmed',
                       'Your draft remains open. Use Save As before leaving it.')
            return False
        return True

    def state(self):
        value = document_state(self.editor, self.document)
        value['cutout_clipboard'] = self.cutout_state()
        value['standalone'] = self.document_window is not None
        # Desktop resolves System itself: the page cannot see the app's appearance.
        from ..ink.paper_appearance import dark_paper, load_appearance
        value['paper_appearance'] = 'dark' if dark_paper(load_appearance(), app_dark=self.app_dark()) else 'light'
        menus = getattr(self.document_window, 'notebook_menus', None)
        if menus is not None:
            menus.update(value)
        return value

    def cutout_state(self):
        from ui_toolkit.qt.documents.protection.clipboard import clipboard_blocked
        if not clipboard_blocked():
            return self.editor.capture_clipboard.state(self.editor.notebook)
        return None

    def save_status(self):
        return save_status(self.document)

    def acknowledge_stroke(self):
        # Share the queued-ink protocol without rebuilding or replaying the page.
        editor = self.editor
        menus = getattr(self.document_window, 'notebook_menus', None)
        if menus is not None:
            menus.update(dict(index=editor.index, count=len(editor.notebook.pages),
                              undo=bool(editor.undo), redo=bool(editor.redo)))
        self.web.page().runJavaScript(stroke_script(editor, self.document))

    def request_command(self, action):
        if self.web is not None:
            self.web.page().runJavaScript('window.notebookCommand && window.notebookCommand(' + json.dumps(action) + ')')

    def request_ui(self, name, value=None):
        if self.web is not None:
            self.web.page().runJavaScript('window.notebookUI && window.notebookUI(' + json.dumps(name) + ',' + json.dumps(value) + ')')

    def open(self, book, key):
        if not self.can_leave():
            return
        if self.document is not None and self.document.book is not book:
            self.document.close()
            self.document = None
        self.key = key
        if self.document_window is not None:
            self.document_window.setWindowTitle(book.name)
        self.editor = Editor(book, self.document.checkpoint if self.document else lambda book: self.repository.save(key, book),
                             capture_clipboard=capture_clipboard(qt.QApplication.instance()))
        self.clear()
        self.progress, saved = self.load_progress(book, key)
        restore_notebook_progress(self.editor, saved)
        self.bridge = Bridge()
        self._position_sequence = -1
        self._deferred_action = None
        self.web = QWebEngineView(self)
        page = CanvasPage(self.web, self.bridge)
        from ui_toolkit.qt.web_pages import match_theme
        match_theme(page, self.web)
        self.web.setPage(page)
        from ui_toolkit.qt.documents.native_pinch import web_native_pinch
        self.web.native_pinch = web_native_pinch(self.web, 'notebookNativeZoom')
        self.web.installEventFilter(self)
        page.command.connect(lambda action: self.deliver(page, action))
        page.loadFinished.connect(self.refresh_appearance)
        page.loadFinished.connect(self.install_focus_filter)
        page.seed_canvas(self.state())
        self.web.setHtml(editor_html(None, self.bridge.url, console_bridge=True, desktop=True,
                                    stylesheet=self.appearance_stylesheet()))
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)
        self.layout.addWidget(self.web, 1)
        from commonUtils.ui.tasks.operation_progress import OperationProgress
        self.operation = OperationProgress(self)
        self.operation.completed.connect(self.saved)
        self.operation.completed.connect(lambda *_: self.idle.emit())
        self.layout.addWidget(self.operation)

    def appearance_stylesheet(self):
        from services.appearance_palette import DARK, LIGHT
        palette = qt.QApplication.palette()
        role = qt.QPalette.ColorRole
        colors = {name: palette.color(value).name() for name, value in {
            'window': role.Window, 'surface': role.Base, 'alternate': role.AlternateBase,
            'text': role.Text, 'muted': role.PlaceholderText, 'border': role.Mid,
            'control_border': role.Mid,
            'accent': role.Link, 'hover': role.Midlight,
        }.items()}
        scheme = 'dark' if palette.color(role.Window).lightness() < 128 else 'light'
        colors['destructive'] = (DARK if scheme == 'dark' else LIGHT)['destructive']
        return ':root{color-scheme:' + scheme + ';' + ';'.join(
            '--' + name + ':' + value for name, value in colors.items()) + '}'

    @staticmethod
    def app_dark():
        palette = qt.QApplication.palette()
        return palette.color(qt.QPalette.ColorRole.Window).lightness() < 128

    def set_paper_appearance(self, value):
        """System, Light or Dark paper; saved for every notebook window."""
        from ..ink.paper_appearance import save_appearance
        save_appearance(value)
        self.apply_paper_appearance()

    def paper_changed(self, kind, value):
        if kind == 'notebook':
            self.apply_paper_appearance()

    def apply_paper_appearance(self):
        from ..ink.paper_appearance import dark_paper, load_appearance
        if self.web is not None:
            dark = dark_paper(load_appearance(), app_dark=self.app_dark())
            self.web.page().runJavaScript(
                "window.notebookDarkPaper && window.notebookDarkPaper(" + json.dumps(dark) + ")")

    def refresh_appearance(self, *_):
        self.apply_paper_appearance()
        if self.web is not None:
            self.web.page().runJavaScript('window.notebookAppearance && window.notebookAppearance('
                                         + json.dumps(self.appearance_stylesheet()) + ')')

    def install_focus_filter(self, *_):
        if self.web is not None and self.web.focusProxy() is not None:
            self.web.focusProxy().installEventFilter(self)

    def eventFilter(self, receiver, event):
        if (event.type() == qt.QEvent.Type.FocusIn and self.web is not None
                and receiver in (self.web, self.web.focusProxy())):
            self.web.page().runJavaScript('window.notebookRefreshCutout?.(' + json.dumps(self.cutout_state()) + ')')
        return super().eventFilter(receiver, event)

    def deliver(self, page, action):
        # A queued event from a retired canvas must not edit the next notebook.
        if self.web is not None and self.web.page() is page:
            self.perform(action)

    def perform(self, action):
        if self.busy:
            # Library autosave and Ctrl+S start saves outside the page's queue.
            # The page sends one command at a time and waits for its reply, so
            # a stroke or brush change made meanwhile runs when the save ends.
            # Dropping it left the page waiting and refusing new strokes.
            self._deferred_action = action
            return
        try:
            op = validate_action(action)
        except ValueError as failure:
            # The bridge consumed this envelope; release its JS queue even
            # when validation rejects it before dispatch or busy ownership.
            self.web.page().send_update(update_script(self.state(), str(failure)))
            return
        if op == 'export':
            return self.export_document()
        if op in {'save', 'save-as'}:
            return self.save_document(save_as=op == 'save-as')
        self.busy = True
        error = ''
        previous_page = page_location(self.editor)
        try:
            if op in ('brush-color', 'brush-intensity', 'snap-to-text', 'working-brush', 'eraser-kind'):
                if op == 'brush-color':
                    self.editor.brush_colors[action['tool']] = action['color']
                elif op == 'brush-intensity':
                    self.editor.brush_intensities[action['tool']] = action['intensity']
                elif op == 'snap-to-text':
                    self.editor.snap_to_text = action['enabled']
                elif op == 'eraser-kind':
                    self.editor.eraser_kind = action['kind']
                else:
                    self.editor.working_brush = action['brush']
                page = self.web.page()
                self._position_sequence = page.bridge.sequence
                status = self.progress.save(notebook_progress_state(self.editor)) if self.progress is not None else None
                setting = {'brush-color': 'brush color', 'brush-intensity': 'stroke intensity',
                           'snap-to-text': 'snap-to-text setting',
                           'working-brush': 'working brush', 'eraser-kind': 'eraser type'}[op]
                page.runJavaScript(brush_color_script(status, setting))
                return
            if op == 'page-previews':
                rows = self.editor.page_previews(action['start'])
                self.web.page().runJavaScript('window.notebookPagePreviews(' + json.dumps(rows, separators=(',', ':')) + ')')
            elif op == 'library':
                from commonUtils.ui.document_host import current_document_host
                host = current_document_host()
                if host is not None:
                    self.web.page().send_update(update_script(self.state(), ''))
                    host.activate()
                else:
                    self.library()
                return
            elif op == 'transfer':
                if not self.confirm_export():
                    self.web.page().send_update(update_script(self.state(), 'Copy cancelled.'))
                    return
                choices = [(key, name) for key, name in self.repository.list() if key != self.key]
                labels = [f'{name} ({key[:6]})' for key, name in choices]
                if not choices:
                    error = 'Create or import a second notebook first.'
                else:
                    label, accepted = qt.QInputDialog.getItem(self, 'Copy page', 'Destination notebook', labels, 0, False)
                    if accepted:
                        key, name = choices[labels.index(label)]
                        file_backed = self.copy_page_to(key)
                        error = (f'Page copied to the draft of {name}. Open it and save to write the copy to a file.'
                                 if file_backed else f'Page copied to {name}.')
            elif op == 'copy-cutout':
                from ui_toolkit.qt.documents.protection.clipboard import clipboard_blocked
                if clipboard_blocked():
                    raise ValueError('Clipboard access is restricted.')
                self.editor.capture_clipboard.copy(decode_picture(action['src']), action, self.editor.notebook.id)
            elif op == 'clear-cutout':
                self.editor.capture_clipboard.clear()
            else:
                if op == 'paste-cutout' and self.cutout_state() is None:
                    raise ValueError('Clipboard is empty or restricted.')
                self.editor.apply(action)
        except Exception as failure:
            error = str(failure)
        finally:
            self.busy = False
        if self.document_window is not None:
            self.document_window.setWindowTitle(self.editor.notebook.name)
        if op == 'stroke' and not error:
            self.acknowledge_stroke()
        else:
            state = self.state()
            script = update_script(state, error)
            location = page_location(self.editor)
            progress = self.progress
            page = self.web.page()
            position_sequence = page.bridge.sequence
            if not error and progress is not None and location != previous_page:
                confirmation = page_display_expression(location)
                deadline = monotonic() + PAGE_DISPLAY_WAIT
                def displayed(result):
                    if (self.progress is not progress or self.web is None or self.web.page() is not page
                            or self.editor is None or page_location(self.editor) != location
                            or position_sequence < self._position_sequence):
                        return
                    if result is True:
                        self._position_sequence = position_sequence
                        if progress.save(notebook_progress_state(self.editor, location)) == 'write-failed':
                            page.runJavaScript("document.getElementById('status').textContent='Could not save the notebook page position.'")
                    elif result is False and state.get('background') and monotonic() < deadline:
                        def check():
                            if self.web is not None and self.web.page() is page:
                                page.send_update(confirmation, displayed)
                        qt.QTimer.singleShot(50, self, check)
                page.send_update(script + ';' + confirmation, displayed)
            else:
                page.send_update(script)

    def copy_page_to(self, key):
        source = self.editor
        recovery = self.repository
        for target in qt.QApplication.allWidgets():
            if (target is self or not isinstance(target, NotebookWorkspace) or target.editor is None
                    or target.key != key or target.repository.root != recovery.root):
                continue
            if target.busy or target.editor.checkpoint_unconfirmed:
                raise ValueError('The receiving notebook has an edit or save in progress. Try again after it finishes.')
            target.editor.copy_page_from(source.notebook, source.index)
            if target.web is not None:
                target.web.page().runJavaScript(page_appended_script(target.editor, target.document))
            menus = getattr(target.document_window, 'notebook_menus', None)
            if menus is not None:
                menus.update(dict(index=target.editor.index, count=len(target.editor.notebook.pages),
                                  undo=bool(target.editor.undo), redo=bool(target.editor.redo)))
            return target.document is not None and (target.document.resource is not None or
                                                     target.document.source_unavailable)
        return copy_page_to_draft(recovery, key, source.notebook, source.index)

    def dispose(self):
        self.retire_progress()
        if self.document is not None:
            self.document.close()
            self.document = None
        self.editor = None
        self.clear()


class NotebookWindow(qt.QMainWindow):
    document_editor_id = 'rmdoc'
    document_editor_name = 'Notebook (.rmdoc)'
    pending_close = False

    def resource_provider(self):
        document = self.centralWidget().document
        return document.resource.provider if document and document.resource else None

    def prepare_credential_lock(self):
        panel = self.centralWidget()
        if panel.busy:
            return False
        if panel.document and panel.document.dirty:
            from ui_toolkit.qt.documents.protection.private_views import resolve_private_edits_before_lock
            return resolve_private_edits_before_lock(self, panel.save_document)
        return True

    def retire_private_content(self):
        self.centralWidget().dispose()

    idle = qt.Signal()

    def preflight_close(self):
        from commonUtils.ui.document_host import CloseOutcome
        panel = self.centralWidget()
        if panel.busy:
            return CloseOutcome.PENDING
        if (getattr(getattr(panel, 'editor', None), 'checkpoint_unconfirmed', False)
                and not (panel.document and panel.document.dirty)):
            show_error(self, 'Notebook recovery is unconfirmed',
                       'Your draft remains open. Use Save As before closing it.')
            return CloseOutcome.VETOED
        if panel.document and panel.document.dirty:
            answer = ask_to_save(self, 'Unsaved notebook changes', 'Save changes before closing?')
            if answer == CANCEL:
                return CloseOutcome.VETOED
            if answer == SAVE:
                return CloseOutcome.PENDING if panel.save_document() else CloseOutcome.VETOED
        return CloseOutcome.ACCEPTED

    def finish_close_decision(self):
        panel = self.centralWidget()
        if panel.document and panel.document.dirty:
            try:
                panel.document.discard()
            except (OSError, ValueError, KeyError) as error:
                show_error(self, 'Notebook could not close',
                           'Could not discard the changes. Your draft remains open. ' + str(error))
                return False
        return True

    def closeEvent(self, event):
        from commonUtils.ui.document_host import CloseOutcome, close_is_approved
        panel = self.centralWidget()
        if not close_is_approved(self):
            result = self.preflight_close()
            if result is not CloseOutcome.ACCEPTED or not self.finish_close_decision():
                self.pending_close = result is CloseOutcome.PENDING and panel.busy
                event.ignore()
                return
        panel.dispose()
        event.accept()


def open_workspace(parent=None, path=None, *, resource=None, document=None):
    if path is not None and resource is None and document is None:
        resource = local_document_resource(path, max_bytes=DESKTOP_MAX_ARCHIVE)
    window = NotebookWindow(parent)
    window.setWindowTitle('Notebook')
    panel = NotebookWorkspace(window, library=resource is None and document is None)
    window.setCentralWidget(panel)
    panel.idle.connect(window.idle)
    from .menus import NotebookMenus
    window.notebook_menus = NotebookMenus(window)
    window.resize(1000, 850)
    window.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
    _windows.append(window)
    window.destroyed.connect(lambda: _windows.remove(window) if window in _windows else None)
    try:
        if resource is not None:
            recovery = panel.repository if persistent_local_document(resource) else None
            opening, resource = resource, None
            document = open_file_notebook(opening, recovery=recovery)
        if document is not None:
            if document.resource is not None and document.resource.policy.persistent and document.recovery is None:
                document.recovery = panel.repository
                document.key = panel.repository.create(document.book)
            panel.open_resource(document)
            if document.resource is not None:
                from ui_toolkit.qt.documents.protection.private_views import protect_private_view
                protect_private_view(window, document.resource.provider)
        elif path is not None:
            panel.import_path(path)
        from commonUtils.ui.document_host import show_document
        show_document(window)
    except BaseException:
        if document is not None:
            document.close()
        elif resource is not None:
            resource.close()
        panel.dispose()
        if window in _windows:
            _windows.remove(window)
        window.deleteLater()
        raise
    return window
