"""Feature-owned submodule, subtree, and worktree dialogs.

Uses the workspace job/operation boundary; never starts independent write workers.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from ..repository import Repository
from .dialogs import FormDialog


class RepositoryTools:
    def __init__(self, page):
        self.page = page

    def worktrees_dialog(self):
        page = self.page
        path, snapshot = page.path, page.snapshot
        def show(entries):
            dialog = FormDialog('Worktrees', page, '\n'.join(f'{e.get("worktree", "")} — {e.get("branch", "detached")}' for e in entries))
            operation = dialog.choice('Action', ['Open worktree', 'Add worktree for existing branch'])
            existing = dialog.choice('Existing worktree', [e['worktree'] for e in entries if 'worktree' in e])
            destination = dialog.text('New worktree folder', folder=True)
            occupied = {e.get('branch') for e in entries}
            branch = dialog.choice('Existing unused branch', [r.name[len('refs/heads/'):] for r in snapshot.refs
                                                              if r.name.startswith('refs/heads/') and r.name not in occupied])
            if dialog.submitted() and page.path == path and not page.closing:
                if operation.currentIndex() == 0:
                    if existing.currentText():
                        page.open_repository(existing.currentText())
                else:
                    target, name = destination.text(), branch.currentText()
                    if not target.strip() or not name:
                        page._message('Choose an unused branch and enter a worktree destination.', error=True)
                        return
                    page.commands.dispatch('Add worktree', 'add_worktree', target, name, repository=path)
        page._job('List worktrees', lambda runner: Repository(path, runner).worktrees(), show)

    def submodules_dialog(self):
        page = self.page
        path, snapshot = page.path, page.snapshot
        recursive = page.preferences.options['recursive_submodules']
        def show(text):
            dialog = FormDialog('Submodules', page, text or 'No submodules. Updates check out the commits recorded by the parent repository.')
            update = 'Initialize/update recursively' if recursive else 'Initialize/update direct submodules'
            operation = dialog.choice('Action', [update, 'Add submodule', 'Open submodule folder'])
            existing = dialog.choice('Registered submodule', snapshot.submodule_paths)
            url = dialog.text('URL for new submodule')
            destination = dialog.text('Relative path for new submodule')
            if dialog.submitted() and page.path == path and not page.closing:
                action, address, target = operation.currentIndex(), url.text(), destination.text()
                if action == 0:
                    page.commands.dispatch('Update submodules', 'update_submodules', recursive,
                                           repository=path, branch=snapshot.status.branch)
                elif action == 1:
                    page.commands.dispatch('Add submodule', 'add_submodule', address, target,
                                           repository=path, branch=snapshot.status.branch)
                else:
                    self.open_submodule(existing.currentText())
        page._job('Read submodule status', lambda runner: Repository(path, runner).submodules(), show)

    def open_submodule(self, relative):
        page = self.page
        path, snapshot = page.path, page.snapshot
        if not snapshot or relative not in snapshot.submodule_paths:
            page._message('Choose a registered submodule.', error=True)
            return
        candidate = (path / relative).resolve()
        if candidate == path or not candidate.is_relative_to(path):
            page._message('The submodule path is outside this repository.', error=True)
            return

        def open_if_initialized(root):
            if page.path != path or page.closing:
                return
            if root != candidate:
                page._message('Initialize the submodule before opening its repository.', error=True)
                return
            page.open_repository(candidate)

        def read(runner):
            if candidate.is_dir():
                return Repository(candidate, runner).root().resolve()
            return None

        page._job('Locate submodule repository', read, open_if_initialized)

    def subtree_dialog(self):
        path = self.page.path
        snapshot = self.page.snapshot
        def show(result):
            if result.returncode not in (0, 129) or 'git subtree' not in (result.stdout.decode('utf-8', 'replace') + result.stderr):
                self.page._message('git subtree is unavailable in this Git installation.', error=True)
                return
            dialog = FormDialog('Subtrees', self.page, 'Add, pull, or push a repository at a relative directory prefix. Git must have a clean working tree. Successful mappings are remembered locally.')
            saved = self.page.preferences.subtrees.get(str(path), [])
            saved = [v for v in saved if isinstance(v, dict) and all(isinstance(v.get(k), str) for k in ('prefix', 'url', 'branch'))]
            mapping = dialog.choice('Saved mapping', ['New mapping', *(v['prefix'] for v in saved)])
            action = dialog.choice('Action', ['add', 'pull', 'push'])
            prefix = dialog.text('Directory prefix')
            url = dialog.text('Upstream URL')
            branch = dialog.text('Upstream branch', 'main')
            squash = dialog.check('Squash imported history')
            def populate(index):
                if index:
                    value = saved[index - 1]
                    prefix.setText(value['prefix']); url.setText(value['url']); branch.setText(value['branch'])
                    squash.setChecked(bool(value.get('squash')))
            mapping.currentIndexChanged.connect(populate)
            if dialog.submitted() and self.page.path == path and not self.page.closing:
                operation = action.currentText()
                value = {'prefix': prefix.text(), 'url': url.text(), 'branch': branch.text(), 'squash': squash.isChecked()}
                if operation == 'push' and not self.page._confirm('Push subtree?', f'Publish {value["prefix"]} to {value["url"]}, branch {value["branch"]}?'):
                    return
                def remember(result):
                    self.page.preferences.subtrees[str(path)] = [value, *(v for v in saved if v['prefix'] != value['prefix'])]
                    self.page._save()
                self.page.commands.dispatch('Subtree ' + operation, 'subtree', value['prefix'], value['url'],
                                            value['branch'], value['squash'], repository=path,
                                            branch=snapshot.status.branch, after=remember)
        self.page._job('Check subtree availability', lambda runner: runner.run(['subtree', '-h'], check=False), show)
