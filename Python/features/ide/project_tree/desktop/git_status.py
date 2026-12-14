"""Read-only Git status snapshots for the project tree, without Git UI ownership."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from threading import Event
from time import monotonic
from commonUtils.ui import pyside as qt

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='ide-git-status')
_worktrees = {}
_FALLBACK_MS = 30_000
_DEBOUNCE_MS = 120
_READ_ERRORS = (ImportError, OSError, ValueError, RuntimeError)
COLORS = {'add': '#009e73', 'modify': '#408bd6', 'delete': '#d55e00',
          'rename': '#a778cf', 'conflict': '#d88928', 'ignored': '#848504'}
STATUS_CODES = {'add': 'A', 'modify': 'M', 'delete': 'D', 'rename': 'R', 'conflict': '!'}


def read_status(project_root, cancel):
    return _StatusReader(cancel).read(project_root)


class _StatusReader:
    def __init__(self, cancel):
        from features.git.changes.editor_baseline import editor_runner

        self.runner = editor_runner(5, cancel)
        self.worktrees = {}

    def read(self, project_root):
        from features.git.repository.operations import Repository

        root = Repository(project_root, runner=self.runner).root()
        return _project_status(project_root, root, self.worktree_status)

    def worktree_status(self, current, deadline):
        from features.git.repository.models import parse_status

        if current in self.worktrees:
            return self.worktrees[current]
        result = self.runner.run(['--no-optional-locks', 'status', '--porcelain=v2', '-z',
                                  '--untracked-files=all', '--ignored=matching'], cwd=current,
                                 timeout=max(.1, deadline - monotonic()))
        if result.truncated:
            raise ValueError('Git status exceeds the project tree limit')
        ignored = []
        status_records = iter(result.stdout.split(b'\0'))
        for record in status_records:
            if record.startswith(b'2 '):
                next(status_records, None)  # Rename source is a path, not a status record.
            if record.startswith(b'! '):
                ignored.append(current / os.fsdecode(record[2:]))
        self.worktrees[current] = ignored, parse_status(result.stdout).changes
        return self.worktrees[current]


def _read_statuses(project_roots, cancel):
    reader = _StatusReader(cancel)
    snapshots = {}
    for project_root in project_roots:
        if cancel.is_set():
            break
        try:
            snapshots[project_root] = reader.read(project_root)
        except _READ_ERRORS:
            snapshots[project_root] = {}
    return snapshots


def _project_status(project_root, root, worktree_status):
    from features.git.repository.models import status_label

    pending, records, visited, changes = [root], [], set(), {}
    deadline = monotonic() + 5
    while pending and len(visited) < 16 and monotonic() < deadline:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        ignored, status = worktree_status(current, deadline)
        for path in ignored:
            if path.is_relative_to(project_root):
                changes[path] = 'ignored', 'Ignored'
            elif project_root.is_relative_to(path):
                changes[project_root] = 'ignored', 'Ignored'
        for change in status:
            path = current / change.path
            records.append((path, change))
            # The parent reports only the submodule folder. Its own Git index
            # is authoritative for individual modified/new files inside it.
            if (change.submodule.startswith('S') and path.is_relative_to(project_root)
                    and (path / '.git').exists() and not path.is_symlink()):
                pending.append(path)
    for path, change in records:
        if not path.is_relative_to(project_root) or (path.is_dir() and not path.is_symlink()):
            continue
        codes = change.index + change.worktree
        kind = ('conflict' if change.conflict else 'delete' if 'D' in codes else
                'modify' if 'M' in codes or 'T' in codes else 'rename' if 'R' in codes else 'add')
        label = status_label(STATUS_CODES[kind])
        if change.index == '?':
            label += ' (untracked)'
        elif not change.conflict:
            label += ' (staged and unstaged)' if change.staged and change.unstaged else \
                     ' (staged)' if change.staged else ' (unstaged)'
        changes[path] = kind, label
    return changes


def _worktree_key(root):
    # Use the nearest marker to batch work. Git still discovers the repository
    # from each distinct project directory, including linked worktrees.
    for directory in (root, *root.parents):
        try:
            if (directory / '.git').exists():
                return directory
        except OSError:
            break
    return root


class _WorktreeStatus(qt.QObject):
    """Debounce refresh requests and publish one batch to the live browsers."""

    ready = qt.Signal(object)
    recheck = qt.Signal()

    def __init__(self, key):
        app = qt.QApplication.instance()
        super().__init__(app)
        self.key = key
        self.projects = {}
        self.future = None
        self.cancel = Event()
        self.dirty = False
        self.fallback = qt.QTimer(self)
        self.fallback.setInterval(_FALLBACK_MS)
        self.fallback.timeout.connect(self.recheck)
        self.fallback.start()
        app.applicationStateChanged.connect(self.application_state_changed)
        self.debounce = qt.QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(_DEBOUNCE_MS)
        self.debounce.timeout.connect(self.start)
        self.poll = qt.QTimer(self)
        self.poll.setInterval(100)
        self.poll.timeout.connect(self.finished)

    def application_state_changed(self, state):
        if state == qt.Qt.ApplicationState.ApplicationActive:
            self.recheck.emit()

    def invalidate(self):
        self.dirty = True
        if self.future is None and not self.debounce.isActive():
            self.debounce.start()

    def start(self):
        self.dirty = False
        roots = tuple(dict.fromkeys(self.projects.values()))
        try:
            self.future = _executor.submit(_read_statuses, roots, self.cancel)
        except (OSError, RuntimeError):
            self.ready.emit({root: {} for root in roots})
            return
        self.poll.start()

    def remove(self, token):
        self.projects.pop(token)
        if self.projects:
            return
        del _worktrees[self.key]
        self.cancel.set()
        self.fallback.stop()
        self.debounce.stop()
        self.poll.stop()
        if self.future is not None:
            self.future.cancel()
        self.deleteLater()

    def finished(self):
        if self.future is None or not self.future.done():
            return
        future, self.future = self.future, None
        self.poll.stop()
        try:
            snapshots = future.result()
        except _READ_ERRORS:
            snapshots = {root: {} for root in self.projects.values()}
        if self.dirty:
            self.debounce.start()
        self.ready.emit(snapshots)


class ProjectGitStatus(qt.QObject):
    def __init__(self, browser):
        super().__init__(browser)
        self.browser = browser
        self.root = None
        self.stopped = False
        self._binding = {}
        binding, token = self._binding, object()
        self._token = token

        # Qt may already have destroyed this controller when releasing its slot.
        def release():
            worktree = binding.pop('worktree', None)
            if worktree is not None:
                worktree.remove(token)

        self._release = release
        self.destroyed.connect(release)
        for signal in (browser.model.rowsInserted, browser.model.rowsRemoved, browser.model.dataChanged):
            signal.connect(self.model_changed)
        self.refresh()

    def refresh(self):
        if self.stopped or getattr(self.browser.workspace, 'closing', False):
            return
        root = self.browser.project.root
        key = _worktree_key(root)
        worktree = self._binding.get('worktree')
        if worktree is None or worktree.key != key:
            self._disconnect()
            worktree = _worktrees.get(key)
            if worktree is None:
                worktree = _worktrees[key] = _WorktreeStatus(key)
            self._binding['worktree'] = worktree
            worktree.ready.connect(self.finished)
            worktree.recheck.connect(self.refresh)
        if self.root != root:
            self.root = root
            self._publish({})
        worktree.projects[self._token] = root
        worktree.invalidate()

    def invalidate(self):
        worktree = self._binding.get('worktree')
        if worktree is not None:
            worktree.invalidate()

    def model_changed(self, index, *_):
        if (self._binding and index.isValid()
                and Path(self.browser.model.filePath(index)).is_relative_to(self.root)):
            self.invalidate()

    def _disconnect(self):
        worktree = self._binding.get('worktree')
        if worktree is not None:
            worktree.ready.disconnect(self.finished)
            worktree.recheck.disconnect(self.refresh)
            self._release()

    def stop(self):
        self.stopped = True
        self._disconnect()

    def finished(self, snapshots):
        if self.root != self.browser.project.root:
            self.refresh()
        elif self.root in snapshots:
            self._publish(snapshots[self.root])

    def _publish(self, changes):
        if changes != self.browser.proxy.git_changes:
            self.browser.proxy.git_changes = changes
            self.browser.tree.viewport().update()
