"""Only complete, fresh, exact-commit trusted workflow coverage can be reused."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

# TEST_STAGE = TestStage.REGRESSION
from copy import deepcopy
from datetime import datetime, timezone
import unittest
from select_release_evidence import select, REQUIRED, hosted_validation_mode


class ReleaseEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.sha = 'a' * 40
        self.now = datetime(2026, 10, 27, tzinfo=timezone.utc)
        self.run = dict(id=42, head_sha=self.sha, path=REQUIRED['validate'][0],
            status='completed', conclusion='success', event='push',
            head_repository={'full_name': 'fixture/repo'}, html_url='https://github.com/fixture/repo/actions/runs/42')
        self.jobs = [dict(name=name, status='completed', conclusion='success', completed_at='2026-10-26T23:00:00Z')
                     for name in REQUIRED['validate'][1]]

    def inspect(self):
        def request(path):
            return {'workflow_runs': [self.run]} if path.startswith('/actions/runs?') else {'jobs': self.jobs}
        return select(request, 'fixture/repo', self.sha, now=self.now)

    def test_complete_exact_commit_matrix_is_reused_with_provenance(self):
        self.assertEqual(self.inspect()['validate']['run_id'], 42)
        self.assertNotIn('mobile-build', self.inspect())

    def test_partial_failed_stale_different_source_or_fork_never_skips(self):
        original = deepcopy(self.jobs)
        self.jobs.pop()
        self.assertEqual(self.inspect(), {})
        for changes in ({'conclusion': 'failure'}, {'conclusion': 'skipped'}, {'completed_at': '2026-10-24T00:00:00Z'}):
            self.jobs = deepcopy(original)
            self.jobs[0].update(changes)
            self.assertEqual(self.inspect(), {})
        self.jobs = original
        for changes in ({'head_sha': 'b' * 40}, {'event': 'pull_request'}, {'head_repository': {'full_name': 'fork/repo'}}):
            saved = deepcopy(self.run)
            self.run.update(changes)
            self.assertEqual(self.inspect(), {})
            self.run = saved


    def test_android_build_and_ui_are_both_required_for_native_evidence_reuse(self):
        self.run['path'] = REQUIRED['mobile-build'][0]
        required = REQUIRED['mobile-build'][1]
        self.assertIn('Build shared Android test app', required)
        self.assertIn('Validate Android', required)
        self.jobs = [dict(name=name, status='completed', conclusion='success',
                         completed_at='2026-10-26T23:00:00Z') for name in required]
        self.assertIn('mobile-build', self.inspect())
        original = deepcopy(self.jobs)
        for name in ('Build shared Android test app', 'Validate Android'):
            for status in ('failure', 'skipped', 'cancelled'):
                self.jobs = deepcopy(original)
                next(job for job in self.jobs if job['name'] == name)['conclusion'] = status
                self.assertNotIn('mobile-build', self.inspect())
            self.jobs = [job for job in deepcopy(original) if job['name'] != name]
            self.assertNotIn('mobile-build', self.inspect())

    def test_debug_off_forces_fresh_without_consulting_previous_hosted_passes(self):
        from unittest.mock import Mock
        request = Mock(side_effect=AssertionError('Fresh debug policy must not reuse prior runs'))
        self.assertEqual(select(request, 'fixture/repo', self.sha, now=self.now, reuse_allowed=False), {})
        request.assert_not_called()


class ReleasePublicationWorkflowTests(unittest.TestCase):
    def test_publish_survives_reused_validation_but_requires_successful_package(self):
        from pathlib import Path
        workflow = (Path(__file__).resolve().parents[1] / 'workflows/release.yml').read_text()
        publish = workflow.split('\n  publish:\n', 1)[1]
        condition = publish.split('    if: >-\n', 1)[1].split('    runs-on:', 1)[0]
        # An explicit status check suppresses implicit success() propagation
        # from deliberately skipped validation ancestors. Packaging still gates publication.
        self.assertIn('always()', condition)
        self.assertIn('!cancelled()', condition)
        self.assertIn("needs.package.result == 'success'", condition)
        self.assertIn("github.event_name == 'push'", condition)
        self.assertIn("startsWith(github.ref, 'refs/tags/v')", condition)


class HostedValidationPolicyTests(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        import subprocess
        from tempfile import TemporaryDirectory
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.subprocess = subprocess
        self.git('init', '-q')
        self.git('config', 'user.name', 'Policy fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('config', 'tag.gpgsign', 'false')
        (self.root / 'source').write_text('reviewed source')
        self.git('add', 'source')
        self.git('commit', '-qm', 'Synthetic source')
        self.commit = self.git('rev-parse', 'HEAD')
        self.ref = 'refs/tags/v0.2.0-alpha.7'
        self.owner = 'Build-Manager-Publication: ' + 'b' * 32

    def git(self, *args):
        return self.subprocess.check_output(['git', *args], cwd=self.root, stderr=self.subprocess.PIPE, text=True).strip()

    def tag(self, policy):
        self.git('tag', '-a', self.ref.removeprefix('refs/tags/'), '-m', self.owner + '\n' + policy)

    def mode(self, event='push', commit=None):
        return hosted_validation_mode(self.root, commit or self.commit, self.ref, event)

    def test_default_strict_lightweight_and_annotated_tags(self):
        self.git('tag', self.ref.removeprefix('refs/tags/'))
        self.assertEqual(self.mode(), 'on')
        self.git('tag', '-d', self.ref.removeprefix('refs/tags/'))
        self.tag('Ordinary reviewed tag')
        self.assertEqual(self.mode(), 'on')

    def test_explicit_owned_annotated_push_tag_selects_distinct_off_mode(self):
        self.tag('Build-Manager-Hosted-Validation: off')
        self.assertEqual(self.mode(), 'off')
        self.assertEqual(self.mode(event='workflow_dispatch'), 'on')

    def test_unknown_duplicate_malformed_and_unowned_opt_out_fail_closed(self):
        for policy in ('Build-Manager-Hosted-Validation: maybe',
                       'Build-Manager-Hosted-Validation: off\nBuild-Manager-Hosted-Validation: on',
                       'build-manager-hosted-validation: off',
                       'Build-Manager-Hosted-Validation=off'):
            with self.subTest(policy=policy):
                self.tag(policy)
                with self.assertRaises(ValueError):
                    self.mode()
                self.git('tag', '-d', self.ref.removeprefix('refs/tags/'))
        self.git('tag', '-a', self.ref.removeprefix('refs/tags/'), '-m', 'Build-Manager-Hosted-Validation: off')
        with self.assertRaisesRegex(ValueError, 'owned publication'):
            self.mode()

    def test_policy_is_bound_to_exact_source(self):
        self.tag('Build-Manager-Hosted-Validation: off')
        with self.assertRaisesRegex(ValueError, 'captured source'):
            self.mode(commit='a' * 40)

    def promotion_fixture(self):
        from select_release_evidence import RELEASE_WORKFLOW
        self.tag('Build-Manager-Hosted-Validation: on')
        promotion = 'refs/tags/v0.2.0-beta.3'
        self.git('tag', '-a', promotion.removeprefix('refs/tags/'),
                 '-m', self.owner + '\nBuild-Manager-Hosted-Validation: on')
        now = datetime(2026, 12, 29, 15, tzinfo=timezone.utc)
        alpha = self.ref.removeprefix('refs/tags/')
        run = dict(id=42, run_attempt=2, head_sha=self.commit, path=RELEASE_WORKFLOW, head_branch=alpha,
                   status='completed', conclusion='failure', event='push',
                   head_repository={'full_name': 'fixture/repo'}, html_url='https://github.com/fixture/repo/actions/runs/42')
        jobs = []
        def job(name, conclusion='success', step=None):
            jobs.append(dict(id=len(jobs) + 1, name=name, status='completed', conclusion=conclusion,
                             completed_at='2026-12-29T14:00:00Z',
                             steps=[dict(name=step, conclusion=conclusion)] if step else []))
        for family, (_, required) in REQUIRED.items():
            for name in sorted(required):
                job(f'{family} / {name}', 'cancelled' if name == 'Validate iOS ipad' else 'success')
        job('evidence', step='Verify recent exact-source workflow evidence')
        job('package', step='Check hosted validation results')
        job('publish', step='Publish without replacing existing assets')
        release = dict(tag_name=alpha, draft=False, published_at='2026-12-29T14:07:00Z',
                       assets=[dict(state='uploaded', size=123, name='release.zip')])

        def inspect():
            def request(path):
                if path == f'/actions/runs?head_sha={self.commit}&status=completed&per_page=100':
                    return dict(workflow_runs=[run])
                if path == '/actions/runs/42/attempts/2/jobs?per_page=100':
                    return dict(total_count=len(jobs), jobs=jobs)
                if path == f'/releases/tags/{alpha}':
                    return release
                self.fail(f'Unexpected GitHub request {path}')
            return select(request, 'fixture/repo', self.commit, root=self.root, promotion_ref=promotion, now=now)
        return inspect, run, jobs, release

    def test_promotion_reuses_only_passing_families_from_published_alpha(self):
        inspect, _, _, _ = self.promotion_fixture()
        reused = inspect()
        self.assertEqual(set(reused), {'validate', 'mobile-runtime'})
        self.assertEqual(reused['validate']['tag'], self.ref.removeprefix('refs/tags/'))
        self.assertEqual(reused['validate']['run_attempt'], 2)

    def test_promotion_requires_publication_and_current_hosted_job_evidence(self):
        inspect, run, jobs, release = self.promotion_fixture()
        for key, value in (('draft', True), ('assets', [])):
            original = release[key]
            release[key] = value
            self.assertEqual(inspect(), {})
            release[key] = original
        publish = jobs[-1]
        publish['steps'][0]['conclusion'] = 'skipped'
        self.assertEqual(inspect(), {})
        publish['steps'][0]['conclusion'] = 'success'
        macos = next(row for row in jobs if row['name'] == 'validate / macos')
        macos['completed_at'] = '2026-12-25T12:00:00Z'
        self.assertEqual(set(inspect()), {'mobile-runtime'})
        run['head_sha'] = 'a' * 40
        self.assertEqual(inspect(), {})

    def test_promotion_never_compares_an_unowned_or_moved_alpha_tag(self):
        inspect, _, _, _ = self.promotion_fixture()
        tag = self.ref.removeprefix('refs/tags/')
        self.git('tag', '-d', tag)
        self.assertEqual(inspect(), {})
        self.git('tag', '-a', tag, '-m', 'Unowned annotation')
        self.assertEqual(inspect(), {})
        self.git('tag', '-d', tag)
        self.git('commit', '--allow-empty', '-qm', 'Different source')
        moved = self.git('rev-parse', 'HEAD')
        self.git('tag', '-a', tag, moved, '-m', self.owner + '\nBuild-Manager-Hosted-Validation: on')
        self.git('checkout', '--detach', '-q', self.commit)
        self.assertEqual(inspect(), {})

    def test_off_main_never_queries_rest_or_claims_verified_reuse(self):
        import json
        import os
        from unittest.mock import Mock, patch
        import select_release_evidence as selector
        self.tag('Build-Manager-Hosted-Validation: off')
        environment = dict(GITHUB_REPOSITORY='fixture/repo', GITHUB_SHA=self.commit,
            GITHUB_REF=self.ref, GITHUB_EVENT_NAME='push', GITHUB_TOKEN='not-used',
            GITHUB_OUTPUT=str(self.root / 'output'), GITHUB_STEP_SUMMARY=str(self.root / 'summary'))
        opener = Mock()
        with patch.dict(os.environ, environment), patch.object(selector.Path, 'cwd', return_value=self.root), \
                patch.object(selector, 'build_opener', return_value=opener):
            # main's relative evidence files belong to this isolated fixture.
            prior = os.getcwd()
            try:
                os.chdir(self.root)
                selector.main()
            finally:
                os.chdir(prior)
        opener.open.assert_not_called()
        self.assertEqual(json.loads((self.root / 'release-evidence.json').read_text()), {})
        policy = json.loads((self.root / 'release-validation-policy.json').read_text())
        self.assertTrue(policy['hosted_skip'])
        self.assertEqual(policy['verified_reuse_families'], [])
        self.assertEqual(policy['source'], self.commit)
        self.assertEqual((self.root / 'output').read_text().splitlines(),
            ['hosted-skip=true', 'validate=false', 'mobile-build=false', 'mobile-runtime=false'])
        summary = (self.root / 'summary').read_text()
        self.assertIn('no hosted validation', summary)
        self.assertNotIn('reused [verified', summary)

    def test_package_gate_requires_success_explicit_reuse_or_opt_out(self):
        from check_release_validation import verify

        def verify_results(result, *, reuse=False, skip=False):
            def request(path):
                self.assertIn(result, {'failure', 'cancelled'})
                self.assertEqual(path, '/actions/runs/42/jobs?filter=latest&per_page=100')
                return dict(jobs=[], total_count=0)
            return verify(dict.fromkeys(REQUIRED, result), dict.fromkeys(REQUIRED, reuse),
                          skip, 'fixture/repo', request, '42')

        self.assertEqual(verify_results('success'), {})
        self.assertEqual(verify_results('skipped', reuse=True), {})
        self.assertEqual(verify_results('skipped', skip=True), {})
        for result in ('skipped', 'failure', 'cancelled', 'timed_out', 'in_progress'):
            with self.subTest(result=result), self.assertRaises(ValueError):
                verify_results(result)
        with self.assertRaises(ValueError):
            verify_results('failure', skip=True)

    def test_workflow_keeps_strict_default_and_separate_bypass_gate(self):
        from pathlib import Path
        workflow = (Path(__file__).resolve().parents[1] / 'workflows/release.yml').read_text()
        for family in ('validate', 'mobile-build', 'mobile-runtime'):
            job = workflow.split('\n  ' + family + ':\n', 1)[1].split('    uses:', 1)[0]
            self.assertIn("outputs['hosted-skip'] != 'true'", job)
        package = workflow.split('\n  package:\n', 1)[1].split('\n  publish:', 1)[0]
        self.assertIn("needs.evidence.result == 'success'", package)
        self.assertIn("outputs['hosted-skip'] != 'true'", package)
        self.assertIn('VALIDATE_RESULT: ${{ needs.validate.result }}', package)
        self.assertLess(package.index('Check hosted validation results'), package.index('Package tagged source'))
        self.assertIn('Package tagged source and pinned submodules', package)
        tooling = package.split('- name: Test release tooling', 1)[1]
        self.assertTrue(tooling.lstrip().startswith("if: needs.evidence.outputs['hosted-skip'] != 'true'"))
        self.assertIn('release-validation-policy.json', workflow)


class RunnerAdmissionTests(unittest.TestCase):
    def test_only_annotated_unassigned_jobs_can_release(self):
        from check_release_validation import IOS_MATRIX, IOS_SKIPPED, NATIVE_GATE, NATIVE_GATE_STEP
        from check_release_validation import RUNNER_UNAVAILABLE, verify

        family = 'mobile-build'
        names = sorted((REQUIRED[family][1] - IOS_MATRIX) | {IOS_SKIPPED, 'environment / profile'})
        jobs = [dict(id=i, name=f'{family} / {name}', status='completed', conclusion='success',
                     runner_id=17, runner_name='Hosted', steps=[])
                for i, name in enumerate(names, 1)]
        build = next(row for row in jobs if row['name'].endswith('Build shared iOS test app'))
        build.update(conclusion='cancelled', runner_id=0, runner_name='',
                     check_run_url=f'https://api.github.com/repos/fixture/repo/check-runs/{build["id"]}')
        next(row for row in jobs if row['name'].endswith(IOS_SKIPPED)).update(conclusion='skipped')
        next(row for row in jobs if row['name'].endswith(NATIVE_GATE)).update(
            conclusion='failure', steps=[dict(name=NATIVE_GATE_STEP, conclusion='failure')])
        android = next(row for row in jobs if row['name'].endswith('Validate Android'))
        results = dict.fromkeys(REQUIRED, 'success') | {family: 'failure'}
        annotations = [dict(annotation_level='failure', message=RUNNER_UNAVAILABLE)]

        def check():
            def request(path):
                if path == '/actions/runs/42/jobs?filter=latest&per_page=100':
                    return dict(jobs=jobs, total_count=len(jobs))
                self.assertEqual(path, f'/check-runs/{build["id"]}/annotations?per_page=100')
                return annotations
            return verify(results, dict.fromkeys(REQUIRED, False), False, 'fixture/repo', request, '42')

        self.assertEqual(set(check()), {build['name'], f'{family} / {NATIVE_GATE}'})
        results[family] = 'abandoned'
        self.assertEqual(set(check()), {build['name'], f'{family} / {NATIVE_GATE}'})
        build['runner_id'] = 17
        with self.assertRaises(ValueError):
            check()
        build['runner_id'] = 0
        build['steps'] = [dict(name='Run native checks', conclusion='cancelled')]
        with self.assertRaises(ValueError):
            check()
        build['steps'] = []
        android['conclusion'] = 'failure'
        with self.assertRaisesRegex(ValueError, 'Validate Android'):
            check()
        android['conclusion'] = 'success'
        annotations[0]['message'] = 'The operation was canceled.'
        with self.assertRaises(ValueError):
            check()


class StandaloneSelectorTests(unittest.TestCase):
    def test_real_script_without_pythonpath_sdk_or_submodule_remains_dependency_free(self):
        import json
        import os
        from pathlib import Path
        import shutil
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        source = Path(__file__).resolve().parents[2]
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            script = root / '.github/scripts/select_release_evidence.py'
            script.parent.mkdir(parents=True)
            shutil.copy2(source / '.github/scripts/select_release_evidence.py', script)
            (root / 'logistics_build').mkdir()
            # No package __init__, SDK, commonUtils or third-party dependencies.
            for name in ('hosted_requirements.py', 'release_test_evidence.py'):
                shutil.copy2(source / 'logistics_build' / name, root / 'logistics_build' / name)
            environment = {key:value for key,value in os.environ.items() if key not in ('PYTHONPATH','PYTHONHOME')}
            environment.update(GITHUB_REPOSITORY='fixture/repo', GITHUB_SHA='a'*40,
                GITHUB_TOKEN='fixture-no-network', LOGISTICS_REUSE_TEST_RESULTS='off',
                GITHUB_REF='refs/heads/fixture', GITHUB_EVENT_NAME='workflow_dispatch',
                BUILD_MANAGER_HOSTED_VALIDATION='off',
                GITHUB_OUTPUT=str(root/'output'), GITHUB_STEP_SUMMARY=str(root/'summary'))
            result = subprocess.run([sys.executable, '-I', '-S', str(script)], cwd=root,
                env=environment, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads((root/'release-evidence.json').read_text()), {})
            self.assertEqual((root/'output').read_text().splitlines(),
                ['hosted-skip=false','validate=false','mobile-build=false','mobile-runtime=false'])
