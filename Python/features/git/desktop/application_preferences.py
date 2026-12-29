"""Runtime application of feature preferences across retained Git panes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
import stat
from copy import deepcopy
from fnmatch import fnmatch
from pathlib import Path
from commonUtils.ui import pyside as qt


class ApplicationPreferences:
    def application_settings_dialog(self):
        self.feature_settings_requested.emit('git')

    def init_preferences(self):
        self.preferences.views.add(self)
        self._message_font = qt.QFont(self.changes.message.font())
        self._diff_font = qt.QFont(self.preview.editor.font())
        self.custom_menu = self.more_menu.addMenu('Custom Actions')
        self.more_menu.addAction('Git preferences', self.application_settings_dialog)
        self.more_menu.addAction('External diff for selected file', lambda: self.external_tool(False))
        self.more_menu.addAction('External merge for selected conflict', lambda: self.external_tool(True))
        self.repository_menu.addSeparator(); self.repository_menu.addAction('Git preferences', self.application_settings_dialog)
        self.debug_action = self.more_menu.addAction('Git diagnostics', self.git_diagnostics)
        self.watch = qt.QFileSystemWatcher(self)
        self.watch.fileChanged.connect(self.files_changed); self.watch.directoryChanged.connect(self.files_changed)
        self._watch_worktree_only = True
        self.file_timer = qt.QTimer(self); self.file_timer.setSingleShot(True); self.file_timer.setInterval(500)
        self.file_timer.timeout.connect(self._refresh_from_watch)
        self.fetch_timer = qt.QTimer(self); self.fetch_timer.timeout.connect(self.background_fetch)
        if not self.preferences.custom:
            from commonUtils.ui.settings.monitor import subscribe_settings
            store = self.preferences.settings
            self._settings_subscription = subscribe_settings((store.defaults, store.personal),
                                                              self._refresh_systemic, self)
        from commonUtils.ui.appearance.styling import styling
        styling().changed.connect(self.apply_preferences)
        self.apply_preferences()

    def _refresh_systemic(self):
        if self.preferences.refresh_systemic():
            self.apply_preferences()

    def apply_preferences(self):
        options = self.preferences.options
        from commonUtils.ui.code_editor.widget import monospace_font
        self.changes.message.setFont(monospace_font() if options['fixed_commit_font'] else self._message_font)
        from commonUtils.ui.appearance.styling import bind_font
        bind_font(self.changes.message, 'code' if options['fixed_commit_font'] else 'ui')
        self.changes.message.column_guide = options['commit_guide'] if options['fixed_commit_font'] else 0
        self.changes.message.viewport().update()
        self.changes.stage_on_double_click = options['stage_double_click']
        if self.changes.default_push != options['push_after_commit'] and self.changes.push_immediately.isEnabled():
            self.changes.push_immediately.setChecked(options['push_after_commit'])
        self.changes.default_push = options['push_after_commit']
        from ui_toolkit.qt.code_editors.code_font import code_font
        code_font().bind(self.preview.editor)
        colors = self.preferences.color_overrides(self.palette())
        self.preview.editor.diff_color_overrides = colors
        self.preview.diff_color_overrides = colors
        self.preview.wrap.setChecked(options['wrap_diff'])
        self.preview._render_diff()
        self.preview.highlighter.rehighlight()
        self.log_toggle.setChecked(options['full_output'])
        self.debug_action.setVisible(options['debug_menu'])
        self.force_push_action.setVisible(options['allow_force_push'])
        self.custom_menu.clear()
        for entry in options['custom_actions']:
            action = self.custom_menu.addAction(entry['caption'], lambda checked=False, entry=deepcopy(entry): self.run_custom_action(entry))
            if entry['shortcut']:
                action.setShortcut(qt.QKeySequence(entry['shortcut'])); action.setShortcutContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
                self.addAction(action)
        self.custom_menu.setEnabled(bool(options['custom_actions']))
        self.fetch_timer.stop()
        if options['fetch_updates']: self.fetch_timer.start(options['fetch_minutes'] * 60000)
        self.update_watch()

    def update_watch(self):
        watched = set(self.watch.files() + self.watch.directories())
        if not self.path or not self.preferences.options['auto_refresh'] or not self.snapshot:
            if watched: self.watch.removePaths(sorted(watched))
            return
        metadata = {str(path) for path in self.snapshot.metadata_watch_paths if path.exists()}
        metadata.add(str(self.path))
        files, folders = set(), set()
        root = str(self.path)
        # Watch tracked files too, so the first edit to a clean file refreshes status.
        candidates = (*self.snapshot.tracked_paths, *(change.path for change in self.snapshot.status.changes))
        for relative in candidates:
            file = os.path.normpath(os.path.join(root, relative))
            files.add(file)
            folders.add(os.path.dirname(file))
        paths = set(metadata)
        for path in sorted((files | folders) - metadata):
            if len(paths) >= 2000:
                break
            try:
                if (path in folders and os.path.isdir(path)) or (path in files and stat.S_ISREG(os.lstat(path).st_mode)):
                    paths.add(path)
            except OSError:
                pass
        if watched - paths: self.watch.removePaths(sorted(watched - paths))
        if paths - watched: self.watch.addPaths(sorted(paths - watched))

    def files_changed(self, path):
        if not self.closing and self.preferences.options['auto_refresh']:
            changed = Path(path)
            metadata = self.snapshot.metadata_watch_paths if self.snapshot else ()
            self._watch_worktree_only &= (bool(metadata) and changed not in metadata
                                         and changed.is_relative_to(self.path) and changed.is_file())
            self.file_timer.start()

    def _refresh_from_watch(self):
        if self._watch_worktree_only and not self.busy and self.path is not None and not self.closing:
            self._refresh(worktree_only=True)
        else:
            self.refresh()

    def background_fetch(self):
        if not self.closing and not self.busy and self.snapshot and 'origin' in self.snapshot.remotes:
            self._operation('Background fetch origin', lambda repo: repo.run(['fetch', '--prune', '--progress', 'origin'], timeout=1800))

    def skip_preview(self, path):
        patterns = [pattern.strip() for pattern in self.preferences.options['diff_ignore_patterns'].split(',') if pattern.strip()]
        if any(fnmatch(path, pattern) or fnmatch(Path(path).name, pattern) for pattern in patterns):
            self.preview.hide_file_actions()
            self.preview.show_text(path, 'Preview skipped by Git diff preferences. File actions still affect the complete file.')
            return True
        return False

    def stage_files(self, paths, unstage=False):
        repository = self.path
        branch = self.snapshot.status.branch if self.snapshot else None
        if self.preferences.options['confirm_stage'] and not self._confirm('Unstage files?' if unstage else 'Stage files?', '\n'.join(paths)): return
        self.commands.dispatch('Unstage files' if unstage else 'Stage files',
                               'unstage' if unstage else 'stage', paths, repository=repository, branch=branch)

    def run_custom_action(self, entry):
        if self.busy or not self.path: return
        changes = self.changes.selected() if self.views.currentIndex() == 0 else []
        path = changes[0].path if len(changes) == 1 else ''
        commit = self.selected_commit()
        values = {'{repo}': str(self.path), '{file}': path, '{commit}': commit.oid if commit else ''}
        args = []
        for argument in entry['arguments']:
            for placeholder, value in values.items():
                if placeholder in argument and not value:
                    self._message(f'Select a file or commit for {placeholder}.', error=True); return
                argument = argument.replace(placeholder, value)
            args.append(argument)
        self._operation(entry['caption'], lambda repo: repo.runner.run(args, external=entry['program'], cwd=repo.path, timeout=1800))

    def git_diagnostics(self):
        self._job('Git diagnostics', lambda runner: runner.version(), lambda version:
                  self._append_log(f'{version}\nExecutable: {self.preferences.executable}\nPreferences: {self.preferences.path}\nRepository: {self.path}\n'))

    def external_tool(self, merge):
        changes = self.changes.selected()
        if len(changes) != 1:
            self._message('Select one file in File status.', error=True); return
        change = changes[0]
        tool = self.preferences.options['external_merge' if merge else 'external_diff']
        if not tool:
            self._message('Choose a Git-configured external tool in Git preferences → Diff.', error=True); return
        if merge and not change.conflict:
            self._message('Select a conflicted file to merge.', error=True); return
        if not merge and change.index == '?':
            self._message('Stage the new file before launching an external diff.', error=True); return
        args = ['mergetool' if merge else 'difftool', '--no-prompt', '--tool=' + tool]
        if not merge and change.staged and change in self.changes.selected(True): args.append('--cached')
        args += ['--', change.path]
        self._operation('External merge' if merge else 'External diff', lambda repo: repo.run(args, timeout=1800))
