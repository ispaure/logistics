"""Repository operations and snapshots, usable without Qt.

UI callers execute these methods on a worker. Refs are validated before being
used as options; paths use literal pathspecs and explicit argument boundaries.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass, replace
from pathlib import Path
import re
import os

from .command_arguments import argument, remote_url
from .commit_history import CommitHistoryMixin
from .configuration import RepositoryConfigurationMixin
from .models import Status, Commit, Ref, parse_status, parse_refs
from .runner import GitError, GitRunner, GitCancelled
from .text_review import TextReviewMixin


@dataclass
class Snapshot:
    root: Path
    status: Status
    commits: list[Commit]
    refs: list[Ref]
    remotes: list[str]
    stashes: list[tuple[str, str, str]]
    operation: str = ''
    more_history: bool = False
    submodule_paths: tuple[str, ...] = ()
    display_name: str = ''
    template_text: str = ''
    template_warning: str = ''
    template_configured: bool = False
    tracked_paths: tuple[str, ...] = ()
    metadata_watch_paths: tuple[Path, ...] = ()

    @property
    def upstream_oid(self):
        name = 'refs/remotes/' + self.status.upstream
        return next((ref.oid for ref in self.refs if ref.name == name), None)


class Repository(CommitHistoryMixin, RepositoryConfigurationMixin, TextReviewMixin):
    def __init__(self, path, runner=None):
        self.path = Path(path).expanduser().absolute()
        self.runner = runner or GitRunner()

    def run(self, args, **kwargs):
        return self.runner.run(args, cwd=self.path, **kwargs)

    def checkout_tracking(self, name, remote_ref):
        self.run(['check-ref-format', '--branch', argument(name)])
        return self.run(['switch', '-c', name, '--track', self._remote_branch('refs/remotes/' + remote_ref)])

    def root(self):
        result = self.run(['rev-parse', '--show-toplevel'])
        return Path(result.stdout.removesuffix(b'\n').decode('utf-8', 'surrogateescape'))

    def status(self, *, refs=None):
        # A read must not rewrite the index and retrigger the filesystem watcher.
        status = parse_status(self.run(['--no-optional-locks', 'status', '--porcelain=v2', '--branch', '-z']).stdout)
        if status.upstream:
            # Git abbreviates a ref ending in /HEAD even when it isn't an alias.
            branch = 'refs/heads/' + status.branch
            if refs is None:
                upstream = self.run(['for-each-ref', '--format=%(upstream)', branch]).stdout
                ref = os.fsdecode(upstream.partition(b'\n')[0])
            else:
                ref = next((row.upstream for row in refs if row.name == branch), '')
            status.upstream = ref.removeprefix('refs/remotes/').removeprefix('refs/heads/') or status.upstream
        return status

    def refs(self):
        return parse_refs(self.run(['for-each-ref', '--format=%(refname)%00%(objectname)%00%(upstream)%00%(HEAD)%00%(symref)',
                                    'refs/heads', 'refs/remotes', 'refs/tags']).stdout)

    def operation(self, worktree=None):
        if worktree is None:
            worktree = self._absolute_paths('--absolute-git-dir')[0]
        for marker, name in (('rebase-merge', 'rebase'), ('rebase-apply', 'rebase'),
                             ('MERGE_HEAD', 'merge'), ('CHERRY_PICK_HEAD', 'cherry-pick'),
                             ('REVERT_HEAD', 'revert'), ('BISECT_LOG', 'bisect')):
            if (worktree / marker).exists():
                return name
        return ''

    def _absolute_paths(self, *options):
        def read(args):
            return self.run(['rev-parse', '--path-format=absolute', *args]).stdout.removesuffix(b'\n')

        output = read(options)
        if len(options) == 1:
            return (Path(os.fsdecode(output)),)
        paths = output.split(b'\n')
        if len(paths) != len(options):  # A checkout may have newlines in its path.
            paths = [read((option,)) for option in options]
        return tuple(Path(os.fsdecode(path)) for path in paths)

    def snapshot(self, limit=200):
        self.runner.version()
        root, worktree, common = self._absolute_paths('--show-toplevel', '--absolute-git-dir', '--git-common-dir')
        self.path = root
        refs = self.refs()
        status = self.status(refs=refs)
        # Empty repositories have no log. Do not swallow unrelated log failures.
        commits = self.history(limit + 1) if refs or status.oid not in ('', '(initial)') else []
        stashes = []
        for line in self.run(['stash', 'list', '--format=%gd%x00%H%x00%gs']).stdout.splitlines():
            ref, oid, subject = line.split(b'\0', 2)
            stashes.append((ref.decode('ascii'), oid.decode('ascii'), subject.decode('utf-8', 'replace')))
        remotes = self.run(['remote']).stdout.decode('utf-8', 'replace').splitlines()
        config = self.run(['config', '--file', '.gitmodules', '--null', '--get-regexp', r'^submodule\..*\.path$'], check=False)
        if config.returncode not in (0,1):
            raise GitError(config.stderr)
        submodule_paths = tuple(os.fsdecode(record.partition(b'\n')[2]) for record in config.stdout.split(b'\0') if b'\n' in record)
        superproject = self.run(['rev-parse', '--show-superproject-working-tree']).stdout.removesuffix(b'\n')
        display_name = root.name
        if superproject:
            parent = Path(os.fsdecode(superproject))
            display_name = parent.name + '/' + root.relative_to(parent).as_posix()
        template, warning = self.read_template()
        tracked = tuple(os.fsdecode(path) for path in self.run(['ls-files', '-z']).stdout.split(b'\0') if path)
        metadata = self.metadata_watch_paths(status, directories=(worktree, common))
        return Snapshot(root, status, commits[:limit], refs, remotes, stashes, self.operation(worktree), len(commits) > limit, submodule_paths, display_name, template, warning,
                        self.config_value('commit.template', local=True) is not None, tracked, metadata)

    def refresh_worktree(self, previous, limit):
        """Refresh a file-edit notification, escalating if the checked-out state changed."""
        status = self.status()
        same_head = replace(status, changes=previous.status.changes) == previous.status
        if (same_head and previous.metadata_watch_paths
                and self.operation(previous.metadata_watch_paths[0]) == previous.operation):
            return replace(previous, status=status)
        return self.snapshot(limit)

    def metadata_watch_paths(self, status, *, directories=None):
        worktree, common = directories or self._absolute_paths('--absolute-git-dir', '--git-common-dir')
        paths = [worktree, worktree / 'HEAD', worktree / 'index', common, common / 'packed-refs']
        for kind, branch in (('heads', status.branch), ('remotes', status.upstream)):
            root = common / 'refs' / kind
            paths.append(root)
            if branch and branch != '(detached)':
                ref = root / branch
                paths.extend((ref, ref.parent))
        return tuple(dict.fromkeys(paths))

    def diff(self, path, *, staged=False, ignore_whitespace=False, against_head=False, original_path=None):
        paths = [original_path, path] if original_path else [path]
        result = self.run(['diff', '--no-ext-diff', '--no-textconv', '--src-prefix=a/', '--dst-prefix=b/', *(['HEAD'] if against_head else ['--cached'] if staged else []),
                           *(['--ignore-all-space'] if ignore_whitespace else []),
                           '--', *paths], check=False, limit=self.runner.diff_limit)
        if result.returncode:
            raise GitError(result.stderr)
        text = result.stdout.decode('utf-8', 'replace')
        return text + ('\n[Diff truncated to configured preview limit]' if result.truncated else '')

    def untracked_preview(self, path):
        file = self.path / path
        if file.is_symlink():
            return 'Symbolic link → ' + str(file.readlink())
        if not file.is_file():
            return 'Directory or nested repository. Open it separately to inspect its files.'
        with file.open('rb') as stream:
            data = stream.read(1024 * 1024 + 1)
        if b'\0' in data:
            return 'Binary file (preview unavailable).'
        return data[:1024 * 1024].decode('utf-8', 'replace') + ('\n[Preview truncated]' if len(data) > 1024 * 1024 else '')

    @staticmethod
    def object_id(oid):
        if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', oid):
            raise GitError('Invalid object ID.')
        return oid

    def stage(self, paths):
        if not paths:
            raise GitError('Select files to stage.')
        return self.run(['add', '--', *paths])

    def unstage(self, paths):
        if not paths:
            raise GitError('Select files to unstage.')
        # rm --cached also works before the first commit, and leaves files on disk.
        if self.status().oid == '(initial)':
            return self.run(['rm', '--cached', '-r', '--', *paths])
        return self.run(['restore', '--staged', '--', *paths])

    def commit(self, message, amend=False, *, expected_head=None):
        if not amend and not message.strip():
            raise GitError('Enter a commit message.')
        if self.operation() in ('rebase', 'cherry-pick', 'revert'):
            raise GitError('Use Continue to finish the current operation.')
        self.check_submodules()
        if amend and expected_head is not None and self.status().oid != self.object_id(expected_head):
            raise GitError('HEAD changed while the amend was being reviewed. Refresh and review the latest commit.')
        message_args = ['-m', message] if message.strip() else ['--no-edit']
        return self.run(['commit', *(['--amend'] if amend else []), *message_args], timeout=600)

    def create_branch(self, name, switch=True, start_oid=None):
        name = argument(name.strip(), 'Branch name')
        self.run(['check-ref-format', '--branch', name])
        args = ['switch', '-c', name] if switch else ['branch', name]
        if start_oid:
            args.append(self.object_id(start_oid))
        return self.run(args)

    def create_tag(self, name, message='', oid=None):
        name = argument(name.strip(), 'Tag name')
        self.run(['check-ref-format', 'refs/tags/' + name])
        args = ['tag', '-a', name, '-m', message] if message.strip() else ['tag', name]
        if oid:
            args.append(self.object_id(oid))
        return self.run(args)

    def delete_tag(self, name):
        return self.run(['tag', '-d', argument(name, 'Tag name')])

    def push_tag(self, remote, name):
        return self.run(['push', '--progress', argument(remote), 'refs/tags/' + argument(name)], timeout=1800)

    def switch(self, name):
        return self.run(['switch', argument(name, 'Branch name')])

    def delete_branch(self, name):
        return self.run(['branch', '-d', argument(name, 'Branch name')])

    def rename_branch(self, old, new):
        self.run(['check-ref-format', '--branch', argument(new, 'Branch name')])
        return self.run(['branch', '-m', argument(old), new])

    def set_upstream(self, branch, ref):
        return self.run(['branch', '--set-upstream-to=' + self._remote_branch(ref), argument(branch)])

    def _remote_branch(self, ref):
        if not ref.startswith('refs/remotes/'):
            raise GitError('Choose an explicit remote branch as the upstream.')
        result = self.run(['symbolic-ref', '--quiet', argument(ref)], check=False)
        if result.returncode == 0:
            raise GitError('Choose an explicit remote branch as the upstream.')
        if result.returncode != 1:
            raise GitError(result.stderr)
        return ref

    def clear_upstream(self, branch):
        return self.run(['branch', '--unset-upstream', argument(branch)])

    def fetch(self, remote=None):
        return self.run(['fetch', '--progress', *([argument(remote)] if remote else ['--all'])], timeout=1800)

    def pull(self, strategy='ff-only'):
        options = {
            'ff-only': ['--ff-only', '--no-rebase'],
            'merge': ['--no-ff' if self.runner.no_ff else '--ff', '--no-rebase', '--no-edit'],
            'rebase': ['--ff', '--rebase'],
        }
        if strategy not in options:
            raise GitError('Unknown pull strategy.')
        return self.run(['pull', '--progress', *options[strategy]], timeout=1800)

    def push(self, remote=None, branch=None, *, force_with_lease=False, lease=None, set_upstream=True):
        self.check_submodules()
        args = ['push', '--progress', '--no-follow-tags', *(['--tags'] if self.runner.push_tags else [])]
        if force_with_lease and (remote or lease is None):
            raise GitError('Force push requires a reviewed upstream tip.')
        if remote:
            if not branch:
                raise GitError('Select a branch to publish.')
            self.run(['check-ref-format', 'refs/heads/' + argument(branch)])
            args += [*(['--set-upstream'] if set_upstream else []), argument(remote), f'HEAD:refs/heads/{branch}']
        else:
            status = self.status()
            if status.branch == '(detached)' or not status.upstream:
                raise GitError('Publish the current branch to configure its upstream before pushing.')
            # An unqualified push may obey push.default=matching or push refspecs
            # and update other branches. This action always targets this branch's
            # configured upstream explicitly.
            remote = self.run(['config', '--get', f'branch.{status.branch}.remote']).stdout.decode('utf-8', 'replace').strip()
            target = self.run(['config', '--get', f'branch.{status.branch}.merge']).stdout.decode('utf-8', 'replace').strip()
            if not target.startswith('refs/heads/') or '\n' in target:
                raise GitError('This branch does not have one branch upstream configured.')
            if force_with_lease:
                upstream, oid = lease
                if status.upstream != upstream:
                    raise GitError('The upstream changed. Refresh before force pushing.')
                args.append(f'--force-with-lease={target}:{self.object_id(oid)}')
            args += [argument(remote, 'Upstream remote'), f'HEAD:{target}']
        return self.run(args, timeout=1800)

    def push_current_to_origin(self, expected_branch):
        status = self.status()
        if status.branch != expected_branch or expected_branch == '(detached)':
            raise GitError('The branch changed after committing. The commit is saved; push it manually.')
        return self.push('origin', expected_branch, set_upstream=not status.upstream)

    def stash_save(self, message, include_untracked=False):
        return self.run(['stash', 'push', *(['--include-untracked'] if include_untracked else []), '-m', message or 'Logistics stash'])

    def stash_action(self, action, ref, *, expected_oid=None, restore_index=False):
        if action not in ('apply', 'pop', 'drop'):
            raise GitError('Invalid stash action.')
        if not re.fullmatch(r'stash@\{\d+\}', ref):
            raise GitError('Invalid stash reference.')
        if restore_index and action == 'drop':
            raise GitError('Only Apply and Pop can restore staged changes.')
        if expected_oid is not None:
            result = self.run(['rev-parse', '--verify', ref], check=False)
            if result.returncode or result.stdout.decode('ascii').strip() != self.object_id(expected_oid):
                raise GitError('The stash list changed. Refresh and select the stash again.')
            if action == 'apply':
                ref = expected_oid
        return self.run(['stash', action, *(['--index'] if restore_index else []), ref])

    def discard(self, paths):
        if not paths:
            raise GitError('Select tracked files to discard.')
        self.backup_files(paths)
        return self.run(['restore', '--worktree', '--', *paths])

    def merge(self, ref):
        return self.run(['merge', '--no-edit', *(['--no-ff'] if self.runner.no_ff else []), argument(ref)], timeout=600)

    def check_submodules(self):
        if self.runner.check_submodules and any(change.submodule.startswith('S') and change.submodule[2:] != '..' for change in self.status().changes):
            raise GitError('A submodule has uncommitted changes. Commit or discard them in the submodule before committing or pushing the parent.')

    def backup_files(self, paths):
        if not self.runner.keep_backups:
            return
        from uuid import uuid4
        import json
        import shutil
        from commonUtils.filesystem.snapshots import verified_file_snapshot, file_revision
        from commonUtils.persistence import atomic_write_bytes
        from commonUtils.runtime.operations import OperationCancelled
        root = self.root().resolve()
        metadata = self.run(['rev-parse', '--path-format=absolute', '--git-path', 'logistics-backups']).stdout.decode().strip()
        folder = Path(metadata) / uuid4().hex
        folder.mkdir(parents=True, exist_ok=False, mode=0o700)
        manifest, revisions = {}, {}

        def validate():
            for path, expected in revisions.items():
                if path.is_symlink() or not path.resolve().is_relative_to(root):
                    raise GitError('Backup source became a link or left this repository. Files were kept.')
                current = file_revision(path) if path.exists() else None
                if current != expected:
                    raise GitError('A file changed while preparing discard backups. Refresh before discarding.')

        try:
            for index, relative in enumerate(paths):
                path = root / relative
                if path.is_symlink() or not path.resolve().is_relative_to(root):
                    raise GitError('Backups require files inside this repository.')
                if not path.exists():
                    revisions[path] = None
                    continue
                if not path.is_file():
                    raise GitError('Backups require regular files inside this repository.')
                before, digest = verified_file_snapshot(path, cancelled=self.runner.cancel.is_set)
                revisions[path] = before
                name = f'{index}.backup'
                target = folder / name
                shutil.copy2(path, target)
                target.chmod(0o600)
                with target.open('r+b') as stream:
                    os.fsync(stream.fileno())
                if verified_file_snapshot(target, cancelled=self.runner.cancel.is_set)[1] != digest:
                    raise GitError(f'Discard backup verification failed for {relative}. Files were kept.')
                manifest[name] = relative
            # Validate the entire selection, including missing files and earlier
            # copies, before admitting the backup manifest and destructive command.
            atomic_write_bytes(folder / 'paths.json', json.dumps(manifest, ensure_ascii=True, indent=2).encode('utf-8'),
                               validate=validate)
        except OperationCancelled:
            raise GitCancelled('Operation cancelled while preparing discard backups.') from None
        except ValueError as error:
            raise GitError(f'Could not verify discard backups. Files were kept. Backup folder: {folder}') from error

    def cherry_pick(self, oid, *, mainline=None):
        return self.run(['cherry-pick', *self._mainline_option(mainline), self.object_id(oid)], timeout=600)

    def revert(self, oid, *, mainline=None):
        return self.run(['revert', '--no-edit', *self._mainline_option(mainline), self.object_id(oid)], timeout=600)

    @staticmethod
    def _mainline_option(parent):
        if parent is None:
            return []
        if type(parent) is not int or parent < 1:
            raise GitError('Choose a mainline parent.')
        return [f'--mainline={parent}']

    def finish_operation(self, operation, abort=False):
        if operation not in ('merge', 'rebase', 'cherry-pick', 'revert'):
            raise GitError('No supported operation in progress.')
        if self.operation() != operation:
            raise GitError('The operation changed. Refresh before continuing or aborting.')
        if not abort and operation == 'merge':
            return self.run(['commit', '--no-edit'], timeout=600)
        # Prevent an invisible editor when completing a rebase/cherry-pick.
        return self.run(['-c', 'core.editor=true', operation, '--abort' if abort else '--continue'], timeout=600)

    def worktrees(self):
        data = self.run(['worktree', 'list', '--porcelain', '-z']).stdout
        result, current = [], {}
        for record in data.split(b'\0'):
            if not record:
                if current:
                    result.append(current)
                    current = {}
            else:
                key, _, value = record.partition(b' ')
                current[key.decode('ascii')] = value.decode('utf-8', 'surrogateescape')
        if current:
            result.append(current)
        return result

    def add_worktree(self, path, branch):
        return self.run(['worktree', 'add', '--', str(Path(path).expanduser().absolute()), argument(branch)])

    def submodules(self):
        return self.run(['submodule', 'status', '--recursive']).stdout.decode('utf-8', 'replace')

    def update_submodules(self, recursive=True):
        return self.run(['submodule', 'update', '--init', *(['--recursive'] if recursive else []), '--progress'], timeout=1800)

    def add_submodule(self, url, path):
        return self.run(['submodule', 'add', '--', remote_url(url), argument(path, 'Submodule path')], timeout=1800)

    def subtree(self, action, prefix, url, branch, squash=False):
        if action not in ('add', 'pull', 'push'):
            raise GitError('Invalid subtree action.')
        prefix = argument(prefix, 'Subtree prefix')
        if Path(prefix).is_absolute() or '..' in Path(prefix).parts:
            raise GitError('Use a relative prefix within the repository.')
        args = ['subtree', action, f'--prefix={prefix}', remote_url(url), argument(branch)]
        if squash and action != 'push':
            args.append('--squash')
        return self.run(args, timeout=1800)


def clone(url, destination, runner=None, recursive=False, branch=''):
    runner = runner or GitRunner()
    runner.version()
    destination = Path(destination).expanduser().absolute()
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise GitError('Choose a new or empty destination directory.')
    args = ['clone', '--progress', *(['--recurse-submodules'] if recursive else [])]
    if branch:
        args += ['--branch', argument(branch, 'Branch name')]
    runner.run([*args, '--', remote_url(url), str(destination)], timeout=1800)
    return destination


def initialize(path, runner=None):
    path = Path(path).expanduser().absolute()
    path.mkdir(parents=True, exist_ok=True)
    (runner or GitRunner()).run(['init', '--', str(path)])
    return path
