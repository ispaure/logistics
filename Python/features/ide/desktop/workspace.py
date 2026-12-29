"""Project-scoped documents, non-detachable groups and cooperative workers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from collections import Counter, deque
from dataclasses import replace
from typing import Callable, NamedTuple
from pathlib import Path
from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.status_line import StatusLine
from ui_toolkit.qt.prompts import ask_to_save, confirm_replace, DISCARD, SAVE
from commonUtils.ui.tasks.operations import ResultWorker
from commonUtils.ui.code_editor.search import SearchPanel
from commonUtils.persistence.text import FileConflictError, MAX_BYTES, read_text_file
from commonUtils.ui.file_browser.index_watcher import create_index_watcher
from features.ide.documents.desktop.buffers import EditorDocument
from features.ide.project_tree.desktop.browser import ProjectBrowser
from features.ide.analysis.desktop.navigation import Navigation
from features.ide.documents.desktop.autosave import pause_autosave
from .disk_changes import DiskChangesMixin
from .editor_groups import EditorGroupsMixin
from .layout_state import LayoutStateMixin


class _OpenTarget(NamedTuple):
    """Captured destination intent; groups are revalidated when a read completes."""
    path: Path
    group: qt.QTabWidget | None
    explicit_group: bool
    position: int | None
    on_open: Callable[[qt.QWidget], object] | None


class ProjectWorkspace(EditorGroupsMixin, DiskChangesMixin, LayoutStateMixin, Navigation, qt.QMainWindow):
    title_changed = qt.Signal(str)
    changed = qt.Signal()
    idle = qt.Signal()

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.setWindowFlags(qt.Qt.WindowType.Widget)
        self.project = project
        self.view_title = project.name
        self.setProperty('workspace_tab_tooltip', str(project.root))
        self.host_page = None
        self.documents = {}
        self.pending_opens = Counter()
        self.unavailable = []
        self.restoring = True
        self.worker = None
        self.queue = deque()
        self.closing = False
        from features.ide.desktop.menus import build_menus
        central = qt.QWidget(self)
        self.setCentralWidget(central)
        layout = qt.QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.workspace_controls_widget = qt.QWidget(self)
        self.workspace_controls = qt.QHBoxLayout(self.workspace_controls_widget)
        self.workspace_controls.setContentsMargins(0, 0, 0, 0)
        self.workspace_controls.addStretch()
        self.workspace_controls_widget.hide()
        layout.addWidget(self.workspace_controls_widget)
        build_menus(self)
        self.init_navigation()
        self.splitter = qt.QSplitter()
        layout.addWidget(self.splitter, 1)
        self.browser = ProjectBrowser(project, self)
        self.browser.opened.connect(self.open_path)
        self.browser.changed.connect(self.changed)
        self.splitter.addWidget(self.browser)
        self.editors = qt.QSplitter()
        self.splitter.addWidget(self.editors)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setChildrenCollapsible(False)
        em = self.fontMetrics().horizontalAdvance('M')
        self.browser.setMinimumWidth(max(160, em * 18))
        self.editors.setMinimumWidth(max(220, em * 24))
        self.splitter.setSizes([max(220, em * 24), 800])
        # The file tree opens wide enough for its filter field, not a share of
        # the window, and keeps any width the person drags (in pixels).
        from ui_toolkit.qt.pane_widths import fit_side
        self.browser_width = fit_side(self.splitter, 0, self.browser_natural_width, 'ide.browser')
        self.search = SearchPanel(self)
        self.search.hide()
        self.search.idle.connect(self.idle)
        layout.addWidget(self.search)
        self.status = StatusLine()
        layout.addWidget(self.status)
        self.autosave_notice = qt.QLabel()
        self.autosave_notice.setWordWrap(True)
        self.autosave_notice.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.autosave_notice.hide()
        layout.addWidget(self.autosave_notice)
        self.splitter.splitterMoved.connect(self.changed)
        self.editors.splitterMoved.connect(self.changed)
        self.init_groups()
        self._show_project_location()
        self.watch = create_index_watcher(self)
        self.watch.fileChanged.connect(self.external_change)
        self.watch.directoryChanged.connect(self.external_directory_change)
        self.disk_parents = {}
        self.disk_pending = set()
        self.disk_timer = qt.QTimer(self)
        self.disk_timer.setSingleShot(True)
        self.disk_timer.setInterval(75)
        self.disk_timer.timeout.connect(self.check_external_changes)
        qt.QApplication.instance().applicationStateChanged.connect(self.application_state_changed)
        self.restore(project.layout)

    def action(self, label, callback, shortcut=None):
        menu = self.menus['Edit' if label in ('Comment / Uncomment', 'Complete…') else 'Navigate']
        action = menu.addAction(label)
        action.triggered.connect(lambda checked=False: callback())
        if shortcut is not None:
            action.setShortcut(qt.QKeySequence(shortcut))
            action.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.addAction(action)
        return action

    def error(self, error):
        self.status.setText(str(error))

    def reset_root(self):
        self.browser.reset_root()
        for doc in self.views():
            getattr(doc, 'editor', doc).set_column_guide(self.project.column_guide)
        self._show_project_location()

    def _show_project_location(self):
        root = self.browser.proxy.folder_roles.root
        self.status.setText(str(root) + ('' if root.is_dir() else ' — unavailable; registration retained'))

    def run(self, callback, done, failed=None):
        if self.closing:
            return
        self.queue.append((callback, done, failed))
        self.start_next()

    def cancelled(self):
        return self.closing or bool(self.worker and self.worker.isInterruptionRequested())

    def start_next(self):
        if self.worker or not self.queue:
            return
        callback, done, failed = self.queue.popleft()
        worker = self.worker = ResultWorker(callback, self)
        def finished():
            self.worker = None
            try:
                if not self.closing and not worker.isInterruptionRequested():
                    if worker.error:
                        (failed or self.error)(worker.error)
                    else:
                        done(worker.result)
            except Exception as error:
                self.error(error)
            finally:
                worker.deleteLater()
                self.start_next()
                self.idle.emit()
        worker.finished.connect(finished)
        worker.start()

    def activate(self, group):
        self.group_controller.activate(group)

    def _active_editor_changed(self, group):
        if hasattr(self, 'search'):
            self.search.set_editor(self.current if isinstance(self.current, EditorDocument) else None)
        self.changed.emit()

    @property
    def current(self):
        return self.active_group.currentWidget() if self.active_group else None

    def group_for(self, doc):
        return self.group_controller.group_for(doc)

    def open_dialog(self):
        paths, _ = qt.QFileDialog.getOpenFileNames(self, 'Open text files', str(self.project.root))
        for path in paths:
            self.open_path(path)

    def open_path(self, path, group=None, position=None, encoding=None, restored_record=None, on_open=None):
        if self.closing:
            return
        path = Path(path).expanduser().resolve()
        for existing in self.documents:
            try:
                if path.samefile(existing):
                    path = existing
                    break
            except OSError:
                continue
        explicit_group = group in self.groups
        group = group if explicit_group else self.active_group
        request = _OpenTarget(path, group, explicit_group, position, on_open)
        def loaded(snapshot):
            self._publish_open(request, snapshot)
        if path in self.documents:
            loaded(None)
        else:
            self.pending_opens[path] += 1
            def completed():
                self.pending_opens[path] -= 1
                if not self.pending_opens[path]:
                    del self.pending_opens[path]
            def opened(snapshot):
                completed()
                loaded(snapshot)
            def failed(error):
                completed()
                if encoding is None and ('decode' in error or 'codec' in error):
                    from commonUtils.persistence.text import ENCODINGS
                    value, ok = qt.QInputDialog.getItem(self, 'Choose original encoding',
                        'Decoding failed; choose the source encoding', ENCODINGS, 0, False)
                    if ok:
                        self.open_path(path, group, position, value, restored_record, on_open)
                        return
                if restored_record is not None:
                    self.unavailable.append(restored_record)
                self.error(error)
            self.run(lambda: read_text_file(path, encoding=encoding), opened, failed)

    def _publish_open(self, request, snapshot):
        """Mount a captured open into its surviving group and existing shared buffer."""
        path, group, explicit_group, position, on_open = request
        representative = self.documents.get(path)
        target = group if group in self.groups else self.active_group
        doc = self.view_for(path, target)
        if doc is None and representative is not None and not explicit_group:
            doc = representative
            target = self.group_for(doc)
        if doc is None:
            from features.ide.documents.desktop.markdown_document import MarkdownDocument
            document_type = MarkdownDocument if path.suffix.lower() in ('.md', '.markdown') else EditorDocument
            document_type = type(representative) if representative else document_type
            doc = document_type(snapshot, self, buffer=representative.buffer if representative else None)
            getattr(doc, 'editor', doc).set_column_guide(self.project.column_guide)
            if representative is None:
                self.documents[path] = doc
                buffer = doc.buffer
                from features.ide.documents.desktop.autosave import AutoSave
                buffer.autosave = AutoSave(self, buffer)
                buffer.markers.run = self.run
                buffer.text.modificationChanged.connect(lambda _: self.update_buffer_titles(buffer))
                self.sync_disk_watches()
                self.external_change(str(path))
            if isinstance(doc, EditorDocument):
                doc.link_requested.connect(lambda request, doc=doc: self.query_link(doc, request))
                doc.viewport().installEventFilter(self)
            self.publish_editor_tab(doc)
            target.addTab(doc, self.document_icon(doc), doc.path.name)
            doc.cursorPositionChanged.connect(self.editor_layout_changed)
            doc.verticalScrollBar().valueChanged.connect(self.editor_layout_changed)
        target.setCurrentWidget(doc)
        self.activate(target)
        doc.setFocus()
        self.place_view(doc, position=position)
        if on_open is not None:
            on_open(doc)
        self.editor_layout_changed()

    def views(self):
        return [g.widget(i) for g in self.groups for i in range(g.count())]

    def view_for(self, path, group=None):
        group = group or self.active_group
        return next((group.widget(i) for i in range(group.count()) if group.widget(i).path == path), None) if group else None

    def update_buffer_titles(self, buffer):
        self.browser.refresh_unsaved()
        for view in buffer.views:
            group = self.group_for(view)
            if group:
                self.publish_editor_tab(view)
                index = group.indexOf(view)
                group.setTabText(index, view.path.name)
                group.setTabIcon(index, self.document_icon(view))
                group.tabBar().refresh_tab_details(index)
        self.changed.emit()

    @staticmethod
    def publish_editor_tab(doc):
        doc.setProperty('workspace_tab_tooltip', str(doc.path))
        doc.setProperty('workspace_tab_dirty', doc.document().isModified())

    def document_icon(self, doc):
        icon = self.browser.model.fileIcon(self.browser.model.index(str(doc.path)))
        return icon if not icon.isNull() else qt.QFileIconProvider().icon(qt.QFileInfo(str(doc.path)))

    def retarget_documents(self, old, new):
        """Follow a successful filesystem rename without replacing live buffers."""
        def updated(path):
            return new / path.relative_to(old) if path.is_relative_to(old) else path
        moved = [(path, updated(path), doc) for path, doc in self.documents.items()
                 if path.is_relative_to(old)]
        for path, target, doc in moved:
            self.documents.pop(path)
            doc.buffer.snapshot = replace(doc.buffer.snapshot, path=target)
            self.documents[target] = doc.buffer.views[0]
            doc.buffer.configure()
            doc.buffer.markers.changed()
            self.external_change(str(target))
            self.update_buffer_titles(doc.buffer)
        if moved:
            self.sync_disk_watches()
        self.history = [(str(updated(Path(path))), position, scroll, group)
                        for path, position, scroll, group in self.history]
        self.browser.refresh_unsaved()

    def update_title(self, doc):
        self.update_buffer_titles(doc.buffer)

    def refresh_autosave_notice(self):
        notices = [doc.buffer.autosave.error or doc.buffer.external_notice
                   for doc in self.documents.values()]
        message = '\n'.join(filter(None, notices))
        self.autosave_notice.setText(message)
        self.autosave_notice.setVisible(bool(message))

    def set_autosave(self, mode):
        self.project.autosave = mode
        for doc in self.documents.values():
            doc.buffer.autosave.timer.stop()
            if mode == 'after_delay':
                doc.buffer.autosave.schedule()
        self.changed.emit()

    def save_current(self, save_as=False):
        doc = self.current
        return self.save_document(doc, save_as) if doc else True

    @pause_autosave
    def save_document(self, doc, save_as=False):
        if doc.buffer.autosave.busy:
            self.error('Autosave is finishing. Please retry Save when it completes.')
            return False
        doc.buffer.autosave.timer.stop()
        target = None
        expected = None
        if save_as:
            name, _ = qt.QFileDialog.getSaveFileName(self, 'Save As', str(doc.path), 'All files (*)',
                options=qt.QFileDialog.Option.DontConfirmOverwrite)
            if not name:
                return False
            target = Path(name).resolve()
            for other in self.documents.values():
                if other.buffer is doc.buffer:
                    continue
                same = target == other.path
                try:
                    same = same or target.samefile(other.path)
                except OSError:
                    pass
                if same:
                    self.error('That file already has an open buffer.')
                    return False
        old = doc.path
        try:
            if target and target != old and target.exists():
                with target.open('rb') as stream:
                    expected = stream.read(MAX_BYTES + 1)
                if len(expected) > MAX_BYTES:
                    raise ValueError('Destination exceeds the 16 MiB file limit.')
                if not confirm_replace(self, target, title='Replace file?'):
                    return False
            doc.save(target, expected=expected)
        except FileConflictError as error:
            doc.buffer.autosave.error = f'Save paused for {old.name}: {error}'
            self.refresh_autosave_notice()
            self.external_change(str(old))
            if target is not None and target != old:
                self.error(f'Save As failed: {error} Your draft is still open.')
                return False
            return self.resolve_save_conflict(doc, error)
        except (OSError, ValueError) as error:
            self.error(f'Save failed: {error}. Reload or Save As a new file to preserve both versions.')
            return False
        self.documents.pop(old, None)
        self.documents[doc.path] = doc.buffer.views[0]
        self.sync_disk_watches()
        self.external_change(str(doc.path))
        doc.buffer.external_notice = ''
        self.update_title(doc)
        doc.buffer.autosave.reset()
        self.status.setText('Saved.')
        return True

    def resolve_save_conflict(self, doc, error):
        dialog = qt.QMessageBox(qt.QMessageBox.Icon.Warning, 'File changed on disk',
                                str(error), parent=self)
        dialog.setTextFormat(qt.Qt.TextFormat.PlainText)
        dialog.setInformativeText('Save your draft to another file, or discard your draft and reload the current file.')
        save_copy = dialog.addButton('Save As…', qt.QMessageBox.ButtonRole.ActionRole)
        reload_disk = dialog.addButton('Discard Draft and Reload', qt.QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton(qt.QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        if dialog.clickedButton() is save_copy:
            return self.save_document(doc, True)
        if dialog.clickedButton() is reload_disk:
            return self.reload_document(doc)
        return False

    @pause_autosave
    def confirm_document(self, doc):
        if doc.buffer.autosave.busy:
            self.error('Autosave is finishing. Please retry closing when it completes.')
            return False
        doc.buffer.autosave.timer.stop()
        if not doc.document().isModified():
            return True
        choice = ask_to_save(self, 'Unsaved changes', f'Save changes to {doc.path.name}?')
        if choice == SAVE:
            return self.save_document(doc)
        return choice == DISCARD

    def close_document(self, doc, *, prune=True):
        if doc is None or (len(doc.buffer.views) == 1 and not self.confirm_document(doc)):
            return False
        with self.group_controller.changing_layout():
            group = self.group_for(doc)
            group.removeTab(group.indexOf(doc))
            remaining = [view for view in doc.buffer.views if view is not doc]
            if remaining:
                self.documents[doc.path] = remaining[0]
            else:
                self.documents.pop(doc.path, None)
                self.disk_pending.discard(doc.path)
                self.sync_disk_watches()
            doc.release()
            self.browser.refresh_unsaved()
            self.refresh_autosave_notice()
            if prune:
                self.remove_empty_groups()
        self.activate(self.active_group)
        return True

    def close_all(self):
        group = self.active_group
        while group.count():
            if not self.close_document(group.widget(0)):
                return False
        return True

    def install_project_menu(self, page):
        from features.ide.desktop.menus import install_project_menu
        install_project_menu(self, page)

    def find(self):
        self.search.set_editor(self.current if isinstance(self.current, EditorDocument) else None)
        if self.current and not isinstance(self.current, EditorDocument):
            self.current.show_find()
            return
        self.search.open(replace=True)

    def locate(self):
        if self.current:
            self.browser.locate(self.current.path)

    def browser_natural_width(self):
        """Wide enough to read the filter field's placeholder, never below the tree's minimum."""
        field = self.browser.filter
        em = field.fontMetrics().horizontalAdvance('M')
        return max(self.browser.minimumWidth(),
                   field.fontMetrics().horizontalAdvance(field.placeholderText()) + 2 * em)

    def close_blockers(self):
        """Name what would make closing this project refuse or wait right now; empty when idle."""
        blockers = []
        if self.worker or self.queue:
            blockers.append('operation')
        if self.search.task.busy:
            blockers.append('search')
        find = getattr(self, 'project_find', None)
        if find is not None and (find.search_future is not None or find.preview_future is not None):
            blockers.append('find')
        if any(getattr(getattr(getattr(doc, 'buffer', None), 'autosave', None), 'busy', False)
               for doc in self.views()):
            blockers.append('autosave')
        return blockers

    @pause_autosave
    def can_close(self):
        if self.worker or self.queue:
            self.error('Please wait for the current operation to finish before closing.')
            return False
        return all(self.confirm_document(doc) for doc in list(self.documents.values()))

    def preflight_close(self):
        from commonUtils.ui.document_host import CloseOutcome
        return CloseOutcome.ACCEPTED if self.host_page is None or self.can_close() else CloseOutcome.VETOED

    def prepare_close(self):
        from commonUtils.ui.document_host import close_is_approved
        if self.host_page is not None:
            if not close_is_approved(self) and not self.host_page._closing_approved and not self.can_close():
                return False
            self.project.layout = self.state()
        self.queue.clear()
        self.pending_opens.clear()
        if self.worker:
            self.worker.cancel()
        ready = self.search.prepare_close() and self.worker is None
        if getattr(self, 'project_find', None) is not None:
            ready = self.project_find.prepare_close() and ready
        self.closing = ready
        if ready:
            self.disk_timer.stop()
            self.disk_pending.clear()
            self.browser.git_status.stop()
            for doc in self.views():
                doc.buffer.autosave.timer.stop()
                if hasattr(doc, 'speech'):
                    doc.speech.stop()
                    if doc._diagram_renderer:
                        doc._diagram_renderer.cancel()
        return ready
