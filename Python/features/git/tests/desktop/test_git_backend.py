"""Real disposable repositories, including conflicts and a local bare remote."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
import os
import shutil
from tempfile import TemporaryDirectory
from threading import Event
import unittest

from features.git.repository.models import parse_status
from features.git.repository.command_arguments import argument, remote_url
from features.git.repository.operations import Repository, clone, initialize
from features.git.repository.runner import GitRunner, GitError, GitCancelled, redact


@unittest.skipUnless(shutil.which('git'), 'Git executable required')
class GitBackendTests(unittest.TestCase):
    def test_file_refresh_reuses_history_and_reloads_after_head_moves(self):
        file = self.repo.path / 'tracked.txt'
        self.commit(file.name, 'original', 'Initial')
        original = self.repo.snapshot()
        file.write_text('edited\n')
        edited = self.repo.refresh_worktree(original, 200)
        self.assertIs(edited.commits, original.commits)
        self.assertIs(edited.refs, original.refs)
        self.assertEqual([change.path for change in edited.status.changes], [file.name])
        new_head = self.commit(file.name, 'another edit', 'External commit')
        updated = self.repo.refresh_worktree(edited, 200)
        self.assertEqual(updated.status.oid, new_head)
        self.assertEqual(updated.commits[0].oid, new_head)
        self.assertEqual(updated.status.changes, [])

    def test_status_does_not_rewrite_index_after_file_timestamp_change(self):
        file = self.repo.path / 'tracked.txt'
        file.write_text('same content\n')
        self.repo.stage(['tracked.txt'])
        self.repo.commit('Initial')
        index = self.repo.path / '.git' / 'index'
        before = index.read_bytes()
        stamp = file.stat().st_mtime_ns + 2_000_000_000
        os.utime(file, ns=(stamp, stamp))
        self.assertEqual(self.repo.status().changes, [])
        self.assertEqual(index.read_bytes(), before)

    @classmethod
    def setUpClass(cls):
        temporary = TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        root = Path(temporary.name)
        cls.repository_template = initialize(root / 'repo')
        repo = Repository(cls.repository_template)
        for key, value in [('user.name', 'Logistics Test'), ('user.email', 'test@example.invalid'),
                           ('commit.gpgsign', 'false'), ('core.autocrlf', 'false'),
                           ('core.hooksPath', str(root / 'no-hooks'))]:
            repo.run(['config', key, value])
        repo.run(['symbolic-ref', 'HEAD', 'refs/heads/main'])

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = Repository(shutil.copytree(self.repository_template, self.root / 'repo'))

    def test_repository_settings_save_template_remotes_and_inherit_identity(self):
        from unittest.mock import patch
        global_config = self.root / 'global.gitconfig'
        global_config.write_text('[user]\n name = Inherited Author\n email = inherited@example.invalid\n')
        with patch.dict(os.environ, {'GIT_CONFIG_GLOBAL': str(global_config)}):
            settings = self.repo.settings()
            local = dict(settings['local'], **{'user.name': None, 'user.email': None})
            saved = self.repo.save_settings({'local': local, 'template_mode': 'custom',
                'template_text': 'Summary\n\nDetails\n', 'remotes': {'origin': '/example/remote.git'}})
            self.assertEqual(saved['template_text'], 'Summary\n\nDetails\n')
            self.assertIsNone(saved['local']['user.name'])
            self.assertEqual(saved['effective']['user.name'], 'Inherited Author')
            self.assertEqual(saved['remotes'], {'origin': '/example/remote.git'})
            self.assertEqual(self.repo.snapshot().template_text, saved['template_text'])
            local = dict(saved['local'], **{'commit.template': ''})
            saved = self.repo.save_settings({'local': local, 'template_mode': 'none',
                'template_text': '', 'remotes': {}})
            self.assertEqual(saved['template_text'], '')
            self.assertEqual(saved['remotes'], {})
            self.assertEqual(global_config.read_text(), '[user]\n name = Inherited Author\n email = inherited@example.invalid\n')

    def test_settings_refuse_to_overwrite_external_changes(self):
        original = self.repo.settings()
        self.repo.remote_add('external', '/example/external.git')
        with self.assertRaisesRegex(GitError, 'changed while the dialog was open'):
            self.repo.save_settings({'original': original, 'local': original['local'],
                'template_mode': 'inherit', 'template_text': '', 'remotes': {}})
        self.assertEqual(self.repo.remote_details('external'), '/example/external.git')

    def test_missing_template_does_not_prevent_opening_repository(self):
        self.repo.run(['config', 'commit.template', str(self.root / 'missing-template')])
        snapshot = self.repo.snapshot()
        self.assertEqual(snapshot.template_text, '')
        self.assertIn('Could not read commit template', snapshot.template_warning)

    def test_remote_edit_reads_original_url_and_rejects_concurrent_url_changes(self):
        self.repo.run(['config', 'url.https://example.invalid/.insteadOf', 'shortcut:'])
        self.repo.remote_add('origin', 'shortcut:owner/project.git')
        original = self.repo.settings()
        url, revision = self.repo.remote_config('origin')
        self.assertEqual(url, 'shortcut:owner/project.git')
        self.assertEqual(original['remotes']['origin'], url)
        self.assertEqual(self.repo.remote_details('origin'), 'https://example.invalid/owner/project.git')

        self.repo.run(['remote', 'set-url', '--add', 'origin', '/example/second.git'])
        with self.assertRaisesRegex(GitError, 'remote URL changed'):
            self.repo.remote_set_url('origin', 'shortcut:elsewhere.git', expected_revision=revision)
        with self.assertRaisesRegex(GitError, 'settings changed'):
            self.repo.save_settings({'original': original, 'local': original['local'],
                'template_mode': 'inherit', 'template_text': '', 'remotes': original['remotes']})
        self.assertEqual(self.repo.remote_config('origin')[0], url)

    def test_search_history_fields_dates_and_deleted_paths(self):
        first = self.commit('nested/special[1].txt', 'first', 'First message\n\nUnique body text')
        self.repo.create_branch('feature/topic')
        self.repo.run(['config', 'user.name', 'Other+Author'])
        self.repo.run(['config', 'user.email', 'other@example.invalid'])
        second = self.commit('new.txt', 'other', 'Second message')
        self.repo.switch('main')
        for query, mode, expected in [('unique body', 'Commit Message', {first}),
                                      (first[:8], 'Commit SHA', {first}),
                                      ('feature/topic', 'Branch', {first, second}),
                                      ('special[1]', 'File Changes', {first}),
                                      ('Other+Author', 'User', {second}),
                                      ('other@example.invalid', 'User', {second})]:
            with self.subTest(mode=mode, query=query):
                self.assertEqual({commit.oid for commit in self.repo.search_history(query, mode)}, expected)
        (self.repo.path / 'nested/special[1].txt').unlink()
        self.repo.stage(['nested/special[1].txt']); self.repo.commit('Delete file')
        deleted = self.repo.status().oid
        self.assertEqual({c.oid for c in self.repo.search_history('special[1]', 'File Changes')}, {first, deleted})
        self.assertEqual(self.repo.search_history('', since='2099-01-01', until='2099-12-31'), [])
        with self.assertRaisesRegex(GitError, 'From date'):
            self.repo.search_history('', since='2099-01-01', until='1980-01-01')

    def test_history_search_crosses_a_backdated_tip_to_find_in_range_ancestors(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {'GIT_COMMITTER_DATE': '2024-03-10T12:00:00Z'}):
            expected = self.commit('match.txt', message='Target in requested dates')
        with patch.dict(os.environ, {'GIT_COMMITTER_DATE': '2000-01-01T12:00:00Z'}):
            self.commit('unrelated.txt', message='Backdated tip')
        for query, mode in [('Target', 'Commit Message'), ('match.txt', 'File Changes'), (expected[:8], 'Commit SHA')]:
            with self.subTest(mode=mode):
                self.assertEqual([commit.oid for commit in self.repo.search_history(
                    query, mode, '2024-03-01', '2024-03-31')], [expected])

    def test_hunk_stage_unstage_discard_and_stale_preview(self):
        lines = [f'Line {i}\n' for i in range(50)]
        self.commit('file.txt', ''.join(lines), 'Base')
        lines[2] = 'first changed\n'; lines[40] = 'last changed\n'
        path = self.repo.path / 'file.txt'; path.write_text(''.join(lines), encoding='utf-8', newline='')
        patch = self.repo.diff('file.txt')
        self.repo.apply_hunk('file.txt', 0, patch)
        staged = self.repo.diff('file.txt', staged=True)
        self.assertIn('+first changed', staged)
        self.assertNotIn('last changed', staged)
        self.assertEqual(path.read_text(), ''.join(lines))
        self.repo.apply_hunk('file.txt', 0, staged, staged=True)
        self.assertEqual(self.repo.diff('file.txt', staged=True), '')
        with self.assertRaisesRegex(GitError, 'changed since the preview'):
            self.repo.apply_hunk('file.txt', 0, staged, staged=True)
        self.repo.apply_hunk('file.txt', 1, self.repo.diff('file.txt'), discard=True)
        self.assertIn('first changed', path.read_text())
        self.assertNotIn('last changed', path.read_text())
        self.assertEqual(self.repo.diff('file.txt', staged=True), '')

    def write(self, name='file.txt', content='one\n'):
        path = self.repo.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8', newline='')
        return path

    def commit(self, name='file.txt', content='one\n', message='First'):
        self.write(name, content)
        self.repo.stage([name])
        self.repo.commit(message)
        return self.repo.status().oid

    def test_commit_changed_files_include_root_deleted_and_literal_paths(self):
        first=self.commit('[literal].txt','first\n')
        self.assertEqual([(e.path,e.mode) for e in self.repo.commit_files(first)],[('[literal].txt','A')])
        self.assertIn('+first',self.repo.commit_file_diff(first,'[literal].txt'))
        (self.repo.path/'[literal].txt').unlink()
        self.repo.stage(['[literal].txt']); self.repo.commit('Delete')
        deleted=self.repo.status().oid
        self.assertEqual([(e.path,e.mode) for e in self.repo.commit_files(deleted)],[('[literal].txt','D')])
        self.assertIn('-first',self.repo.commit_file_diff(deleted,'[literal].txt'))

    def test_merge_changed_files_compare_first_parent(self):
        self.commit()
        self.repo.create_branch('feature')
        self.commit('feature.txt','feature\n','Feature')
        self.repo.switch('main')
        self.commit('main.txt','main\n','Main')
        self.repo.merge('feature')
        merged=self.repo.status().oid
        self.assertEqual([e.path for e in self.repo.commit_files(merged)],['feature.txt'])
        self.assertIn('+feature',self.repo.commit_file_diff(merged,'feature.txt'))

    def test_empty_repository_snapshot_and_unborn_unstage(self):
        snapshot = self.repo.snapshot()
        self.assertEqual(snapshot.status.oid, '(initial)')
        self.assertEqual(snapshot.commits, [])
        self.write()
        self.repo.stage(['file.txt'])
        self.repo.unstage(['file.txt'])
        self.assertTrue((self.repo.path / 'file.txt').exists())
        self.assertEqual(self.repo.status().changes[0].index, '?')

    def test_status_handles_unicode_spaces_newlines_and_literal_pathspec(self):
        names = ['space name.txt', 'é漢.txt', '[literal].txt', '-dash.txt']
        if os.name != 'nt': names += [':literal.txt', 'line\nbreak.txt']
        for name in names: self.write(name)
        self.assertEqual({c.path for c in self.repo.status().changes}, set(names))
        self.repo.stage(names)
        self.assertTrue(all(c.staged for c in self.repo.status().changes))
        self.repo.commit('Paths')
        self.assertEqual({e.path for e in self.repo.tree(self.repo.status().oid)}, set(names))

    def test_history_tree_blob_and_changed_diff(self):
        first = self.commit('dir/a.txt', 'hello\n', 'First commit')
        self.commit('dir/a.txt', 'second\n', 'Second commit')
        snapshot = self.repo.snapshot()
        self.assertEqual([c.subject for c in snapshot.commits], ['Second commit', 'First commit'])
        self.assertEqual(snapshot.commits[0].parents, (first,))
        self.assertEqual(self.repo.blob(self.repo.tree(first)[0].oid), 'hello\n')
        self.assertIn('First commit', self.repo.commit_details(first))
        self.write('dir/a.txt', 'third\n')
        self.assertIn('+third', self.repo.diff('dir/a.txt'))
        self.repo.stage(['dir/a.txt'])
        self.assertIn('+third', self.repo.diff('dir/a.txt', staged=True))

    def test_stage_rename_and_unstage_both_paths(self):
        self.commit('old name.txt')
        (self.repo.path / 'old name.txt').rename(self.repo.path / 'new name.txt')
        self.repo.stage(['old name.txt', 'new name.txt'])
        change = self.repo.status().changes[0]
        self.assertEqual((change.path, change.original_path, change.index), ('new name.txt', 'old name.txt', 'R'))
        self.repo.unstage([change.path, change.original_path])
        self.assertTrue((self.repo.path / 'new name.txt').exists())

    def test_corrupt_discard_backup_never_replaces_working_file(self):
        from unittest.mock import patch
        self.commit()
        file = self.write(content='uncommitted work\n')
        self.repo.runner.keep_backups = True
        def corrupt(source, target):
            Path(target).write_bytes(b'incomplete backup')
        with patch('shutil.copy2', side_effect=corrupt), self.assertRaises(GitError):
            self.repo.discard(['file.txt'])
        self.assertEqual(file.read_text(), 'uncommitted work\n')

    def test_change_during_discard_backup_never_replaces_newer_work(self):
        from unittest.mock import patch
        self.commit()
        file = self.write(content='uncommitted work\n')
        self.repo.runner.keep_backups = True
        copy = shutil.copy2
        def changed(source, target):
            result = copy(source, target)
            file.write_text('newer external work\n')
            return result
        with patch('shutil.copy2', side_effect=changed), self.assertRaises(GitError):
            self.repo.discard(['file.txt'])
        self.assertEqual(file.read_text(), 'newer external work\n')

    def test_change_to_earlier_file_while_backing_up_selection_aborts_discard(self):
        from unittest.mock import patch
        self.commit()
        self.commit('second.txt', 'base second\n', 'Second file')
        first = self.write(content='first draft\n')
        second = self.write('second.txt', 'second draft\n')
        self.repo.runner.keep_backups = True
        copy = shutil.copy2
        def changed(source, target):
            result = copy(source, target)
            if Path(source).resolve() == second.resolve():
                first.write_text('newer first draft\n')
            return result
        with patch('shutil.copy2', side_effect=changed), self.assertRaises(GitError):
            self.repo.discard(['file.txt', 'second.txt'])
        self.assertEqual(first.read_text(), 'newer first draft\n')
        self.assertEqual(second.read_text(), 'second draft\n')

    def test_file_created_during_backup_is_not_silently_discarded(self):
        from unittest.mock import patch
        self.commit()
        self.commit('second.txt', 'base second\n', 'Second file')
        first = self.repo.path / 'file.txt'
        first.unlink()
        second = self.write('second.txt', 'second draft\n')
        self.repo.runner.keep_backups = True
        copy = shutil.copy2
        def appeared(source, target):
            result = copy(source, target)
            first.write_text('new external file\n')
            return result
        with patch('shutil.copy2', side_effect=appeared), self.assertRaises(GitError):
            self.repo.discard(['file.txt', 'second.txt'])
        self.assertEqual(first.read_text(), 'new external file\n')
        self.assertEqual(second.read_text(), 'second draft\n')

    def test_cancellation_during_backup_keeps_work_and_uses_git_cancellation(self):
        from unittest.mock import patch
        self.commit()
        file = self.write(content='uncommitted work\n')
        self.repo.runner.keep_backups = True
        copy = shutil.copy2
        def cancelled(source, target):
            result = copy(source, target)
            self.repo.runner.cancel.set()
            return result
        with patch('shutil.copy2', side_effect=cancelled), self.assertRaises(GitCancelled):
            self.repo.discard(['file.txt'])
        self.assertEqual(file.read_text(), 'uncommitted work\n')

    def test_branch_stash_discard_and_amend(self):
        self.commit()
        self.repo.create_branch('feature/test')
        self.assertEqual(self.repo.status().branch, 'feature/test')
        self.repo.rename_branch('feature/test', 'feature/renamed')
        self.write(content='changed\n')
        self.repo.stash_save('Save it')
        self.assertEqual(len(self.repo.snapshot().stashes), 1)
        self.assertFalse(self.repo.status().changes)
        self.repo.stash_action('pop', 'stash@{0}')
        self.repo.discard(['file.txt'])
        self.assertEqual((self.repo.path / 'file.txt').read_text(), 'one\n')
        self.repo.commit('Amended', amend=True)
        self.assertEqual(self.repo.history()[0].subject, 'Amended')
        self.repo.switch('main')
        with self.assertRaises(GitError): self.repo.delete_branch('feature/renamed')
        self.repo.create_branch('temporary', switch=False)
        self.repo.delete_branch('temporary')

    def test_conflicting_merge_can_resolve_and_continue(self):
        self.commit()
        self.repo.create_branch('other')
        self.commit(content='other\n', message='Other')
        self.repo.switch('main')
        self.commit(content='main\n', message='Main')
        with self.assertRaises(GitError): self.repo.merge('other')
        self.assertEqual(self.repo.operation(), 'merge')
        self.assertTrue(self.repo.status().changes[0].conflict)
        self.write(content='resolved\n')
        self.repo.stage(['file.txt'])
        self.repo.finish_operation('merge')
        self.assertFalse(self.repo.operation())
        self.assertEqual(len(self.repo.history()[0].parents), 2)

    def test_stash_action_refuses_a_reordered_stash_list(self):
        self.commit()
        self.write(content='first stash\n')
        self.repo.stash_save('First stash')
        ref, oid, _ = self.repo.snapshot().stashes[0]
        self.write(content='second stash\n')
        self.repo.stash_save('Second stash')
        with self.assertRaisesRegex(GitError, 'stash list changed'):
            self.repo.stash_action('drop', ref, expected_oid=oid)
        self.assertEqual(len(self.repo.snapshot().stashes), 2)
        self.assertFalse(self.repo.status().changes)

    def test_stash_apply_can_restore_both_staged_and_unstaged_changes(self):
        self.commit()
        self.write(content='Staged edit\n')
        self.repo.stage(['file.txt'])
        self.write(content='Unstaged edit\n')
        self.repo.stash_save('Mixed changes')
        ref, oid, _ = self.repo.snapshot().stashes[0]
        self.repo.stash_action('apply', ref, expected_oid=oid, restore_index=True)
        change, = self.repo.status().changes
        self.assertTrue(change.staged and change.unstaged)
        self.assertEqual(self.repo.run(['show', ':file.txt']).stdout, b'Staged edit\n')
        self.assertEqual((self.repo.path / 'file.txt').read_text(), 'Unstaged edit\n')
        self.assertEqual(self.repo.snapshot().stashes[0][1], oid)

    def test_amend_refuses_to_replace_a_new_commit_on_the_same_branch(self):
        reviewed = self.commit()
        latest = self.commit('second.txt', message='New tip')
        with self.assertRaisesRegex(GitError, 'HEAD changed'):
            self.repo.commit('Unexpected rewrite', amend=True, expected_head=reviewed)
        self.assertEqual(self.repo.status().oid, latest)

    def test_abort_conflicting_merge(self):
        self.commit()
        self.repo.create_branch('other')
        self.commit(content='other\n')
        self.repo.switch('main')
        self.commit(content='main\n')
        with self.assertRaises(GitError): self.repo.merge('other')
        self.repo.finish_operation('merge', abort=True)
        self.assertEqual((self.repo.path / 'file.txt').read_text(), 'main\n')

    def test_clone_fetch_publish_pull_and_remote_edit(self):
        self.commit()
        bare = self.root / 'remote.git'
        self.repo.runner.run(['init', '--bare', '--', str(bare)])
        self.repo.remote_add('origin', str(bare))
        self.repo.push('origin', 'main')
        self.repo.run(['branch', '--unset-upstream'])
        self.repo.set_upstream('main', 'refs/remotes/origin/main')
        self.assertEqual(self.repo.status().upstream, 'origin/main')
        self.repo.runner.run(['--git-dir', str(bare), 'symbolic-ref', 'HEAD', 'refs/heads/main'])
        copy = Repository(clone(str(bare), self.root / 'copy'))
        self.assertEqual(copy.status().branch, 'main')
        self.commit(content='remote update\n', message='Remote')
        self.repo.push()
        copy.fetch()
        self.assertEqual(copy.status().behind, 1)
        copy.pull()
        self.assertEqual((copy.path / 'file.txt').read_text(), 'remote update\n')
        copy.remote_set_url('origin', str(bare))
        self.assertEqual(copy.remote_details('origin'), str(bare))
        copy.remote_remove('origin')
        self.assertEqual(copy.snapshot().remotes, [])

    def test_clone_refuses_nonempty_destination(self):
        self.commit()
        with self.assertRaises(GitError): clone(str(self.repo.path), self.repo.path)

    def test_remote_branch_ending_in_head_can_track_but_symbolic_alias_cannot(self):
        first = self.commit()
        bare = self.root / 'remote.git'
        self.repo.runner.run(['init', '--bare', '--initial-branch=main', str(bare)])
        self.repo.remote_add('origin', str(bare))
        self.repo.push('origin', 'main')
        self.repo.push('origin', 'feature/HEAD', set_upstream=False)
        self.repo.run(['remote', 'set-head', 'origin', 'main'])
        refs = {ref.name: ref for ref in self.repo.refs()}
        alias = 'refs/remotes/origin/HEAD'
        remote = 'refs/remotes/origin/feature/HEAD'
        self.assertEqual(refs[alias].symbolic_target, 'refs/remotes/origin/main')
        self.assertEqual(refs[remote].symbolic_target, '')
        with self.assertRaisesRegex(GitError, 'explicit remote branch'):
            self.repo.set_upstream('main', alias)
        self.repo.set_upstream('main', remote)
        self.assertEqual(self.repo.status().upstream, 'origin/feature/HEAD')
        self.repo.clear_upstream('main')
        self.assertFalse(self.repo.status().upstream)
        self.repo.checkout_tracking('local-feature', 'origin/feature/HEAD')
        self.assertEqual(self.repo.status().oid, first)
        self.assertEqual(self.repo.status().upstream, 'origin/feature/HEAD')

    def test_pull_strategy_overrides_conflicting_local_git_config(self):
        self.commit()
        bare = self.root / 'remote.git'
        self.repo.runner.run(['init', '--bare', '--initial-branch=main', str(bare)])
        self.repo.remote_add('origin', str(bare))
        self.repo.push('origin', 'main')
        copy = Repository(clone(str(bare), self.root / 'copy'))
        copy.set_identity('Pull Test', 'pull@example.invalid')
        copy.run(['config', 'commit.gpgsign', 'false'])
        (copy.path / 'local.txt').write_text('Independent local changes\n')
        copy.stage(['local.txt'])
        copy.commit('Local change')
        local = copy.status().oid
        copy.create_branch('rebase-check', switch=False)
        copy.set_upstream('rebase-check', 'refs/remotes/origin/main')
        remote = self.commit('remote.txt', content='Independent remote changes\n')
        self.repo.push()

        copy.run(['config', 'pull.rebase', 'true'])
        with self.assertRaises(GitError):
            copy.pull('ff-only')
        self.assertEqual(copy.status().oid, local)
        copy.run(['config', 'pull.ff', 'only'])
        copy.pull('merge')
        metadata = copy.commit_metadata(copy.status().oid)
        self.assertEqual(metadata['parents'].split(), [local, remote])

        copy.switch('rebase-check')
        copy.pull('rebase')
        metadata = copy.commit_metadata(copy.status().oid)
        self.assertEqual(metadata['parents'], remote)
        self.assertTrue((copy.path / 'local.txt').exists())

    def test_push_after_commit_keeps_an_existing_differently_named_upstream(self):
        first = self.commit()
        bare = self.root / 'remote.git'
        self.repo.runner.run(['init', '--bare', str(bare)])
        self.repo.remote_add('origin', str(bare))
        self.repo.push('origin', 'review/main')
        current = self.commit(content='New commit\n')
        self.repo.push_current_to_origin('main')
        refs = Repository(bare).run(['show-ref', '--heads']).stdout.decode().splitlines()
        self.assertIn(f'{first} refs/heads/review/main', refs)
        self.assertIn(f'{current} refs/heads/main', refs)
        self.assertEqual(self.repo.status().upstream, 'origin/review/main')

    def test_force_push_uses_reviewed_tip_after_tracking_ref_updates(self):
        first = self.commit()
        bare = self.root / 'remote.git'
        self.repo.runner.run(['init', '--bare', str(bare)])
        self.repo.remote_add('origin', str(bare))
        self.repo.push('origin', 'main')
        lease = (self.repo.status().upstream, self.repo.snapshot().upstream_oid)
        self.assertEqual(lease, ('origin/main', first))

        self.repo.create_branch('other')
        updated = self.commit('other.txt', 'Another writer\n')
        self.repo.push('origin', 'main', set_upstream=False)
        self.repo.switch('main')
        self.repo.fetch()
        self.assertEqual(self.repo.snapshot().upstream_oid, updated)
        self.commit('local.txt', 'Independent update\n')
        with self.assertRaises(GitError):
            self.repo.push(force_with_lease=True, lease=lease)
        self.assertEqual(Repository(bare).run(['rev-parse', 'refs/heads/main']).stdout.decode().strip(), updated)

    def test_merge_cherry_pick_and_revert_use_the_selected_mainline(self):
        self.commit()
        self.repo.create_branch('feature')
        self.commit('feature.txt', 'Feature\n')
        self.repo.switch('main')
        parent = self.commit('main.txt', 'Main\n')
        self.repo.merge('feature')
        merge = self.repo.status().oid
        self.repo.create_branch('replay', start_oid=parent)
        self.repo.cherry_pick(merge, mainline=1)
        feature = self.repo.path / 'feature.txt'
        self.assertEqual(feature.read_text(), 'Feature\n')
        self.repo.revert(merge, mainline=1)
        self.assertFalse(feature.exists())

    def test_push_only_updates_current_upstream_even_with_matching_config(self):
        first = self.commit()
        bare = self.root / 'remote.git'
        self.repo.runner.run(['init', '--bare', '--', str(bare)])
        self.repo.remote_add('origin', str(bare))
        self.repo.push('origin', 'main')
        self.repo.create_branch('other')
        self.repo.push('origin', 'other')
        other = self.commit('other.txt', message='Other change')
        self.repo.switch('main')
        main = self.commit('main.txt', message='Main change')
        self.repo.run(['config', 'push.default', 'matching'])
        self.repo.push()
        read = lambda ref: self.repo.runner.run(['--git-dir', str(bare), 'rev-parse', ref]).stdout.decode().strip()
        self.assertEqual(read('main'), main)
        self.assertEqual(read('other'), first)
        self.assertNotEqual(read('other'), other)

    def test_tags_comparison_and_reflog_recovery(self):
        first = self.commit()
        self.repo.create_tag('v1.0', 'First release', first)
        self.repo.create_tag('lightweight', oid=first)
        self.assertIn('refs/tags/v1.0', [ref.name for ref in self.repo.refs()])
        self.commit(content='second\n', message='Second')
        lost = self.repo.status().oid
        self.assertIn('+second', self.repo.compare(first, lost))
        self.repo.commit('Replace second', amend=True)
        reflog = self.repo.reflog()
        self.assertIn(lost, [entry[0] for entry in reflog])
        self.repo.create_branch('rescue/recovered', switch=False, start_oid=lost)
        self.assertEqual(next(r.oid for r in self.repo.refs() if r.name == 'refs/heads/rescue/recovered'), lost)
        bare = self.root / 'tags.git'
        self.repo.runner.run(['init', '--bare', '--', str(bare)])
        self.repo.remote_add('origin', str(bare)); self.repo.push_tag('origin', 'v1.0')
        self.assertEqual(self.repo.runner.run(['--git-dir', str(bare), 'rev-parse', 'v1.0^{commit}']).stdout.decode().strip(), first)
        self.repo.delete_tag('lightweight')
        self.assertNotIn('refs/tags/lightweight', [r.name for r in self.repo.refs()])

    def test_repository_identity_can_be_configured_without_global_edits(self):
        self.repo.set_identity('Local Author', 'local@example.invalid')
        self.assertEqual(self.repo.identity(), ('Local Author', 'local@example.invalid'))
        self.commit()
        self.assertEqual(self.repo.history()[0].author, 'Local Author')

    @unittest.skipIf(os.name == 'nt', 'POSIX path fixture')
    def test_repository_root_preserves_trailing_newline(self):
        path = self.root / 'repo\n'
        repo = Repository(initialize(path))
        self.assertEqual(repo.root(), path.resolve())

    def test_worktree_discovery_and_creation(self):
        self.commit()
        self.repo.create_branch('second', switch=False)
        path = self.root / 'work tree'
        self.repo.add_worktree(path, 'second')
        other = Repository(path)
        self.assertEqual(other.snapshot().status.branch, 'second')
        self.assertEqual(len(other.worktrees()), 2)
        self.assertEqual(other.root(), path.resolve())

    def test_cherry_pick_and_revert(self):
        self.commit()
        self.repo.create_branch('other')
        oid = self.commit('extra.txt', message='Extra')
        self.repo.switch('main')
        self.repo.cherry_pick(oid)
        self.assertTrue((self.repo.path / 'extra.txt').exists())
        self.repo.revert(self.repo.status().oid)
        self.assertFalse((self.repo.path / 'extra.txt').exists())

    def test_invalid_options_credentials_and_ids_rejected(self):
        for value in ('-x', '', 'line\nbreak'):
            with self.assertRaises(GitError): argument(value)
        for value in ('https://token@example.com/repo', 'https://example.com/repo?token=x', 'ssh://user:secret@host/repo'):
            with self.assertRaises(GitError): remote_url(value)
        with self.assertRaises(GitError): self.repo.commit_details('HEAD;anything')
        with self.assertRaises(GitError): self.repo.create_branch('-bad')
        with self.assertRaises(GitError): self.repo.subtree('add', '../bad', 'example', 'main')

    def test_cancellation_and_missing_executable(self):
        event = Event(); event.set()
        with self.assertRaises(GitCancelled): GitRunner(cancel=event).run(['status'])
        with self.assertRaises(GitError): GitRunner('/missing/git').run(['status'])

    def test_capture_limit_and_host_environment_isolation(self):
        from unittest.mock import patch
        self.commit()
        result = self.repo.run(['show', 'HEAD:file.txt'], check=False, limit=2)
        self.assertTrue(result.truncated)
        with self.assertRaises(GitError): self.repo.run(['show', 'HEAD:file.txt'], limit=2)
        with patch.dict(os.environ, {'GIT_DIR': str(self.root / 'missing')}):
            self.assertEqual(self.repo.status().branch, 'main')

    def test_submodule_add_status_and_recursive_update(self):
        self.commit()
        source = Repository(initialize(self.root / 'child'))
        for key, value in [('user.name', 'Test'), ('user.email', 'test@example.invalid'), ('commit.gpgsign', 'false'), ('core.hooksPath', str(self.root/'no-hooks'))]:
            source.run(['config', key, value])
        (source.path / 'child.txt').write_text('child\n')
        source.stage(['child.txt']); source.commit('Child')
        class LocalTransportRunner(GitRunner):
            def run(self, args, **kwargs):
                return super().run(['-c', 'protocol.file.allow=always', *args], **kwargs)
        self.repo.runner = LocalTransportRunner()
        self.repo.add_submodule(str(source.path), 'modules/child repo')
        self.assertIn('modules/child repo', self.repo.submodules())
        self.assertEqual(self.repo.snapshot().submodule_paths,('modules/child repo',))
        self.repo.stage(['.gitmodules', 'modules/child repo']); self.repo.commit('Add submodule')
        self.repo.update_submodules()
        child = Repository(self.repo.path / 'modules/child repo')
        self.assertEqual(child.status().oid, source.status().oid)
        self.assertEqual(child.snapshot().display_name, 'repo/modules/child repo')
        self.assertFalse(self.repo.status().changes)

    def test_subtree_add_pull_and_push(self):
        help_result = self.repo.run(['subtree', '-h'], check=False)
        if 'git subtree' not in help_result.stderr + help_result.stdout.decode('utf-8', 'replace'):
            self.skipTest('git subtree not installed')
        self.commit()
        source = Repository(initialize(self.root / 'upstream'))
        for key, value in [('user.name', 'Test'), ('user.email', 'test@example.invalid'), ('commit.gpgsign', 'false'), ('core.hooksPath', str(self.root/'no-hooks'))]:
            source.run(['config', key, value])
        source.run(['symbolic-ref', 'HEAD', 'refs/heads/main'])
        (source.path / 'child.txt').write_text('first\n')
        source.stage(['child.txt']); source.commit('Child')
        self.repo.subtree('add', 'vendor/child', str(source.path), 'main', squash=True)
        self.assertEqual((self.repo.path/'vendor/child/child.txt').read_text(), 'first\n')
        (source.path / 'child.txt').write_text('updated\n')
        source.stage(['child.txt']); source.commit('Update child')
        self.repo.subtree('pull', 'vendor/child', str(source.path), 'main', squash=True)
        self.assertEqual((self.repo.path/'vendor/child/child.txt').read_text(), 'updated\n')
        (self.repo.path/'vendor/child/child.txt').write_text('published\n', newline='')
        self.repo.stage(['vendor/child/child.txt']); self.repo.commit('Vendor fix')
        bare = self.root / 'subtree-remote.git'
        self.repo.runner.run(['init', '--bare', '--', str(bare)])
        self.repo.subtree('push', 'vendor/child', str(bare), 'main')
        result = self.repo.runner.run(['--git-dir', str(bare), 'show', 'main:child.txt'])
        self.assertEqual(result.stdout, b'published\n')

    @unittest.skipIf(os.name == 'nt', 'POSIX child-process fixture')
    def test_cancels_running_process_and_children(self):
        from threading import Thread
        from time import monotonic, sleep
        cancel = Event()
        progress = []
        outcome = []
        runner = GitRunner(cancel=cancel, progress=progress.append)
        def run():
            try:
                runner.run(['-c', 'alias.slow=!echo started >&2; sleep 30', 'slow'], cwd=self.repo.path)
            except GitCancelled: outcome.append('cancelled')
        thread = Thread(target=run)
        thread.start()
        deadline = monotonic() + 5
        try:
            while not progress:
                self.assertLess(monotonic(), deadline)
                sleep(.01)
        finally:
            cancel.set(); thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcome, ['cancelled'])


class GitParsingTests(unittest.TestCase):
    def test_redaction(self):
        secret = 'fatal https://user:secret@example.com/repo?token=abc password=hunter2 ssh://user:othersecret@host/repo Authorization: Bearer sensitive'
        result = redact(secret)
        for value in ('secret', 'abc', 'hunter2', 'sensitive'): self.assertNotIn(value, result)

    def test_conflict_parser_and_branch_tracking(self):
        data = (b'# branch.oid abc\0# branch.head main\0# branch.upstream origin/main\0# branch.ab +2 -3\0'
                b'u UU N... 100644 100644 100644 100644 a b c conflict.txt\0')
        status = parse_status(data)
        self.assertEqual((status.ahead, status.behind), (2, 3))
        self.assertTrue(status.changes[0].conflict)
        self.assertEqual(status.changes[0].path, 'conflict.txt')


if __name__ == '__main__': unittest.main()
