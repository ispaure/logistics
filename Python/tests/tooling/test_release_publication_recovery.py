"""Owned immutable publication recovery; provider effects are scripted only."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import copy
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from logistics_build import build_project
from logistics_build import github_publication as owner
from logistics_build.release_workflow_contract import verify_release_workflow


class Missing(RuntimeError):
    status = 404


class Provider:
    repository = 'owner/project'
    base = '/repos/owner/project'

    def __init__(self, case):
        self.case = case
        self.tag_exists = True
        self.number = 1
        self.posts = []
        self.reconciles = []
        self.asset_reads = 0
        self.partial = 0
        self.unknown = False
        self.jobs = self.success_jobs()
        self.release = dict(id=42, tag_name=case.tag, draft=False, prerelease=True,
            html_url='https://example.invalid/release', name='Reviewed', body='Reviewed notes',
            assets=[dict(id=4, name='release.zip', digest='sha256:' + 'a' * 64, size=123)])

    @staticmethod
    def success_jobs():
        return [dict(id=i + 1, name=name, status='completed', conclusion='success' if name in {'evidence', 'package', 'publish'} else 'skipped')
                for i, name in enumerate(('evidence', 'validate', 'mobile-build', 'mobile-runtime', 'package', 'publish'))]

    def get(self, path, **kwargs):
        if '/git/ref/tags/' in path:
            if not self.tag_exists:
                raise Missing()
            return dict(object=dict(type='tag', sha=self.case.tag_object))
        if '/git/tags/' in path:
            return dict(object=dict(type='commit', sha=self.case.commit))
        if '/commits/' in path:
            return dict(sha=self.case.commit)
        if '/releases/' in path:
            self.asset_reads += 1
            if self.partial:
                self.partial -= 1
                result = copy.deepcopy(self.release)
                result['assets'] = []
                return result
            return copy.deepcopy(self.release)
        if '/attempts/' in path and '/jobs?' in path:
            return dict(jobs=copy.deepcopy(self.jobs))
        if '/actions/runs?' in path:
            return dict(workflow_runs=[dict(id=77, run_attempt=self.number, head_sha=self.case.commit,
                head_branch=self.case.tag, path='.github/workflows/release.yml')])
        raise AssertionError(path)

    def resolve_ref(self, tag):
        return self.case.commit

    def attempt(self, run, attempt, commit, **kwargs):
        assert (run, attempt, commit) == (77, self.number, self.case.commit)
        return dict(id=run, run_attempt=attempt, head_sha=commit, status='queued', conclusion=None)

    def job_log(self, job, **kwargs):
        return 'Finalizing artifact upload\nUnexpected token <, <!DOCTYPE html> is not valid JSON'

    def rerun_failed(self, run, commit, **kwargs):
        record = json.loads(self.case.receipt.read_text())
        assert record['reruns'][-1]['status'] == 'intent'
        self.posts.append((run, kwargs['expected_attempt']))
        self.number += 1
        self.jobs = self.success_jobs()
        if self.unknown:
            raise RuntimeError('Provider response unknown after accepted POST')
        return dict(status='accepted', run_id=run, run_attempt=self.number)

    def reconcile_rerun(self, run, commit, **kwargs):
        self.reconciles.append(kwargs['expected_attempt'])
        return dict(status='accepted', run_id=run, run_attempt=self.number)

    def request(self, method, path, body=None):
        assert method == 'PATCH'
        self.posts.append((method, body))
        self.release.update(body)
        return copy.deepcopy(self.release)


class PublicationRecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.receipt = self.root / 'publication.json'
        self.tag = 'v0.2.0-alpha.99'
        self.token = 'b' * 32
        self.dependency = 'c' * 40
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=self.root, stderr=subprocess.PIPE, text=True).strip()
        self.git = git
        git('init', '-q')
        git('config', 'user.name', 'Publication fixture')
        git('config', 'user.email', 'fixture@example.invalid')
        git('config', 'commit.gpgsign', 'false')
        git('config', 'tag.gpgsign', 'false')
        self.workflow = self.root / '.github/workflows/release.yml'
        self.workflow.parent.mkdir(parents=True)
        shutil.copyfile(Path(owner.__file__).parents[1] / '.github/workflows/release.yml', self.workflow)
        git('add', '.')
        git('update-index', '--add', '--cacheinfo', '160000,' + self.dependency + ',Python/commonUtils')
        git('commit', '-qm', 'Synthetic release DAG')
        self.commit = git('rev-parse', 'HEAD')
        self.message = 'Logistics source release\n\nBuild-Manager-Publication: ' + self.token
        git('tag', '-a', self.tag, self.commit, '-m', self.message)
        self.tag_object = git('rev-parse', 'refs/tags/' + self.tag)
        self.client = Provider(self)
        self.verified = []
        def verify(asset, commit, dependency, cancelled, **kwargs):
            self.verified.append((commit, dependency))
            return dict(sha256='a' * 64, bytes=123, logistics_commit=commit, commonUtils_commit=dependency)
        self.addCleanup(patch.stopall)
        patch('logistics_build.release_verification.verify_asset', side_effect=verify).start()
        self.real_metadata = owner._publication_metadata
        patch.object(owner, '_publication_metadata', side_effect=lambda root, commit, tag, release, client, cancelled: release).start()
        patch('builtins.print').start()
        self.seed()

    def seed(self, **changes):
        binding = dict(repository=self.client.repository, root=str(self.root.resolve()), tag=self.tag,
            commit=self.commit, commonUtils_commit=self.dependency, owner=self.token,
            reuse_test_results=True, github_validation='on', workflow='.github/workflows/release.yml')
        value = dict(schema=1, binding=binding, status='tag-pushed', tag_object=self.tag_object, reruns=[], run_id=77, attempt=1)
        value.update(changes)
        self.receipt.write_text(json.dumps(value))
        return value

    def run_owned(self, *, timeout=5, **kwargs):
        # A fake provider is fast, but the observer uses real Git and fsync.
        return owner._owned_release_source(self.root, self.client, self.tag, self.commit, Event(),
            receipt=self.receipt, owner=self.token, reuse_test_results=True,
            published_commit=True, timeout=timeout, poll=.001, **kwargs)

    def test_release_plan_hosted_policy_defaults_on_and_off_is_explicit(self):
        from logistics_build.manager_journeys import run_values
        project = object.__new__(build_project.LogisticsProject)
        project.root, project.interpreter = self.root, Path(sys.executable)
        for choice in (None, 'on', 'off'):
            with self.subTest(choice=choice):
                overrides = {} if choice is None else run_values({'testing.github_validation': choice})
                source = dict(dirty=False, logistics_commit=self.commit, run_overrides=overrides)
                plan = project.github_plan('Release', 'macos', source, self.root / 'plan', {}, 'HEAD', self.tag)
                self.assertEqual(len(plan.phases), 1)  # Advanced Release has no local test phases.
                self.assertEqual(plan.source['github_validation'], choice or 'on')
                self.assertEqual('--skip-hosted-validation' in plan.phases[0].argv, choice == 'off')
                self.assertIn('--operation-receipt', plan.phases[0].argv)
                self.assertIn('--publication-owner', plan.phases[0].argv)
        with self.assertRaisesRegex(ValueError, 'GitHub release validation'):
            run_values({'testing.github_validation': 'skip'})
        descriptor = json.loads((Path(owner.__file__).parents[1] / 'build-project.json').read_text())
        field = next(row for row in descriptor['run_fields'] if row['id'] == 'testing.github_validation')
        self.assertEqual(field['default'], 'on')
        self.assertEqual(set(field['options']), {'on', 'off'})

    def test_policy_cannot_change_on_owned_resume_and_legacy_bypass_needs_journal(self):
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.run_owned(github_validation='off')
        with self.assertRaisesRegex(ValueError, 'requires its reviewed publication journal'):
            owner.release_source(self.root, self.client, self.tag, self.commit, Event(), skip_hosted_validation=True)
        self.assertFalse(self.client.posts)

    def test_fresh_off_tag_records_marker_and_receipt_mode(self):
        self.receipt.unlink()
        self.git('tag', '-d', self.tag)
        self.client.tag_exists = False
        run = subprocess.run
        def command(argv, **kwargs):
            if argv[:2] == ['git', 'push']:
                record = json.loads(self.receipt.read_text())
                self.assertEqual(record['binding']['github_validation'], 'off')
                self.tag_object = self.git('rev-parse', 'refs/tags/' + self.tag)
                contents = self.git('for-each-ref', '--format=%(contents)', 'refs/tags/' + self.tag)
                self.assertIn('Build-Manager-Hosted-Validation: off', contents)
                self.assertIn('Build-Manager-Publication: ' + self.token, contents)
                self.client.tag_exists = True
                return subprocess.CompletedProcess(argv, 0)
            return run(argv, **kwargs)
        with patch.object(owner.subprocess, 'run', side_effect=command):
            self.assertEqual(self.run_owned(github_validation='off'), 0)
        self.assertFalse(self.client.posts)

    def test_cli_capability_preflight_also_precedes_optional_evidence_publish(self):
        argv = ['build_project', 'release', '--root', str(self.root), '--tag', self.tag,
            '--commit', self.commit, '--operation-receipt', str(self.receipt),
            '--publication-owner', self.token, '--test-evidence-request', str(self.root / 'request.json')]
        with patch('sys.argv', argv), patch.object(build_project.manager_settings, 'settings', return_value=({}, {})), \
                patch.object(build_project, 'github_client', return_value=object()), \
                patch.object(build_project.signal, 'signal'), \
                patch('logistics_build.release_test_evidence.publish_note') as publish, \
                patch.object(owner.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'lacks owned publication recovery'):
                build_project.main()
        publish.assert_not_called()
        run.assert_not_called()

    def test_cli_owned_resume_skips_newer_tree_guard_and_evidence_republication(self):
        argv = ['build_project', 'release', '--root', str(self.root), '--tag', self.tag,
            '--commit', self.commit, '--operation-receipt', str(self.receipt),
            '--publication-owner', self.token, '--test-evidence-request', str(self.root / 'request.json')]
        with patch('sys.argv', argv), patch.object(build_project.manager_settings, 'settings', return_value=({}, {})), \
                patch.object(build_project, 'github_client', return_value=self.client), \
                patch.object(build_project.signal, 'signal'), \
                patch('logistics_build.release_test_evidence.publish_note') as publish, \
                patch.object(build_project, 'git', side_effect=AssertionError('Old immutable receipt is checked by its owning helper')), \
                patch.object(build_project, 'release_source', return_value=0) as release:
            self.assertEqual(build_project.main(), 0)
        publish.assert_not_called()
        self.assertEqual(release.call_args.kwargs['operation_receipt'], self.receipt)

    def test_real_sdk_paired_transport_or_old_pin_preflight(self):
        from build_manager.github import GitHub
        calls = []
        def transport(method, path, body):
            calls.append(method)
            self.assertEqual(method, 'GET')
            if path.endswith('/attempts/1'):
                return dict(id=77, run_attempt=1, head_sha=self.commit, head_branch=self.tag,
                    path='.github/workflows/release.yml', repository=dict(full_name='owner/project'),
                    status='queued', conclusion=None)
            return self.client.get(path)
        client = GitHub('owner/project', transport=transport)
        if not all(callable(getattr(client, name, None)) for name in ('get', 'attempt', 'rerun_failed', 'reconcile_rerun', 'job_log')):
            with self.assertRaisesRegex(RuntimeError, 'lacks owned publication recovery'):
                owner._owned_release_source(self.root, client, self.tag, self.commit, Event(),
                    receipt=self.receipt, owner=self.token, reuse_test_results=True, published_commit=True)
            self.assertEqual(calls, [])
            return
        self.assertEqual(owner._owned_release_source(self.root, client, self.tag, self.commit, Event(),
            receipt=self.receipt, owner=self.token, reuse_test_results=True, published_commit=True, timeout=.2, poll=.001), 0)
        self.assertTrue(calls)
        self.assertEqual(set(calls), {'GET'})

    def test_shared_branch_push_is_skipped_when_github_already_has_the_pinned_commit(self):
        def git(cwd, *args):
            return subprocess.check_output(['git', *args], cwd=cwd, stderr=subprocess.PIPE, text=True).strip()
        remote, shared, other = self.root / 'shared.git', self.root / 'shared', self.root / 'other'
        git(self.root, 'init', '-q', '--bare', str(remote))
        for clone in (shared, other):
            clone.mkdir()
            git(clone, 'init', '-q', '-b', 'shared-reviewed')
            for key, value in (('user.name', 'Fixture'), ('user.email', 'fixture@example.invalid'),
                               ('commit.gpgsign', 'false')):
                git(clone, 'config', key, value)
            git(clone, 'remote', 'add', 'origin', str(remote))
        git(shared, 'commit', '-q', '--allow-empty', '-m', 'pinned')
        self.assertEqual(owner._publish_shared_branch(shared, 'shared-reviewed'), 'pushed')
        pinned = git(shared, 'rev-parse', 'HEAD')
        # Another checkout lands newer work on the branch after the release pinned its commit.
        git(other, 'fetch', '-q', 'origin', 'shared-reviewed')
        git(other, 'reset', '-q', '--hard', 'FETCH_HEAD')
        git(other, 'commit', '-q', '--allow-empty', '-m', 'later work')
        git(other, 'push', '-q', 'origin', 'shared-reviewed')
        later = git(other, 'rev-parse', 'HEAD')
        self.assertEqual(owner._publish_shared_branch(shared, 'shared-reviewed'), 'contained')
        self.assertEqual(git(remote, 'rev-parse', 'shared-reviewed'), later)
        self.assertEqual(git(shared, 'rev-parse', 'HEAD'), pinned)
        # Diverged local work is still pushed, and GitHub's rejection still fails the release.
        git(shared, 'commit', '-q', '--allow-empty', '-m', 'unpublished')
        with self.assertRaises(subprocess.CalledProcessError):
            owner._publish_shared_branch(shared, 'shared-reviewed')

    def test_fresh_tag_persists_owner_intent_before_push(self):
        self.receipt.unlink()
        self.git('tag', '-d', self.tag)
        self.client.tag_exists = False
        run = subprocess.run
        pushes = []
        def command(argv, **kwargs):
            if argv[:2] == ['git', 'push']:
                record = json.loads(self.receipt.read_text())
                self.assertEqual(record['status'], 'tag-push-intent')
                self.tag_object = self.git('rev-parse', 'refs/tags/' + self.tag)
                self.assertEqual(record['tag_object'], self.tag_object)
                self.assertEqual(record['binding']['github_validation'], 'on')
                self.assertNotIn('Build-Manager-Hosted-Validation:', self.git('for-each-ref', '--format=%(contents)', 'refs/tags/' + self.tag))
                self.client.tag_exists = True
                pushes.append(argv)
                return subprocess.CompletedProcess(argv, 0)
            return run(argv, **kwargs)
        with patch.object(owner.subprocess, 'run', side_effect=command):
            self.assertEqual(self.run_owned(), 0)
        self.assertEqual(len(pushes), 1)

    def test_source_tag_and_observation_keep_one_lock_and_durable_effect_order(self):
        from build_manager.profiles import save_json
        self.seed(status='prepared', run_id=None)
        self.git('tag', '-d', self.tag)
        self.client.tag_exists = False
        active = False
        events = []
        run, git, read_text = subprocess.run, owner.git, Path.read_text
        get, asset, terminal = self.client.get, owner._publication_asset, owner._publication_terminal

        @contextmanager
        def lock(path):
            nonlocal active
            self.assertFalse(active)
            self.assertEqual(path, self.receipt.with_suffix('.lock'))
            active = True
            events.append('locked')
            try:
                yield
            finally:
                events.append('unlocked')
                active = False

        def read(path, *args, **kwargs):
            if path == self.receipt:
                self.assertTrue(active, 'Receipt binding must be read under the publication lock')
            return read_text(path, *args, **kwargs)

        def save(path, value):
            self.assertTrue(active)
            events.append('save:' + value['status'])
            save_json(path, value)

        def source(root, *args):
            if args == ('status', '--porcelain'):
                return ''
            if args == ('branch', '--show-current'):
                return 'shared-reviewed'
            return git(root, *args)

        def command(argv, **kwargs):
            if argv[:2] not in (['git', 'push'], ['git', 'tag']):
                return run(argv, **kwargs)
            self.assertTrue(active)
            if argv[:2] == ['git', 'tag']:
                events.append('create-tag')
                self.assertEqual(json.loads(self.receipt.read_text())['status'], 'tag-create-intent')
                return run(argv, **kwargs)
            target = argv[-1]
            events.append('push:' + target)
            record = json.loads(self.receipt.read_text())
            if target == 'refs/tags/' + self.tag:
                self.assertEqual(record['status'], 'tag-push-intent')
                self.tag_object = self.git('rev-parse', target)
                self.assertEqual(record['tag_object'], self.tag_object)
                self.client.tag_exists = True
            else:
                self.assertEqual(record['status'], 'branch-push-intent')
            return subprocess.CompletedProcess(argv, 0)

        def provider_read(*args, **kwargs):
            self.assertTrue(active)
            return get(*args, **kwargs)

        def observe(callback, label, *args, **kwargs):
            self.assertTrue(active)
            events.append(label)
            return callback(*args, **kwargs)

        with patch('build_manager.locking.workspace_lock', side_effect=lock), \
                patch('build_manager.profiles.save_json', side_effect=save), \
                patch.object(Path, 'read_text', read), patch.object(owner, 'git', side_effect=source), \
                patch.object(owner.subprocess, 'run', side_effect=command), \
                patch.object(self.client, 'get', side_effect=provider_read), \
                patch.object(owner, '_publication_asset', side_effect=lambda *a, **k: observe(asset, 'asset', *a, **k)), \
                patch.object(owner, '_publication_terminal', side_effect=lambda *a, **k: observe(terminal, 'jobs', *a, **k)):
            self.assertEqual(owner._owned_release_source(self.root, self.client, self.tag, self.commit, Event(),
                receipt=self.receipt, owner=self.token, reuse_test_results=True,
                published_commit=False, timeout=.2, poll=.001), 0)
        self.assertEqual(events, ['locked', 'save:branch-push-intent', 'push:shared-reviewed',
            'push:' + self.commit + ':refs/heads/alpha', 'save:tag-create-intent', 'create-tag',
            'save:tag-push-intent', 'push:refs/tags/' + self.tag, 'save:tag-pushed', 'asset',
            'save:tag-pushed', 'jobs', 'asset', 'save:verified', 'unlocked'])

    def test_unknown_local_tag_creation_resumes_without_recreating(self):
        self.receipt.unlink()
        self.git('tag', '-d', self.tag)
        self.client.tag_exists = False
        run = subprocess.run
        creates, pushes = [], []

        def command(argv, **kwargs):
            if argv[:2] == ['git', 'tag']:
                self.assertEqual(json.loads(self.receipt.read_text())['status'], 'tag-create-intent')
                creates.append(argv)
                run(argv, **kwargs)
                raise subprocess.CalledProcessError(1, argv)
            if argv[:2] == ['git', 'push']:
                pushes.append(argv)
                self.tag_object = self.git('rev-parse', 'refs/tags/' + self.tag)
                self.client.tag_exists = True
                return subprocess.CompletedProcess(argv, 0)
            return run(argv, **kwargs)

        with patch.object(owner.subprocess, 'run', side_effect=command):
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_owned()
            self.assertEqual(json.loads(self.receipt.read_text())['status'], 'tag-create-intent')
            self.assertEqual(self.run_owned(), 0)
        self.assertEqual(len(creates), 1)
        self.assertEqual(len(pushes), 1)

    def test_accepted_tag_push_unknown_resumes_without_second_push(self):
        self.receipt.unlink()
        self.git('tag', '-d', self.tag)
        self.client.tag_exists = False
        run = subprocess.run
        pushes = []
        def command(argv, **kwargs):
            if argv[:2] == ['git', 'push']:
                pushes.append(argv)
                self.tag_object = self.git('rev-parse', 'refs/tags/' + self.tag)
                self.client.tag_exists = True
                raise subprocess.CalledProcessError(1, argv)
            return run(argv, **kwargs)
        with patch.object(owner.subprocess, 'run', side_effect=command):
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_owned()
            self.assertEqual(self.run_owned(), 0)
        self.assertEqual(len(pushes), 1)

    def test_metadata_repair_reads_captured_notes_and_preserves_state_and_assets(self):
        script = self.root / '.github/scripts/publish_release.py'
        script.parent.mkdir(parents=True)
        shutil.copyfile(Path(owner.__file__).parents[1] / '.github/scripts/publish_release.py', script)
        notes = self.root / '.github/release-notes/v0.2.0-alpha.1.md'
        notes.parent.mkdir()
        notes.write_text('# Old title\n\nReviewed exact description.\n')
        self.git('add', '.github')
        self.git('commit', '-qm', 'Captured reviewed notes')
        source = self.git('rev-parse', 'HEAD')
        release = copy.deepcopy(self.client.release)
        before = copy.deepcopy(release['assets'])
        actual = self.real_metadata(self.root, source, self.tag, release, self.client, Event())
        self.assertEqual(actual['name'], 'Logistics 0.2.0-alpha.99')
        self.assertEqual(actual['body'], '# Logistics 0.2.0-alpha.99\n\nReviewed exact description.\n')
        self.assertEqual(actual['assets'], before)
        self.assertFalse(actual['draft'])
        self.assertTrue(actual['prerelease'])
        self.assertEqual(self.client.posts, [('PATCH', dict(name=actual['name'], body=actual['body']))])
        self.real_metadata(self.root, source, self.tag, actual, self.client, Event())
        self.assertEqual(len(self.client.posts), 1)

    def test_owned_existing_asset_and_exact_terminal_jobs_rescue_stale_aggregate(self):
        with patch.object(owner.subprocess, 'run', wraps=subprocess.run) as run:
            self.assertEqual(self.run_owned(), 0)
        self.assertTrue(self.verified)
        self.assertFalse(self.client.posts)
        self.assertFalse(any(call.args[0][:2] == ['git', 'push'] for call in run.call_args_list))
        proof = json.loads(self.receipt.read_text())['proof']
        self.assertEqual(proof['aggregate_status'], 'queued')
        self.assertEqual(proof['run_attempt'], 1)

    def test_terminal_contract_accepts_cosmetic_edits_in_captured_workflow(self):
        source = self.workflow.read_text()
        formatted = source.replace('on:\n', "'on': # trigger configuration\n", 1).replace(
            '  contents: read\n  actions: read', '  actions: read\n  contents: read').replace(
            'needs: [evidence, validate, mobile-build, mobile-runtime]',
            'needs:\n      - mobile-runtime\n      - evidence\n      - mobile-build\n      - validate').replace(
            'needs: package', 'needs: [package]').replace(
            "needs.package.result == 'success'", "needs.package.result=='success'")
        self.assertNotEqual(formatted, source)
        self.workflow.write_bytes(formatted.replace('\n', '\r\n').encode())
        self.git('add', '.github/workflows/release.yml')
        self.git('commit', '-qm', 'Reformat synthetic release workflow')
        captured = self.git('rev-parse', 'HEAD')
        self.workflow.write_text('jobs: {}\n')

        self.assertTrue(owner._publication_terminal(self.root, captured, self.client.jobs))

    def test_terminal_contract_rejects_workflow_drift(self):
        source = self.workflow.read_bytes().replace(b'\r\n', b'\n')
        changes = (
            (b'  publish:\n', b'  ship:\n'),
            (b'  publish:\n', b'  publish:\n    name: Ship\n'),
            (b'needs: [evidence, validate, mobile-build, mobile-runtime]', b'needs: [evidence, validate, mobile-build]'),
            (b'needs: package', b'needs: evidence'),
            (b'needs: package', b'needs: [package, package]'),
            (b'needs.evidence.result ==', b'needs.evidence.result !='),
            (b"needs.package.result == 'success'", b"needs.package.result == 'suc cess'"),
            (b'archive-platform-checks.yml', b'other-checks.yml'),
            (b'run: python .github/scripts/select_release_evidence.py', b'run: echo success'),
            (b'    timeout-minutes: 8', b'    timeout-minutes: 9'),
            (b'    timeout-minutes: 5', b'    timeout-minutes: 5\n    continue-on-error: true'),
            (b'actions/download-artifact@', b'actions/upload-artifact@'),
            (b"        if: needs.evidence.outputs['hosted-skip'] != 'true'", b'        if: [true]'),
            (b'persist-credentials: false', b"persist-credentials: 'false'"),
            (b'    needs: package', b'    needs: evidence\n    needs: package'),
            (b'    needs: package', b'    needs: [package'),
            (b'  evidence:', b'  evidence: &anchor'),
        )
        for original, changed in changes:
            with self.subTest(changed=changed):
                self.assertIn(original, source)
                with self.assertRaisesRegex(ValueError, 'Release DAG changed'):
                    verify_release_workflow(source.replace(original, changed, 1))

    def test_terminal_contract_retains_the_earlier_evidence_timeout(self):
        source = self.workflow.read_bytes()
        self.assertTrue(verify_release_workflow(source.replace(
            b'    timeout-minutes: 8', b'    timeout-minutes: 3', 1)))

    def test_changed_captured_gate_prevents_transient_rerun(self):
        self.workflow.write_text(self.workflow.read_text().replace(
            "github.event_name == 'push'", "github.event_name == 'workflow_dispatch'"))
        self.git('add', '.github/workflows/release.yml')
        self.git('commit', '-qm', 'Change synthetic publication condition')
        self.commit = self.git('rev-parse', 'HEAD')
        self.git('tag', '-fa', self.tag, self.commit, '-m', self.message)
        self.tag_object = self.git('rev-parse', 'refs/tags/' + self.tag)
        self.seed()
        self.failed('timed_out', artifact=True)

        with self.assertRaisesRegex(ValueError, 'Release DAG changed'):
            self.run_owned()

        self.assertFalse(self.client.posts)
        record = json.loads(self.receipt.read_text())
        self.assertEqual(record['reruns'], [])
        self.assertNotIn('proof', record)

    def test_unowned_existing_tag_is_not_adopted(self):
        self.receipt.unlink()
        with self.assertRaisesRegex(ValueError, 'without this operation'):
            self.run_owned()
        self.assertFalse(self.receipt.exists())

    def test_owner_source_and_dependency_mismatch_are_rejected(self):
        for field, value in (('owner', 'd' * 32), ('commit', 'e' * 40), ('commonUtils_commit', 'f' * 40)):
            with self.subTest(field=field):
                saved = self.seed()
                saved['binding'][field] = value
                self.receipt.write_text(json.dumps(saved))
                with self.assertRaisesRegex(ValueError, 'differs'):
                    self.run_owned()
        self.assertFalse(self.client.posts)

    def test_moved_tag_is_rejected(self):
        self.tag_object = 'f' * 40
        with self.assertRaisesRegex(ValueError, 'unowned, moved'):
            self.run_owned()

    def test_missing_new_sdk_apis_fail_before_any_source_or_provider_effect(self):
        with patch.object(owner.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'lacks owned publication recovery'):
                owner._owned_release_source(self.root, object(), self.tag, self.commit, Event(),
                    receipt=self.receipt, owner=self.token, reuse_test_results=True, published_commit=True)
        run.assert_not_called()

    def test_missing_workflow_parser_fails_before_any_source_or_provider_effect(self):
        with patch('importlib.import_module', side_effect=ModuleNotFoundError('yaml')) as load, \
                patch.object(owner.subprocess, 'run') as run, patch.object(self.client, 'get') as read:
            with self.assertRaisesRegex(RuntimeError, 'requires the locked desktop dependencies'):
                self.run_owned()
        load.assert_called_once_with('logistics_build.release_workflow_contract')
        run.assert_not_called()
        read.assert_not_called()

    def test_pre_cancelled_or_invalid_budget_or_commit_has_no_provider_effect(self):
        for change in ({'timeout': 0}, {'poll': float('inf')}, {'commit': 'HEAD'}, {'cancelled': True}):
            event = Event()
            if change.get('cancelled'):
                event.set()
            with self.subTest(change=change), patch.object(self.client, 'get') as read:
                with self.assertRaises((ValueError, RuntimeError)):
                    owner._owned_release_source(self.root, self.client, self.tag, change.get('commit', self.commit), event,
                        receipt=self.receipt, owner=self.token, reuse_test_results=True, published_commit=True,
                        timeout=change.get('timeout', .2), poll=change.get('poll', .001))
                read.assert_not_called()

    def failed(self, conclusion='failure', artifact=False):
        self.client.jobs[0].update(conclusion=conclusion, steps=[
            dict(number=1, name='Verify recent exact-source workflow evidence', conclusion='success'),
            dict(number=2, name='Run actions/upload-artifact@verified', conclusion=conclusion)] if artifact else
            [dict(number=1, name='Run application tests', conclusion='failure')])
        self.client.jobs[-2]['conclusion'] = self.client.jobs[-1]['conclusion'] = 'skipped'

    def test_valid_zip_never_overrides_product_gate_failure(self):
        self.failed()
        with self.assertRaisesRegex(RuntimeError, 'Required release jobs failed'):
            self.run_owned()
        self.assertTrue(self.verified)
        self.assertFalse(self.client.posts)
        self.assertNotEqual(json.loads(self.receipt.read_text())['status'], 'verified')

    def test_cancelled_artifact_finalization_html_permits_one_failed_jobs_rerun(self):
        self.failed('cancelled', artifact=True)
        self.assertEqual(self.run_owned(), 0)
        self.assertEqual(self.client.posts, [(77, 1)])
        self.assertEqual(json.loads(self.receipt.read_text())['attempt'], 2)

    def test_user_cancellation_without_finalization_proof_is_not_retried(self):
        self.failed('cancelled', artifact=True)
        self.client.job_log = lambda *args, **kwargs: 'User cancelled this job'
        with self.assertRaisesRegex(RuntimeError, 'Required release jobs failed'):
            self.run_owned()
        self.assertFalse(self.client.posts)

    def test_unknown_post_is_reconciled_read_only_on_resume(self):
        self.failed('timed_out', artifact=True)
        self.client.unknown = True
        with self.assertRaisesRegex(RuntimeError, 'response unknown'):
            self.run_owned()
        self.assertEqual(self.client.posts, [(77, 1)])
        self.assertEqual(json.loads(self.receipt.read_text())['reruns'][-1]['status'], 'intent')
        self.assertEqual(self.run_owned(), 0)
        self.assertEqual(self.client.posts, [(77, 1)])
        self.assertEqual(self.client.reconciles, [1])

    def test_second_artifact_failure_never_sends_second_rerun(self):
        self.failed('timed_out', artifact=True)
        rerun = self.client.rerun_failed

        def fail_again(*args, **kwargs):
            accepted = rerun(*args, **kwargs)
            self.failed('timed_out', artifact=True)
            return accepted

        with patch.object(self.client, 'rerun_failed', side_effect=fail_again):
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, 'Required release jobs failed'):
                    self.run_owned()
        self.assertEqual(self.client.posts, [(77, 1)])
        record = json.loads(self.receipt.read_text())
        self.assertEqual(record['status'], 'failed')
        self.assertEqual(record['failed_attempt'], 2)
        self.assertEqual(len(record['reruns']), 1)

    RATE_LIMITED = (
        "2026-12-12T17:33:01.0Z FAILURE: Build failed with an exception.\n"
        "2026-12-12T17:33:01.1Z > Could not resolve all artifacts for configuration 'classpath'.\n"
        "2026-12-12T17:33:01.2Z    > Could not GET 'https://repo.maven.apache.org/maven2/com/chaquo/python/gradle/17.0.0/"
        "gradle-17.0.0.pom'. Received status code 429 from server: Too Many Requests\n"
        "2026-12-12T17:33:01.3Z BUILD FAILED in 12s\n")

    def android_rate_limited(self, log=RATE_LIMITED):
        jobs = self.client.jobs
        jobs[-2]['conclusion'] = jobs[-1]['conclusion'] = 'skipped'
        build = dict(id=90, name='mobile-build / Build shared Android test app', status='completed', conclusion='failure',
                     steps=[dict(number=1, name='Prepare a clean, curated mobile payload', conclusion='success'),
                            dict(number=2, name='Generate and build the Android application', conclusion='failure')])
        gate = dict(id=91, name='mobile-build / Require every selected native check', status='completed', conclusion='failure',
                    steps=[dict(number=1, name='Reject failed, cancelled or required skipped checks', conclusion='failure')])
        jobs[2:3] = [build, gate]
        self.client.job_log = lambda *args, **kwargs: log

    def test_android_dependency_rate_limit_permits_one_failed_jobs_rerun(self):
        self.android_rate_limited()
        self.assertEqual(self.run_owned(), 0)
        self.assertEqual(self.client.posts, [(77, 1)])
        self.assertEqual(json.loads(self.receipt.read_text())['attempt'], 2)

    def test_android_failures_other_than_dependency_rate_limits_are_not_retried(self):
        cases = {
            'compile error': self.RATE_LIMITED.replace('status code 429', 'status code 404'),
            'tests ran': self.RATE_LIMITED + '2026-12-12T17:34:00.0Z > Task :app:compileDebugKotlin\n',
            'no gradle report': 'Received status code 429 from server\n',
        }
        for label, log in cases.items():
            with self.subTest(label):
                self.setUp()
                self.android_rate_limited(log)
                with self.assertRaisesRegex(RuntimeError, 'Required release jobs failed'):
                    self.run_owned()
                self.assertFalse(self.client.posts)

    def test_dependency_rate_limit_never_hides_another_failed_job(self):
        self.android_rate_limited()
        self.client.jobs[1].update(conclusion='failure', steps=[dict(number=1, name='Run application tests', conclusion='failure')])
        with self.assertRaisesRegex(RuntimeError, 'Required release jobs failed'):
            self.run_owned()
        self.assertFalse(self.client.posts)

    def ios_runner_disconnected(self):
        from logistics_build.hosted_requirements import RUNNER_DISCONNECTED, RUNNER_UNAVAILABLE

        jobs = self.client.jobs
        jobs[-2].update(conclusion='failure', steps=[
            dict(number=1, name='Check hosted validation results', conclusion='failure')])
        jobs[-1]['conclusion'] = 'skipped'
        iphone = dict(id=90, name='mobile-build / Validate iOS iphone', status='completed', conclusion='failure',
                      runner_id=12, runner_group_name='GitHub Actions', check_run_url=(
                          'https://api.github.com/repos/owner/project/check-runs/90'), steps=[
            dict(number=1, name='Restore the shared test application', started_at='started', completed_at='done', conclusion='success'),
            dict(number=2, name='Exercise panels, rotation and safe areas', started_at='started', completed_at=None, conclusion=None),
            dict(number=3, name='Preserve device reports and diagnostics', started_at=None, completed_at=None, conclusion=None),
        ])
        gate = dict(id=91, name='mobile-build / Require every selected native check', status='completed',
                    conclusion='failure', steps=[dict(number=1, name='Reject failed, cancelled or required skipped checks',
                                                     conclusion='failure')])
        ipad = dict(id=92, name='mobile-build / Validate iOS ipad', status='completed', conclusion='cancelled',
                    runner_id=0, steps=[], check_run_url='https://api.github.com/repos/owner/project/check-runs/92')
        jobs[2:3] = [iphone, gate, ipad]
        annotations = {90: [dict(path='.github', annotation_level='failure', message=RUNNER_DISCONNECTED)],
                       92: [dict(path='.github', annotation_level='failure', message=RUNNER_UNAVAILABLE)]}
        original_get = self.client.get

        def get(path, **kwargs):
            if '/check-runs/' in path:
                return annotations[int(path.split('/check-runs/', 1)[1].split('/', 1)[0])]
            return original_get(path, **kwargs)

        self.client.get = get
        return iphone, annotations

    def test_confirmed_ios_runner_disconnect_retries_failed_release_jobs(self):
        self.ios_runner_disconnected()
        self.assertEqual(self.run_owned(), 0)
        self.assertEqual(self.client.posts, [(77, 1)])
        self.assertEqual(json.loads(self.receipt.read_text())['attempt'], 2)

    def test_two_ios_disconnects_require_both_exact_provider_verdicts(self):
        for confirmed in (True, False):
            with self.subTest(confirmed=confirmed):
                self.setUp()
                iphone, annotations = self.ios_runner_disconnected()
                ipad = next(job for job in self.client.jobs if job['name'] == 'mobile-build / Validate iOS ipad')
                ipad.update(conclusion='failure', runner_id=13, runner_group_name='GitHub Actions',
                            steps=[dict(step) for step in iphone['steps']])
                if confirmed:
                    annotations[92] = [dict(row) for row in annotations[90]]
                    self.assertEqual(self.run_owned(), 0)
                    self.assertEqual(self.client.posts, [(77, 1)])
                else:
                    with self.assertRaisesRegex(RuntimeError, 'Required release jobs failed'):
                        self.run_owned()
                    self.assertFalse(self.client.posts)

    def test_disconnect_never_masks_a_test_result_or_another_failure(self):
        for scenario in ('app verdict', 'user cancellation', 'other failure'):
            with self.subTest(scenario=scenario):
                self.setUp()
                iphone, annotations = self.ios_runner_disconnected()
                if scenario == 'app verdict':
                    iphone['steps'][1].update(completed_at='done', conclusion='failure')
                elif scenario == 'user cancellation':
                    annotations[90][0]['message'] = 'The operation was canceled.'
                else:
                    self.client.jobs[1].update(conclusion='failure', steps=[
                        dict(number=1, name='Run application tests', conclusion='failure')])
                with self.assertRaisesRegex(RuntimeError, 'Required release jobs failed'):
                    self.run_owned()
                self.assertFalse(self.client.posts)

    def test_cancelled_observation_resumes_without_republishing(self):
        cancelled = Event()
        asset = owner._publication_asset

        def stop_after_asset(*args, **kwargs):
            result = asset(*args, **kwargs)
            cancelled.set()
            return result

        with patch.object(owner, '_publication_asset', side_effect=stop_after_asset):
            with self.assertRaisesRegex(TimeoutError, 'resume this exact receipt/tag'):
                owner._owned_release_source(self.root, self.client, self.tag, self.commit, cancelled,
                    receipt=self.receipt, owner=self.token, reuse_test_results=True,
                    published_commit=True, timeout=5, poll=.001)
        record = json.loads(self.receipt.read_text())
        self.assertEqual(record['status'], 'observation-stopped')
        self.assertEqual(record['tag_object'], self.tag_object)
        self.assertNotIn('proof', record)
        with patch.object(owner.subprocess, 'run', wraps=subprocess.run) as run:
            self.assertEqual(self.run_owned(), 0)
        self.assertFalse(any(call.args[0][:2] in (['git', 'tag'], ['git', 'push']) for call in run.call_args_list))
        self.assertFalse(self.client.posts)

    def test_cancellation_after_terminal_witness_prevents_verified_receipt(self):
        cancelled = Event()
        terminal = owner._publication_terminal

        def stop_after_jobs(*args):
            result = terminal(*args)
            cancelled.set()
            return result

        with patch.object(owner, '_publication_terminal', side_effect=stop_after_jobs):
            with self.assertRaisesRegex(RuntimeError, 'cancelled before external effect or completion'):
                owner._owned_release_source(self.root, self.client, self.tag, self.commit, cancelled,
                    receipt=self.receipt, owner=self.token, reuse_test_results=True,
                    published_commit=True, timeout=5, poll=.001)
        self.assertNotIn('proof', json.loads(self.receipt.read_text()))
        self.assertFalse(self.client.posts)

    def test_partial_release_is_observed_without_upload_or_metadata_patch(self):
        self.client.partial = 2
        self.assertEqual(self.run_owned(), 0)
        self.assertGreaterEqual(self.client.asset_reads, 3)
        self.assertFalse(self.client.posts)

    def test_asset_deleted_or_replaced_before_terminal_witness_never_passes(self):
        terminal = owner._publication_terminal
        original = copy.deepcopy(self.client.release)
        for replaced in (False, True):
            with self.subTest(replaced=replaced):
                self.seed()
                self.client.release = copy.deepcopy(original)
                def observe(root, commit, jobs):
                    if replaced:
                        self.client.release['assets'][0]['id'] = 999
                    else:
                        self.client.release = None
                    return terminal(root, commit, jobs)
                with patch.object(owner, '_publication_terminal', side_effect=observe):
                    with self.assertRaisesRegex(RuntimeError, 'changed during gate observation'):
                        self.run_owned()
                self.assertNotEqual(json.loads(self.receipt.read_text())['status'], 'verified')
                self.assertFalse(self.client.posts)
        self.client.release = original

    def test_early_visible_success_jobs_are_not_terminal_proof(self):
        self.client.jobs = self.client.jobs[:1]
        with self.assertRaises(TimeoutError):
            self.run_owned(timeout=.2)
        self.assertFalse(self.client.posts)

    def test_release_state_and_duplicate_asset_are_strict(self):
        for changes in (dict(tag_name='v0.2.0-beta.99'), dict(prerelease=False),
                        dict(assets=self.client.release['assets'] * 2)):
            with self.subTest(changes=changes):
                original = copy.deepcopy(self.client.release)
                self.client.release.update(changes)
                with self.assertRaisesRegex(RuntimeError, 'identity or channel'):
                    self.run_owned()
                self.client.release = original


if __name__ == '__main__':
    unittest.main()
