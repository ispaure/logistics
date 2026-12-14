"""Forms collect immutable operation inputs; GitJobs owns execution and refresh."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from ...operations import Repository
from ....changes.desktop.working_tree import ChangesPanel
from ..dialogs import FormDialog
from .requests import GitCommand


class RepositoryCommands:
    def __init__(self, view):
        self.view = view

    def dispatch(self, label, method, *args, repository=None, branch=None, after=None, **kwargs):
        view = self.view
        repository = repository if repository is not None else view.path
        if repository is None or view.closing or view.path != repository:
            return False
        sensitive = method in {'commit', 'push', 'push_current_to_origin', 'pull', 'merge',
                               'cherry_pick', 'revert', 'finish_operation', 'discard', 'stash_save',
                               'stash_action', 'create_branch', 'create_tag', 'switch', 'checkout_tracking',
                               'stage', 'unstage', 'apply_hunk', 'save_conflict', 'subtree',
                               'update_submodules', 'add_submodule'}
        if sensitive and branch is None:
            snapshot = getattr(view, 'snapshot', None)
            branch = snapshot.status.branch if snapshot is not None else None
        request = GitCommand.capture(repository, label, method, args, kwargs,
                                     expected_branch=branch if sensitive else None)
        def completed(result):
            if not view.closing and view.path == request.repository and after is not None:
                after(result)
        return view._operation(label, request.execute, completed if after is not None else None)

    def commit(self, message, amend):
        view = self.view
        captured_path = view.path
        status = view.snapshot.status if view.snapshot else None
        captured_branch = status.branch if status else None
        expected_head = status.oid if amend and status else None
        if not amend and not message.strip():
            view._message('Enter a commit message.', error=True)
            view.changes.message.setFocus()
            return
        if amend and not view._confirm('Amend last commit?',
                f'Replace commit {expected_head[:12] if expected_head else "at HEAD"}? Published history may need coordinated recovery.'):
            return
        if amend and message == getattr(view, '_template_message', None):
            message = ''
        push = view.changes.push_immediately.isChecked()

        def committed(result):
            view.changes.message.clear()
            view.changes.amend.setChecked(False)
            if push:
                self.dispatch('Push committed changes', 'push_current_to_origin', captured_branch or '',
                              repository=captured_path, branch=captured_branch)

        self.dispatch('Amend commit' if amend else 'Commit staged changes', 'commit', message, amend,
                      after=committed, repository=captured_path, branch=captured_branch,
                      **({'expected_head': expected_head} if amend else {}))


    def discard_dialog(self, changes):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        if not changes:
            view._message('Select unstaged tracked files to discard.', error=True)
            return
        if not all(ChangesPanel.can_discard(change) for change in changes):
            view._message('Discard supports ordinary tracked files. Resolve conflicts or manage untracked, renamed, and submodule files separately.', error=True)
            return
        paths = ChangesPanel.paths(changes)
        if view._confirm('Discard unstaged edits?', 'Restore these files from the index. These unstaged edits cannot be recovered through Git:\n\n' + '\n'.join(paths)):
            self.dispatch('Discard unstaged edits', 'discard', paths, repository=captured_path, branch=captured_branch)


    def fetch(self):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        self.dispatch('Fetch remotes', 'fetch', repository=captured_path, branch=captured_branch)



    def pull_dialog(self):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        if not view.snapshot: return
        upstream = view.snapshot.status.upstream
        if not upstream:
            view._message('Set a branch upstream before pulling. Use Set upstream in the branch menu.', error=True)
            return
        dialog = FormDialog('Pull upstream', view, f'Current upstream: {upstream}. Fetch is included. A failed merge or rebase may require conflict resolution.')
        strategy = dialog.choice('Strategy', ['Fast-forward only', 'Merge', 'Rebase'])
        strategy.setCurrentIndex(('ff-only', 'merge', 'rebase').index(view.preferences.options['pull_strategy']))
        if dialog.submitted():
            value = ('ff-only', 'merge', 'rebase')[strategy.currentIndex()]
            self.dispatch('Pull upstream', 'pull', value, repository=captured_path, branch=captured_branch)


    def push(self, *, force_with_lease=False):
        view = self.view
        repository, snapshot = view.path, view.snapshot
        if snapshot is None:
            return
        branch, upstream = snapshot.status.branch, snapshot.status.upstream
        if branch == '(detached)':
            view._message('Create or switch to a branch before pushing.', error=True)
            return
        lease = None
        if force_with_lease:
            if not view.preferences.options['allow_force_push'] or not upstream:
                return
            oid = snapshot.upstream_oid
            if not oid:
                view._message('Fetch the upstream branch before force pushing.', error=True)
                return
            lease = (upstream, oid)
            if not view._confirm('Force push with lease?',
                                 f'Replace history at {upstream} only if its tip still matches {oid[:12]}?'):
                return
        elif not upstream:
            return self._publish_branch(repository, snapshot)
        self.dispatch('Force push branch' if force_with_lease else 'Push branch', 'push',
                      force_with_lease=force_with_lease, lease=lease, repository=repository, branch=branch)

    def publish_dialog(self):
        view = self.view
        repository, snapshot = view.path, view.snapshot
        if snapshot is None:
            return
        if snapshot.status.branch == '(detached)':
            view._message('Create or switch to a branch before pushing.', error=True)
            return
        self._publish_branch(repository, snapshot)

    def _publish_branch(self, repository, snapshot):
        view = self.view
        if not snapshot.remotes:
            view._message('Add a remote before publishing.', error=True)
            return
        branch, upstream = snapshot.status.branch, snapshot.status.upstream
        dialog = FormDialog('Publish branch', view,
                            f'Push {branch} to the selected destination and remember it as the upstream.'
                            + (f' This replaces the current upstream: {upstream}.' if upstream else ''))
        remote = dialog.choice('Remote', snapshot.remotes)
        if 'origin' in snapshot.remotes:
            remote.setCurrentText('origin')
        target = dialog.text('Remote branch', branch)
        if not dialog.submitted():
            return
        destination = remote.currentText()
        if not destination:
            view._message('Add a remote before publishing.', error=True)
            return
        self.dispatch('Publish branch', 'push', destination, target.text(),
                      repository=repository, branch=branch)


    def branch_dialog(self):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        dialog = FormDialog('Create branch', view)
        name = dialog.text('Branch name')
        switch = dialog.check('Switch to the new branch', True)
        commit = view.selected_commit()
        base = dialog.check('Start at selected commit' + (f' ({commit.oid[:8]})' if commit else ''))
        base.setEnabled(commit is not None)
        if dialog.submitted():
            value, checkout = name.text(), switch.isChecked()
            oid = commit.oid if commit and base.isChecked() else None
            self.dispatch('Create branch', 'create_branch', value, checkout, oid, repository=captured_path, branch=captured_branch)


    def stash_dialog(self):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        dialog = FormDialog('Stash changes', view)
        message = dialog.text('Message')
        untracked = dialog.check('Include untracked files')
        if dialog.submitted():
            value, include = message.text(), untracked.isChecked()
            self.dispatch('Stash changes', 'stash_save', value, include, repository=captured_path, branch=captured_branch)


    def ref_menu(self, point):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        if view.busy: return
        item = view.refs.itemAt(point)
        value = item.data(0, qt.Qt.ItemDataRole.UserRole) if item else None
        if not value: return
        kind, name, ref = value
        def invoke(callback, *args):
            snapshot = view.snapshot
            if (view.closing or view.path != captured_path
                    or (snapshot.status.branch if snapshot else None) != captured_branch):
                return
            return callback(*args)
        menu = qt.QMenu(view)
        if kind == 'branch':
            if name != captured_branch:
                menu.addAction('Switch branch', lambda: invoke(self.switch_branch, name))
            menu.addAction('Merge into current branch…', lambda: invoke(view._merge, name))
            menu.addAction('Rename…', lambda: invoke(view.rename_branch, name))
            menu.addAction('Set upstream…', lambda: invoke(view.upstream_dialog, name))
            if ref is not None and ref.upstream:
                menu.addAction('Clear upstream…', lambda: invoke(self.clear_upstream, name, ref.upstream))
            menu.addAction('Delete merged branch…', lambda: invoke(view.delete_branch, name))
        elif kind == 'remote_branch' and not ref.symbolic_target:
            menu.addAction('Check out tracking branch…', lambda: invoke(view.checkout_remote, name))
            menu.addAction('Merge into current branch…', lambda: invoke(view._merge, ref.name))
        elif kind == 'remote':
            menu.addAction('Fetch', lambda: self.dispatch('Fetch remote', 'fetch', name, repository=captured_path, branch=captured_branch))
            menu.addAction('View in Browser', lambda: invoke(view.view_remote, name))
            menu.addAction('Edit URL…', lambda: invoke(view.remote_dialog, name))
            menu.addAction('Remove remote…', lambda: invoke(view.remove_remote, name))
        elif kind == 'stash':
            for action in ('apply', 'pop', 'drop'):
                menu.addAction(action.capitalize() + '…', lambda checked=False, action=action: invoke(view.stash_action, action, name, ref))
        elif kind == 'tag':
            menu.addAction('View tag commit', lambda: invoke(view.show_ref_commit, ref))
            menu.addAction('Push tag…', lambda: invoke(view.push_tag, name))
            menu.addAction('Delete local tag…', lambda: invoke(view.delete_tag, name))
        if menu.actions(): menu.exec(view.refs.viewport().mapToGlobal(point))


    def switch_branch(self, name):
        view = self.view
        repository, snapshot = view.path, view.snapshot
        if snapshot is None or snapshot.status.branch == name:
            return
        branch = snapshot.status.branch
        if view.preferences.options['confirm_switch'] and not view._confirm('Switch branch?', f'Switch to {name}?'):
            return
        self.dispatch('Switch branch', 'switch', name, repository=repository, branch=branch)

    def rename_branch(self, old):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        dialog = FormDialog('Rename branch', view)
        new = dialog.text('New branch name', old)
        if dialog.submitted():
            name = new.text()
            self.dispatch('Rename branch', 'rename_branch', old, name, repository=captured_path, branch=captured_branch)


    def delete_branch(self, name):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        if view._confirm('Delete branch?', f'Delete local branch {name}? Git will refuse if it is unmerged or checked out.'):
            self.dispatch('Delete merged branch', 'delete_branch', name, repository=captured_path, branch=captured_branch)


    def upstream_dialog(self, name):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        refs = view.snapshot.refs
        choices = [ref.name for ref in refs if ref.name.startswith('refs/remotes/') and not ref.symbolic_target]
        if not choices:
            view._message('Fetch a remote branch before setting an upstream.', error=True)
            return
        dialog = FormDialog('Set branch upstream', view, f'Configure tracking for {name} without pushing any commits.')
        remote = dialog.choice('Remote branch', choices)
        upstream = next((ref.upstream for ref in refs if ref.name == 'refs/heads/' + name), '')
        if upstream in choices:
            remote.setCurrentText(upstream)
        if dialog.submitted() and remote.currentText():
            ref = remote.currentText()
            if ref != upstream:
                self.dispatch('Set branch upstream', 'set_upstream', name, ref, repository=captured_path, branch=captured_branch)

    def clear_upstream(self, name, upstream):
        view = self.view
        path = view.path
        if view._confirm('Clear branch upstream?', f'Stop tracking {upstream} from {name}? Both branches will be kept.'):
            self.dispatch('Clear branch upstream', 'clear_upstream', name, repository=path)


    def checkout_remote(self, ref):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        dialog = FormDialog('Create tracking branch', view)
        matching = [remote for remote in view.snapshot.remotes if ref.startswith(remote + '/')]
        remote = max(matching, key=len, default=ref.partition('/')[0])
        name = dialog.text('Local branch name', ref.removeprefix(remote + '/'))
        if dialog.submitted():
            value = name.text()
            self.dispatch('Create tracking branch', 'checkout_tracking', value, ref, repository=captured_path, branch=captured_branch)


    def stash_action(self, action, ref, expected_oid=None):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        title = action.capitalize() + ' stash'
        restore_index = False
        if action == 'drop':
            if not view._confirm(title + '?', f'Drop {ref}? Dropped stashes may be difficult to recover.'):
                return
        else:
            note = f'Restore {ref}. Conflicts may need manual resolution.'
            if action == 'pop':
                note += ' Git removes the stash after applying it successfully.'
            dialog = FormDialog(title, view, note)
            index = dialog.check('Restore staged changes to the index')
            if not dialog.submitted():
                return
            restore_index = index.isChecked()
        self.dispatch(title, 'stash_action', action, ref, expected_oid=expected_oid,
                      restore_index=restore_index, repository=captured_path, branch=captured_branch)


    def remote_dialog(self, name=None):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        if name:
            path = view.path
            view._job('Read remote URL', lambda runner: Repository(path, runner).remote_config(name),
                      lambda state: self._remote_form(name, *state) if view.path == captured_path and not view.closing else None)
        else:
            view._remote_form()


    def _remote_form(self, name=None, current_url='', revision=None):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        dialog = FormDialog('Edit remote URL' if name else 'Add remote', view)
        remote = dialog.text('Remote name', name or 'origin')
        if name: remote.setReadOnly(True)
        url = dialog.text('Repository URL or local path', current_url)
        if dialog.submitted():
            value, address = remote.text(), url.text()
            if not name:
                self.dispatch('Add remote', 'remote_add', value, address, repository=captured_path)
            elif address != current_url:
                self.dispatch('Edit remote', 'remote_set_url', value, address, repository=captured_path,
                              expected_revision=revision)


    def remove_remote(self, name):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        if view._confirm('Remove remote?', f'Remove {name} and its local tracking references? The remote repository is kept.'):
            self.dispatch('Remove remote', 'remote_remove', name, repository=captured_path, branch=captured_branch)


    def merge_dialog(self):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        if not view.snapshot: return
        dialog = FormDialog('Merge into current branch', view)
        ref = dialog.choice('Branch to merge', [r.name for r in view.snapshot.refs
                            if not r.current and not r.symbolic_target and not r.name.startswith('refs/tags/')])
        if dialog.submitted() and ref.currentText():
            self._merge(ref.currentText(), repository=captured_path, branch=captured_branch)


    def _merge(self, ref, *, repository=None, branch=None):
        view = self.view
        captured_path = repository if repository is not None else view.path
        captured_branch = branch if branch is not None else view.snapshot.status.branch if view.snapshot else None
        if view.closing or view.path != captured_path:
            return
        if view._confirm('Merge branch?', f'Merge {ref} into {captured_branch}? Conflicts will appear in Changes.'):
            self.dispatch('Merge branch', 'merge', ref, repository=captured_path, branch=captured_branch)


    def cherry_pick(self):
        self._commit_action('Cherry-pick', 'cherry_pick')

    def revert(self):
        self._commit_action('Revert', 'revert')

    def _commit_action(self, title, callback):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        commit = view.selected_commit()
        if not commit:
            view._message('Select a commit in History or Search first.', error=True)
            return
        description = f'{title} {commit.oid[:8]} — {commit.subject}?'
        options = {}
        if len(commit.parents) > 1:
            dialog = FormDialog(title + ' merge commit', view, description +
                                ' Choose the parent Git should treat as the mainline when computing changes.')
            parents = dialog.choice('Mainline parent', ['Choose a parent…', *(
                f'{number}. {oid[:12]}' for number, oid in enumerate(commit.parents, 1))])
            ok = dialog.buttons.button(qt.QDialogButtonBox.StandardButton.Ok)
            ok.setEnabled(False)
            parents.currentIndexChanged.connect(lambda index: ok.setEnabled(index > 0))
            if not dialog.submitted() or parents.currentIndex() <= 0:
                return
            options['mainline'] = parents.currentIndex()
        elif not view._confirm(title + ' commit?', description):
            return
        self.dispatch(title + ' commit', callback, commit.oid, repository=captured_path,
                      branch=captured_branch, **options)


    def finish_operation(self, abort=False):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        if not view.snapshot: return
        operation = view.snapshot.operation
        if abort and not view._confirm('Abort operation?', f'Abort the current {operation}? Git will attempt to restore its starting state.'):
            return
        self.dispatch(('Abort ' if abort else 'Continue ') + operation, 'finish_operation', operation, abort, repository=captured_path, branch=captured_branch)


    def tag_dialog(self):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        dialog = FormDialog('Create tag', view, 'Leave the message empty for a lightweight tag. Tags are created locally; use the tag context menu to push one.')
        name = dialog.text('Tag name')
        message = dialog.text('Annotation (optional)')
        selected = view.selected_commit()
        base = dialog.check('Tag selected commit' + (f' ({selected.oid[:8]})' if selected else ''))
        base.setEnabled(selected is not None)
        if dialog.submitted():
            value, annotation = name.text(), message.text()
            oid = selected.oid if selected and base.isChecked() else None
            self.dispatch('Create tag', 'create_tag', value, annotation, oid, repository=captured_path, branch=captured_branch)


    def push_tag(self, name):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        dialog = FormDialog('Push tag', view, f'Publish tag {name}.')
        remote = dialog.choice('Remote', view.snapshot.remotes)
        if dialog.submitted() and remote.currentText():
            value = remote.currentText()
            self.dispatch('Push tag', 'push_tag', value, name, repository=captured_path, branch=captured_branch)


    def delete_tag(self, name):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        if view._confirm('Delete local tag?', f'Delete tag {name} locally? Any remote copy is kept.'):
            self.dispatch('Delete tag', 'delete_tag', name, repository=captured_path, branch=captured_branch)


    def reflog_dialog(self):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        path = view.path
        def show(entries):
            if view.path != captured_path or view.closing:
                return
            if not entries:
                view._message('This repository has no HEAD reflog entries.')
                return
            dialog = FormDialog('Recover from reflog', view, 'Create a branch at a previous HEAD position. This preserves the current working tree unless you choose to switch branches. Only the latest 100 HEAD entries are shown.')
            entry = dialog.choice('Reflog entry', [f'{ref} · {oid[:8]} · {message}' for oid, ref, message in entries])
            name = dialog.text('Recovery branch', 'rescue/recovered')
            switch = dialog.check('Switch to recovery branch')
            if dialog.submitted():
                oid, value, checkout = entries[entry.currentIndex()][0], name.text(), switch.isChecked()
                self.dispatch('Create recovery branch', 'create_branch', value, checkout, oid, repository=captured_path, branch=captured_branch)
        view._job('Read reflog', lambda runner: Repository(path, runner).reflog(), show)


    def identity_dialog(self):
        view = self.view
        captured_path = view.path
        captured_branch = view.snapshot.status.branch if view.snapshot else None
        path = view.path
        def show(values):
            if view.path != captured_path or view.closing:
                return
            dialog = FormDialog('Repository commit identity', view, 'Save author identity in this repository’s local Git configuration. Linked worktrees share these settings. Global Git settings are kept.')
            name = dialog.text('Author name', values[0])
            email = dialog.text('Author email', values[1])
            if dialog.submitted():
                author, address = name.text(), email.text()
                self.dispatch('Save repository identity', 'set_identity', author, address, repository=captured_path, branch=captured_branch)
        view._job('Read commit identity', lambda runner: Repository(path, runner).identity(), show)
