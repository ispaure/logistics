"""Browsable rename previews; all scanning/planning/disk work uses a shared worker."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import asdict
from datetime import datetime
from pathlib import Path
import json
import re
import stat
from commonUtils.ui import pyside as qt
from commonUtils.filesystem import format_size
from commonUtils.filesystem.rename import RenameRules, apply_renames, plan_renames, undo_renames
from commonUtils.filesystem.traversal import natural_path_key, scan_directory
from .folder_tree import FolderRevealMixin
from .preview import set_rename_preview
from .rename_work import RenameWork
from .widget_layout import BulkRenameLayoutMixin


class CandidateRow(qt.QTreeWidgetItem):
    def __init__(self, path, size, modified, folder):
        super().__init__([path.name, path.name, str(path.parent), '', '', ''])
        self._size = size
        self._modified = modified
        self._folder = folder
        self._size_text = None
        self._modified_text = None
        self.setData(0, qt.Qt.ItemDataRole.UserRole, path)
        self.setToolTip(0, str(path))

    def data(self, column, role):
        if role == qt.Qt.ItemDataRole.DisplayRole:
            if column == 3:
                if self._size_text is None:
                    self._size_text = '' if self._folder else format_size(self._size)
                return self._size_text
            if column == 4:
                if self._modified_text is None:
                    self._modified_text = datetime.fromtimestamp(self._modified).strftime('%Y-%m-%d %H:%M')
                return self._modified_text
        value = super().data(column, role)
        if role == qt.Qt.ItemDataRole.ToolTipRole and column == 1 and value is None:
            return self.text(1)
        return value


class BulkRenameWidget(BulkRenameLayoutMixin, FolderRevealMixin, qt.QWidget):
    """Embed a folder browser or supply explicit paths. Only selected rows are renamed."""
    renamed = qt.Signal(object)
    preview_ready = qt.Signal(object)
    idle = qt.Signal()

    def __init__(self, directory=None, parent=None, *, paths=()):
        super().__init__(parent)
        paths = tuple(Path(path).absolute() for path in paths)
        self.directory = Path(directory or (paths[0].parent if paths else Path.home())).absolute()
        self._work = RenameWork()
        self._items = {}
        self._closing = False
        self._folder_reveal_pending = None
        self._loaded_tree_directories = set()
        self._tree_anchor = self.directory.anchor
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(3)
        self._build_folder_controls(layout)
        self._build_browser_area(layout)
        self._build_action_area(layout)
        self.preview_timer = qt.QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(180)
        self.preview_timer.timeout.connect(self._preview)
        self._update_actions()
        if paths:
            qt.QTimer.singleShot(0, lambda: self._load_paths(paths) if self._work.generation == 0 else None)
        else:
            qt.QTimer.singleShot(0, lambda: self.load_directory(self.directory) if self._work.generation == 0 else None)

    @property
    def plan(self):
        return self._work.plan

    @property
    def receipt(self):
        return self._work.receipt

    def set_inputs(self, directory=None, *, paths=()):
        """Replace the candidates while retaining all rule/filter controls.

        Latest request wins. Disk writes finish before the view is replaced.
        """
        paths = tuple(Path(path).absolute() for path in paths)
        self._work.queue_inputs(directory, paths)
        self.preview_timer.stop()
        self.rename_button.setEnabled(False)
        if self.progress.busy:
            if self._work.phase in ('scan', 'preview'):
                self.progress.request_cancel()
            return
        self._replace_inputs()

    def _replace_inputs(self):
        directory, paths = self._work.take_inputs()
        self.table.clear(); self._items = {}
        if paths:
            self.directory = paths[0].parent
            self.path_edit.setText(str(self.directory))
            self._load_paths(paths)
        else:
            self.load_directory(directory or self.directory)

    def prepare_close(self):
        self._work.pending_preview = False
        self._work.pending_inputs = None
        self.preview_timer.stop()
        return self.can_close()

    def selected_paths(self):
        return tuple(item.data(0, qt.Qt.ItemDataRole.UserRole) for item in self.table.selectedItems())

    def _browse(self):
        path = qt.QFileDialog.getExistingDirectory(self, 'Choose folder', str(self.directory))
        if path:
            self.load_directory(path)

    def _enter_folder(self, item, column):
        path = item.data(0, qt.Qt.ItemDataRole.UserRole)
        if self._items[path][2]:
            self.load_directory(path)

    def _scan_options(self):
        return dict(mask=self.mask.text(), files=self.include_files.isChecked(),
                    folders=self.include_folders.isChecked(), hidden=self.include_hidden.isChecked(),
                    recursive=self.recursive.isChecked(), max_depth=self.depth.value(),
                    regex=self.filter_regex.isChecked(), match_case=self.filter_case.isChecked())

    def load_directory(self, path):
        if self.progress.busy:
            return False
        directory = Path(path).absolute()
        options = self._scan_options()
        def work(report, cancelled):
            root = directory.resolve(strict=True)
            rows = scan_directory(root, cancelled=cancelled, include_stat=True, **options)
            return root, [(path, info.st_size, info.st_mtime, stat.S_ISDIR(info.st_mode))
                          for path, info in rows]
        self._start('scan', work, 'Scanning folder…')
        return True

    @staticmethod
    def _scan_items(paths, cancelled):
        items = []
        parents = {}
        for path in paths:
            if cancelled():
                from commonUtils.filesystem.rename import RenameCancelled
                raise RenameCancelled('Folder scan cancelled')
            parent = path.parent
            if parent not in parents:
                parents[parent] = parent.resolve()
            path = parents[parent] / path.name
            info = path.lstat()
            items.append((path, info.st_size, info.st_mtime, stat.S_ISDIR(info.st_mode)))
        return sorted(items, key=lambda item: natural_path_key(item[0]))

    def _load_paths(self, paths):
        self._start('scan', lambda report, cancelled: (self.directory.resolve(), self._scan_items(paths, cancelled)),
                    'Loading selected paths…')

    def _fill(self, items):
        blocker = qt.QSignalBlocker(self.table)
        self.table.setUpdatesEnabled(False)
        self.table.clear()
        self._items = {}
        icons = {True: self._folder_icon_provider.icon(qt.QFileIconProvider.IconType.Folder),
                 False: self._folder_icon_provider.icon(qt.QFileIconProvider.IconType.File)}
        rows = []
        for path, size, modified, folder in items:
            self._items[path] = (size, modified, folder)
            item = CandidateRow(path, size, modified, folder)
            item.setIcon(0, icons[folder])
            rows.append(item)
        self.table.addTopLevelItems(rows)
        self.table.selectAll()
        self.table.setUpdatesEnabled(True)
        del blocker
        self._work.invalidate_plan()
        self.selection_label.setText(f'{len(items)} items selected')

    def request_preview(self):
        self._work.generation += 1
        self.rename_button.setEnabled(False)
        self.preview_timer.start()

    def _preview_clicked(self):
        if self.progress.busy and self._work.phase == 'preview':
            self.preview_timer.stop()
            self._work.pending_preview = False
            self.progress.request_cancel()
        else:
            self.request_preview()

    def _preview(self):
        if self.progress.busy:
            self._work.pending_preview = True
            return
        generation, paths, rules = self._work.generation, self.selected_paths(), self.controls.rules()
        self.selection_label.setText(f'{len(paths)} of {self.table.topLevelItemCount()} selected')
        self._start('preview', lambda report, cancelled: (generation, plan_renames(paths, rules, cancelled=cancelled)),
                    'Updating rename preview…')

    def _show_plan(self, generation, plan):
        if not self._work.admit_plan(generation, plan):
            return
        entries = {entry.source: entry for entry in plan.entries}
        vertical = self.table.verticalScrollBar().value()
        horizontal = self.table.horizontalScrollBar().value()
        self.table.setUpdatesEnabled(False)
        blocker = qt.QSignalBlocker(self.table)
        try:
            self._project_plan_rows(entries)
        finally:
            del blocker
            self.table.setUpdatesEnabled(True)
            self.table.verticalScrollBar().setValue(vertical)
            self.table.horizontalScrollBar().setValue(horizontal)
        errors = sum(bool(entry.error) for entry in plan.entries)
        self.status.setText(f'{len(plan.entries)} selected · {len(plan.changes)} changes · {errors} errors. '
                            + ('Fix all errors before renaming.' if errors else 'No disk changes until Rename selected.'))
        self.preview_ready.emit(plan)

    def _project_plan_rows(self, entries):
        """Project admitted names/errors while the caller holds update/selection guards."""
        for index in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(index)
            entry = entries.get(item.data(0, qt.Qt.ItemDataRole.UserRole))
            set_rename_preview(item, entry.target.name if entry else item.text(0))
            status = entry.error if entry and entry.error else 'Ready' if entry and entry.changed else 'Unchanged' if entry else 'Not selected'
            item.setText(5, status)
            color = qt.QColor('#bb2525') if entry and entry.error else self.palette().color(
                qt.QPalette.ColorRole.Link if entry and entry.changed else qt.QPalette.ColorRole.Text)
            item.setForeground(1, color)
            item.setForeground(5, color)
            item.setToolTip(5, status)

    def _start(self, state, work, message):
        self.preview_timer.stop()
        self._work.phase = state
        if state == 'scan':
            self._work.plan = None
        self.progress.start(work, message=message, cancel_message='Cancelling; restoring original names if needed…',
                            show_progress=state != 'preview')
        self._update_actions()

    def _update_actions(self):
        busy = self.progress.busy
        editing = not busy or self._work.phase == 'preview'
        self.controls.setEnabled(editing)
        self.table.setEnabled(editing)
        self.select_all_button.setEnabled(editing)
        self.select_none_button.setEnabled(editing)
        for widget in (self.folder_tree, self.path_edit, self.browse_button, self.refresh_button,
                       self.filter_button, self.load_preset_button, self.save_preset_button,
                       self.reset_button):
            widget.setEnabled(not busy)
        previewing = busy and self._work.phase == 'preview'
        self.preview_button.setText('Cancel preview' if previewing else 'Preview')
        self.preview_button.setEnabled(not busy or (previewing and not self.progress.cancelled.is_set()))
        self.up_button.setEnabled(not busy and self.directory.parent != self.directory)
        self.rename_button.setEnabled(not busy and self._work.can_apply())
        self.undo_button.setEnabled(bool(not busy and self._work.receipt and self._work.receipt.entries))

    def _finished(self, result, error):
        state = self._work.finish()
        self.progress.hide()
        if state == 'scan':
            self._complete_scan(result, error)
        elif state == 'preview':
            self._complete_preview(result, error)
        else:
            self._complete_batch(result, error, applying=state == 'rename')

        # Replacing inputs starts another scan; do not publish idle between them.
        if self._work.pending_inputs is not None and not self._closing:
            self._replace_inputs()
            return
        if self._work.pending_preview:
            self._work.pending_preview = False
            self.preview_timer.start()
        self._update_actions()
        self.idle.emit()
        if self._closing:
            self.close()

    def _complete_scan(self, result, error):
        if self.progress.cancelled.is_set():
            error = 'Folder scan cancelled'
        if error:
            self.status.setText(error)
            return
        self.directory, items = result
        self.path_edit.setText(str(self.directory))
        self._fill(items)
        if self.directory.anchor != self._tree_anchor:
            self._tree_anchor = self.directory.anchor
            self.folder_model.setRootPath(self._tree_anchor)
        self._folder_reveal_pending = self.directory
        self._folder_reveal_timer.start(0)
        self.request_preview()

    def _complete_preview(self, result, error):
        if self.progress.cancelled.is_set():
            error = 'Preview cancelled'
        if error:
            self.status.setText(error)
            self._work.plan = None
            return
        self._show_plan(*result)

    def _complete_batch(self, result, error, *, applying):
        # A worker exception is separate from a batch result that reports rollback.
        if error:
            self.status.setText(error)
            if applying:
                self._work.plan = None
            return
        if not result.success:
            self._work.plan = None
            if result.recovery:
                paths = '\n'.join(f'{current} → {original}: {problem}'
                                  for current, original, problem in result.recovery)
                message = f'{result.error}\nManual recovery required:\n{paths}'
                self._work.receipt = None
            else:
                message = f'{result.error} Batch rolled back.'
            self.renamed.emit(result)
            self.status.setText(message)
            return

        mapping = {entry.source: entry.target for entry in result.entries}
        self._fill([(mapping.get(path, path), *details) for path, details in self._items.items()])
        self._work.receipt = result if applying else None
        self.renamed.emit(result)
        verb = 'renamed' if applying else 'restored'
        self.status.setText(f'{len(result.entries)} items {verb}. '
                            'Rules retained; change a rule or click Preview to prepare another batch.')

    def apply(self):
        if self.progress.busy or not self._work.can_apply():
            return False
        plan = self._work.plan
        self._start('rename', lambda report, cancelled: apply_renames(plan, report=report, cancelled=cancelled),
                    'Renaming selected items…')
        return True

    def undo(self):
        if self.progress.busy or not self._work.receipt:
            return False
        receipt = self._work.receipt
        self._start('undo', lambda report, cancelled: undo_renames(receipt, report=report, cancelled=cancelled),
                    'Restoring original names…')
        return True

    def save_preset(self):
        path, _ = qt.QFileDialog.getSaveFileName(self, 'Save rename rules', '', 'JSON rules (*.json)')
        if not path:
            return False
        try:
            data = json.dumps(asdict(self.controls.rules()), ensure_ascii=False, indent=2).encode('utf-8')
            file = qt.QSaveFile(path)
            if not file.open(qt.QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(file.errorString())
            if file.write(data) != len(data) or not file.commit():
                raise OSError(file.errorString())
            return True
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return False

    def load_preset(self):
        if self.progress.busy:
            return False
        path, _ = qt.QFileDialog.getOpenFileName(self, 'Load rename rules', '', 'JSON rules (*.json)')
        if not path:
            return False
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8'))
            self.controls.set_rules(RenameRules(**data))
            return True
        except (OSError, ValueError, TypeError, re.error, OverflowError) as error:
            self.status.setText(f'Could not load rules: {error}')
            return False

    def can_close(self):
        if self.progress.busy:
            self.progress.request_cancel()
            return False
        return True

    def closeEvent(self, event):
        if self.can_close():
            self.preview_timer.stop()
            self._folder_reveal_timer.stop()
            self._folder_reveal_pending = None
            super().closeEvent(event)
        else:
            self._closing = True
            event.ignore()
